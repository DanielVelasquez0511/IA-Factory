"""Genera UNA imagen por escena.

Uso:
    python scripts/generar_imagenes.py --episodio 00 --simulacro
    python scripts/generar_imagenes.py --episodio 01              (solo muestra el plan)
    python scripts/generar_imagenes.py --episodio 01 --confirmar  (gasta API)

- Antepone `memoria/estilo.md` (solo su ficha visual) y `memoria/estilo_visual.md`
  a cada prompt.
- Campo opcional `"personaje": "nombre"` en la escena: si existe
  `assets/personajes/<nombre>.png`, se envía en base64 junto al texto para mantener
  el mismo rostro, peinado, ropa y estilo 2D. Sin el campo, se buscan imágenes de
  `assets/personajes/` cuyo nombre aparece en la escena.
- Caché por hash en imagenes/cache.json: nunca regenera lo que ya existe.
"""
from __future__ import annotations

import argparse
import base64
import re
import sys
import unicodedata
from pathlib import Path

import requests

import config
import qa_ia

EXT_REF = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MIME_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
MAX_INTENTOS = 2


def _slug(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def referencia_por_nombre(nombre: str) -> Path | None:
    """assets/personajes/<nombre>.png (o jpg/webp). Compara por nombre normalizado,
    así que "Marta" encuentra marta.png y no se puede salir de la carpeta."""
    objetivo = _slug(str(nombre))
    if not objetivo:
        return None
    candidatos = [f for f in sorted(config.DIR_PERSONAJES.glob("*"))
                  if f.suffix.lower() in EXT_REF and _slug(f.stem) == objetivo]
    candidatos.sort(key=lambda f: f.suffix.lower() != ".png")  # prefiere .png
    return candidatos[0] if candidatos else None


def referencias_personaje(esc: dict) -> list[Path]:
    """Referencias de la escena.

    Con el campo "personaje" se usa EXACTAMENTE esa imagen (consistencia total).
    Sin él, se buscan imágenes de assets/personajes/ cuyo nombre aparece en la escena.
    """
    nombre = esc.get("personaje")
    if nombre:
        ref = referencia_por_nombre(nombre)
        if ref:
            return [ref]
        print(f"[AVISO] escena {esc.get('id')}: no existe assets/personajes/{nombre}.png; "
              "se genera SIN imagen de referencia.", file=sys.stderr)
    texto = "_" + _slug(" ".join(str(esc.get(k, "")) for k in
                               ("accion", "narracion", "expresion", "plano"))) + "_"
    refs = [f for f in sorted(config.DIR_PERSONAJES.glob("*"))
            if f.suffix.lower() in EXT_REF and f"_{_slug(f.stem)}_" in texto]
    return refs[:2]


def _sin_titulo(texto: str) -> str:
    """Quita el título (# ...) y las notas internas (> ...) que no deben ir al modelo."""
    return "\n".join(l for l in texto.splitlines()
                     if not l.startswith(("# ", "> "))).strip()


def reglas_de_estilo() -> str:
    """estilo.md (solo la ficha visual, sin subtítulos/audio/narración) + estilo_visual.md."""
    if not config.ARCHIVO_ESTILO_VISUAL.exists():
        raise FileNotFoundError(f"Falta {config.relativa(config.ARCHIVO_ESTILO_VISUAL)}")
    base = config.ARCHIVO_ESTILO.read_text(encoding="utf-8").split("\n## ")[0]
    visual = config.ARCHIVO_ESTILO_VISUAL.read_text(encoding="utf-8")
    return f"{_sin_titulo(base)}\n\n{_sin_titulo(visual)}"


ESTILO_PIXEL_ART = (
    "Pixel art 8-bits/16-bits estilo videojuego retro, ilustración educativa vertical 9:16. "
    "Píxeles grandes y nítidos, paleta limitada de colores planos y saturados (rosa piel, rojo "
    "coral, azul, amarillo), sin degradados ni antialiasing, contornos oscuros de 1 píxel, fondo "
    "simple con cuadrícula suave. Vista de corte esquemática y amigable, no realista ni gráfica: "
    "glóbulos rojos como discos pixelados, plaquetas como puntos amarillos, glóbulos blancos y "
    "anticuerpos como sprites sencillos. Sin texto, sin logotipos, sin marcas de agua.")


ESTILO_ANCLA = (
    "ESTILO OBLIGATORIO EN ESTA ESCENA: personaje en ilustración 2D con contorno negro definido "
    "y uniforme, sombreado plano por bloques (cel-shaded, 2-3 tonos con borde nítido) y rim light "
    "blanco/dorado marcado en el borde, sobre un entorno oscuro y opresivo de bajo key. "
    "EVITAR: render 3D suave tipo animación moderna (Pixar/Disney), piel con degradados suaves, "
    "fotorrealismo o aspecto de fotografía. Sin texto, letras, números ni marcas de agua.")


def prompt_imagen(guion: dict, esc: dict, refs: list[Path] | None = None) -> str:
    if guion.get("sin_voz"):        # modo 8bit_sin_voz: estilo pixel art propio
        return "\n\n".join([
            ESTILO_PIXEL_ART,
            f"Escena: {esc['accion']}.\nPlano: {esc['plano']}. Cámara: {esc['camara']}.\n"
            f"Ambiente: {esc['ambiente']}.",
            "Formato vertical 9:16. La imagen no debe contener texto, rótulos ni marcas de agua."])
    personajes = guion.get("personajes", [])
    nombre = esc.get("personaje")
    if nombre:
        personajes = [p for p in personajes if _slug(p.get("nombre", "")) == _slug(nombre)]
    pers = "; ".join(f"{p['nombre']}: {p.get('descripcion', '')}" for p in personajes)
    partes = [reglas_de_estilo(),
              f"Escena: {str(esc['accion']).rstrip('. ')}.\nPlano: {esc['plano']}. "
              f"Cámara: {esc['camara']}.\n"
              f"Expresión: {esc['expresion']}.\nAmbiente: {esc['ambiente']}."]
    if pers:
        partes.append(f"Personajes: {pers}.")
    if refs:
        partes.append("La(s) imagen(es) adjunta(s) son la referencia del personaje"
                      + (f" {nombre}" if nombre else "") + ". Conserva EXACTAMENTE el mismo "
                      "rostro, peinado, ropa y estilo 2D vectorial (contorno, cel-shading y rim "
                      "light). Solo cambian la pose, la expresión y el encuadre.")
    partes.append(ESTILO_ANCLA)  # al final: es lo último que lee el modelo, en TODAS las escenas
    partes.append("Formato vertical 9:16. La imagen no debe contener texto, rótulos ni marcas de agua.")
    return "\n\n".join(partes)


def _data_url(ruta: Path) -> str:
    b64 = base64.b64encode(ruta.read_bytes()).decode("ascii")
    return f"data:{EXT_REF[ruta.suffix.lower()]};base64,{b64}"


def _cabeceras() -> dict:
    if not config.OPENROUTER_API_KEY:
        raise RuntimeError("Falta OPENROUTER_API_KEY en .env")
    return {"Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
            "Content-Type": "application/json"}


def verificar_modelo() -> None:
    """Comprueba en /api/v1/models que MODELO_IMAGEN tenga 'image' en output_modalities."""
    if not config.MODELO_IMAGEN:
        raise RuntimeError("MODELO_IMAGEN está vacío en .env")
    r = requests.get(f"{config.OPENROUTER_API_ORIGIN}/api/v1/models",
                     headers=_cabeceras(), timeout=60)
    r.raise_for_status()
    modelo = next((m for m in r.json().get("data", []) if m.get("id") == config.MODELO_IMAGEN), None)
    if modelo is None:
        raise RuntimeError(f"El modelo '{config.MODELO_IMAGEN}' no aparece en /api/v1/models")
    salidas = (modelo.get("architecture") or {}).get("output_modalities") \
        or modelo.get("output_modalities") or []
    if "image" not in salidas:
        raise RuntimeError(f"El modelo '{config.MODELO_IMAGEN}' no produce imágenes "
                           f"(output_modalities={salidas})")


def generar_real(prompt: str, refs: list[Path]) -> tuple[bytes, str]:
    """Chat completions con salida de imagen. Devuelve (bytes, extensión)."""
    contenido = [{"type": "text", "text": prompt}]
    contenido += [{"type": "image_url", "image_url": {"url": _data_url(p)}} for p in refs]
    cuerpo = {"model": config.MODELO_IMAGEN, "modalities": ["image", "text"],
              "image_config": {"aspect_ratio": "9:16"},
              "messages": [{"role": "user", "content": contenido}]}
    r = requests.post(f"{config.OPENROUTER_API_ORIGIN}/api/v1/chat/completions",
                      headers=_cabeceras(), json=cuerpo, timeout=300)
    if r.status_code != 200:
        raise RuntimeError(f"OpenRouter respondió {r.status_code}: {r.text[:300]}")
    msg = r.json()["choices"][0]["message"]
    imgs = msg.get("images") or []
    url = imgs[0]["image_url"]["url"] if imgs else ""
    m = re.match(r"data:(image/[a-z+]+);base64,(.+)", url, re.S)
    if not m:
        raise RuntimeError("La respuesta no trajo una imagen en data URL")
    return base64.b64decode(m.group(2)), MIME_EXT.get(m.group(1), ".png")


def auditar_imagen(ruta: Path, esc: dict, refs: list[Path]) -> dict:
    """Ojo IA: audita la imagen con MODELO_QA.

    Verifica: sin texto incrustado, anatomía correcta, coherencia con la referencia del
    personaje y espacio libre arriba para subtítulos. Devuelve
    {"aprobado": bool, "problemas": [...], "ajuste_prompt": "..."}.
    """
    instruccion = (
        "Audita la PRIMERA imagen (escena generada para un video vertical 9:16). "
        f"Escena prevista: {esc.get('accion', '')} | plano: {esc.get('plano', '')}.\n"
        "Criterios: (1) NO hay texto, letras, números, logotipos ni marcas de agua; "
        "(2) anatomía correcta (manos, dedos, ojos, extremidades sin deformaciones); "
        + ("(3) el personaje mantiene rostro, peinado y vestuario de la SEGUNDA imagen (referencia); "
           if refs else "(3) no hay referencia: omite este criterio; ")
        + "(4) el tercio superior está despejado (sin rostro ni elementos importantes) para subtítulos. "
        'Responde SOLO JSON: {"aprobado": bool, "problemas": ["..."], "ajuste_prompt": '
        '"instrucción corta y concreta para corregir los problemas al regenerar"}.')
    partes = [qa_ia.parte_imagen(ruta)] + [qa_ia.parte_imagen(r) for r in refs[:1]]
    r = qa_ia.consultar(instruccion, partes)
    return {"aprobado": bool(r.get("aprobado")), "problemas": r.get("problemas") or [],
            "ajuste_prompt": str(r.get("ajuste_prompt") or "")}


def generar_simulacro(destino: Path, numero: int) -> None:
    """Imagen de prueba `testsrc` 1080x1920 con un tono distinto por escena."""
    config.ejecutar_ffmpeg(["-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=1:duration=1",
                            "-vf", f"hue=h={(numero * 47) % 360}", "-frames:v", "1",
                            destino.name], cwd=destino.parent)


def ruta_imagen_escena(ep: str, numero: int, simulacro: bool) -> Path | None:
    """Ruta de la imagen de una escena (None si todavía no existe)."""
    carpeta = config.dir_episodio(ep) / "imagenes"
    if simulacro:
        ruta = carpeta / f"sim_escena_{numero:02d}.png"
        return ruta if ruta.exists() else None
    ent = (config.leer_json(carpeta / "cache.json", {}) or {}).get(str(numero))
    ruta = carpeta / ent["archivo"] if ent else None
    return ruta if ruta and ruta.exists() else None


def main() -> int:
    ap = argparse.ArgumentParser(description="Una imagen por escena")
    ap.add_argument("--episodio", required=True)
    ap.add_argument("--simulacro", action="store_true", help="Imágenes de prueba, sin API")
    ap.add_argument("--confirmar", action="store_true", help="Confirma el gasto de API")
    ap.add_argument("--solo-escena", type=int, help="Procesa solo esa escena")
    ap.add_argument("--sin-qa", action="store_true", help="Omite el Ojo IA (auditoría de imagen)")
    args = ap.parse_args()

    ep = config.normalizar_episodio(args.episodio)
    guion = config.cargar_guion(ep)
    carpeta = config.dir_episodio(ep) / "imagenes"
    carpeta.mkdir(parents=True, exist_ok=True)
    escenas = [e for e in guion["escenas"]
               if args.solo_escena is None or int(e["id"]) == args.solo_escena]
    if not escenas:
        print(f"[ERROR] No existe la escena {args.solo_escena}", file=sys.stderr)
        return 1

    if args.simulacro:
        for esc in escenas:
            n = int(esc["id"])
            destino = carpeta / f"sim_escena_{n:02d}.png"
            if not destino.exists():
                generar_simulacro(destino, n)
        print(f"OK  {len(escenas)} imágenes de simulacro en {config.relativa(carpeta)}")
        return 0

    ruta_cache = carpeta / "cache.json"
    cache = config.leer_json(ruta_cache, {}) or {}
    pendientes = []
    for esc in escenas:
        n = int(esc["id"])
        refs = referencias_personaje(esc)
        prompt = prompt_imagen(guion, esc, refs)
        h = config.hash_prompt(prompt, config.MODELO_IMAGEN, *[config.hash_archivo(r) for r in refs])
        ent = cache.get(str(n))
        if ent and ent.get("hash") == h and (carpeta / ent["archivo"]).exists():
            continue
        pendientes.append((n, prompt, refs, h))

    if not pendientes:
        print("Todas las imágenes ya existen (caché): no se llama a la API.")
        return 0
    print(f"Se generarán {len(pendientes)} imágenes con '{config.MODELO_IMAGEN}' "
          f"(1 llamada por imagen). Revisa el precio del modelo en OpenRouter.")
    if not args.confirmar:
        print("Falta confirmación. Repite con --confirmar.")
        return 2

    try:
        verificar_modelo()
    except Exception as e:  # noqa: BLE001
        config.registrar_error(ep, "modelo_imagen_invalido", str(e))
        return 1

    esc_por_id = {int(e["id"]): e for e in escenas}
    ruta_qa = carpeta / "qa_imagenes.json"
    qa = config.leer_json(ruta_qa, {}) or {}
    for n, prompt, refs, h in pendientes:
        ultimo = None
        for intento in range(1, MAX_INTENTOS + 1):
            try:
                datos, ext = generar_real(prompt, refs)
                archivo = f"escena_{n:02d}_{h[:8]}{ext}"
                (carpeta / archivo).write_bytes(datos)
                # Ojo IA: auditar; si falla, ajustar el prompt y regenerar MÁXIMO 1 vez.
                if not args.sin_qa:
                    registro = {"aprobado": None, "regenerada": False, "problemas": []}
                    try:
                        res = auditar_imagen(carpeta / archivo, esc_por_id[n], refs)
                        registro.update(aprobado=res["aprobado"], problemas=res["problemas"])
                        if not res["aprobado"]:
                            print(f"[Ojo IA] escena {n} rechazada: {'; '.join(res['problemas'][:3])}. "
                                  "Regenerando 1 vez con prompt ajustado.")
                            prompt2 = (prompt + "\n\nCORRECCIONES OBLIGATORIAS: "
                                       + (res["ajuste_prompt"] or "; ".join(res["problemas"]))
                                       + ". Sin texto ni letras; tercio superior despejado.")
                            datos, ext = generar_real(prompt2, refs)
                            archivo = f"escena_{n:02d}_{h[:8]}_r{ext}"
                            (carpeta / archivo).write_bytes(datos)
                            registro["regenerada"] = True
                            res2 = auditar_imagen(carpeta / archivo, esc_por_id[n], refs)
                            registro.update(aprobado=res2["aprobado"], problemas_final=res2["problemas"])
                            if not res2["aprobado"]:
                                print(f"[AVISO] escena {n}: sigue con observaciones tras regenerar; "
                                      "revisar a mano (ver qa_imagenes.json).", file=sys.stderr)
                    except Exception as e_qa:  # noqa: BLE001  (el QA no debe perder la imagen pagada)
                        registro["error_qa"] = str(e_qa)
                        print(f"[AVISO] Ojo IA no disponible en escena {n}: {e_qa}", file=sys.stderr)
                    qa[str(n)] = registro
                    config.escribir_json(ruta_qa, qa)
                cache[str(n)] = {"hash": h, "archivo": archivo}
                config.escribir_json(ruta_cache, cache)  # reanudable escena a escena
                print(f"OK  escena {n}: {archivo}")
                break
            except Exception as e:  # noqa: BLE001
                ultimo = e
                print(f"[AVISO] escena {n}, intento {intento}/{MAX_INTENTOS}: {e}", file=sys.stderr)
        else:
            config.registrar_error(ep, "imagen_fallida", str(ultimo), escena=n)
            return 1
    config.actualizar_estado(ep, imagenes={"total": len(guion["escenas"]), "modelo": config.MODELO_IMAGEN})
    return 0


if __name__ == "__main__":
    sys.exit(main())
