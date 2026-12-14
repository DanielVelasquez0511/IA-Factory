# 01 · Orquestador y ahorro

## Reparto de modelos
- **Plan (modelo fuerte):** escribe los guiones maestros y destraba bloqueos.
- **Act (modelo económico):** escribe código y ejecuta comandos.

## Ahorro de tokens
- Máximo 2 intentos fallidos por problema. Después, detenerse y pedir revisión.
- Prohibido leer binarios (mp4, mp3, png, jpg), salvo el mosaico de
  `memoria/frames/` cuando se analiza una referencia (regla 05).
- No volcar logs largos al chat: filtrar la salida (últimas líneas o errores).
- Leer solo los archivos necesarios; no releer lo que ya se conoce.
- Reutilizar la caché por hash antes de volver a generar nada.

## Ahorro de API
- Antes de gastar API (voz, imagen, video), mostrar el costo estimado
  y ESPERAR confirmación explícita del usuario.
- Durante la construcción y las pruebas usar siempre `--simulacro`.
- Nunca regenerar lo que ya existe en disco.

## Flujo por fases
- Al terminar una fase: listar archivos creados, decir qué se verificó
  y esperar el "sigue" del usuario.
- Si una fase falla dos veces, detenerse y explicar el error.

## Convenciones
- Código, comentarios y documentación en español.
- Python 3.11+, `pathlib`, rutas relativas, compatible con Windows.
- Ninguna clave en el código: todo sale de `.env`.
- Ningún video lleva marca de agua.
