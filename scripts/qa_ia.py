"""Cliente de control de calidad multimodal (OpenRouter + MODELO_QA, Gemini 2.5 Flash).

Lo usan generar_voz (Oído IA), generar_imagenes (Ojo IA) y auditor_estudio.
Siempre pide un JSON; si la API falla devuelve un error claro (el llamador decide
si el QA es bloqueante). Las claves salen de .env.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import requests

import config

MIME_IMG = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def parte_texto(texto: str) -> dict:
    return {"type": "text", "text": texto}


def parte_imagen(ruta: Path) -> dict:
    ruta = Path(ruta)
    b64 = base64.b64encode(ruta.read_bytes()).decode("ascii")
    mime = MIME_IMG.get(ruta.suffix.lower(), "image/png")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def parte_audio(ruta: Path) -> dict:
    ruta = Path(ruta)
    fmt = ruta.suffix.lower().lstrip(".") or "mp3"
    return {"type": "input_audio",
            "input_audio": {"data": base64.b64encode(ruta.read_bytes()).decode("ascii"),
                            "format": fmt}}


def extraer_json(texto: str) -> dict:
    t = re.sub(r"^```(?:json)?|```$", "", (texto or "").strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise
        return json.loads(t[a:b + 1])


def consultar(instruccion: str, partes: list[dict], modelo: str | None = None) -> dict:
    """Envía instrucción + partes (imágenes/audio) y devuelve el JSON de la respuesta."""
    if not config.OPENROUTER_API_KEY:
        raise RuntimeError("Falta OPENROUTER_API_KEY en .env")
    cuerpo = {"model": modelo or config.MODELO_QA, "temperature": 0.1, "max_tokens": 2000,
              "response_format": {"type": "json_object"},
              "messages": [
                  {"role": "system", "content": "Eres un supervisor de calidad de producción de "
                   "video. Respondes SOLO con un objeto JSON válido, sin texto extra."},
                  {"role": "user", "content": [parte_texto(instruccion), *partes]}]}
    url = f"{config.OPENROUTER_API_ORIGIN}/api/v1/chat/completions"
    cab = {"Authorization": f"Bearer {config.OPENROUTER_API_KEY}", "Content-Type": "application/json"}
    r = requests.post(url, headers=cab, json=cuerpo, timeout=300)
    if r.status_code == 400 and "response_format" in r.text:
        cuerpo.pop("response_format")
        r = requests.post(url, headers=cab, json=cuerpo, timeout=300)
    if r.status_code != 200:
        raise RuntimeError(f"OpenRouter (QA) respondió {r.status_code}: {r.text[:300]}")
    contenido = r.json()["choices"][0]["message"].get("content") or ""
    return extraer_json(contenido)
