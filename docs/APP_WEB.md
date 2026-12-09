# App web de Elton (v1)

Estado: **construida 2026-12-08 en la rama `app-web`, sin fusionar.** Es la
etapa 5 de la hoja de ruta (P3): «App web en la MacBook (solo local)».

Etiquetas: **[C]** Comprobado · **[I]** Inferencia · **[P]** Propuesta ·
**[D]** Decisión pendiente del dueño.

---

## 1. Qué es

Una página web que hace lo mismo que la terminal de Elton, pero con botones:

- Escribes a Elton y la respuesta aparece mientras la escribe.
- Cuando dices «Recuerda que…», salen dos botones: **Guardar** y **No guardar**.
- Arriba ves los motores (Tableta, S23, MacBook), su velocidad y cuál está en uso.
- En el **Menú**: Recordatorios, Notas, Listas, Conversación nueva,
  Conversaciones, Conversaciones anteriores, Modo rápido, Modo profundo,
  Modo automático, Comandos, Ayuda y Cerrar sesión.
- **Hasta 3 conversaciones abiertas** a la vez, como botones bajo la barra de
  arriba; las cerradas quedan guardadas (apartado 7 bis).
- **Comandos** abre la guía de comandos de terminal (`docs/COMANDOS.md`):
  abrir la tableta, el túnel, reiniciar Ollama… con un botón **Copiar** en
  cada comando. También se puede preguntar «¿Cómo abro la terminal de la
  tableta?» o escribir `/comandos tableta`: Elton contesta con la guía tal
  cual, sin pasar por el modelo.
- Se puede «instalar» en el teléfono como una app (PWA): tiene su ícono y se
  abre a pantalla completa, sin la barra del navegador.

Elton, Elton Control, la memoria y el registro siguen **solo en la MacBook**.
La página no tiene ningún poder propio: cada mensaje pasa por Elton y por
Elton Control igual que si lo hubieras tecleado en la terminal.

Archivos:

| Archivo | Para qué |
|---|---|
| `web/servidor.py` | El servidor (solo biblioteca estándar de Python) |
| `web/clave.py` | Crear o cambiar la contraseña |
| `web/almacen.py` | Guardar sesiones y conversaciones (archivos 600, escritura atómica) |
| `web/estatico/` | Páginas, estilos, JavaScript, manifiesto, service worker e iconos |
| `web/iconos.py` | Vuelve a dibujar los iconos (no hace falta usarlo) |
| `herramientas/elton-web.service` | Plantilla para arrancarlo solo con la MacBook (no instalada) |
| `pruebas/test_web.py` | Pruebas de la app web, sin red ni datos reales |
| `docs/COMANDOS.md` | La guía de comandos (única fuente; la usan /comandos y la pantalla Comandos) |

---

## 2. Cómo está protegida [C]

1. **Solo escucha en la propia MacBook** (`127.0.0.1`, puerto 8765). Ningún
   otro equipo de la red puede conectarse: no se abre ningún puerto en el
   cortafuegos.
2. **El teléfono entra por un túnel SSH** desde Termux, con la llave SSH que
   ya usa el S23. El túnel va cifrado. Para el navegador del teléfono, la
   app está en `http://127.0.0.1:8765` (su «propio equipo»), que cuenta como
   lugar seguro: por eso se puede instalar como app sin certificados.
3. **Contraseña del dueño.** En disco solo se guarda una *huella* (scrypt
   con sal aleatoria) en `~/elton/datos/web/clave.json` (permisos 600, carpeta
   700). Nunca la contraseña.
4. **Cookie de sesión** aleatoria. En disco (`~/elton/datos/web/sesiones.json`,
   600) solo se guarda su *huella* SHA-256, nunca la cookie: con la huella no
   se puede entrar. Así la sesión **sobrevive a un reinicio del servidor**.
   - `HttpOnly`: ningún JavaScript puede leerla.
   - `SameSite=Lax`: se envía al volver a abrir la app (con `Strict` Android la perdía al cambiar de app y pedía la contraseña otra vez); otra web no puede enviar acciones porque cada POST exige el origen y el Host de la app.
   - Sin `Secure`: la app va por `http://127.0.0.1` (el túnel ya cifra el
     camino) y algunos navegadores no guardan cookies `Secure` en http.
   - Caduca a los 7 días sin uso y, como mucho, a los 30 días, también tras un
     reinicio (las horas se guardan con la huella).
   - **Cerrar sesión** la borra al momento, también del disco.
   - Si el archivo tiene permisos abiertos o está dañado, se ignora (hay que
     volver a entrar) y se avisa en el registro del servidor.
