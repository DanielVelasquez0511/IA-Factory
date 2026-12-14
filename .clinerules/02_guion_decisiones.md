# 02 · Guion y decisiones A/B

## Alcance
- El LLM escribe SOLO `episodios/ep_XX/guion.json`. Nunca código.
- Antes de escribir, leer `memoria/patrones.md` y `memoria/serie.json`.
- Historias, personajes, nombres y diálogos son ORIGINALES.
- No repetir el estilo visual: los scripts anteponen `memoria/estilo.md`
  a cada prompt de imagen.

## Estructura narrativa
- ~290 palabras en total (≈2 minutos).
- 15 a 20 escenas de 5 a 8 s cada una.
- Gancho en los primeros 3 s.
- Giro y clímax en el último tercio.
- Cierre de 10-15 s con el dilema A/B y una pregunta para comentarios.
- Narración en español, 2.ª o 3.ª persona, frases cortas, ritmo pausado.

## Generación automática
- `python scripts/generar_guion.py --episodio XX --tema "..." --estilo terror|curiosidad
  [--personaje nombre]` usa MODELO_GUION; sin `--confirmar` solo muestra el costo.

## Raíz del JSON
`titulo`, `personajes[]`, `dilema{pregunta, A, B}`, `resumen_para_siguiente`.

## Campos de cada escena
`id`, `duracion_s`, `narracion`, `plano`, `accion`, `expresion`, `camara`,
`movimiento`, `sfx[]`, `ambiente`, `tension` (1-5).

## Movimiento
- Valores: `video_ia`, `local_zoom_in`, `local_zoom_out`, `local_pan`.
- `video_ia` solo en escenas clave y nunca más de MAX_CLIPS_VIDEO_IA.
- El resto usa movimiento local (gratis).

## Después de publicar
- Registrar en `memoria/serie.json`: titulo, resumen, dilema, opción
  ganadora (si hubo votación) y estado actual de los personajes recurrentes.
