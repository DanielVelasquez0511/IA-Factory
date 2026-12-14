"""Genera los clips de video IA (solo escenas con movimiento "video_ia").

Uso:
    python scripts/generar_clips.py --episodio 00 --simulacro
    python scripts/generar_clips.py --episodio 01              (valida y muestra el plan)
    python scripts/generar_clips.py --episodio 01 --confirmar  (gasta API)

- Máximo MAX_CLIPS_VIDEO_IA escenas "video_ia" (si hay más, se aborta).
- Máximo 2 reintentos por escena; sondeo y descarga inmediata a clips/.
- Caché por hash del prompt: si el mp4 ya existe, no se regenera.
- Todo lo que habla con la API vive en video_api.py.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import config
import generar_imagenes
import video_api

MAX_REINTENTOS = 2
RESOLUCIONES = ("1080p", "720p", "480p")   # orden de preferencia
ASPECTO = "9:16"
ERRORES_FATALES = ("modelo_no_soporta_first_frame", "polling_origen_distinto",
                   "falta_api_key", "http_400", "http_401", "http_402")


def escenas_video_ia(guion: dict, solo: int | None = None) -> list[dict]:
    return [e for e in guion["escenas"] if e.get("movimiento") == "video_ia"
            and (solo is None or int(e["id"]) == solo)]


def prompt_video(esc: dict) -> str:
    """Prompt de movimiento: la imagen ya fija el estilo, solo se describe la acción."""
    return (f"{esc['accion']}. Cámara: {esc['camara']}. Expresión: {esc['expresion']}. "
            f"Ambiente: {esc['ambiente']}. Movimiento sutil y lento, partículas de polvo, "
            "iluminación dramática de bajo key. Sin texto ni marcas de agua.")


def ruta_clip(ep: str, esc: dict, simulacro: bool, h: str = "") -> Path:
    carpeta = config.dir_episodio(ep) / "clips"
    n = int(esc["id"])
    return carpeta / (f"sim_video_ia_{n:02d}.mp4" if simulacro else f"video_ia_{n:02d}_{h[:8]}.mp4")


def clip_simulacro(destino: Path, duracion: float, numero: int) -> None:
    """Clip de prueba `testsrc` vertical, con tono distinto por escena."""
    config.ejecutar_ffmpeg([
        "-f", "lavfi", "-i", f"testsrc=size=1080x1920:rate={config.FPS}:duration={duracion}",
        "-vf", f"hue=h={(numero * 47 + 120) % 360},format=yuv420p", "-c:v", "libx264",
        "-preset", "veryfast", "-pix_fmt", "yuv420p", "-an", destino.name], cwd=destino.parent)


def elegir_resolucion(info: dict) -> str:
    soportadas = info.get("supported_resolutions") or []
    return next((r for r in RESOLUCIONES if r in soportadas), soportadas[0] if soportadas else "")


def generar_una(ep: str, esc: dict, imagen: Path, destino: Path, info: dict) -> None:
    """Envía, sondea y descarga UN clip. Lanza ErrorVideoApi si falla."""
    dur = video_api.elegir_duracion(info, float(esc["duracion_s"]))
    res = elegir_resolucion(info)
    video_api.validar_modelo(config.MODELO_VIDEO, dur, res, ASPECTO, True, info=info)
    job = video_api.enviar_job(config.MODELO_VIDEO, prompt_video(esc), imagen, dur, res, ASPECTO)
    n = str(esc["id"])
    clips = config.leer_estado(ep).get("clips", {})
    clips[n] = {"job_id": job["id"], "estado": "enviado"}
    config.actualizar_estado(ep, clips=clips)
    final = video_api.esperar_job(video_api.url_sondeo(job))
    if final.get("status") != "completed":
        raise video_api.ErrorVideoApi(f"job_{final.get('status')}",
                                      f"El job terminó como {final.get('status')}: {final.get('error')}")
    video_api.descargar(job["id"], destino)  # de inmediato: la copia remota expira
    clips[n] = {"job_id": job["id"], "estado": "descargado", "archivo": config.relativa(destino)}
    config.actualizar_estado(ep, clips=clips)


def main() -> int:
    ap = argparse.ArgumentParser(description="Clips de video IA por escena")
    ap.add_argument("--episodio", required=True)
    ap.add_argument("--simulacro", action="store_true", help="Clips de prueba, sin API")
    ap.add_argument("--confirmar", action="store_true", help="Confirma el gasto de API")
    ap.add_argument("--solo-escena", type=int, help="Procesa solo esa escena")
    args = ap.parse_args()

    ep = config.normalizar_episodio(args.episodio)
    guion = config.cargar_guion(ep)
    todas = escenas_video_ia(guion)
    if len(todas) > config.MAX_CLIPS_VIDEO_IA:
        config.registrar_error(ep, "demasiados_clips_video_ia",
                               f"El guion tiene {len(todas)} escenas video_ia y el máximo es "
                               f"{config.MAX_CLIPS_VIDEO_IA}. Corrige el guion o MAX_CLIPS_VIDEO_IA.")
        return 1
    escenas = escenas_video_ia(guion, args.solo_escena)
    if not escenas:
        print("No hay escenas video_ia que generar.")
        return 0

    if args.simulacro:
        for esc in escenas:
            destino = ruta_clip(ep, esc, True)
            if not destino.exists():
                clip_simulacro(destino, float(esc["duracion_s"]), int(esc["id"]))
        print(f"OK  {len(escenas)} clips de simulacro en clips/")
        return 0

    # --- modo real: validar ANTES de gastar, de forma barata (solo GET) ---
    try:
        info = video_api.obtener_modelo(config.MODELO_VIDEO)
        dur_max = video_api.elegir_duracion(info, max(float(e["duracion_s"]) for e in escenas))
        video_api.validar_modelo(config.MODELO_VIDEO, dur_max, elegir_resolucion(info),
                                 ASPECTO, True, info=info)
    except video_api.ErrorVideoApi as e:
        config.registrar_error(ep, e.codigo, e.mensaje)
        return 1

    trabajos = []
    for esc in escenas:
        imagen = generar_imagenes.ruta_imagen_escena(ep, int(esc["id"]), False)
        if imagen is None:
            config.registrar_error(ep, "falta_imagen", f"Falta la imagen de la escena {esc['id']}. "
                                   "Ejecuta generar_imagenes.py primero.", escena=esc["id"])
            return 1
        h = config.hash_prompt(prompt_video(esc), config.MODELO_VIDEO, config.hash_archivo(imagen))
        destino = ruta_clip(ep, esc, False, h)
        if not destino.exists():
            trabajos.append((esc, imagen, destino))
    if not trabajos:
        print("Todos los clips ya existen (caché): no se llama a la API.")
        return 0

    print(f"Se generarán {len(trabajos)} clips con '{config.MODELO_VIDEO}' "
          f"(resolución {elegir_resolucion(info)}). Revisa el precio del modelo en OpenRouter.")
    if not args.confirmar:
        print("Falta confirmación. Repite con --confirmar.")
        return 2

    for esc, imagen, destino in trabajos:
        for intento in range(1, MAX_REINTENTOS + 2):  # 1 envío + 2 reintentos
            try:
                generar_una(ep, esc, imagen, destino, info)
                print(f"OK  escena {esc['id']}: {config.relativa(destino)}")
                break
            except video_api.ErrorVideoApi as e:
                print(f"[AVISO] escena {esc['id']}, intento {intento}: {e.codigo}", file=sys.stderr)
                # Los errores de configuración no se reintentan nunca (evita bucles).
                if e.codigo in ERRORES_FATALES or intento > MAX_REINTENTOS:
                    config.registrar_error(ep, e.codigo, e.mensaje, escena=esc["id"])
                    return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
