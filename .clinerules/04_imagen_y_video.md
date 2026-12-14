# 04 · Imagen y video

## Flujo
- Imagen → video. Una imagen por escena, con la referencia de
  `assets/personajes/` para mantener la consistencia del personaje.
- `scripts/video_api.py` es el ÚNICO archivo que habla con la API de video.
- Cachear por hash del prompt. Nunca regenerar lo que ya existe.

## Imagen
- Verificar en `/api/v1/models` que MODELO_IMAGEN tenga "image" en
  `output_modalities` antes de generar.

## Escenas "video_ia" (OpenRouter)
- POST `{OPENROUTER_API_ORIGIN}/api/v1/videos` con `frame_images`
  (frame_type `first_frame`). Imagen local = data URL base64.
- Antes de enviar, consultar `/api/v1/videos/models` y validar modelo,
  duración, resolución, relación de aspecto y soporte de first_frame.
- Si no soporta first_frame: escribir en `estado.json` el error
  `modelo_no_soporta_first_frame` con mensaje claro y DETENERSE.
  Nunca entrar en bucle.
- Sondear `GET /api/v1/videos/{jobId}` hasta `completed`, `failed`,
  `cancelled` o `expired`.
- Antes de enviar el token, verificar que la URL de polling use el
  origen configurado en OPENROUTER_API_ORIGIN.
- Al llegar a `completed`, descargar de `/api/v1/videos/{jobId}/content`
  a `clips/` de inmediato: OpenRouter borra su copia en `expires_at`.

## Límites
- Máximo MAX_CLIPS_VIDEO_IA clips de video IA por episodio.
- Máximo 2 reintentos por escena; luego registrar el error en `estado.json`.
- Mostrar costo estimado y esperar confirmación antes de gastar (regla 01).