5. **Límite de intentos:** tras 5 contraseñas incorrectas en 5 minutos, hay
   que esperar (ni siquiera la buena entra mientras tanto).
6. **Comprobación del origen:** cada petición debe venir dirigida a
   `127.0.0.1:8765` o `localhost:8765` (protege del «DNS rebinding»). Lo que
   cambia algo debe ser POST con JSON, y si el navegador dice de qué web
   viene, debe ser esta misma. Si no, se rechaza (403).
7. **Cabeceras estrictas:** CSP sin scripts en línea ni recursos de fuera,
   `nosniff`, sin `Referer`, la API nunca se guarda en caché. El texto de
   Elton y el tuyo se pintan siempre como texto, nunca como HTML.
8. **Cada conversación es una sesión de Elton aparte** (historial, modos,
   confirmación pendiente, motor). Cada navegador tiene sus propias
   conversaciones abiertas (hasta 3). La web y la terminal nunca se mezclan,
   ni dos conversaciones entre sí: un «Confirmar» en una no puede confirmar
   lo propuesto en otra (la página nombra su conversación en cada petición
   y, además, Elton Control solo acepta la respuesta de la sesión que hizo
   la propuesta). Las confirmaciones pendientes nunca se guardan en disco.
9. **Errores:** la página muestra mensajes sencillos en español; los
   detalles técnicos solo van al registro del servidor, nunca al navegador.

---

## 3. Poner la contraseña (el dueño, una vez)

En la MacBook, en una terminal:

```
cd ~/elton
python3 -m web.clave
```

Pide la contraseña dos veces (mínimo 8 caracteres; no se ve al escribir).
Para cambiarla, se repite el mismo comando: la nueva vale al momento.
Las sesiones ya abiertas siguen abiertas hasta que caduquen o pulses
«Cerrar sesión» (ahora sobreviven a un reinicio del servidor).

---

## 4. Arrancarla

A mano (se para con Ctrl+C):

```
cd ~/elton
python3 -m web.servidor
```

Con otro puerto: `python3 -m web.servidor --puerto 8766`. Si no hay
contraseña, no arranca y lo dice.

Para que arranque sola con la MacBook (opcional, cuando quieras; sin sudo):

```
mkdir -p ~/.config/systemd/user
cp ~/elton/herramientas/elton-web.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now elton-web
```

Ver si funciona: `systemctl --user status elton-web`. Sus avisos:
`journalctl --user -u elton-web`.

---

## 5. Abrirla

### En la MacBook

Firefox o Chromium → `http://127.0.0.1:8765` → contraseña → listo.

### En el S23

1. En **Termux**, abre el túnel (se queda abierto mientras Termux viva):

   ```
   ssh -N -L 8765:127.0.0.1:8765 usuario@192.0.2.19
   ```

   Importante: usa el **mismo número a los dos lados** (8765:…:8765). La app
   comprueba el puerto y rechaza otro.
2. En **Chrome**: `http://127.0.0.1:8765` → contraseña.
3. Menú de Chrome (⋮) → **Añadir a pantalla de inicio** → **Instalar**.
   Aparece el ícono «Elton».
4. A partir de ahí: abre Termux (túnel), luego el ícono Elton.

[I] Por ahora solo funciona en casa (la MacBook se alcanza por el wifi).
Fuera de casa hará falta la VPN (ver «Pendiente»).

---

## 6. El ícono doble «Elton + Termux» en el S23 [P]

El S23 solo da sus núcleos rápidos a las apps **que se ven en pantalla**. Si
Termux queda en segundo plano, su Ollama va muy lento (la barra de la app lo
dice: «S23 · dormido (lento)», y sale el aviso de abrir el ícono doble). La
solución es tener las dos apps a la vista a la vez con un **par de apps** de
Samsung:

