"""Supervisor de colisiones, medición y continuidad (QA previo al ensamblado).

Uso:
    python scripts/auditor_estudio.py --episodio 01             (medición + clips con IA)
    python scripts/auditor_estudio.py --episodio 01 --sin-ia    (solo medición con ffprobe)

También lo llama producir.py antes de unir los segmentos.

Qué hace:
1. Mide con ffprobe la duración de cada segmento de escena y la compara con voz.mp3
   (sin desincronización de audio/video).
2. Para los clips de video IA (veo-3.1-lite u otro MODELO_VIDEO) extrae 3 fotogramas
   (inicio, mitad, fin) con FFmpeg y los envía a MODELO_QA para detectar objetos que se
   atraviesan, deformaciones bruscas o pérdida del personaje.
3. Guarda `episodios/ep_XX/reporte_qa.json` con el estado de cada escena
   (aprobado / revisar).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import config
import qa_ia

TOLERANCIA_S = 0.15          # desfase máximo admitido entre suma de escenas y voz.mp3
PAUSA_FINAL_S = 0.6          # misma cola que usa producir.py tras la última palabra


# ---------------------------------------------------------------- ffprobe
def duracion_ffprobe(ruta: Path) -> float:
    """Duración exacta en segundos con ffprobe (cae a ffmpeg si ffprobe no existe)."""
    cmd = [config.FFPROBE_PATH, "-v", "error", "-show_entries", "format=duration",
           "-of", "json", str(ruta)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            return float(json.loads(r.stdout)["format"]["duration"])
    except (FileNotFoundError, KeyError, ValueError):
        pass
    return config.duracion_media(ruta)      # respaldo: ffmpeg -i


def medir_sincronia(guion: dict, duraciones: list[float], segmentos: list[Path | None],
                    voz: Path) -> dict:
    """Compara suma de escenas (planificada y medida) con voz.mp3."""
    dur_voz = duracion_ffprobe(voz)
    suma_plan = round(sum(duraciones), 3)
    por_escena, suma_real = [], 0.0
    for esc, d, seg in zip(guion["escenas"], duraciones, segmentos):
        real = None
        if seg is not None and Path(seg).exists():
            real = round(duracion_ffprobe(seg), 3)
            suma_real += real
        por_escena.append({"id": esc["id"], "duracion_plan_s": d, "duracion_medida_s": real})
    medidas = all(e["duracion_medida_s"] is not None for e in por_escena)
    suma_ref = round(suma_real, 3) if medidas else suma_plan
    # El video debe cubrir la voz y no pasarse más que la pausa final prevista.
    desfase = round(suma_ref - dur_voz, 3)
    ok = -TOLERANCIA_S <= desfase <= PAUSA_FINAL_S + TOLERANCIA_S
    return {"voz_s": round(dur_voz, 3), "suma_escenas_plan_s": suma_plan,
            "suma_escenas_medida_s": round(suma_real, 3) if medidas else None,
            "desfase_s": desfase, "tolerancia_s": TOLERANCIA_S, "aprobado": ok,
            "escenas": por_escena}


# ---------------------------------------------------------------- clips IA
def extraer_fotogramas(clip: Path, carpeta: Path, n: int) -> list[Path]:
    """3 fotogramas (inicio, mitad, fin) del clip con FFmpeg."""
    carpeta.mkdir(parents=True, exist_ok=True)
    dur = duracion_ffprobe(clip)
    tiempos = [("inicio", 0.0), ("mitad", dur / 2), ("fin", max(dur - 0.15, 0.0))]
    salidas = []
    for nombre, t in tiempos:
        destino = carpeta / f"escena_{n:02d}_{nombre}.jpg"
        config.ejecutar_ffmpeg(["-ss", f"{t:.3f}", "-i", str(clip), "-frames:v", "1",
                                "-vf", "scale=540:-2", "-q:v", "3", str(destino)])
        salidas.append(destino)
    return salidas


def auditar_clip(esc: dict, fotos: list[Path], ref: Path | None) -> dict:
    instruccion = (
        "Se te dan 3 fotogramas en orden (inicio, mitad, fin) de un clip de video IA "
        f"vertical. Acción prevista: {esc.get('accion', '')}. "
        + ("La 4.ª imagen es la referencia del personaje. " if ref else "")
        + "Verifica: (a) no hay objetos atravesándose entre sí (colisiones/clipping); "
        "(b) no hay deformaciones bruscas de rostro, cuerpo u objetos entre fotogramas; "
        "(c) el personaje no se pierde ni cambia de identidad (si debía aparecer). "
        'Responde SOLO JSON: {"aprobado": bool, "colisiones": bool, "deformaciones": bool, '
        '"personaje_perdido": bool, "problemas": ["..."]}.')
    partes = [qa_ia.parte_imagen(f) for f in fotos] + ([qa_ia.parte_imagen(ref)] if ref else [])
    r = qa_ia.consultar(instruccion, partes)
    return {"aprobado": bool(r.get("aprobado")), "colisiones": bool(r.get("colisiones")),
            "deformaciones": bool(r.get("deformaciones")),
            "personaje_perdido": bool(r.get("personaje_perdido")),
            "problemas": r.get("problemas") or []}


def _ref_personaje(esc: dict) -> Path | None:
    nombre = esc.get("personaje")
    if not nombre:
        return None
    import generar_imagenes                      # import tardío: evita ciclos
    return generar_imagenes.referencia_por_nombre(nombre)


# ---------------------------------------------------------------- principal
def auditar_episodio(ep: str, guion: dict, duraciones: list[float], segmentos: list[Path | None],
                     clips_ia: dict[int, Path], usar_ia: bool = True) -> dict:
    """Genera y guarda reporte_qa.json. `clips_ia`: {id_escena: ruta del clip video_ia}."""
    carpeta = config.dir_episodio(ep)
    reporte: dict = {"episodio": ep, "fecha": datetime.now().isoformat(timespec="seconds"),
                     "modelo_qa": config.MODELO_QA if usar_ia else None}
    sinc = reporte["sincronia"] = medir_sincronia(guion, duraciones, segmentos, carpeta / "voz.mp3")

    estados = {}
    for esc in guion["escenas"]:
        estados[int(esc["id"])] = {"id": esc["id"], "estado": "aprobado", "motivos": [],
                                   "movimiento": esc.get("movimiento"), "clip_ia": None}
    if not sinc["aprobado"]:
        for e in estados.values():
            e["estado"] = "revisar"
            e["motivos"].append(f"desfase global audio/video de {sinc['desfase_s']} s")

    qa_imagenes = config.leer_json(carpeta / "imagenes" / "qa_imagenes.json", {}) or {}
    for esc in guion["escenas"]:
        n = int(esc["id"])
        est = estados[n]
        img = qa_imagenes.get(str(n))
        if img and img.get("aprobado") is False:
            est["estado"] = "revisar"
            est["motivos"].append("Ojo IA: la imagen sigue con observaciones tras regenerar")
        clip = clips_ia.get(n)
        if clip is None:
            continue
        est["clip_ia"] = {"archivo": config.relativa(clip), "modelo": config.MODELO_VIDEO}
        if not usar_ia:
            est["clip_ia"]["auditoria"] = "omitida"
            continue
        try:
            fotos = extraer_fotogramas(clip, carpeta / "qa_frames", n)
            res = auditar_clip(esc, fotos, _ref_personaje(esc))
            est["clip_ia"]["auditoria"] = res
            if not res["aprobado"]:
                est["estado"] = "revisar"
                est["motivos"] += res["problemas"] or ["clip con anomalías"]
        except Exception as e:  # noqa: BLE001
            est["clip_ia"]["auditoria"] = {"error": str(e)}
            est["estado"] = "revisar"
            est["motivos"].append(f"no se pudo auditar el clip: {e}")

    reporte["escenas"] = list(estados.values())
    a_revisar = [e["id"] for e in estados.values() if e["estado"] != "aprobado"]
    reporte["resumen"] = {"sincronia_ok": sinc["aprobado"],
                          "escenas_aprobadas": len(estados) - len(a_revisar),
                          "escenas_a_revisar": a_revisar}
    reporte["aprobado"] = sinc["aprobado"] and not a_revisar
    config.escribir_json(carpeta / "reporte_qa.json", reporte)
    return reporte


def main() -> int:
    ap = argparse.ArgumentParser(description="Auditor de estudio: sincronía y continuidad")
    ap.add_argument("--episodio", required=True)
    ap.add_argument("--sin-ia", action="store_true", help="Solo medición local (sin API)")
    args = ap.parse_args()

    import producir                               # import tardío: producir importa este módulo
    ep = config.normalizar_episodio(args.episodio)
    guion = config.cargar_guion(ep)
    carpeta = config.dir_episodio(ep)
    tiempos = config.leer_json(carpeta / "voz_tiempos.json")
    if tiempos is None or not (carpeta / "voz.mp3").exists():
        config.registrar_error(ep, "qa_sin_voz", "Faltan voz.mp3 y voz_tiempos.json")
        return 1
    simulacro = tiempos.get("modo") != "elevenlabs"
    duraciones = producir.calcular_duraciones(guion, tiempos)
    try:
        segmentos = producir.hacer_segmentos(ep, guion, duraciones, simulacro, None)
    except Exception as e:  # noqa: BLE001
        config.registrar_error(ep, "qa_sin_material", str(e))
        return 1
    clips = {int(e["id"]): producir.ruta_video_ia(ep, e, simulacro) for e in guion["escenas"]
             if e.get("movimiento") == "video_ia"}
    clips = {n: c for n, c in clips.items() if c}
    rep = auditar_episodio(ep, guion, duraciones, segmentos, clips,
                           usar_ia=not (args.sin_ia or simulacro))
    print(f"{'OK' if rep['aprobado'] else 'REVISAR'}  "
          f"{config.relativa(carpeta / 'reporte_qa.json')}  (desfase {rep['sincronia']['desfase_s']} s; "
          f"a revisar: {rep['resumen']['escenas_a_revisar'] or 'ninguna'})")
    return 0 if rep["sincronia"]["aprobado"] else 1


if __name__ == "__main__":
    sys.exit(main())
