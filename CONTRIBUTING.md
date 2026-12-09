# Cómo proponer cambios

¡Gracias por tu interés en Elton! Es un proyecto personal: **el dueño decide
qué entra**. Las propuestas son bienvenidas, pero ninguna se acepta sin su revisión.

## Antes de empezar

1. Abre un **issue** con la plantilla «Propuesta» y explica qué quieres cambiar y por qué.
2. Espera una respuesta antes de dedicar tiempo a un pull request grande.
3. Para fallos de seguridad, sigue `SECURITY.md` (nunca en público).

## Reglas obligatorias

1. **Nada se ejecuta sin pasar por Elton Control.** Toda acción nueva debe
   crearse como solicitud (`control.crear_solicitud`), estar en la lista blanca
   (`control/lista_blanca.py`) y quedar en el registro. Nada de llamadas directas
   a `subprocess`, shell ni `sudo` desde el núcleo o la web.
2. **Los modelos nunca son autoridad.** Un texto generado por un modelo no puede
   aprobar, confirmar ni ampliar permisos.
3. **Sin secretos en los PRs.** Nada de contraseñas, tokens, claves, direcciones
   IP reales, nombres de equipos ni datos personales. Usa valores de ejemplo
   (`192.0.2.x`, `100.64.0.x`, «el dueño»). Nunca subas nada de `datos/`.
4. **Pruebas obligatorias.** Cada cambio llega con sus pruebas en `pruebas/` y
   todas deben pasar:

   ```bash
   python3 -B -m unittest discover -s pruebas -q
   ```

   Las pruebas no pueden usar la red, Ollama real ni la carpeta `datos/`.
5. **Sin dependencias nuevas** sin justificarlo en el issue.

## Estilo

- Código, comentarios, mensajes y commits **en español**.
- Cambios pequeños y enfocados: un tema por pull request.
- Explica en el PR qué se comprobó y qué no.
