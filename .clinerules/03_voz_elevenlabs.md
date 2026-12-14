# 03 · Voz con ElevenLabs

## Configuración
- Modelo: leer de `ELEVENLABS_MODEL` (por defecto `eleven_flash_v2_5`).
- Voz: `ELEVENLABS_VOICE_ID`. Clave: `ELEVENLABS_API_KEY`. Todo desde `.env`.
- Endpoint: `POST /v1/text-to-speech/{voice_id}/with-timestamps`.

## Salidas por episodio
- `episodios/ep_XX/voz.mp3`
- `episodios/ep_XX/voz_tiempos.json` con los tiempos por palabra.
- `episodios/ep_XX/subtitulos.ass` generado a partir de esos tiempos.

## Reglas
- La narración sale de `guion.json` (campo `narracion` de cada escena).
- Si `voz.mp3` y `voz_tiempos.json` ya existen, no volver a llamar a la API.
- Antes de llamar a la API, mostrar caracteres a enviar y costo estimado,
  y esperar confirmación (regla 01).
- Si la voz suena plana, probar A/B con un guion corto de unas pocas
  frases ANTES de cambiar de modelo.
- `--simulacro` no llama a ElevenLabs: genera un tono suave con FFmpeg
  y reparte las palabras dentro de la `duracion_s` de cada escena.

## Subtítulos (.ass)
- PlayResX=1080, PlayResY=1920, Alignment=8, MarginV≈340.
- Grupos de 3-4 palabras; palabra activa en negrita con color de acento.
- Recordar que ASS usa el orden de color BGR.
