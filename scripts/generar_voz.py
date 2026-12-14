"""Genera la voz en off y los subtítulos de un episodio.

Uso:
    python scripts/generar_voz.py --episodio 00 --simulacro
    python scripts/generar_voz.py --episodio 01 --confirmar

Salidas en episodios/ep_XX/: voz.mp3, voz_tiempos.json, subtitulos.ass
Sin --simulacro llama a ElevenLabs (de pago): exige --confirmar.
"""
from __future__ import annotations

import argparse
import base64
import re
import subprocess
import sys

import requests

import config

# Colores ASS en formato BGR: &HAABBGGRR
COLOR_TEXTO = "&H00FFFFFF"      # blanco
COLOR_ACENTO = "&H000080FF"     # naranja (RGB 255,128,0)
COLOR_CONTORNO = "&H00101010"   # casi negro
PALABRAS_POR_GRUPO = 4
FIN_DE_FRASE = (".", "?", "!", "…")


# ---------------------------------------------------------------- tiempos
def _segmentar_palabras(texto: str) -> list[tuple[str, int, int]]:
    """Devuelve (palabra, índice_inicial, índice_final_exclusivo) de cada palabra."""
    return [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+", texto)]


def tiempos_simulacro(guion: dict) -> dict:
    """Reparte las palabras de cada escena dentro de su duracion_s."""
    palabras, escenas, t0 = [], [], 0.0
    for esc in guion["escenas"]:
        dur = float(esc["duracion_s"])
        ws = (esc.get("narracion") or "").split()
        # La voz ocupa ~90% de la escena; el resto es una pausa.
        paso = (dur * 0.9) / len(ws) if ws else 0
        for i, w in enumerate(ws):
            palabras.append({
                "texto": w,
                "inicio": round(t0 + i * paso, 3),
                "fin": round(t0 + (i + 1) * paso, 3),
                "escena": esc["id"],
            })
        escenas.append({"id": esc["id"], "inicio": round(t0, 3), "fin": round(t0 + dur, 3)})
        t0 += dur
    return {"modo": "simulacro", "duracion_total": round(t0, 3),
            "palabras": palabras, "escenas": escenas}


def tiempos_desde_elevenlabs(guion: dict, alineacion: dict, texto: str) -> dict:
    """Convierte los tiempos por carácter de ElevenLabs en tiempos por palabra."""
    inicios = alineacion["character_start_times_seconds"]
    fines = alineacion["character_end_times_seconds"]
    # Rango de caracteres de cada escena dentro del texto completo.
    rangos, pos = [], 0
    for esc in guion["escenas"]:
        n = len((esc.get("narracion") or "").strip())
        rangos.append((esc["id"], pos, pos + n))
        pos += n + 1  # +1 por el espacio separador

    palabras = []
    for w, a, b in _segmentar_palabras(texto):
        a = min(a, len(inicios) - 1)
        b = min(b, len(fines)) - 1
        escena = next((i for i, ini, fin in rangos if ini <= a <= fin), rangos[-1][0])
        palabras.append({"texto": w, "inicio": round(inicios[a], 3),
                         "fin": round(fines[b], 3), "escena": escena})

    escenas = []
    for esc_id, _, _ in rangos:
        ws = [p for p in palabras if p["escena"] == esc_id]
        if ws:
            escenas.append({"id": esc_id, "inicio": ws[0]["inicio"], "fin": ws[-1]["fin"]})
    total = palabras[-1]["fin"] if palabras else 0.0
    return {"modo": "elevenlabs", "duracion_total": total,
            "palabras": palabras, "escenas": escenas}


# ---------------------------------------------------------------- subtítulos
def _t_ass(seg: float) -> str:
    """Segundos -> H:MM:SS.cc"""
    cs = int(round(max(seg, 0) * 100))
    h, resto = divmod(cs, 360000)
    m, resto = divmod(resto, 6000)
    s, cs = divmod(resto, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _agrupar(palabras: list[dict]) -> list[list[dict]]:
    """Agrupa de a 3-4 palabras, cortando también al final de una frase."""
    grupos, actual = [], []
    for p in palabras:
        actual.append(p)
        corta = p["texto"].endswith(FIN_DE_FRASE) and len(actual) >= 3
        if len(actual) >= PALABRAS_POR_GRUPO or corta:
            grupos.append(actual)
            actual = []
    if actual:
        grupos.append(actual)
    return grupos


def generar_ass(tiempos: dict) -> str:
    cabecera = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Principal,Arial,84,{COLOR_TEXTO},{COLOR_TEXTO},{COLOR_CONTORNO},&H80000000,"
        "-1,0,0,0,100,100,0,0,1,3,0,8,60,60,340,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lineas = []
    for grupo in _agrupar(tiempos["palabras"]):
        for i, activa in enumerate(grupo):
            ini = activa["inicio"]
            # La palabra activa dura hasta que empieza la siguiente del grupo.
            fin = grupo[i + 1]["inicio"] if i + 1 < len(grupo) else activa["fin"]
            if fin - ini < 0.05:
                continue
            partes = []
            for j, p in enumerate(grupo):
                txt = p["texto"].replace("{", "(").replace("}", ")")
                if j == i:
                    partes.append(f"{{\\b1\\c{COLOR_ACENTO}&\\fscx108\\fscy108}}{txt}{{\\r}}")
                else:
                    partes.append(txt)
            lineas.append(
                f"Dialogue: 0,{_t_ass(ini)},{_t_ass(fin)},Principal,,0,0,0,,{' '.join(partes)}"
            )
    return cabecera + "\n".join(lineas) + "\n"


# ---------------------------------------------------------------- audio
def audio_simulacro(destino, duracion: float) -> None:
    """Tono suave de prueba con FFmpeg (sin API)."""
    cmd = [config.FFMPEG_PATH, "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", f"sine=frequency=220:duration={duracion:.3f}",
           "-af", "volume=0.08", "-ac", "1", "-ar", "44100", "-q:a", "5", destino.name]
    subprocess.run(cmd, cwd=destino.parent, check=True)


def llamar_elevenlabs(texto: str) -> dict:
    if not config.ELEVENLABS_API_KEY or not config.ELEVENLABS_VOICE_ID:
        raise RuntimeError("Faltan ELEVENLABS_API_KEY o ELEVENLABS_VOICE_ID en .env")
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{config.ELEVENLABS_VOICE_ID}/with-timestamps"
    resp = requests.post(
        url,
        headers={"xi-api-key": config.ELEVENLABS_API_KEY, "Content-Type": "application/json"},
        json={"text": texto, "model_id": config.ELEVENLABS_MODEL},
        timeout=180,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"ElevenLabs respondió {resp.status_code}: {resp.text[:300]}")
    return resp.json()


# ---------------------------------------------------------------- principal
def main() -> int:
    ap = argparse.ArgumentParser(description="Voz en off y subtítulos de un episodio")
    ap.add_argument("--episodio", required=True, help="Número de episodio, p. ej. 00")
    ap.add_argument("--simulacro", action="store_true", help="No llama a ElevenLabs")
    ap.add_argument("--confirmar", action="store_true",
                    help="Confirma el gasto de API (obligatorio sin --simulacro)")
    args = ap.parse_args()

    ep = config.normalizar_episodio(args.episodio)
    carpeta = config.dir_episodio(ep)
    guion = config.cargar_guion(ep)
    mp3 = carpeta / "voz.mp3"
    json_t = carpeta / "voz_tiempos.json"
    ass = carpeta / "subtitulos.ass"

    texto = " ".join((e.get("narracion") or "").strip() for e in guion["escenas"]).strip()

    if args.simulacro:
        previos = config.leer_json(json_t, {}) or {}
        if previos.get("modo") == "elevenlabs":
            print("[ERROR] Ya hay una voz REAL en este episodio; el simulacro la sobrescribiría. "
                  "Usa otro episodio o borra voz.mp3 y voz_tiempos.json a mano.", file=sys.stderr)
            return 1
        tiempos = tiempos_simulacro(guion)
        audio_simulacro(mp3, tiempos["duracion_total"])
    elif mp3.exists() and json_t.exists():
        print("voz.mp3 y voz_tiempos.json ya existen: no se llama a ElevenLabs.")
        tiempos = config.leer_json(json_t)
    else:
        print(f"Se enviarán {len(texto)} caracteres a ElevenLabs (modelo {config.ELEVENLABS_MODEL}).")
        if not args.confirmar:
            print("Falta confirmación. Revisa el costo y repite con --confirmar.")
            return 2
        try:
            datos = llamar_elevenlabs(texto)
            alin = datos.get("alignment") or datos.get("normalized_alignment")
            tiempos = tiempos_desde_elevenlabs(guion, alin, texto)
        except Exception as e:  # noqa: BLE001
            config.registrar_error(ep, "voz_elevenlabs", str(e))
            return 1
        mp3.write_bytes(base64.b64decode(datos["audio_base64"]))

    config.escribir_json(json_t, tiempos)
    ass.write_text(generar_ass(tiempos), encoding="utf-8")
    config.actualizar_estado(ep, voz={"modo": tiempos["modo"],
                                      "duracion_total": tiempos["duracion_total"]})
    print(f"OK  {config.relativa(mp3)}  {config.relativa(json_t)}  {config.relativa(ass)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
