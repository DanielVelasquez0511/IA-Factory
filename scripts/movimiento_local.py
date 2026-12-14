"""Convierte imágenes estáticas en clips con zoom/pan y polvo flotante.

Uso (prueba suelta):
    python scripts/movimiento_local.py imagen.png salida.mp4 --duracion 6 --movimiento local_zoom_in

Anti-jitter: zoompan trabaja en píxeles enteros, así que la entrada se escala
antes a 4x (4320x7680, lanczos) y se usa `d = duracion_s × 30` con
`s=1080x1920`. Cada paso de movimiento equivale a 1/4 de píxel final.
Si es muy lento, usa `--escala 2` y compara.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import config

ZOOM_MAX = 0.12          # 12 % de acercamiento/alejamiento
MOVIMIENTOS = ("local_zoom_in", "local_zoom_out", "local_pan")


def filtro_zoompan(movimiento: str, frames: int, escala: int = 4) -> str:
    """Cadena de filtros: escala lanczos + zoompan (sin la capa de polvo)."""
    z = ZOOM_MAX
    if movimiento == "local_zoom_in":
        expr = (f"z='1+{z}*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'")
    elif movimiento == "local_zoom_out":
        expr = (f"z='1+{z}-{z}*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'")
    elif movimiento == "local_pan":
        expr = (f"z='1+{z}':x='(iw-iw/zoom)*on/{frames}':y='ih/2-(ih/zoom/2)'")
    else:
        raise ValueError(f"Movimiento local desconocido: {movimiento}")
    return (f"scale={config.ANCHO * escala}:{config.ALTO * escala}:flags=lanczos,"
            f"zoompan={expr}:d={frames}:s={config.ANCHO}x{config.ALTO}:fps={config.FPS}")


def filtro_polvo() -> str:
    """Capa de partículas: ruido pequeño con umbral, ampliado, ámbar y a la deriva."""
    # Ruido sobre negro llega a ~0.39; el umbral deja solo los puntos más brillantes.
    return ("color=c=black:s=270x480:r=30,noise=alls=100:allf=t,format=gray,"
            "curves=all='0/0 0.33/0 0.38/1 1/1',"
            "scale=1080:1920:flags=bicubic,gblur=sigma=1.4,"
            "scroll=vertical=0.0015:horizontal=0.0006,"
            "format=rgb24,colorchannelmixer=rr=1:gg=0:bb=0:gr=0.72:br=0.35")


def crear_clip(imagen: Path, destino: Path, duracion_s: float, movimiento: str,
               escala: int = 4, polvo: bool = True) -> Path:
    """Genera `destino` (mp4 1080x1920, 30 fps, yuv420p, sin audio)."""
    imagen, destino = Path(imagen).resolve(), Path(destino).resolve()
    frames = max(1, round(float(duracion_s) * config.FPS))
    mov = filtro_zoompan(movimiento, frames, escala)
    base = ["-i", imagen.name]
    if polvo:
        # El polvo es una fuente generada dentro del propio grafo (sin entrada extra).
        grafo = (f"[0:v]{mov},format=gbrp[v];"
                 f"{filtro_polvo()},format=gbrp[p];"
                 "[v][p]blend=all_mode=screen:all_opacity=0.55,format=yuv420p[out]")
        args = [*base, "-filter_complex", grafo]
    else:
        args = [*base, "-filter_complex", f"[0:v]{mov},format=yuv420p[out]"]
    args += ["-map", "[out]", "-frames:v", str(frames), "-r", str(config.FPS),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
             "-pix_fmt", "yuv420p", "-an", destino.name]
    destino.parent.mkdir(parents=True, exist_ok=True)
    # `cwd` en la carpeta de la imagen: rutas simples y sin problemas de Windows.
    config.ejecutar_ffmpeg(_con_salida_absoluta(args, destino), cwd=imagen.parent)
    return destino


def _con_salida_absoluta(args: list, destino: Path) -> list:
    """La salida va con ruta absoluta (el cwd es la carpeta de la imagen)."""
    return [*args[:-1], str(destino)]


def main() -> int:
    ap = argparse.ArgumentParser(description="Imagen -> clip con movimiento local")
    ap.add_argument("imagen")
    ap.add_argument("salida")
    ap.add_argument("--duracion", type=float, default=6)
    ap.add_argument("--movimiento", choices=MOVIMIENTOS, default="local_zoom_in")
    ap.add_argument("--escala", type=int, choices=(2, 4), default=4)
    ap.add_argument("--sin-polvo", action="store_true")
    a = ap.parse_args()
    crear_clip(Path(a.imagen), Path(a.salida), a.duracion, a.movimiento, a.escala, not a.sin_polvo)
    print(f"OK  {a.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
