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
import json
import os
import re
import subprocess
import sys
import unicodedata

import requests

import config
import qa_ia

# Colores ASS en formato BGR: &HAABBGGRR
COLOR_TEXTO = "&H00FFFFFF"      # blanco
COLOR_ACENTO = "&H00FFFFFF"     # blanco: la palabra activa/clave solo se distingue en negrita (\b1)
COLOR_CONTORNO = "&H00101010"   # casi negro
COLOR_SOMBRA = "&H8C000000"     # negro ~45 % opaco: sombra suave

# Posición y tipografía de los subtítulos (resolución 1080x1920)
FUENTE = "Arial"                # sans-serif limpia; para otra, copiarla a assets/fuentes
TAMANO_FUENTE = 80
GROSOR_CONTORNO = 1.5           # contorno oscuro fino
DISTANCIA_SOMBRA = 4
DESENFOQUE_SOMBRA = 1.2         # \blur: suaviza contorno y sombra
MARGEN_VERTICAL = 240           # px desde arriba: zona segura superior (lejos de los controles inferiores)
PALABRAS_POR_GRUPO = 4
FIN_DE_FRASE = (".", "?", "!", "…")


# ---------------------------------------------------------------- texto y Oído IA
def normalizar_texto(texto: str) -> str:
    """Prepara la narración para ElevenLabs.

    - "la A / la B" -> "opción A / opción B" (también "la A o la B").
    - Puntos suspensivos excesivos -> un solo punto (evita vocales estiradas).
    """
    t = re.sub(r"\b[Ll]a\s+([AB])\b", r"opción \1", texto or "")
    t = re.sub(r"(\.\s*){2,}|…+", ". ", t)          # "..." / "…" -> "."
    t = re.sub(r"([,;:!?])\1+", r"\1", t)            # signos repetidos
    t = re.sub(r"\.\s*\.", ".", t)
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def guion_normalizado(guion: dict) -> dict:
    """Copia del guion con las narraciones normalizadas (no toca el archivo)."""
    copia = {**guion, "escenas": [dict(e) for e in guion["escenas"]]}
    for e in copia["escenas"]:
        e["narracion"] = normalizar_texto(e.get("narracion") or "")
    return copia


def modelos_con_audio() -> tuple[dict, list[str]]:
    """Consulta /api/v1/models. Devuelve ({id: modalidades_de_entrada}, ids con entrada de audio)."""
    cab = {"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"} if config.OPENROUTER_API_KEY else {}
    r = requests.get(f"{config.OPENROUTER_API_ORIGIN}/api/v1/models", headers=cab, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"/api/v1/models respondió {r.status_code}: {r.text[:200]}")
    entradas = {}
    for m in r.json().get("data", []):
        arq = m.get("architecture") or {}
        entradas[m.get("id", "")] = [str(x).lower() for x in (arq.get("input_modalities") or [])]
    return entradas, sorted(i for i, mods in entradas.items() if "audio" in mods)


def verificar_modelo_oido() -> tuple[bool, str]:
    """Comprueba que MODELO_OIDO_IA exista y acepte audio de entrada (sin romper si no)."""
    modelo = config.MODELO_OIDO_IA
    if not config.OPENROUTER_API_KEY:
        return False, "Falta OPENROUTER_API_KEY en .env"
    try:
        entradas, con_audio = modelos_con_audio()
    except Exception as e:  # noqa: BLE001
        return False, f"No se pudo consultar /api/v1/models: {e}"
    sugeridos = ", ".join(con_audio[:15]) or "(ninguno encontrado)"
    if not modelo:
        return False, ("MODELO_OIDO_IA no está definido en .env. Modelos con entrada de audio "
                       f"disponibles: {sugeridos}")
    if modelo not in entradas:
        return False, (f"MODELO_OIDO_IA='{modelo}' no existe en /api/v1/models. "
                       f"Modelos con entrada de audio disponibles: {sugeridos}")
    if "audio" not in entradas[modelo]:
        return False, (f"MODELO_OIDO_IA='{modelo}' no soporta entrada de audio "
                       f"(input_modalities={entradas[modelo]}). "
                       f"Modelos con entrada de audio disponibles: {sugeridos}")
    return True, ""