1. Abre Termux y la app Elton en **pantalla dividida** (botón de apps
   recientes → ícono de la app → «Abrir en vista de pantalla dividida»).
2. Ajusta la división: **Elton grande** arriba, **Termux pequeño** abajo.
3. Pulsa el botón de opciones de la línea divisoria (los tres puntos) →
   **Añadir par de apps a** → **Pantalla de inicio** (o al panel Edge).
4. Aparece un ícono doble «Elton + Termux»: un toque abre las dos así.

[I] Los nombres exactos de los menús cambian un poco según la versión de One UI.

### Rutina de Samsung (opcional) [P]

Con **Modos y rutinas** se puede crear una rutina «Al abrir la app Elton» →
«Mantener la pantalla encendida» y/o «Modo de rendimiento», que se deshace al
cerrarla. Es opcional: primero probar si el par de apps basta.

---

## 7. Cómo funciona por dentro (para Claude)

- `POST /api/entrar {clave}` → cookie. `POST /api/salir`.
- `POST /api/mensaje {texto}` → respuesta en vivo como líneas JSON
  (`application/x-ndjson`): `fragmento`, `respuesta` (comandos), `error` y
  `fin` (con `pendiente`). Los mensajes pasan primero por
  `elton.procesar_comando` (comandos, «recuerda que…», respuestas a una
  confirmación) y, si no es un comando, por `elton.conversar` en vivo.
- `POST /api/confirmar {guardar: true|false}` → envía «sí» o «no» por
  `procesar_comando` con la sesión de ese navegador (Elton Control decide).
- `POST /api/modo {modo: rapido|profundo|auto}` → `/modo …`.
- `POST /api/nueva` → cambia la conversación activa por una vacía; la
  anterior queda en «anteriores» (la página ya usa `/api/conversaciones`).
- Conversaciones (ids de 16 cifras hex que genera el servidor, validados
  antes de formar cualquier ruta; nunca rutas):
  - `GET /api/conversaciones` → `{conversacion (la activa), conversaciones
    [{id, titulo, actividad, activa, pendiente}], maximo}`. `GET /api/estado`
    y `GET /api/historial` traen lo mismo.
  - `POST /api/conversaciones {}` → nueva y activa; con 3 abiertas, 409
    `{lleno: true}` (la página pregunta cuál cerrar); con 50 guardadas, 409
    `{tope: true}`.
  - `POST /api/conversaciones/activar {id}` · `POST /api/conversaciones/cerrar
    {id}` (queda guardada; si está respondiendo, 409).
  - `GET /api/conversaciones/anteriores` · `GET /api/conversaciones/ver?id=…`
    (leer sin abrir) · `POST /api/conversaciones/reabrir {id}` (cuenta para
    las 3; si está abierta en otro navegador, 409) ·
    `POST /api/conversaciones/borrar {id, confirmo: true}` (para siempre; solo
    las cerradas).
  - `mensaje`, `confirmar`, `modo`, `asistente` y `nueva` aceptan
    `conversacion` (id): si ya no existe, 404 con `recargar: true` y la
    página vuelve a cargar. Sin `conversacion`, va a la activa.
- `GET /api/estado` → motores (`motores.estado_motores`, `velocidad`,
  `en_descanso`), aviso del S23, modo y si hay un recuerdo pendiente. La página
  lo pide cada 10 s mientras está a la vista.
- `GET /api/comandos` → `docs/COMANDOS.md` ya troceado por
  `nucleo/guia_comandos.py` (`introduccion`, `secciones` con `titulo` y
  `bloques` de tipo `texto` o `codigo`), JSON. La página lo pinta con
  `textContent` (nunca HTML) y pone «Copiar» en cada bloque de código
  (`navigator.clipboard`; si no se puede, selecciona el texto). Sin la guía: 404.
