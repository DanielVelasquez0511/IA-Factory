"""Orquesta la producción local de un episodio y exporta final.mp4.

Uso:
    python scripts/producir.py --episodio 00 --simulacro   (todo falso, sin API)
    python scripts/producir.py --episodio 01               (usa voz, imágenes y clips ya generados)
    python scripts/producir.py --episodio 01 --solo-escena 3

Este script NO llama a ninguna API de pago. En modo real exige que ya existan
voz.mp3, voz_tiempos.json, subtitulos.ass y las imágenes (generar_*.py).

Pasos: segmentos por escena -> unión -> mezcla de audio (voz + ambiente +
música con ducking + SFX, loudnorm) -> subtítulos quemados -> final.mp4.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import auditor_estudio
import config
import generar_clips
import generar_imagenes
import movimiento_local

EXT_AUDIO = (".wav", ".mp3", ".ogg", ".m4a", ".flac")
PAUSA_FINAL_S = 0.6


def _slug(t: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def buscar_audio(carpeta: Path, nombre: str = "") -> Path | None:
    """Archivo de audio en `carpeta` cuyo nombre (sin extensión) coincide; sin nombre, el primero."""
    archivos = sorted(f for f in carpeta.glob("*") if f.suffix.lower() in EXT_AUDIO)
    if not nombre:
        return archivos[0] if archivos else None
    return next((f for f in archivos if _slug(f.stem) == _slug(nombre)), None)


def calcular_duraciones(guion: dict, tiempos: dict) -> list[float]:
    """Duración de cada escena. Con voz real sigue a la voz; en simulacro usa duracion_s."""
    esc = guion["escenas"]
    inicio_voz = {e["id"]: e["inicio"] for e in tiempos.get("escenas", [])}
    real = tiempos.get("modo") == "elevenlabs"
    duraciones, acum = [], 0.0
    for i, e in enumerate(esc):
        if not real:
            d = float(e["duracion_s"])
        elif i + 1 < len(esc) and esc[i + 1]["id"] in inicio_voz:
            d = inicio_voz[esc[i + 1]["id"]] - acum
        elif i + 1 == len(esc):
            d = tiempos["duracion_total"] + PAUSA_FINAL_S - acum
        else:
            d = float(e["duracion_s"])
        d = max(round(d, 3), 1.0)
        duraciones.append(d)
        acum += d
    return duraciones


def ruta_video_ia(ep: str, esc: dict, simulacro: bool) -> Path | None:
    carpeta = config.dir_episodio(ep) / "clips"
    n = int(esc["id"])
    if simulacro:
        r = carpeta / f"sim_video_ia_{n:02d}.mp4"
        return r if r.exists() else None
    candidatos = sorted(carpeta.glob(f"video_ia_{n:02d}_*.mp4"), key=lambda p: p.stat().st_mtime)
    return candidatos[-1] if candidatos else None


def segmento_desde_video(clip: Path, destino: Path, dur: float) -> None:
    """Ajusta un clip IA a 1080x1920/30fps y a la duración exacta de la escena."""
    vf = (f"scale={config.ANCHO}:{config.ALTO}:force_original_aspect_ratio=increase,"
          f"crop={config.ANCHO}:{config.ALTO},fps={config.FPS},"
          f"tpad=stop_mode=clone:stop_duration={dur},format=yuv420p")
    config.ejecutar_ffmpeg(["-i", clip.name, "-vf", vf, "-t", f"{dur}", "-c:v", "libx264",
                            "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                            "-an", destino.name], cwd=clip.parent)


def hacer_segmentos(ep: str, guion: dict, duraciones: list[float], simulacro: bool,
                    solo: int | None) -> list[Path]:
    carpeta = config.dir_episodio(ep) / "clips"
    segmentos = []
    for esc, dur in zip(guion["escenas"], duraciones):
        n = int(esc["id"])
        if solo is not None and n != solo:
            segmentos.append(None)
            continue
        imagen = generar_imagenes.ruta_imagen_escena(ep, n, simulacro)
        mov = esc.get("movimiento", "local_zoom_in")
        video = ruta_video_ia(ep, esc, simulacro) if mov == "video_ia" else None
        if mov == "video_ia" and video is None:
            print(f"[AVISO] escena {n}: no hay clip video_ia; se usa zoom local.")
        if video is None and imagen is None:
            raise FileNotFoundError(f"Falta la imagen de la escena {n} (generar_imagenes.py)")
        fuente = video or imagen
        mov_eff = mov if mov in movimiento_local.MOVIMIENTOS else "local_zoom_in"
        h = config.hash_prompt(config.hash_archivo(fuente), mov_eff if not video else "video",
                               str(dur), "v2")
        seg = carpeta / f"seg_{n:02d}_{h[:8]}.mp4"
        if not seg.exists():
            if video:
                segmento_desde_video(video, seg, dur)
            else:
                movimiento_local.crear_clip(imagen, seg, dur, mov_eff)
        segmentos.append(seg)
    return segmentos


def unir_segmentos(ep: str, segmentos: list[Path]) -> Path:
    carpeta = config.dir_episodio(ep) / "clips"
    lista = carpeta / "lista.txt"
    lista.write_text("".join(f"file '{s.name}'\n" for s in segmentos), encoding="utf-8")
    destino = carpeta / "video_base.mp4"
    config.ejecutar_ffmpeg(["-f", "concat", "-safe", "0", "-i", lista.name, "-c", "copy",
                            destino.name], cwd=carpeta)
    return destino


def _rel(ruta: Path, desde: Path) -> str:
    """Ruta relativa a `desde` con barras normales (válida en filtros de FFmpeg)."""
    return Path(os.path.relpath(ruta, desde)).as_posix()


def mezclar_audio(ep: str, guion: dict, duraciones: list[float], total: float
                  ) -> tuple[Path, list[str]]:
    """Mezcla voz + ambiente + música (ducking) + SFX y normaliza con loudnorm."""
    carpeta = config.dir_episodio(ep)
    avisos: list[str] = []
    entradas: list[str] = []      # argumentos de entrada de FFmpeg
    etapas: list[str] = []        # fragmentos del filter_complex
    mezcla: list[str] = []        # etiquetas que van al amix
    contador = [0]

    def agregar(args: list[str]) -> int:
        entradas.extend(args)
        contador[0] += 1
        return contador[0] - 1

    sin_voz = bool(guion.get("sin_voz"))

    if sin_voz:
        # 0) pista base silenciosa (voz.mp3 generado por generar_voz.py) con la duración total
        i_voz = agregar(["-i", "voz.mp3"])
        etapas.append(f"[{i_voz}:a]aresample=44100[base]")
        mezcla.append("[base]")
    else:
        # 0) voz (se duplica: una copia va a la mezcla, otra al sidechain)
        i_voz = agregar(["-i", "voz.mp3"])
        etapas.append(f"[{i_voz}:a]aresample=44100,asplit=2[voz][vozsc]")
        mezcla.append("[voz]")

    # 1) música (archivo real o drone sintético de relleno); con voz, ducking; sin voz, suave
    musica = buscar_audio(config.DIR_MUSICA)
    if musica:
        i_m = agregar(["-stream_loop", "-1", "-i", _rel(musica, carpeta)])
    else:
        avisos.append("sin música en assets/musica: se usa un drone sintético de relleno")
        i_m = agregar(["-f", "lavfi", "-i", f"sine=frequency={220 if sin_voz else 55}"
                                            f":duration={total:.2f}"])
    if sin_voz:
        etapas.append(f"[{i_m}:a]aresample=44100,volume=0.15,tremolo=f=2:d=0.3[mus]")
    else:
        etapas.append(f"[{i_m}:a]aresample=44100,volume=0.35,tremolo=f=0.25:d=0.4[mus0]")
        etapas.append("[mus0][vozsc]sidechaincompress=threshold=0.02:ratio=10:attack=20:"
                      "release=500[mus]")
    mezcla.append("[mus]")

    # 2) ambiente: assets/sfx/ambiente_base.* o ruido marrón suave de relleno
    base = buscar_audio(config.DIR_SFX, "ambiente_base")
    if base:
        i_a = agregar(["-stream_loop", "-1", "-i", _rel(base, carpeta)])
    else:
        avisos.append("sin assets/sfx/ambiente_base: se usa ruido marrón suave de relleno")
        i_a = agregar(["-f", "lavfi", "-i",
                       f"anoisesrc=color=brown:amplitude=0.5:duration={total:.2f}"])
    etapas.append(f"[{i_a}:a]aresample=44100,lowpass=f=900,volume={0.05 if sin_voz else 0.12}[amb]")
    mezcla.append("[amb]")

    # 3) SFX al inicio de su escena (archivo con ese nombre; en modo sin voz, si falta,
    #    se sintetiza un bip retro con FFmpeg para que el video nunca quede mudo)
    inicio, faltantes = 0.0, set()
    for esc, dur in zip(guion["escenas"], duraciones):
        for nombre in esc.get("sfx") or []:
            f = buscar_audio(config.DIR_SFX, nombre)
            ms = int(inicio * 1000)
            if f is not None:
                k = agregar(["-i", _rel(f, carpeta)])
                etapas.append(f"[{k}:a]aresample=44100,volume=0.8,adelay={ms}|{ms}[sfx{k}]")
            elif sin_voz:
                faltantes.add(nombre)
                frec = 440 + (int(config.hash_prompt(nombre, largo=4), 16) % 12) * 110
                k = agregar(["-f", "lavfi", "-i", f"sine=frequency={frec}:duration=0.2"])
                etapas.append(f"[{k}:a]aresample=44100,afade=t=out:st=0.12:d=0.08,volume=0.5,"
                              f"adelay={ms}|{ms}[sfx{k}]")
            else:
                faltantes.add(nombre)
                continue
            mezcla.append(f"[sfx{k}]")
        inicio += dur
    if faltantes:
        avisos.append("SFX sin archivo en assets/sfx ("
                      + ("se sintetiza un bip retro" if sin_voz else "se omiten") + "): "
                      + ", ".join(sorted(faltantes)))

    etapas.append("".join(mezcla) + f"amix=inputs={len(mezcla)}:normalize=0:duration=longest,"
                  "loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
    destino = carpeta / "mezcla.m4a"
    config.ejecutar_ffmpeg([*entradas, "-filter_complex", ";".join(etapas), "-map", "[aout]",
                            "-t", f"{total:.3f}", "-ar", "44100", "-c:a", "aac", "-b:a", "192k",
                            destino.name], cwd=carpeta)
    return destino, avisos


def exportar_final(ep: str, video: Path, audio: Path, total: float) -> Path:
    """Quema subtitulos.ass y exporta final.mp4 (H.264, yuv420p, 30 fps).

    Gotchas de Windows: `cwd` en la carpeta del episodio, ruta relativa en
    `subtitles=` y `fontsdir` relativo a esa misma carpeta.
    """
    carpeta = config.dir_episodio(ep)
    fuentes = _rel(config.DIR_FUENTES, carpeta)
    ass = carpeta / "subtitulos.ass"
    # Sin ningún "Dialogue:" (modo sin voz y sin rótulos) no se quema nada.
    hay_texto = ass.exists() and "Dialogue:" in ass.read_text(encoding="utf-8")
    vf = (f"subtitles=subtitulos.ass:fontsdir={fuentes},format=yuv420p" if hay_texto
          else "format=yuv420p")
    destino = carpeta / "final.mp4"
    config.ejecutar_ffmpeg(["-i", _rel(video, carpeta), "-i", audio.name, "-vf", vf,
                            "-map", "0:v", "-map", "1:a", "-r", str(config.FPS),
                            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                            "-t", f"{total:.3f}", "-movflags", "+faststart", destino.name],
                           cwd=carpeta)
    return destino


def preparar_simulacro(ep: str) -> None:
    """Genera voz, imágenes y clips falsos llamando a los otros scripts (sin API)."""
    for script in ("generar_voz.py", "generar_imagenes.py", "generar_clips.py"):
        r = subprocess.run([sys.executable, str(config.RAIZ / "scripts" / script),
                            "--episodio", ep, "--simulacro"], cwd=config.RAIZ)
        if r.returncode != 0:
            raise RuntimeError(f"{script} --simulacro falló (código {r.returncode})")


def render_escena(ep: str, guion: dict, duraciones: list[float], n: int, seg: Path) -> Path:
    """Vista previa de UNA escena: su segmento con el trozo de voz que le corresponde."""
    carpeta = config.dir_episodio(ep)
    inicio = sum(d for e, d in zip(guion["escenas"], duraciones) if int(e["id"]) < n)
    dur = next(d for e, d in zip(guion["escenas"], duraciones) if int(e["id"]) == n)
    destino = carpeta / f"escena_{n:02d}.mp4"
    config.ejecutar_ffmpeg(["-i", _rel(seg, carpeta), "-ss", f"{inicio:.3f}", "-t", f"{dur:.3f}",
                            "-i", "voz.mp3", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                            "-c:a", "aac", "-shortest", destino.name], cwd=carpeta)
    return destino


def main() -> int:
    ap = argparse.ArgumentParser(description="Producción local de un episodio")
    ap.add_argument("--episodio", required=True)
    ap.add_argument("--simulacro", action="store_true",
                    help="Voz, imágenes y clips falsos; sin gastar API")
    ap.add_argument("--solo-escena", type=int, help="Renderiza solo esa escena (vista previa)")
    ap.add_argument("--sin-qa", action="store_true", help="Omite el auditor de estudio")
    args = ap.parse_args()

    ep = config.normalizar_episodio(args.episodio)
    carpeta = config.dir_episodio(ep)
    try:
        if args.simulacro:
            preparar_simulacro(ep)
        else:
            faltan = [f for f in ("voz.mp3", "voz_tiempos.json", "subtitulos.ass")
                      if not (carpeta / f).exists()]
            if faltan:
                raise FileNotFoundError(f"Faltan en {config.relativa(carpeta)}: {', '.join(faltan)}. "
                                        "Ejecuta generar_voz.py primero.")
        guion = config.cargar_guion(ep)
        tiempos = config.leer_json(carpeta / "voz_tiempos.json")
        duraciones = calcular_duraciones(guion, tiempos)
        segmentos = hacer_segmentos(ep, guion, duraciones, args.simulacro, args.solo_escena)

        if args.solo_escena is not None:
            ids = [int(e["id"]) for e in guion["escenas"]]
            seg = segmentos[ids.index(args.solo_escena)]
            salida = render_escena(ep, guion, duraciones, args.solo_escena, seg)
            print(f"OK  {config.relativa(salida)}  (vista previa sin subtítulos)")
            return 0

        # Supervisor de sincronía y continuidad (reporte_qa.json) antes de ensamblar.
        if not args.sin_qa:
            clips = {int(e["id"]): ruta_video_ia(ep, e, args.simulacro) for e in guion["escenas"]
                     if e.get("movimiento") == "video_ia"}
            rep = auditor_estudio.auditar_episodio(
                ep, guion, duraciones, segmentos, {n: c for n, c in clips.items() if c},
                usar_ia=not args.simulacro)
            if not rep["sincronia"]["aprobado"]:
                raise RuntimeError(f"Desincronización audio/video de {rep['sincronia']['desfase_s']} s "
                                   "(ver reporte_qa.json)")
            if rep["resumen"]["escenas_a_revisar"]:
                print(f"[AVISO] QA: escenas a revisar {rep['resumen']['escenas_a_revisar']} "
                      "(ver reporte_qa.json)")

        video = unir_segmentos(ep, segmentos)
        total = round(sum(duraciones), 3)
        audio, avisos = mezclar_audio(ep, guion, duraciones, total)
        final = exportar_final(ep, video, audio, total)
    except Exception as e:  # noqa: BLE001
        config.registrar_error(ep, "produccion_fallida", str(e))
        return 1

    for a in avisos:
        print(f"[AVISO] {a}")
    config.actualizar_estado(ep, produccion={"final": config.relativa(final), "duracion_s": total,
                                             "simulacro": args.simulacro})
    print(f"OK  {config.relativa(final)}  ({total:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