def auditar_voz(mp3, texto: str) -> dict:
    """Oído IA: envía voz.mp3 (base64, input_audio mp3) + el texto narrado a MODELO_OIDO_IA.

    Devuelve {"aprobado": bool, "problemas": [...], "texto_corregido": "..."}.
    """
    instruccion = (
        "Escucha esta locución en español y compárala con el texto narrado:\n"
        f"{texto}\n\n"
        "Detecta solo problemas audibles reales: vocales estiradas, pausas raras o cortes, "
        "errores de pronunciación, palabras omitidas o inventadas. Responde ÚNICAMENTE con un "
        'JSON estricto: {"aprobado": bool, "problemas": ["..."], "texto_corregido": "..."}. '
        "texto_corregido es el texto COMPLETO reescrito para que la voz lo pronuncie mejor "
        "(puntuación o grafía), con el mismo sentido y casi la misma longitud. Si todo está "
        'bien: aprobado=true, problemas=[] y texto_corregido="".')
    r = qa_ia.consultar(instruccion, [qa_ia.parte_audio(mp3)], modelo=config.MODELO_OIDO_IA)
    if not isinstance(r, dict) or not isinstance(r.get("aprobado"), bool):
        raise ValueError("respuesta del Oído IA sin el campo booleano 'aprobado'")
    corr = r.get("texto_corregido")
    if isinstance(corr, list):      # el modelo devolvió una lista por escenas: se une
        corr = " ".join(str(c.get("narracion", "")) if isinstance(c, dict) else str(c) for c in corr)
    problemas = r.get("problemas") or []
    if not isinstance(problemas, list):
        problemas = [problemas]
    return {"aprobado": r["aprobado"], "problemas": [str(p) for p in problemas],
            "texto_corregido": normalizar_texto(str(corr or ""))}


def oido_ia(guion: dict, texto: str, mp3, carpeta) -> tuple[dict | None, dict]:
    """Audita la voz; si no se aprueba, regenera MÁXIMO 1 vez con texto_corregido y re-audita.

    Nunca lanza: ante cualquier fallo conserva la voz ya generada.
    Devuelve (tiempos_nuevos | None, informe).
    """
    ok, motivo = verificar_modelo_oido()
    if not ok:
        print(f"[AVISO] Oído IA omitido: {motivo}", file=sys.stderr)
        return None, {"modo": "oido_ia_no_disponible", "motivo": motivo}
    print(f"Oído IA: auditando voz con {config.MODELO_OIDO_IA}...")
    informe: dict = {"modo": "oido_ia", "modelo": config.MODELO_OIDO_IA,
                     "intentos": [], "regenerada": False}
    try:
        res = auditar_voz(mp3, texto)
        informe["intentos"].append(res)
        if res["aprobado"]:
            print("[Oído IA] Aprobada.")
            return None, informe
        print(f"[Oído IA] No aprobada ({len(res['problemas'])} problemas):")
        for p in res["problemas"] or ["(sin detalle)"]:
            print(f"  - {p}")
        corregido = res["texto_corregido"]
        if not corregido or corregido == texto:
            print("[Oído IA] Sin texto_corregido útil: se conserva la voz.")
            return None, informe
    except Exception as e:  # noqa: BLE001
        informe.update(modo="oido_ia_error", error=str(e))
        print(f"[AVISO] Oído IA no disponible: {e}", file=sys.stderr)
        return None, informe

    # Única regeneración permitida.
    respaldo = carpeta / "voz_v1.mp3"
    respaldo.write_bytes(mp3.read_bytes())
    print(f"[Oído IA] Regenerando 1 vez con texto_corregido ({len(corregido)} caracteres)...")
    try:
        tiempos = sintetizar(guion, corregido, mp3)
    except Exception as e:  # noqa: BLE001
        mp3.write_bytes(respaldo.read_bytes())
        informe.update(error_regeneracion=str(e))
        print(f"[AVISO] Falló la regeneración; se conserva la voz original: {e}", file=sys.stderr)
        return None, informe
    informe["regenerada"] = True
    informe["texto_regenerado"] = corregido
    try:
        res2 = auditar_voz(mp3, corregido)
        informe["intentos"].append(res2)
        print("[Oído IA] Re-auditoría: " + ("aprobada." if res2["aprobado"] else
              "aún con problemas; no se regenera de nuevo (límite 1)."))
    except Exception as e:  # noqa: BLE001
        informe["error_reauditoria"] = str(e)
        print(f"[AVISO] No se pudo re-auditar: {e}", file=sys.stderr)
    return tiempos, informe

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

    # Si el texto fue corregido, su longitud difiere de la del guion: se escala
    # la posición para asignar cada palabra a su escena.
    total_guion = max(pos - 1, 1)
    factor = len(texto) / total_guion

    palabras = []
    for w, a, b in _segmentar_palabras(texto):
        a = min(a, len(inicios) - 1)
        b = min(b, len(fines)) - 1
        a_esc = a / factor if factor else a
        escena = next((i for i, ini, fin in rangos if ini <= a_esc <= fin), rangos[-1][0])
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