- Asistente (`docs/ASISTENTE.md`):
  - `GET /api/recordatorios`, `/api/notas`, `/api/listas` → `{tipo, elementos}`
    leídos por Elton Control (`asistente.consultar`, R1, registrado).
  - `POST /api/asistente {accion: hecho|borrar_recordatorio|borrar_nota|tachar|borrar_lista, id, lista}`
    → se convierte en el comando de siempre (`/hecho 3`, `/borrar nota 2`,
    `/hecho compras 1`…), que solo **propone**; la respuesta trae
    `pendiente` y `tipo_pendiente: "asistente"` y la barra muestra
    *Confirmar / Cancelar* (`POST /api/confirmar`, igual que los recuerdos).
  - `GET /api/estado`, `GET /api/historial` y el `fin` de `/api/mensaje`
    traen `vencidos` (recordatorios cuya hora llegó) para el banner amarillo
    con botón *Hecho*, y `tipo_pendiente` (`recuerdo`, `asistente` o `null`).
- `GET /api/historial` → lo que se ve en pantalla, para no perderlo al
  recargar (no es el historial del modelo, que lleva los recuerdos dentro).
- Una petición a la vez por conversación (si no, 409 «Espera a que termine»).
- Métricas y sondeo de motores solo se activan al arrancar de verdad
  (`main()`), nunca en las pruebas.

---

## 7 bis. Varias conversaciones [C]

Decisión del dueño (2026-12-09): en el teléfono, varias conversaciones a la
vista, **como mucho 3 abiertas**, y las cerradas **guardadas**, no borradas.

![Fila de conversaciones](manual/conversaciones-fila.jpg)

- Bajo la barra de arriba hay un botón por conversación abierta (con las
  primeras palabras del primer mensaje) y **+** para empezar otra. Un punto
  rojo indica que esa conversación espera tu Confirmar/Cancelar.
- Con 3 abiertas, **+** no cierra ninguna por su cuenta: pregunta cuál
  cerrar, u ofrece cerrar la que lleva más tiempo sin usarse. Siempre pide
  confirmación.

![Elegir cuál cerrar](manual/conversaciones-limite.jpg)

- **Cerrar** una conversación no la borra: pasa a *Menú → Conversaciones
  anteriores* (título y fecha), donde se puede **Leer**, **Continuar** (vuelve
  a estar abierta y cuenta para las 3) o **Borrar** para siempre (pide
  confirmación).
- Al continuar una, Elton recibe los últimos 4 intercambios tal como se
  vieron (sin comandos); los recuerdos de la memoria se buscan de nuevo en
  cada mensaje. Lo que esperaba confirmación al cerrarla se descarta.
- Guardado: `~/elton/datos/web/conversaciones/<id>.json` (carpeta 700,
  archivos 600, escritura atómica). Solo se guardan las que tienen algún
  mensaje. Topes con aviso claro, nunca borrado silencioso: 200 mensajes por
  conversación (después pide empezar otra) y 50 conversaciones en total
  (después pide borrar alguna anterior).
- El modo (rápido/profundo) y el motor son de cada conversación.
- Las abiertas también vuelven tras reiniciar el servidor (las vacías no).
- Si una sesión caduca o cierras sesión, sus conversaciones abiertas pasan a
  «anteriores».

---

## 7 ter. Leer en voz alta y fotos (2026-12-09) [C]

- **🔊 Escuchar** (V1): solo en el navegador, con `speechSynthesis` y la voz del
  teléfono. Elige una voz en español (prefiere `es-MX`, luego `es-US`, y voces locales;
  acepta `es_MX` con guion bajo como lo escribe Android). Trocea el texto en frases de
  ≤ 180 caracteres porque Chrome en Android corta las largas. Quita símbolos de
  formato, enlaces y emojis. Sin voz en español, explica cómo instalarla.
- **📷 Foto** (V2/V4): `POST /api/foto` con JSON `{imagen (base64), modo
  ("describir"|"leer"), pregunta, conversacion}`. Exige sesión, mismo origen y JSON,
  como el resto. Límite del cuerpo 2 MB solo para esta ruta (`MAX_CUERPO_FOTO`); las
  demás siguen en 32 KB. La app achica la foto en el teléfono con un `<canvas>`:
  512 px de lado largo para «Describir» y 1024 px para «Leer el texto». La miniatura
  también es un `<canvas>`, así que la CSP no cambia (`img-src 'self'`).
