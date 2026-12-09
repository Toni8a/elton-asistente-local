# Propuesta: sesiones en Elton (cierra el hallazgo H)

Estado: **implementado** (2026-12-08, rama `sesiones`). Propuesta aprobada por el dueño.

## Qué cambió [C]

- `nucleo/sesion.py`: clase `Sesion` con `id` aleatorio (`secrets.token_hex(16)`),
  `historial`, `modo_en_historial`, `modo_preferido`, `recuerdo_pendiente`,
  `metricas_ultima_respuesta`, `metricas_ultima_memoria` y `motor`. En
  `nucleo/elton.py` y `nucleo/motores.py` ya no queda estado de conversación global.
- `nucleo/elton.py`: `conversar(mensaje, sesion, al_fragmento=None)`,
  `procesar_comando(mensaje, sesion)`, `procesar_comando_memoria(mensaje, sesion)`,
  `resolver_modo(mensaje, sesion)` y `obtener_contexto_memoria(consulta, sesion)`.
  `main()` crea una sola `Sesion` al arrancar: para el dueño todo sigue igual.
- `nucleo/motores.py`: `nueva_conversacion(sesion)`, `elegir(sesion)`,
  `chat(datos, sesion)`, `chat_en_vivo(datos, sesion, al_fragmento, al_relevo=None)`
  y `estado_motores(sesion=None)`. El motor «pegado» vive en `sesion.motor`; la
  configuración y la caché de salud siguen siendo comunes (con su bloqueo). Si
  se recarga la configuración, cada sesión vuelve a elegir motor en su próxima
  petición.
- `control/__init__.py`: `procesar(solicitud, sesion=None)` y
  `confirmar(id, respuesta, sesion=None)`. Una confirmación solo vale desde la
  sesión que creó la solicitud; un intento desde otra se deniega, queda en el
  registro y no consume la solicitud. El registro anota `sesion` (solo el id).
  Un id de sesión con formato no válido se deniega. Sin sesión (Aiden) todo
  funciona como antes.
- Tests: `PruebasSesiones` en `test_elton.py` y `test_motores.py`, y tres
  pruebas nuevas en `test_control.py`.

## Pendiente [P]

- `/olvidar` vacía solo el historial de la sesión que lo pide. Si otra sesión
  abierta tenía ese recuerdo en su historial, lo conserva hasta su `/limpiar`
  o su recorte. Con una sola terminal no ocurre; conviene decidirlo antes de
  la app web (etapa 5).

## Problema [C]

Elton guarda el estado de la conversación en variables globales del módulo
`nucleo/elton.py`. Con una sola terminal no pasa nada, pero en cuanto haya dos
entradas a la vez (terminal + app web, o MacBook + S23) se mezclarían:

| Estado global | Dónde | Qué se mezclaría |
|---|---|---|
| `historial` | `nucleo/elton.py` | Una pantalla vería la conversación de la otra |
| `_modo_en_historial`, `modo_preferido` | `nucleo/elton.py` | `/modo profundo` en una cambiaría la otra |
| `_recuerdo_pendiente` | `nucleo/elton.py` | Un «sí» en el S23 confirmaría un recuerdo propuesto en la MacBook |
| `metricas_ultima_respuesta`, `metricas_ultima_memoria` | `nucleo/elton.py` | Métricas de la respuesta equivocada |
| `_motor_conversacion` | `nucleo/motores.py` | Una conversación «arrastraría» el motor de la otra |

El caso del recuerdo pendiente es el grave: es una confirmación de escritura.

## Propuesta [P]

1. Una clase `Sesion` con todo ese estado (historial, modos, recuerdo pendiente,
   métricas, motor elegido) y un identificador aleatorio.
2. `conversar(mensaje, sesion, al_fragmento=None)` y `procesar_comando(mensaje, sesion)`
   reciben la sesión; nada de estado global.
3. La terminal crea una sesión al arrancar: para el dueño todo sigue igual.
4. `motores.elegir(sesion)`: el motor «pegado» vive en la sesión.
5. Las confirmaciones de Control ya van por id de solicitud (de un solo uso y
   con caducidad); además, la sesión solo puede confirmar las solicitudes que
   ella misma creó.
6. El registro de Control anota el id de la sesión (no su contenido).

## Pruebas que la cerrarían

- Dos sesiones conversando a la vez no ven el historial de la otra.
- Un «sí» en la sesión B no confirma el recuerdo pendiente de la sesión A.
- `/modo` y `/limpiar` en una sesión no afectan a la otra.
- Cada sesión mantiene su propio motor.
- Todos los tests actuales siguen pasando con una sesión por defecto.

## Cuándo

Obligatorio antes de la app web (etapa 5) y de la app en el S23 (etapa 7).
Tamaño estimado: una sesión de trabajo, sobre todo para adaptar los tests.