def _norm(palabra: str) -> str:
    """Minúsculas, sin tildes ni signos: para comparar palabras clave."""
    t = unicodedata.normalize("NFD", palabra.lower())
    return re.sub(r"[\W_]+", "", "".join(c for c in t if unicodedata.category(c) != "Mn"))


def claves_por_escena(guion: dict | None) -> dict:
    """{id_escena: {palabras clave normalizadas}} desde el campo opcional
    "palabras_clave" de cada escena (lista de palabras sueltas)."""
    if not guion:
        return {}
    return {e["id"]: {_norm(w) for w in (e.get("palabras_clave") or []) if _norm(w)}
            for e in guion["escenas"]}


def generar_ass(tiempos: dict, guion: dict | None = None) -> str:
    claves = claves_por_escena(guion)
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
        # Texto normal sin negrita; sombra suave (BackColour semitransparente + blur);
        # Alignment=8 (arriba al centro) y MarginV alto: queda en el tercio superior
        # (0-640 px), lejos de los controles inferiores de Shorts/TikTok.
        f"Style: Principal,{FUENTE},{TAMANO_FUENTE},{COLOR_TEXTO},{COLOR_TEXTO},{COLOR_CONTORNO},"
        f"{COLOR_SOMBRA},0,0,0,0,100,100,0,0,1,{GROSOR_CONTORNO},{DISTANCIA_SOMBRA},8,70,70,"
        f"{MARGEN_VERTICAL},1\n\n"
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
                es_clave = _norm(p["texto"]) in claves.get(p.get("escena"), ())
                if j == i:      # palabra activa: negrita + color de acento
                    partes.append(f"{{\\b1\\c{COLOR_ACENTO}&\\fscx108\\fscy108}}{txt}{{\\r}}")
                elif es_clave:  # palabra clave: negrita en blanco
                    partes.append(f"{{\\b1}}{txt}{{\\r}}")
                else:
                    partes.append(txt)
            lineas.append(f"Dialogue: 0,{_t_ass(ini)},{_t_ass(fin)},Principal,,0,0,0,,"
                          f"{{\\blur{DESENFOQUE_SOMBRA}}}{' '.join(partes)}")
    return cabecera + "\n".join(lineas) + "\n"


# ---------------------------------------------------------------- modo sin voz (8 bits)
TAMANO_ROTULO = 64              # más pequeño que la locución: es solo un rótulo de etapa
MARGEN_ROTULO = 200             # px desde arriba: zona segura superior


def tiempos_sin_voz(guion: dict) -> dict:
    """Sin palabras habladas: solo los límites de cada escena según duracion_s."""
    escenas, t0 = [], 0.0
    for esc in guion["escenas"]:
        dur = float(esc["duracion_s"])
        escenas.append({"id": esc["id"], "inicio": round(t0, 3), "fin": round(t0 + dur, 3)})
        t0 += dur
    return {"modo": "sin_voz", "duracion_total": round(t0, 3), "palabras": [], "escenas": escenas}


def generar_ass_rotulos(tiempos: dict, guion: dict) -> str:
    """ASS solo con el rótulo breve de etapa (campo opcional `rotulo`) arriba, en zona segura.

    Sin rótulos queda un .ass válido sin eventos (no se quema ningún texto).
    """
    base = generar_ass({"palabras": []}, None)
    base = re.sub(r"(Style: Principal,[^,]*,)\d+", rf"\g<1>{TAMANO_ROTULO}", base)
    base = base.replace(f",{MARGEN_VERTICAL},1\n", f",{MARGEN_ROTULO},1\n")
    por_id = {e["id"]: e for e in tiempos["escenas"]}
    lineas = []
    for esc in guion["escenas"]:
        rotulo = " ".join(str(esc.get("rotulo") or "").split())
        t = por_id.get(esc["id"])
        if not rotulo or not t:
            continue
        rotulo = rotulo.replace("{", "(").replace("}", ")")
        lineas.append(f"Dialogue: 0,{_t_ass(t['inicio'] + 0.1)},{_t_ass(t['fin'] - 0.1)},Principal,,"
                      f"0,0,0,,{{\\blur{DESENFOQUE_SOMBRA}\\b1}}{rotulo}")
    return base + ("\n".join(lineas) + "\n" if lineas else "")


