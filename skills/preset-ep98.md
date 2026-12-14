# Skill: Preset ep_98 — entorno de prueba de calidad

## Estado actual de ep_98

```
guion.json      ✅ existe (simulacro, estilo 8bit_sin_voz, 18 escenas)
imagenes/       ⚠️  solo imágenes simuladas (sim_escena_*.png) — regenerar
voz.mp3         ✅ existe (modo sin_voz: 72 s de silencio estructurado)
voz_tiempos.json✅ existe
subtitulos.ass  ✅ existe
clips/          ✅ 8 clips existentes (seg_01 a seg_08)
final.mp4       ❌ no existe — producción falló (FFmpeg error 3221225786)
reporte_qa.json ❌ no existe
```

**El episodio necesita**: imágenes reales, QA y re-producción.

---

## Preset de calidad para regenerar ep_98

### Opción A — Regenerar con tema nuevo (calidad máxima, estilo curiosidad)

```bash
# Paso 1: Nuevo guion con calidad máxima
python scripts/generar_guion.py \
  --episodio 98 \
  --tema "cómo cicatriza una quemadura solar en la piel" \
  --estilo curiosidad \
  --forzar

# (Revisar costo estimado antes de --confirmar)
python scripts/generar_guion.py \
  --episodio 98 \
  --tema "cómo cicatriza una quemadura solar en la piel" \
  --estilo curiosidad \
  --forzar --confirmar

# Paso 2: Imágenes con calidad real
python scripts/generar_imagenes.py --episodio 98 --confirmar

# Paso 3: Voz (si el estilo tiene narracion)
python scripts/generar_voz.py --episodio 98 --confirmar

# Paso 4: Clips de video
python scripts/generar_clips.py --episodio 98

# Paso 5: QA bloqueante (leer reporte antes de producir)
python scripts/qa_ia.py --episodio 98

# Paso 6: Produccion final
python scripts/producir.py --episodio 98
```

### Opción B — Reutilizar guion actual (8bit_sin_voz) y solo regenerar imágenes

```bash
# Solo regenerar imágenes con modelo real (el guion ya existe)
python scripts/generar_imagenes.py --episodio 98 --confirmar

# QA + producción
python scripts/qa_ia.py --episodio 98
python scripts/producir.py --episodio 98
```

---

## Configuración de calidad recomendada en .env para ep_98

```env
# Guion de alta calidad (más caro pero mejor estructura)
MODELO_GUION=google/gemini-2.5-flash

# Imagen: modelo que soporte reference image (para consistencia de personaje)
MODELO_IMAGEN=<tu modelo de imagen preferido>

# Clips: máximo posible para evitar slideshow
MAX_CLIPS_VIDEO_IA=10

# QA multimodal
MODELO_QA=google/gemini-2.5-flash
```

---

## Reglas de protección activas durante pruebas

- Nunca usar `--episodio 00` ni `--episodio 01` en ningún comando.
- Si el agente `director` se usa para ep_98, invocará a `guardian-episodios`
  automáticamente antes de cada paso de escritura.
- Al terminar ep_98, invocar `medidor` para ver métricas de calidad antes
  de usar ep_98 como referencia para episodios de producción.

---

## Qué verificar al terminar ep_98

Usar el agente `medidor` y confirmar:
- [ ] % movimiento local < 30 %
- [ ] Escenas tension >= 4 todas con `video_ia`
- [ ] QA aprobado (`reporte_qa.json` con `"aprobado": true`)
- [ ] `final.mp4` generado sin errores de FFmpeg
- [ ] Duración coherente con suma de `duracion_s` del guion (tolerancia ±3 s)
