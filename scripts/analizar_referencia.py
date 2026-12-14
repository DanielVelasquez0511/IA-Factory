"""Extrae 10 fotogramas de un video de referencia y los une en UN mosaico.

Uso:
    python scripts/analizar_referencia.py ruta/al/video.mp4

- No copia el video al proyecto.
- Guarda el mosaico en memoria/frames/ y lo registra en memoria/referencias.json.
- Del mosaico solo se deben extraer PATRONES abstractos (regla 05).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import config

NUM_FRAMES = 10
ANCHO_FRAME = 360
COLUMNAS, FILAS = 5, 2


def duracion_video(video: Path) -> float:
    """Lee la duración desde la salida de `ffmpeg -i` (no requiere ffprobe)."""
    r = subprocess.run([config.FFMPEG_PATH, "-hide_banner", "-i", str(video)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    if not m:
        raise RuntimeError("No se pudo leer la duración del video (¿ruta o FFmpeg incorrectos?)")
    h, mi, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return h * 3600 + mi * 60 + s


def main() -> int:
    ap = argparse.ArgumentParser(description="Mosaico de 10 fotogramas de una referencia")
    ap.add_argument("video", help="Ruta al .mp4 de referencia")
    args = ap.parse_args()

    video = Path(args.video)
    if not video.is_file():
        print(f"[ERROR] No existe el video: {video}", file=sys.stderr)
        return 1

    try:
        dur = duracion_video(video)
    except Exception as e:  # noqa: BLE001
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1

    refs = config.leer_json(config.ARCHIVO_REFERENCIAS, {"referencias": []})
    num = len(refs["referencias"]) + 1
    config.DIR_FRAMES.mkdir(parents=True, exist_ok=True)
    mosaico = config.DIR_FRAMES / f"ref_{num:03d}.jpg"

    # 10 fotogramas repartidos de forma uniforme + escala + tile en una sola pasada.
    filtro = (f"fps={NUM_FRAMES}/{dur:.3f},scale={ANCHO_FRAME}:-2,"
              f"tile={COLUMNAS}x{FILAS}")
    cmd = [config.FFMPEG_PATH, "-y", "-loglevel", "error", "-i", str(video.resolve()),
           "-vf", filtro, "-frames:v", "1", "-q:v", "3", mosaico.name]
    r = subprocess.run(cmd, cwd=config.DIR_FRAMES, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not mosaico.exists():
        print(f"[ERROR] FFmpeg falló: {r.stderr[-400:]}", file=sys.stderr)
        return 1

    refs["referencias"].append({
        "id": f"ref_{num:03d}",
        "nombre": video.stem,
        "fecha": date.today().isoformat(),
        "mosaico": config.relativa(mosaico),
        "duracion_s": round(dur, 1),
    })
    config.escribir_json(config.ARCHIVO_REFERENCIAS, refs)
    print(f"OK  mosaico: {config.relativa(mosaico)}")
    print("Siguiente paso: analizar SOLO el mosaico y proponer patrones abstractos (regla 05).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
