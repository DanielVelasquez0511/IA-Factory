# IA-Factory — Reglas del proyecto para Claude Code

## Filosofía de producción

**Calidad visual y movimiento fluido primero. El ahorro de API va segundo.**
Nunca sacrifiques un clip de video real por un zoom barato. Si hay duda entre gastar
un crédito más o entregar un slideshow, gasta el crédito.

---

## Reglas de movimiento (NO negociables)

### Prohibiciones absolutas
- **Efecto slideshow**: ningún episodio puede tener más del 30 % de sus escenas con
  movimiento local (`local_zoom_in`, `local_zoom_out`, `local_pan`). Si el guion
  asigna más, se rechaza antes de gastar en imágenes o voz.
- **Filtros artificiales de partículas**: ningún prompt de imagen puede contener los
  términos `particles`, `bokeh overlay`, `lens flare`, `dust overlay`, `sparkle effect`,
  `light leak`, `film grain overlay` ni similares. Estos simulan movimiento con imagen
  estática y están prohibidos.
- **Movimiento local en escenas de alta tensión**: escenas con `tension >= 4` deben
  usar `video_ia`. El script `generar_guion.py` ya lo hace con `TENSION_MIN_VIDEO_IA=4`;
  ningún paso posterior puede degradar ese valor.

### Movimiento local permitido
Solo en escenas con `tension <= 3` y únicamente cuando ya se agotó `MAX_CLIPS_VIDEO_IA`.
En ese caso el movimiento debe ser fluido y coherente con la acción de la escena:
- `local_zoom_in` → acercamiento a un detalle relevante en la escena
- `local_zoom_out` → revelación de un entorno o consecuencia
- `local_pan` → seguimiento de movimiento horizontal real (personaje que camina, etc.)

---

## Reglas de continuidad visual

Cada prompt de imagen enviado a `generar_imagenes.py` DEBE:
1. Mantener el mismo personaje con la misma descripción física que en `personajes[0]`.
2. Si existe `assets/personajes/<nombre>.png`, pasarla siempre como referencia; nunca omitirla.
3. Referenciar el entorno establecido en la escena anterior cuando hay continuidad de espacio.
4. No usar términos genéricos como "a person" o "someone" cuando el personaje tiene nombre.

---

## Reglas de QA (bloqueante)

- `qa_ia.py` debe correr y producir `reporte_qa.json` **antes** de llamar a `producir.py`.
- Si el reporte contiene `"aprobado": false` en cualquier sección, la pipeline se detiene.
- El agente `qa-estricto` revisa adicionalmente: coherencia de personaje entre escenas,
  términos prohibidos en prompts, y sincronía de subtítulos (tolerancia: ±0.5 s).
- Nunca omitir QA por velocidad ni por modo `--simulacro` en producción real.

---

## Sandbox de pruebas

**`ep_98` es el episodio de prueba.** Toda iteración, cambio de modelo, nuevo preset
o experimento se corre primero sobre `ep_98`.

**`ep_00` y `ep_01` son de solo lectura.** Ningún script, agente ni comando puede
escribir, regenerar ni borrar archivos en `episodios/ep_00/` o `episodios/ep_01/`.
Antes de cualquier operación de escritura, verificar el número de episodio.

---

## Uso de subagentes

| Agente | Cuándo invocarlo |
|---|---|
| `director` | Producir un episodio completo de principio a fin |
| `qa-estricto` | Auditar un episodio terminado antes de publicar |
| `guardian-episodios` | Verificar que una operación no afecta ep_00 ni ep_01 |
| `medidor` | Ver costos, tiempos y puntuaciones de calidad de cualquier episodio |

## Skills disponibles

| Skill | Qué contiene |
|---|---|
| `skills/flujo-produccion.md` | Orden exacto de scripts y archivos que produce cada uno |
| `skills/calidad-visual.md` | Checklist de calidad, términos prohibidos, criterios de aprobación |
| `skills/preset-ep98.md` | Preset listo para correr sobre ep_98 con configuración de calidad |
