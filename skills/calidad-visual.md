# Skill: Calidad visual de IA-Factory

## Checklist de aprobación (todos deben cumplirse)

### Guion
- [ ] Escenas con `tension >= 4` usan `"movimiento": "video_ia"`
- [ ] Movimiento local no supera el 30 % del total de escenas
- [ ] Ningún campo visual contiene términos prohibidos (ver lista abajo)
- [ ] `aparece_protagonista: true` solo en escenas donde el personaje se ve realmente
- [ ] La última escena termina con pregunta al público (estilos terror/curiosidad)

### Imágenes
- [ ] Si el personaje tiene `assets/personajes/<nombre>.png`, se pasó como referencia
- [ ] Ningún prompt contiene términos de filtros artificiales (ver lista)
- [ ] El entorno es coherente con la escena anterior cuando hay continuidad de espacio
- [ ] El personaje mantiene la misma descripción física en todas sus escenas

### Clips de video
- [ ] Los clips `video_ia` corresponden a escenas de alta tensión (>= 4)
- [ ] Los clips locales tienen movimiento coherente con la acción descrita en la escena
- [ ] No hay clips con imagen completamente estática más de 1 s

### Audio y subtítulos
- [ ] `voz.mp3` cubre todas las escenas con `narracion` no vacía
- [ ] Subtítulos sincronizados con tolerancia <= 0.5 s
- [ ] Sin silencios inesperados > 2 s entre escenas narradas

---

## Términos prohibidos en prompts de imagen

Ningún prompt puede contener (insensible a mayúsculas):

```
particles           bokeh overlay       lens flare
dust overlay        sparkle effect      light leak
film grain overlay  glitter             confetti
smoke overlay       fog overlay         haze overlay
```

Estos términos simulan movimiento con imagen estática (efecto slideshow).

---

## Reglas de continuidad visual

### Personajes
- El nombre del personaje debe aparecer en el campo `accion` cuando `aparece_protagonista: true`.
- La descripción en `personajes[0].descripcion` debe ser idéntica en todas las escenas.
- Nunca usar "a person", "someone", "a figure" cuando el personaje tiene nombre.

### Entorno
- Si las escenas 3-5 están en el mismo lugar, el prompt de la 4 y la 5 deben
  referenciar ese mismo lugar por nombre, no describirlo de nuevo desde cero.
- Cambios de entorno deben ser explícitos en `ambiente` (ej. "ahora en el exterior").

---

## Criterios de aprobación del QA multimodal

El modelo QA (`MODELO_QA = google/gemini-2.5-flash`) evalúa:

| Criterio | Peso | Umbral mínimo |
|---|---|---|
| Coherencia de personaje | Alto | personaje reconocible en todas sus escenas |
| Calidad de imagen (nitidez, composición) | Medio | sin artefactos graves |
| Correspondencia imagen-narración | Alto | la imagen ilustra lo que dice la narración |
| Continuidad de entorno | Medio | mismo lugar = mismo fondo reconocible |
| Ausencia de contenido prohibido | Crítico | 0 infracciones |

Si el criterio crítico falla, el QA bloquea independientemente del resto.
