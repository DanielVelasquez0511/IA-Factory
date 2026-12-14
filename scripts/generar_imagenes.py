"""Genera UNA imagen por escena.

Uso:
    python scripts/generar_imagenes.py --episodio 00 --simulacro
    python scripts/generar_imagenes.py --episodio 01              (solo muestra el plan)
    python scripts/generar_imagenes.py --episodio 01 --confirmar  (gasta API)

- Antepone `memoria/estilo.md` a cada prompt.
- Usa como referencia las imágenes de `assets/personajes/` cuyo nombre de
  archivo coincide con un personaje mencionado en la escena.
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

EXT_REF = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MIME_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
MAX_INTENTOS = 2


def _slug(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def referencias_personaje(esc: dict) -> list[Path]:
    """Imágenes de assets/personajes/ cuyo nombre aparece en la escena (máx. 2)."""
    texto = "_" + _slug(" ".join(str(esc.get(k, "")) for k in
                               ("accion", "narracion", "expresion", "plano"))) + "_"
    refs = [f for f in sorted(config.DIR_PERSONAJES.glob("*"))
            if f.suffix.lower() in EXT_REF and f"_{_slug(f.stem)}_" in texto]
    return refs[:2]


def prompt_imagen(guion: dict, esc: dict) -> str:
    estilo = config.ARCHIVO_ESTILO.read_text(encoding="utf-8").strip()
    pers = "; ".join(f"{p['nombre']}: {p.get('descripcion', '')}"
                     for p in guion.get("personajes", []))
    return (f"{estilo}\n\nEscena: {esc['accion']}.\nPlano: {esc['plano']}. "
            f"Cámara: {esc['camara']}.\nExpresión: {esc['expresion']}.\n"
            f"Ambiente: {esc['ambiente']}.\nPersonajes: {pers}.\n"
            "Formato vertical 9:16. Mantén el aspecto del personaje de las imágenes de referencia.")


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
        prompt = prompt_imagen(guion, esc)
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

    for n, prompt, refs, h in pendientes:
        ultimo = None
        for intento in range(1, MAX_INTENTOS + 1):
            try:
                datos, ext = generar_real(prompt, refs)
                archivo = f"escena_{n:02d}_{h[:8]}{ext}"
                (carpeta / archivo).write_bytes(datos)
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
