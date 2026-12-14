"""Cliente ÚNICO para la API de video (OpenRouter).

Es el único archivo que habla con la API de video (regla 04). Si cambias
de proveedor, solo se toca este módulo.

Funciones públicas:
    listar_modelos()                 -> lista de modelos de video
    validar_modelo(...)              -> lanza ErrorVideoApi si no es compatible
    enviar_job(...)                  -> {"id", "polling_url", ...}
    consultar_estado(polling_url)    -> dict con "status", etc.
    esperar_job(...)                 -> sondea hasta un estado final
    descargar(job_id, destino)       -> guarda el mp4 en disco

SUPUESTO a confirmar en la primera prueba real: el formato exacto de
`frame_images` y los campos del sondeo (`status`, `polling_url`, `error`)
siguen la documentación de OpenRouter; si cambian, se ajusta aquí.
"""
from __future__ import annotations

import base64
import mimetypes
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import config

ESTADOS_FINALES = {"completed", "failed", "cancelled", "expired"}
TIMEOUT = 60


class ErrorVideoApi(Exception):
    """Error de la API de video con un código estable para `estado.json`."""

    def __init__(self, codigo: str, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


# ---------------------------------------------------------------- utilidades
def _url(ruta: str) -> str:
    return f"{config.OPENROUTER_API_ORIGIN}{ruta}"


def _headers() -> dict:
    if not config.OPENROUTER_API_KEY:
        raise ErrorVideoApi("falta_api_key", "Falta OPENROUTER_API_KEY en .env")
    return {"Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
            "Content-Type": "application/json"}


def _mismo_origen(url: str) -> bool:
    """True si la URL usa exactamente el origen configurado (esquema + host)."""
    a, b = urlparse(url), urlparse(config.OPENROUTER_API_ORIGIN)
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


def imagen_a_data_url(ruta: Path) -> str:
    """Convierte una imagen local en data URL base64."""
    ruta = Path(ruta)
    mime = mimetypes.guess_type(ruta.name)[0] or "image/png"
    b64 = base64.b64encode(ruta.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


# ---------------------------------------------------------------- modelos
def listar_modelos() -> list[dict]:
    """GET /api/v1/videos/models (lista pública de modelos de video)."""
    try:
        r = requests.get(_url("/api/v1/videos/models"), timeout=TIMEOUT)
        r.raise_for_status()
    except requests.RequestException as e:
        raise ErrorVideoApi("modelos_no_disponibles", f"No se pudo consultar modelos: {e}") from e
    return r.json().get("data", [])


def obtener_modelo(modelo: str) -> dict:
    """Descriptor del modelo en /api/v1/videos/models o ErrorVideoApi."""
    if not modelo:
        raise ErrorVideoApi("falta_modelo_video", "MODELO_VIDEO está vacío en .env")
    info = next((m for m in listar_modelos() if m.get("id") == modelo), None)
    if info is None:
        raise ErrorVideoApi("modelo_no_encontrado",
                            f"El modelo '{modelo}' no aparece en /api/v1/videos/models")
    return info


def validar_modelo(modelo: str, duracion_s: int, resolucion: str,
                   aspecto: str = "9:16", requiere_first_frame: bool = True,
                   info: dict | None = None) -> dict:
    """Valida modelo, duración, resolución, aspecto y soporte de first_frame.

    Devuelve el descriptor del modelo o lanza ErrorVideoApi. No reintenta.
    """
    info = info or obtener_modelo(modelo)

    if requiere_first_frame and "first_frame" not in (info.get("supported_frame_images") or []):
        raise ErrorVideoApi(
            "modelo_no_soporta_first_frame",
            f"El modelo '{modelo}' no soporta first_frame (soporta: "
            f"{info.get('supported_frame_images') or 'ninguno'}). Elige otro MODELO_VIDEO.")

    comprobaciones = (
        ("duracion_no_soportada", "supported_durations", duracion_s, "duración"),
        ("resolucion_no_soportada", "supported_resolutions", resolucion, "resolución"),
        ("aspecto_no_soportado", "supported_aspect_ratios", aspecto, "relación de aspecto"),
    )
    for codigo, campo, valor, nombre in comprobaciones:
        validos = info.get(campo) or []
        if valor not in validos:
            raise ErrorVideoApi(codigo, f"El modelo '{modelo}' no admite {nombre} "
                                        f"'{valor}'. Valores válidos: {validos}")
    return info


def elegir_duracion(info: dict, deseada_s: float) -> int:
    """Menor duración soportada que cubra `deseada_s` (o la mayor disponible)."""
    ds = sorted(info.get("supported_durations") or [])
    if not ds:
        raise ErrorVideoApi("duracion_no_soportada", "El modelo no declara duraciones")
    return next((d for d in ds if d >= deseada_s), ds[-1])


# ---------------------------------------------------------------- jobs
def enviar_job(modelo: str, prompt: str, imagen_inicial: Path, duracion_s: int,
               resolucion: str, aspecto: str = "9:16") -> dict:
    """POST /api/v1/videos con la imagen como first_frame (data URL base64)."""
    cuerpo = {
        "model": modelo,
        "prompt": prompt,
        "duration": duracion_s,
        "resolution": resolucion,
        "aspect_ratio": aspecto,
        "frame_images": [{
            "type": "image_url",
            "image_url": {"url": imagen_a_data_url(imagen_inicial)},
            "frame_type": "first_frame",
        }],
    }
    try:
        r = requests.post(_url("/api/v1/videos"), headers=_headers(), json=cuerpo, timeout=120)
    except requests.RequestException as e:
        raise ErrorVideoApi("error_red", f"Fallo de red al enviar el job: {e}") from e
    if r.status_code not in (200, 201, 202):
        raise ErrorVideoApi(f"http_{r.status_code}", f"Envío rechazado: {r.text[:400]}")
    datos = r.json()
    if not datos.get("id"):
        raise ErrorVideoApi("respuesta_invalida", f"Sin 'id' en la respuesta: {str(datos)[:300]}")
    return datos


def url_sondeo(job: dict) -> str:
    """URL de sondeo del job: `polling_url` si viene; si no, la ruta estándar."""
    return job.get("polling_url") or _url(f"/api/v1/videos/{job['id']}")


def consultar_estado(polling_url: str) -> dict:
    """GET del estado. Solo envía el token si la URL usa el origen configurado."""
    if not _mismo_origen(polling_url):
        raise ErrorVideoApi(
            "polling_origen_distinto",
            f"La URL de sondeo no usa el origen configurado ({config.OPENROUTER_API_ORIGIN}); "
            "no se envía el token.")
    try:
        r = requests.get(polling_url, headers=_headers(), timeout=TIMEOUT)
        r.raise_for_status()
    except requests.RequestException as e:
        raise ErrorVideoApi("error_red", f"Fallo al consultar el estado: {e}") from e
    return r.json()


def esperar_job(polling_url: str, cada_s: float = 15, max_espera_s: float = 900) -> dict:
    """Sondea hasta completed/failed/cancelled/expired. Con tope de espera."""
    limite = time.monotonic() + max_espera_s
    while True:
        estado = consultar_estado(polling_url)
        if estado.get("status") in ESTADOS_FINALES:
            return estado
        if time.monotonic() > limite:
            raise ErrorVideoApi("tiempo_agotado", f"El job no terminó en {max_espera_s:.0f}s")
        time.sleep(cada_s)


def descargar(job_id: str, destino: Path) -> Path:
    """Descarga el mp4 desde /api/v1/videos/{jobId}/content a `destino`.

    Llamar de inmediato al llegar a `completed`: OpenRouter borra su copia
    en `expires_at`.
    """
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_suffix(destino.suffix + ".part")
    url = _url(f"/api/v1/videos/{job_id}/content")
    try:
        with requests.get(url, headers=_headers(), stream=True, timeout=TIMEOUT) as r:
            if r.status_code != 200:
                raise ErrorVideoApi(f"http_{r.status_code}", f"Descarga rechazada: {r.text[:300]}")
            with parcial.open("wb") as f:
                for trozo in r.iter_content(chunk_size=1 << 20):
                    f.write(trozo)
    except requests.RequestException as e:
        raise ErrorVideoApi("error_red", f"Fallo de red al descargar: {e}") from e
    parcial.replace(destino)
    return destino
