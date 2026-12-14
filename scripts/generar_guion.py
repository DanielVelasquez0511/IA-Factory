"""Genera `episodios/ep_XX/guion.json` con un modelo de texto barato (OpenRouter).

Uso:
    python scripts/generar_guion.py --episodio 01 --tema "un granero abandonado con dos puertas" --estilo terror
    python scripts/generar_guion.py --episodio 02 --tema "como cicatriza una herida en la piel paso a paso" --estilo curiosidad
    ... --personaje marta        (asigna "personaje": "marta" a las escenas donde aparece)
    ... --confirmar              (sin él solo se muestra el costo estimado: regla 01)
    ... --simulacro              (sin API: guion de prueba con la misma normalización)

El modelo sale de MODELO_GUION (.env). El código normaliza y valida la respuesta
para que sea 100 % compatible con generar_voz, generar_imagenes, generar_clips y
producir (ver .clinerules/02_guion_decisiones.md). No sobrescribe sin --forzar.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata

import requests

import config

ESTILO_8BIT = "8bit_sin_voz"
ESTILOS = ("terror", "curiosidad", ESTILO_8BIT)
# Modo 8bit_sin_voz: escenas cortas, sin narración (la información va en imagen + sfx + rótulo).
MIN_ESCENAS_8BIT, MAX_ESCENAS_8BIT = 18, 30
DUR_MIN_8BIT, DUR_MAX_8BIT = 3.0, 5.0
MAX_ROTULO_PALABRAS = 4
MOVS_LOCALES = ("local_zoom_in", "local_zoom_out", "local_pan")
MOVS = ("video_ia", *MOVS_LOCALES)
MIN_ESCENAS, MAX_ESCENAS = 15, 20
PALABRAS_MIN, PALABRAS_MAX = 220, 360          # objetivo ~290
DUR_MIN, DUR_MAX = 5.0, 8.0
TENSION_MIN_VIDEO_IA = 4                        # video_ia solo en escenas de alto impacto
MAX_INTENTOS = 2
CAMPOS_VISUALES = ("plano", "accion", "expresion", "camara", "ambiente")
# Términos que suelen disparar filtros de seguridad de las IA de imagen/video.
PROHIBIDAS = re.compile(
    r"sangr|\bgore\b|mutil|desmembr|cad[aá]ver|decapit|v[ií]sceras|degoll|apu[nñ]al|"
    r"ensangrent|suicid|ahorc|tortur|cuchill|pistola|disparo|carne expuesta|"
    r"hueso expuesto|herida abierta", re.I)

ESQUEMA = """{
 "titulo": "str",
 "personajes": [{"nombre": "str", "descripcion": "aspecto FIJO: edad, pelo, ropa, rasgos"}],
 "dilema": {"pregunta": "str", "A": "str", "B": "str"},
 "resumen_para_siguiente": "str (2 frases)",
 "escenas": [{"id": 1, "duracion_s": 5-8, "narracion": "str", "plano": "str", "accion": "str",
   "expresion": "str", "camara": "str",
   "movimiento": "video_ia | local_zoom_in | local_zoom_out | local_pan",
   "sfx": ["nombre_en_snake_case"], "ambiente": "str", "tension": 1-5,
    "rotulo": "solo 8bit_sin_voz: etapa en 1-4 palabras (narracion va vacia)",
   "palabras_clave": ["1-2 palabras sueltas copiadas de la narracion"],
   "aparece_protagonista": true}]
}"""

GUIAS = {
    "terror": (
        "ESTILO terror: suspense psicológico/misterio. Atmósfera opresiva (espacios cerrados, "
        "sombras, luz mínima); el miedo nace de lo sugerido (sonidos, objetos, reacciones, "
        "lo que NO se ve). Tensión creciente 1→5 con un giro en el último tercio. Las dos "
        "últimas escenas (10-15 s) plantean una elección múltiple: la última narración termina "
        "con una pregunta tipo '¿Qué harías tú: A o B?' con A y B concretos y opuestos. "
        "Visual: personaje 2D expresivo en un entorno 3D opresivo; planos cerrados y contrapicados."),
    "curiosidad": (
        "ESTILO curiosidad: explicación dinámica por capas/etapas; cada escena es una etapa o "
        "capa distinta (de lo visible a lo microscópico y de vuelta). Ritmo rápido, frases "
        "cortas, datos concretos y verificables (no inventes cifras dudosas). Gancho: pregunta "
        "o dato sorprendente en los primeros 3 s. Visual: ilustraciones didácticas detalladas "
        "(cortes transversales, esquemas por capas, zoom a estructuras), estilizadas y "
        "esquemáticas con colores planos; SIN sangre realista ni tejido expuesto: en los campos "
        "visuales usa 'glóbulos rojos', 'plasma', 'vasos', 'células', nunca 'sangre'. 'tension' "
        "= nivel de intriga/impacto. Cierre: dato final + pregunta para comentarios con dos "
        "opciones A/B (en 'dilema' y en la última narración)."),
    ESTILO_8BIT: (
        "ESTILO 8bit_sin_voz: video explicativo SIN voz de un proceso del cuerpo humano, etapa por "
        "etapa, en pixel art 8-bits/16-bits (paleta limitada, píxeles grandes, fondo plano). "
        "Cada escena es una etapa o paso claro del proceso, en orden cronológico, mostrada con "
        "elementos pixelados: capas de piel (epidermis, dermis), vasos, glóbulos rojos, plaquetas, "
        "glóbulos blancos, anticuerpos, fibras, células nuevas. Nunca uses la palabra 'sangre' "
        "(di 'glóbulos rojos', 'plasma', 'vasos', 'células') y evita escenas gráficas o explícitas: "
        "vista de corte esquemática, simpática y didáctica, sin tejido expuesto realista. "
        "'narracion' SIEMPRE es \"\" (no hay voz). Cada escena trae un 'rotulo' de 1-4 palabras "
        "con el nombre de la etapa (ej. 'Coagulación', 'Defensas', 'Nueva piel'). 'sfx': 1-3 "
        "sonidos retro/biológicos en snake_case (ej. bip_8bit, pop_celula, blip_alerta, "
        "arpegio_subida, golpe_suave, brillo_magico). 'tension' = intensidad de la etapa. "
        "Gancho visual en la escena 1. Cierre con la piel recuperada y una pregunta breve en "
        "'dilema' (opciones A/B) solo para el texto de la descripción."),
}


def _slug(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def contexto_memoria() -> str:
    """Patrones y serie (regla 02), en pocas líneas para ahorrar tokens."""
    partes = []
    pat = config.DIR_MEMORIA / "patrones.md"
    if pat.exists():
        cuerpo = "\n".join(l for l in pat.read_text(encoding="utf-8").splitlines()
                           if l.strip() and not l.startswith("# ")).strip()
        if cuerpo:
            partes.append("Patrones de ritmo y estructura a aplicar:\n" + cuerpo)
    serie = config.leer_json(config.ARCHIVO_SERIE, {}) or {}
    previos = [f"- {e.get('titulo', '')}: {e.get('resumen', '')} | dilema: {e.get('dilema', '')}"
               f" | ganó: {e.get('opcion_ganadora', 'n/d')}" for e in serie.get("episodios", [])[-3:]]
    if previos:
        partes.append("Episodios previos (continuidad; no repitas tramas):\n" + "\n".join(previos))
    pers = [f"{p.get('nombre', '')}: {p.get('estado', '')}" for p in serie.get("personajes", [])]
    if pers:
        partes.append("Personajes recurrentes: " + "; ".join(pers))
    return "\n\n".join(partes)


def construir_mensajes(tema: str, estilo: str, personaje: str | None, max_clips: int) -> list[dict]:
    if estilo == ESTILO_8BIT:
        ritmo = [f"Entre {MIN_ESCENAS_8BIT} y {MAX_ESCENAS_8BIT} escenas de {DUR_MIN_8BIT:.0f} a "
                 f"{DUR_MAX_8BIT:.0f} s, sin narración (\"narracion\": \"\"), en español solo para "
                 "los rótulos. Datos biológicos correctos y verificables."]
    else:
        ritmo = [f"Entre {MIN_ESCENAS} y {MAX_ESCENAS} escenas de 5 a 8 s; ~290 palabras de "
                 "narración en total, en español, frases cortas, ritmo pausado (terror) o rápido "
                 "(curiosidad). Gancho en la escena 1 (primeros 3 s), clímax en el último tercio. "
                 "Historia 100 % original."]
    reglas = [
        f"TEMA: {tema}",
        GUIAS[estilo],
        *ritmo,
        f"'video_ia' SOLO en escenas clave de alto impacto (tensión 4-5), como máximo {max_clips}; "
        "el resto usa local_zoom_in, local_zoom_out o local_pan, alternándolos.",
        "Campos visuales (plano, accion, expresion, camara, ambiente): describe solo lo que se "
        "VE, de forma concreta y autónoma (el generador de imágenes no ve las otras escenas). "
        "No describas el estilo gráfico global y no pidas texto, letras ni carteles en pantalla. "
        "Nombra al protagonista por su nombre en 'accion' cuando aparezca.",
        "SEGURIDAD: sin gore, sangre, heridas abiertas, violencia explícita, armas, menores en "
        "peligro ni autolesión; sugiere la amenaza con sombras, sonidos, objetos y reacciones.",
        "sfx: 1-3 nombres en snake_case sin tildes (ej. gota_agua, golpe_sordo).",
    ]
    if personaje:
        reglas.append(f"El protagonista se llama exactamente '{personaje}': debe ser personajes[0].nombre "
                      "y 'aparece_protagonista' es true solo en las escenas donde se ve.")
    memoria = contexto_memoria()
    if memoria:
        reglas.append(memoria)
    reglas.append("Devuelve SOLO un JSON con este esquema:\n" + ESQUEMA)
    if estilo == ESTILO_8BIT:
        sistema = ("Eres guionista de videos verticales 9:16 explicativos en pixel art, SIN voz, "
                   "con rótulos en español. Respondes SOLO con un objeto JSON válido, sin texto "
                   "extra ni bloques de código. No escribes código.")
    else:
        sistema = ("Eres guionista de videos verticales 9:16 de 2 minutos, narrados en español. "
                   "Respondes SOLO con un objeto JSON válido, sin texto extra ni bloques de código. "
                   "No escribes código.")
    return [{"role": "system", "content": sistema}, {"role": "user", "content": "\n\n".join(reglas)}]


def _cabeceras() -> dict:
    if not config.OPENROUTER_API_KEY:
        raise RuntimeError("Falta OPENROUTER_API_KEY en .env")
    return {"Authorization": f"Bearer {config.OPENROUTER_API_KEY}", "Content-Type": "application/json"}


def consultar_precio() -> dict:
    """Precios por token de MODELO_GUION desde /api/v1/models (GET público, sin costo)."""
    r = requests.get(f"{config.OPENROUTER_API_ORIGIN}/api/v1/models", timeout=60)
    r.raise_for_status()
    m = next((x for x in r.json().get("data", []) if x.get("id") == config.MODELO_GUION), None)
    if m is None:
        raise RuntimeError(f"El modelo '{config.MODELO_GUION}' no aparece en /api/v1/models")
    p = m.get("pricing") or {}
    return {"entrada": float(p.get("prompt") or 0), "salida": float(p.get("completion") or 0)}


def llamar_llm(mensajes: list[dict]) -> str:
    cuerpo = {"model": config.MODELO_GUION, "messages": mensajes, "temperature": 0.9,
              "max_tokens": 8000, "response_format": {"type": "json_object"}}
    url = f"{config.OPENROUTER_API_ORIGIN}/api/v1/chat/completions"
    r = requests.post(url, headers=_cabeceras(), json=cuerpo, timeout=300)
    if r.status_code == 400 and "response_format" in r.text:   # modelo sin modo JSON
        cuerpo.pop("response_format")
        r = requests.post(url, headers=_cabeceras(), json=cuerpo, timeout=300)
    if r.status_code != 200:
        raise RuntimeError(f"OpenRouter respondió {r.status_code}: {r.text[:300]}")
    return r.json()["choices"][0]["message"].get("content") or ""


def extraer_json(texto: str):
    """Parsea JSON aunque venga con ```json ... ``` o texto alrededor."""
    t = re.sub(r"^```(?:json)?|```$", "", texto.strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise
        return json.loads(t[a:b + 1])


def _texto(v) -> str:
    return " ".join(str(v or "").split())


def normalizar(raw: dict, estilo: str, personaje: str | None, max_clips: int
               ) -> tuple[dict, list[str], list[str]]:
    """Convierte la respuesta del LLM al formato exacto que consumen los scripts.

    Devuelve (guion, errores, avisos). Con errores el guion NO debe guardarse.
    """
    errores, avisos = [], []
    if not isinstance(raw, dict) or not isinstance(raw.get("escenas"), list):
        return {}, ["La respuesta no tiene la lista 'escenas'"], []
    sin_voz = estilo == ESTILO_8BIT
    d_min, d_max = (DUR_MIN_8BIT, DUR_MAX_8BIT) if sin_voz else (DUR_MIN, DUR_MAX)

    escenas = []
    for i, e in enumerate(raw["escenas"], 1):
        if not isinstance(e, dict):
            errores.append(f"La escena {i} no es un objeto")
            continue
        try:
            dur = min(max(float(e.get("duracion_s", 6)), d_min), d_max)
        except (TypeError, ValueError):
            dur = 4.0 if sin_voz else 6.0
        try:
            tension = min(max(int(e.get("tension", 3)), 1), 5)
        except (TypeError, ValueError):
            tension = 3
        # Sin voz: la narración se fuerza a "" aunque el LLM la devuelva.
        esc = {"id": i, "duracion_s": round(dur, 1),
               "narracion": "" if sin_voz else _texto(e.get("narracion"))}
        if sin_voz:
            rotulo = " ".join(_texto(e.get("rotulo")).split()[:MAX_ROTULO_PALABRAS])
            esc["rotulo"] = rotulo
            if not rotulo:
                errores.append(f"Escena {i}: falta 'rotulo' (etapa en 1-4 palabras)")
            elif PROHIBIDAS.search(rotulo):
                errores.append(f"Escena {i}: el rótulo contiene términos prohibidos (sangre...)")
        for campo in CAMPOS_VISUALES:
            esc[campo] = _texto(e.get(campo))
        mov = e.get("movimiento")
        esc["movimiento"] = mov if mov in MOVS else "local_zoom_in"
        esc["sfx"] = [s for s in (_slug(x) for x in (e.get("sfx") or [])) if s][:3]
        esc["tension"] = tension
        esc["palabras_clave"] = [_texto(w) for w in (e.get("palabras_clave") or []) if _texto(w)][:2]
        esc["_protagonista"] = bool(e.get("aparece_protagonista"))
        for campo in (() if sin_voz else ("narracion",)) + CAMPOS_VISUALES:
            if not esc[campo]:
                errores.append(f"Escena {i}: falta '{campo}'")
        if sin_voz and not esc["sfx"]:
            errores.append(f"Escena {i}: falta 'sfx' (1-3 sonidos retro en snake_case)")
        if PROHIBIDAS.search(" ".join(esc[c] for c in CAMPOS_VISUALES)):
            errores.append(f"Escena {i}: términos que pueden disparar filtros de seguridad "
                           "en los campos visuales (sangre, armas, heridas...). Reformula sin ellos")
        escenas.append(esc)

    mn, mx = (MIN_ESCENAS_8BIT, MAX_ESCENAS_8BIT) if sin_voz else (MIN_ESCENAS, MAX_ESCENAS)
    lim_min, lim_max = (mn - 6, mx + 6) if sin_voz else (12, 24)
    if not lim_min <= len(escenas) <= lim_max:
        errores.append(f"Hay {len(escenas)} escenas; se esperan {mn}-{mx}")
    elif not mn <= len(escenas) <= mx:
        avisos.append(f"{len(escenas)} escenas (objetivo {mn}-{mx})")

    # video_ia: solo alto impacto y como máximo max_clips (el resto pasa a movimiento local).
    cand = [e for e in escenas if e["movimiento"] == "video_ia" and e["tension"] >= TENSION_MIN_VIDEO_IA]
    cand.sort(key=lambda e: (-e["tension"], e["id"]))
    elegidas = {e["id"] for e in cand[:max(max_clips, 0)]}
    descartadas = sum(1 for e in escenas if e["movimiento"] == "video_ia" and e["id"] not in elegidas)
    if descartadas:
        avisos.append(f"{descartadas} escenas video_ia pasaron a movimiento local (límite "
                      f"MAX_CLIPS_VIDEO_IA={max_clips} o tensión < {TENSION_MIN_VIDEO_IA})")
    rot = 0
    for e in escenas:
        if e["id"] in elegidas:
            continue
        if e["movimiento"] not in MOVS_LOCALES:
            e["movimiento"] = MOVS_LOCALES[rot % 3]
        rot += 1

    # Personajes y asignación de "personaje" por escena.
    pers = [{"nombre": _texto(p.get("nombre")), "descripcion": _texto(p.get("descripcion"))}
            for p in raw.get("personajes") or [] if isinstance(p, dict) and _texto(p.get("nombre"))]
    if personaje:
        if not pers:
            pers = [{"nombre": personaje, "descripcion": ""}]
        pers[0]["nombre"] = personaje              # el protagonista es el primero
    for e in escenas:
        visible = e.pop("_protagonista")
        if personaje and (visible or _slug(personaje) in _slug(e["accion"])):
            e["personaje"] = personaje
    if not pers and not sin_voz:        # el modo 8 bits explica procesos: no exige protagonista
        errores.append("Falta 'personajes'")

    d = raw.get("dilema") if isinstance(raw.get("dilema"), dict) else {}
    dilema = {k: _texto(d.get(k)) for k in ("pregunta", "A", "B")}
    if not all(dilema.values()):
        errores.append("Falta 'dilema' completo (pregunta, A y B)")

    if not sin_voz:
        palabras = sum(len(e["narracion"].split()) for e in escenas)
        if not PALABRAS_MIN <= palabras <= PALABRAS_MAX:
            avisos.append(f"{palabras} palabras de narración (objetivo ~290)")
        if escenas and "?" not in escenas[-1]["narracion"]:
            avisos.append("La última narración no termina con la pregunta al público")
        if estilo == "terror" and dilema["pregunta"] and escenas and "A" not in escenas[-1]["narracion"]:
            avisos.append("Terror: la última narración debería nombrar las opciones A y B")

    guion = {"titulo": _texto(raw.get("titulo")) or "Sin título", "personajes": pers,
             "dilema": dilema, "resumen_para_siguiente": _texto(raw.get("resumen_para_siguiente")),
             "escenas": escenas}
    if sin_voz:
        guion = {"estilo": ESTILO_8BIT, "sin_voz": True, **guion}
    return guion, errores, avisos


def guion_simulacro(tema: str, estilo: str, personaje: str | None) -> dict:
    """Respuesta 'del LLM' fabricada localmente (sin API) para probar la normalización."""
    if estilo == ESTILO_8BIT:
        etapas = ["Herida", "Plaquetas", "Coagulación", "Costra", "Alerta", "Defensas",
                  "Limpieza", "Anticuerpos", "Fibras", "Vasos nuevos", "Células nuevas",
                  "Cierre", "Nueva piel", "Resultado"]
        escenas = [{
            "id": i, "duracion_s": 4, "narracion": "", "rotulo": etapas[(i - 1) % len(etapas)],
            "plano": "corte transversal pixel art de la piel",
            "accion": f"Etapa {i} de {tema}: glóbulos rojos y plaquetas pixelados avanzan por un vaso",
            "expresion": "neutra, didáctica", "camara": "plano fijo frontal",
            "movimiento": "local_zoom_in" if i % 2 else "local_pan",
            "sfx": ["Bip 8bit", "pop_celula"], "ambiente": "fondo plano azul oscuro con cuadrícula",
            "tension": 1 + i % 5} for i in range(1, 19)]
        return {"titulo": f"Simulacro 8 bits: {tema[:40]}", "personajes": [],
                "dilema": {"pregunta": "¿Qué etapa te sorprendió más?", "A": "Coagulación",
                           "B": "Defensas"},
                "resumen_para_siguiente": "Resumen de prueba.", "escenas": escenas}
    nombre = personaje or "Lucía"
    escenas = []
    for i in range(1, 17):
        escenas.append({
            "id": i, "duracion_s": 7 if i < 16 else 8,
            "narracion": (f"Escena {i} sobre {tema}. " + "Nada era lo que parecía en ese lugar. " * 2
                          + ("¿Qué harías tú: A o B?" if i == 16 else "")),
            "plano": "plano cerrado", "accion": f"{nombre} observa un detalle del lugar",
            "expresion": "miedo contenido", "camara": "contrapicado leve",
            "movimiento": "video_ia" if i in (6, 11, 14, 15) else "local_zoom_in",
            "sfx": ["Gota de agua", "golpe_sordo"], "ambiente": "espacio cerrado y polvoriento",
            "tension": 5 if i in (11, 14) else (4 if i == 6 else 2 + i % 3),
            "palabras_clave": ["nada"], "aparece_protagonista": i % 3 != 0})
    return {"titulo": f"Simulacro: {tema[:40]}", "personajes": [
                {"nombre": nombre, "descripcion": "Persona de 30 años, pelo oscuro, chaqueta marrón"}],
            "dilema": {"pregunta": "¿Qué harías tú?", "A": "Entrar", "B": "Huir"},
            "resumen_para_siguiente": "Resumen de prueba.", "escenas": escenas}


def estimar_costo(mensajes: list[dict]) -> tuple[int, int, float | None]:
    """(tokens de entrada aprox., tokens de salida aprox., USD o None si no hay precio)."""
    entrada = sum(len(m["content"]) for m in mensajes) // 3
    salida = 4500
    try:
        p = consultar_precio()
        return entrada, salida, entrada * p["entrada"] + salida * p["salida"]
    except RuntimeError:
        raise                       # modelo inexistente: no se debe seguir
    except Exception as e:  # noqa: BLE001  (red caída, etc.: solo se pierde la estimación)
        print(f"[AVISO] No se pudo consultar el precio: {e}", file=sys.stderr)
        return entrada, salida, None


def main() -> int:
    ap = argparse.ArgumentParser(description="Genera guion.json con un modelo barato")
    ap.add_argument("--episodio", required=True)
    ap.add_argument("--tema", required=True)
    ap.add_argument("--estilo", required=True, choices=ESTILOS)
    ap.add_argument("--personaje", help="Nombre del protagonista (asigna \"personaje\" a sus escenas)")
    ap.add_argument("--confirmar", action="store_true", help="Confirma el gasto de API")
    ap.add_argument("--simulacro", action="store_true", help="Sin API: guion de prueba")
    ap.add_argument("--forzar", action="store_true", help="Sobrescribe un guion.json existente")
    args = ap.parse_args()

    ep = config.normalizar_episodio(args.episodio)
    destino = config.dir_episodio(ep) / "guion.json"
    if destino.exists() and not args.forzar:
        print(f"[ERROR] {config.relativa(destino)} ya existe. Usa --forzar para sobrescribirlo.",
              file=sys.stderr)
        return 1
    personaje = _texto(args.personaje) or None
    max_clips = config.MAX_CLIPS_VIDEO_IA
    mensajes = construir_mensajes(_texto(args.tema), args.estilo, personaje, max_clips)

    if args.simulacro:
        raws = [guion_simulacro(_texto(args.tema), args.estilo, personaje)]
    else:
        try:
            ent, sal, usd = estimar_costo(mensajes)
        except RuntimeError as e:
            config.registrar_error(ep, "modelo_guion_invalido",
                                   f"{e}. Cambia MODELO_GUION en .env por un modelo de texto vigente.")
            return 1
        costo = f"~{usd:.4f} USD" if usd is not None else "costo desconocido"
        print(f"Modelo {config.MODELO_GUION}: ~{ent} tokens de entrada + ~{sal} de salida ({costo}).")
        if not args.confirmar:
            print("Falta confirmación. Repite con --confirmar.")
            return 2
        raws = None

    errores: list[str] = []
    guion: dict = {}
    for intento in range(1, MAX_INTENTOS + 1):
        try:
            raw = raws[0] if raws else extraer_json(llamar_llm(mensajes))
            guion, errores, avisos = normalizar(raw, args.estilo, personaje, max_clips)
        except Exception as e:  # noqa: BLE001
            guion, errores, avisos = {}, [f"{type(e).__name__}: {e}"], []
        if not errores:
            break
        print(f"[AVISO] intento {intento}/{MAX_INTENTOS}: " + " | ".join(errores[:4]), file=sys.stderr)
        if raws:
            break
        mensajes = mensajes + [{"role": "user", "content":
                                "El JSON anterior tiene estos problemas, corrígelos y devuelve el JSON "
                                "completo: " + "; ".join(errores[:6])}]
    if errores:
        config.registrar_error(ep, "guion_invalido", "; ".join(errores[:6]))
        return 1

    config.escribir_json(destino, guion)
    clips = sum(1 for e in guion["escenas"] if e["movimiento"] == "video_ia")
    pal = sum(len(e["narracion"].split()) for e in guion["escenas"])
    config.actualizar_estado(ep, guion={"modelo": "simulacro" if args.simulacro else config.MODELO_GUION,
                                        "estilo": args.estilo, "tema": _texto(args.tema),
                                        "sin_voz": bool(guion.get("sin_voz"))})
    for a in avisos:
        print(f"[AVISO] {a}")
    print(f"OK  {config.relativa(destino)}  ({len(guion['escenas'])} escenas, {pal} palabras, "
          f"{clips} video_ia de máx. {max_clips})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
