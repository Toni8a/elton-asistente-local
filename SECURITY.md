# Seguridad

Elton maneja datos personales del dueño y puede consultar el estado de sus equipos,
así que los fallos de seguridad se tratan **en privado**.

## Cómo reportar un fallo

- **No abras un issue público** ni un pull request que describa el fallo.
- Usa el botón **«Report a vulnerability»** de la pestaña **Security** de este
  repositorio (aviso privado de GitHub).
- Incluye: qué parte afecta (por ejemplo `control/`, `web/servidor.py`), cómo
  reproducirlo paso a paso y qué impacto crees que tiene.
- **No incluyas datos reales** (contraseñas, tokens, direcciones IP propias,
  contenido de memoria). Usa valores de ejemplo.

## Qué esperar

- Es un proyecto personal: la respuesta puede tardar unos días.
- Se confirmará la recepción, se evaluará y, si procede, se corregirá antes de
  hablarlo en público.

## Qué nos interesa especialmente

- Cualquier forma de que una acción se ejecute **sin pasar por Elton Control**
  o sin la confirmación del dueño.
- Que un texto del modelo o de una página consiga aprobar una acción.
- Fugas de secretos al registro, a la memoria o a la app web.
- Formas de acceder a la app web desde fuera de `127.0.0.1`.
