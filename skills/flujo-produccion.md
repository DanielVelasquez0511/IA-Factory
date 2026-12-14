# Skill: Flujo de producción de IA-Factory

## Pipeline completa (orden obligatorio)

```
1. generar_guion.py      → episodios/ep_XX/guion.json
2. generar_imagenes.py   → episodios/ep_XX/imagenes/*.png + imagenes/cache.json
3. generar_voz.py        → episodios/ep_XX/voz.mp3 + voz_tiempos.json + subtitulos.ass
4. generar_clips.py      → episodios/ep_XX/clips/*.mp4 + clips/lista.txt
5. [QA bloqueante]       → episodios/ep_XX/reporte_qa.json  (antes de producir)
6. producir.py           → episodios/ep_XX/final.mp4
```

## Comandos de referencia

```bash
# Guion (muestra costo, luego confirmar con --confirmar)
python scripts/generar_guion.py --episodio 98 --tema "tema aqui" --estilo curiosidad

# Imagenes
python scripts/generar_imagenes.py --episodio 98 --confirmar

# Voz
python scripts/generar_voz.py --episodio 98 --confirmar

# Clips (usa MAX_CLIPS_VIDEO_IA del .env)
python scripts/generar_clips.py --episodio 98

# QA (leer reporte antes de producir)
python scripts/qa_ia.py --episodio 98

# Produccion final (solo si QA aprobó)
python scripts/producir.py --episodio 98
```

## Estado del episodio

Cada script actualiza `episodios/ep_XX/estado.json`. Leer antes de cada paso:

```json
{
  "guion":     { "modelo": "...", "estilo": "...", "tema": "..." },
  "imagenes":  { "total": 13, "cache_hits": 2, "generadas": 11 },
  "voz":       { "duracion_total": 91.5, "oido_ia": { "aprobado": true } },
  "clips":     { "video_ia": 10, "locales": 3 },
  "produccion":{ "archivo": "episodios/ep_01/final.mp4", "duracion": 91.5 },
  "error":     null
}
```

Si `"error"` no es null, ese paso falló. Leer `"mensaje"` antes de reintentar.

## Regla de no-repetición

Si el campo del paso existe y no hay `"error"`, **no volver a llamar al script**.
La caché de imágenes (`imagenes/cache.json`) también evita regenerar imágenes
cuyo prompt no cambió.

## Simulacro vs producción real

- `--simulacro`: no llama a ninguna API; genera datos falsos para probar la pipeline.
- `--confirmar`: gasta API real. Siempre mostrar el costo estimado antes de confirmar.
- En producción real, nunca usar `--simulacro`.