- El servidor (`nucleo/vision.py`) solo acepta JPEG, PNG o WebP de hasta 1,5 MB y prueba
  en orden la tableta y la MacBook. Nunca usa el S23. Solo usa un equipo si tiene el
  modelo `hf.co/LiquidAI/LFM3-VL-2B-GGUF:Q4_K_M`.
- Mira una foto a la vez, con `think:false`, `temperature 0.1` y `num_ctx 4096`. En la
  tableta usa `num_thread 4` y `keep_alive 120`; en la MacBook, `keep_alive 0`.
- La foto no se escribe en disco ni en el registro; el registro solo anota el equipo
  y los segundos. En la conversación quedan «📷 Foto…» y «📷 En la foto: …», y ese
  par entra en el historial para poder preguntar sobre la foto.
- Medido con la copia de prueba (puerto 8799) y la tableta real:
  - Ticket sintético: leído entero y sin errores. Tardó 35 s la primera vez (con la
    carga del modelo) y 24 s la segunda.
  - Cita médica, desde la pantalla del navegador: leída sin errores.
  - Preguntas de seguimiento («¿cuánto gasté y dónde?», «¿qué fue lo más caro?»):
    correctas, unos 11 s.

## 7 quater. Dictado 🎤 (2026-12-09) [C]

- La app graba con `MediaRecorder` (webm/opus) y el **navegador** lo decodifica y lo
  baja a WAV PCM 16 bits, mono, 16 kHz (`OfflineAudioContext`); así no hace falta ffmpeg
  ni en la MacBook ni en la tableta. Máximo 60 s.
- `POST /api/voz` con `{audio: base64}` (límite propio de 3 MB). `nucleo/dictado.py`
  valida el WAV y lo manda por `ssh tableta` por la **entrada estándar**; la orden remota
  es fija (nunca lleva texto del dueño), escribe un temporal en la tableta y lo borra al
  terminar (`trap`). En la MacBook no se escribe nada.
- `whisper-cli` small q8_0, `-l es -t 4`, con «Elton.» como guía de vocabulario.
  Un dictado a la vez; si el modelo de visión está cargado en la tableta, se descarga antes.
- El texto vuelve a la caja de mensaje: el dueño lo revisa y lo envía. No toca la
  conversación ni se registra su contenido.
- `Permissions-Policy: microphone=(self)` (antes `()`): solo esta app puede pedir el micrófono.
  El navegador solo lo permite en contexto seguro (`127.0.0.1`), que es como se abre la app.
- Medido (2026-12-09): grabación de 15,4 s convertida por el navegador de pruebas →
  transcrita sin errores en 7,2 s. Con un tono sin voz responde «No se entendió nada».
- Sin reserva: si la tableta no responde, la app sugiere el micrófono del teclado
  (la MacBook no tiene `cmake` para compilar whisper.cpp).

## 8. Pendiente [P]

- **Fuera de casa:** VPN WireGuard (P2), y después la app por la VPN con
  emparejamiento revocable (etapa 7) en vez del túnel SSH.
- Comprobar en el S23 real la instalación como app, el túnel y el par de apps
  (no se ha podido probar desde aquí; el service worker tampoco se pudo
  probar en el navegador de pruebas de Claude).
- Abrir el túnel automáticamente (p. ej. Termux:Widget) en vez de teclearlo.
- Notificaciones (cuando Elton termine una respuesta larga, y avisos de
  recordatorios en el teléfono; ver `docs/ASISTENTE.md`, apartado 7).
- Pantallas de memoria (`/memoria` con botones), del registro de Control y de
  la temperatura del servidor, que la etapa 5 también menciona.
- ~~Cerrar todas las sesiones al cambiar la contraseña~~ (hecho 2026-12-09: cada
  sesión guarda una huella corta de `clave.json`; si cambia, la sesión se cierra en
  la siguiente petición, sin reiniciar el servicio).
- `/olvidar` no toca las conversaciones guardadas: su texto visible (y lo que
  Elton recibe al continuarlas) puede seguir mencionando un recuerdo
  olvidado. Decidir si `/olvidar` debe avisar o limpiar.
- `/olvidar` en una sesión no vacía el historial de otra sesión abierta (ver
  `docs/SESIONES.md`).