# ---------------------------------------------------------------- audio
def audio_silencio(destino, duracion: float) -> None:
    """Pista base silenciosa de la duración total (sin API); sobre ella se mezclan sfx y música."""
    cmd = [config.FFMPEG_PATH, "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", f"{duracion:.3f}",
           "-q:a", "9", destino.name]
    subprocess.run(cmd, cwd=destino.parent, check=True)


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


def sintetizar(guion: dict, texto: str, mp3) -> dict:
    """Llama a ElevenLabs, guarda el mp3 y devuelve los tiempos por palabra."""
    datos = llamar_elevenlabs(texto)
    alin = datos.get("alignment") or datos.get("normalized_alignment")
    tiempos = tiempos_desde_elevenlabs(guion, alin, texto)
    mp3.write_bytes(base64.b64decode(datos["audio_base64"]))
    return tiempos


# ---------------------------------------------------------------- principal
def main() -> int:
    ap = argparse.ArgumentParser(description="Voz en off y subtítulos de un episodio")
    ap.add_argument("--episodio", required=True, help="Número de episodio, p. ej. 00")
    ap.add_argument("--simulacro", action="store_true", help="No llama a ElevenLabs")
    ap.add_argument("--confirmar", action="store_true",
                    help="Confirma el gasto de API (obligatorio sin --simulacro)")
    ap.add_argument("--sin-qa", action="store_true",
                    help="Omite el control de calidad auditivo (Oído IA / Gemini)")
    args = ap.parse_args()

    ep = config.normalizar_episodio(args.episodio)
    carpeta = config.dir_episodio(ep)
    guion = config.cargar_guion(ep)
    mp3 = carpeta / "voz.mp3"
    json_t = carpeta / "voz_tiempos.json"
    ass = carpeta / "subtitulos.ass"

    # Normalización previa a ElevenLabs ("la A / la B" -> "opción A / opción B", etc.).
    guion = guion_normalizado(guion)
    texto = " ".join((e.get("narracion") or "").strip() for e in guion["escenas"]).strip()
    ruta_guion = carpeta / "guion.json"
    auditoria: dict = {"modo": "no_ejecutada"}

    if guion.get("sin_voz"):
        # Modo 8bit_sin_voz: costo de voz $0. Pista base silenciosa + rótulos de etapa.
        previos = config.leer_json(json_t, {}) or {}
        if previos.get("modo") == "elevenlabs":
            print("[ERROR] Ya hay una voz REAL en este episodio; el guion sin voz la "
                  "sobrescribiría. Usa otro episodio o borra voz.mp3 y voz_tiempos.json.",
                  file=sys.stderr)
            return 1
        tiempos = tiempos_sin_voz(guion)
        audio_silencio(mp3, tiempos["duracion_total"])
        print("Modo sin_voz: no se llama a ElevenLabs (voz $0).")
    elif args.simulacro:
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
            tiempos = sintetizar(guion, texto, mp3)
        except Exception as e:  # noqa: BLE001
            config.registrar_error(ep, "voz_elevenlabs", str(e))
            return 1

        # Oído IA: audita la voz y permite MÁXIMO 1 regeneración con texto_corregido.
        if args.sin_qa:
            auditoria = {"modo": "omitida"}
        else:
            nuevos, auditoria = oido_ia(guion, texto, mp3, carpeta)
            if nuevos:
                tiempos = nuevos
        # Persistir el texto normalizado/corregido para que imágenes y subtítulos coincidan.
        config.escribir_json(ruta_guion, guion)

    config.escribir_json(json_t, tiempos)
    if tiempos["modo"] == "sin_voz":
        ass.write_text(generar_ass_rotulos(tiempos, guion), encoding="utf-8")
    else:
        ass.write_text(generar_ass(tiempos, guion), encoding="utf-8")
    config.actualizar_estado(ep, voz={"modo": tiempos["modo"],
                                      "duracion_total": tiempos["duracion_total"],
                                      "oido_ia": auditoria})
    print(f"OK  {config.relativa(mp3)}  {config.relativa(json_t)}  {config.relativa(ass)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
