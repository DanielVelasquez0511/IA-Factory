"""Configuración compartida de IA-Factory.

Carga `.env`, define rutas relativas a la raíz del proyecto y ofrece
utilidades comunes (JSON, hash de prompts, estado y registro de errores).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# Evita errores de codificación en la consola de Windows.
for _flujo in (sys.stdout, sys.stderr):
    try:
        _flujo.reconfigure(encoding="utf-8")
    except Exception:
        pass

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

# --- Rutas (todas derivadas de la raíz) ---
DIR_MEMORIA = RAIZ / "memoria"
DIR_FRAMES = DIR_MEMORIA / "frames"
DIR_ASSETS = RAIZ / "assets"
DIR_PERSONAJES = DIR_ASSETS / "personajes"
DIR_ESCENARIOS = DIR_ASSETS / "escenarios"
DIR_SFX = DIR_ASSETS / "sfx"
DIR_MUSICA = DIR_ASSETS / "musica"
DIR_FUENTES = DIR_ASSETS / "fuentes"
DIR_EPISODIOS = RAIZ / "episodios"
ARCHIVO_ESTILO = DIR_MEMORIA / "estilo.md"
ARCHIVO_ESTILO_VISUAL = DIR_MEMORIA / "estilo_visual.md"
ARCHIVO_SERIE = DIR_MEMORIA / "serie.json"
ARCHIVO_REFERENCIAS = DIR_MEMORIA / "referencias.json"

# --- Variables de entorno ---
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_API_ORIGIN = os.getenv("OPENROUTER_API_ORIGIN", "https://openrouter.ai").rstrip("/")
MODELO_IMAGEN = os.getenv("MODELO_IMAGEN", "")
MODELO_VIDEO = os.getenv("MODELO_VIDEO", "")
MODELO_GUION = os.getenv("MODELO_GUION", "google/gemini-3.5-flash-lite")
MODELO_QA = os.getenv("MODELO_QA", "google/gemini-2.5-flash")
# Oído IA (auditoría de voz): modelo con ENTRADA DE AUDIO; si no se define, usa MODELO_QA.
MODELO_OIDO_IA = os.getenv("MODELO_OIDO_IA", "").strip() or MODELO_QA
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "")
ELEVENLABS_MODEL = os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5")
_ff = os.getenv("FFMPEG_PATH", "ffmpeg")
# Si es una ruta relativa con separadores, se resuelve contra la raíz (los
# comandos cambian de `cwd`, así que una ruta relativa dejaría de funcionar).
FFMPEG_PATH = (str((RAIZ / _ff).resolve())
               if ("/" in _ff or "\\" in _ff) and not Path(_ff).is_absolute() else _ff)


def _entero_env(nombre: str, defecto: int) -> int:
    try:
        return int(os.getenv(nombre, defecto))
    except (TypeError, ValueError):
        return defecto


_fp = os.getenv("FFPROBE_PATH", "")
if not _fp:
    _p = Path(FFMPEG_PATH)
    _fp = str(_p.with_name(_p.name.replace("ffmpeg", "ffprobe"))) if "ffmpeg" in _p.name else "ffprobe"
FFPROBE_PATH = _fp

MAX_CLIPS_VIDEO_IA = _entero_env("MAX_CLIPS_VIDEO_IA", 8)

# Formato de salida
ANCHO, ALTO, FPS = 1080, 1920, 30


# --- Utilidades de rutas ---
def normalizar_episodio(numero: str | int) -> str:
    """Devuelve el número de episodio con dos dígitos: 0 -> '00'."""
    return str(numero).strip().zfill(2)


def dir_episodio(numero: str | int) -> Path:
    return DIR_EPISODIOS / f"ep_{normalizar_episodio(numero)}"


def relativa(ruta: Path) -> str:
    """Ruta relativa a la raíz, con barras normales (para logs y JSON)."""
    try:
        return Path(ruta).resolve().relative_to(RAIZ).as_posix()
    except ValueError:
        return Path(ruta).as_posix()


# --- JSON ---
def leer_json(ruta: Path, defecto=None):
    ruta = Path(ruta)
    if not ruta.exists():
        return defecto
    with ruta.open(encoding="utf-8") as f:
        return json.load(f)


def escribir_json(ruta: Path, datos) -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
        f.write("\n")


def cargar_guion(numero: str | int) -> dict:
    """Lee `guion.json` del episodio y valida lo mínimo necesario."""
    ruta = dir_episodio(numero) / "guion.json"
    guion = leer_json(ruta)
    if guion is None:
        raise FileNotFoundError(f"No existe {relativa(ruta)}")
    if not guion.get("escenas"):
        raise ValueError(f"{relativa(ruta)} no tiene la lista 'escenas'")
    return guion


# --- Hash de prompts (caché) ---
def hash_prompt(*partes: str, largo: int = 16) -> str:
    texto = "\n".join(str(p) for p in partes)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:largo]


def hash_archivo(ruta: Path, largo: int = 16) -> str:
    h = hashlib.sha256()
    with Path(ruta).open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()[:largo]


# --- FFmpeg ---
def ejecutar_ffmpeg(args: list, cwd: Path | None = None) -> None:
    """Ejecuta FFmpeg y lanza RuntimeError con el final del log si falla."""
    cmd = [FFMPEG_PATH, "-y", "-hide_banner", "-loglevel", "error", *[str(a) for a in args]]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"FFmpeg falló ({r.returncode}): {r.stderr.strip()[-700:]}")


def duracion_media(ruta: Path) -> float:
    """Duración en segundos leída de `ffmpeg -i` (no requiere ffprobe)."""
    r = subprocess.run([FFMPEG_PATH, "-hide_banner", "-i", str(ruta)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    if not m:
        raise RuntimeError(f"No se pudo leer la duración de {ruta}")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


# --- Estado y errores ---
def ruta_estado(numero: str | int) -> Path:
    return dir_episodio(numero) / "estado.json"


def leer_estado(numero: str | int) -> dict:
    return leer_json(ruta_estado(numero), {}) or {}


def actualizar_estado(numero: str | int, **cambios) -> dict:
    estado = leer_estado(numero)
    estado.update(cambios)
    estado["actualizado"] = datetime.now().isoformat(timespec="seconds")
    escribir_json(ruta_estado(numero), estado)
    return estado


def registrar_error(numero: str | int, codigo: str, mensaje: str, **extra) -> None:
    """Guarda el error en `estado.json` (último error + historial) y lo muestra."""
    estado = leer_estado(numero)
    error = {
        "codigo": codigo,
        "mensaje": mensaje,
        "fecha": datetime.now().isoformat(timespec="seconds"),
        **extra,
    }
    estado["error"] = error
    estado.setdefault("historial_errores", []).append(error)
    estado["actualizado"] = error["fecha"]
    escribir_json(ruta_estado(numero), estado)
    print(f"[ERROR] {codigo}: {mensaje}", file=sys.stderr)
