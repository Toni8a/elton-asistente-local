# Asistente personal: recordatorios, notas y listas (v1)

> Etiquetas: **[C]** Comprobado en el código · **[I]** Inferencia ·
> **[P]** Propuesta · **[D]** Decisión pendiente del dueño.

Elton te ayuda en el día a día con tres cosas:

- **Recordatorios:** «recuérdame mañana a las 9 am llamar al dentista».
- **Notas:** textos que quieres tener a mano («la talla de zapato de Ana es 24»).
- **Listas:** por ejemplo la de compras («apunta leche y huevos»).

**Regla de oro:** Elton **nunca** guarda, marca ni borra nada sin que tú digas
«sí». Siempre te enseña exactamente qué va a hacer y espera.

---

## 1. Cómo pedirlo

### Con tus palabras

Escribe normal, en la terminal o en la app web:

- «Recuérdame mañana a las 9 am llamar al dentista»
- «Apunta leche, huevos y pan en la lista de compras»
- «Anota que el código del portón es 4321»

Elton (el modelo) entiende la petición y **propone** la acción. Debajo verás
la pregunta, por ejemplo:

```
¿Creo el recordatorio «llamar al dentista» para el jueves 10 de diciembre de 2026, 09:00?
Responde «sí» para confirmar o «no» para cancelar.
```

En la app web aparecen dos botones: **Confirmar** y **Cancelar**.

### Con comandos (más rápido y exacto)

| Comando | Qué hace |
|---------|----------|
| `/recordatorios` | Lista tus recordatorios pendientes, con su fecha. |
| `/recordatorio <cuándo> <texto>` | Propone un recordatorio. Ej.: `/recordatorio mañana 9:00 llamar al dentista` |
| `/hecho <n>` | Propone marcar el recordatorio *n* como hecho. |
| `/notas` | Lista tus notas. |
| `/nota <texto>` | Propone guardar una nota. |
| `/listas` | Tus listas y cuántos elementos tiene cada una. |
| `/lista compras` | Muestra la lista «compras». |
| `/lista compras + leche, huevos` | Propone añadir elementos (separados por comas). |
| `/hecho compras <n>` | Propone quitar el elemento *n* (ya comprado). |
| `/borrar recordatorio <n>` · `/borrar nota <n>` · `/borrar lista <nombre>` | Propone borrar. **No se puede deshacer.** |
| `/asistente` | Este resumen. |

Los comandos de ver (`/recordatorios`, `/notas`, `/listas`, `/lista compras`)
no preguntan nada: solo enseñan.

Los nombres de lista son una palabra corta en minúsculas (`compras`,
`farmacia`, `ferreteria`). Si dices «la lista de la compra», Elton usa `compra`.

---

## 2. Cómo escribir el «cuándo»

Elton entiende la fecha con reglas fijas (no la adivina el modelo), en la hora
de Ciudad de México:

| Escribes | Significa |
|----------|-----------|
| `hoy 21:00` | hoy a las 21:00 |
| `mañana 9:00` | mañana a las 09:00 |
| `pasado mañana 9 pm` | dentro de dos días a las 21:00 |
| `mañana a las 5 de la tarde` | mañana a las 17:00 |
| `en 20 minutos`, `en una hora y media`, `en media hora` | desde ahora |
| `en 2 días a las 10:00` | dentro de dos días a las 10:00 |
| `el viernes 18:30` | el próximo viernes |
| `el próximo martes 9:00` | el martes de la semana que viene |
| `15/12 10:00` | 15 de diciembre (día/mes, como en México) |
| `24 de diciembre a las 8 am` | eso mismo |
| `a mediodía` | hoy a las 12:00 |

**Cuando hay dudas, Elton pregunta en vez de adivinar:**

- **Horas con dos puntos son de 24 h:** `9:00` son las 9 de la mañana; para la
  noche escribe `21:00` o `9 pm`.
- **«a las 9» sin más** → pregunta si es de la mañana o de la noche.
- **Fecha sin hora** («mañana», «el viernes») → pregunta la hora.
- **Hora de hoy que ya pasó** («a las 8:00» a las 10) → te propone «mañana 08:00».
- **El mismo día de la semana** («el martes» siendo martes) → pregunta si hoy o la semana que viene.
- **De madrugada** (antes de las 5:00), «mañana» puede querer decir «hoy más
  tarde» → pregunta qué día.

---

## 3. Cómo funciona la confirmación

> Aiden solicita. Elton Control decide. El ejecutor realiza. El registro
> documenta. El dueño decide todo.

1. Tu comando, o la herramienta que pide el modelo, se convierte en una
   **solicitud** a **Elton Control** (el código que decide; no usa IA).
2. Control comprueba que la acción está en su **lista blanca** y que los
   datos son válidos (largo del texto, nombre de la lista, número de
   elementos, fecha con zona horaria…). Si algo no cuadra, la rechaza.
3. Control **redacta la pregunta** (no el modelo) y la anota en su
   **registro** (la bitácora encadenada de `datos/registro/`). Del texto solo
   guarda una huella, nunca el contenido.
4. Tú contestas «sí» (o pulsas **Confirmar**). Cualquier otro mensaje la descarta.
5. Solo entonces el ejecutor guarda el cambio, y el registro anota el resultado.

Detalles:

- La pregunta caduca a los **2 minutos**.
- Solo la puede confirmar **la misma conversación** que la creó (la app del
  teléfono no puede confirmar algo propuesto en la terminal, ni al revés).
- **Lo que diga el modelo no cuenta.** Si el modelo escribe «¡ya lo guardé!»,
  se descarta: solo vale la pregunta de Control y tu «sí».
- También los comandos piden confirmación (a diferencia de `/recordar`), para
  que veas la fecha que entendió Elton antes de guardarla.

---

## 4. En la app web

- **Menú → Recordatorios / Notas / Listas:** abre un panel con lo guardado.
  Los botones **Hecho**, **Quitar** y **Borrar** solo **proponen**: después
  pulsa **Confirmar** abajo.
- **Recordatorios vencidos:** cuando llega la hora, aparecen arriba en una
  franja amarilla con un botón **Hecho** (que también pide confirmación).
- En la terminal, los vencidos se muestran al arrancar y al principio de tu
  siguiente mensaje (una vez por conversación).

---

## 5. Dónde se guarda

En la MacBook, en `~/elton/datos/asistente/` (fuera de git):

| Archivo | Contenido |
|---------|-----------|
| `recordatorios.json` | Recordatorios (pendientes y hechos recientes) |
| `notas.json` | Notas |
| `listas.json` | Listas y sus elementos |

- Carpeta con permisos `700` y archivos `600`: solo tu usuario los lee.
- Cada guardado es **atómico**: se escribe un archivo temporal y se cambia de
  golpe. Si se va la luz a mitad, queda la versión anterior entera.
- Si un archivo se daña, Elton **no lo sobrescribe**: avisa y no toca nada.
- **[I] Borrar no tiene copia de seguridad.** Lo borrado no se recupera
  (la pregunta lo avisa). El respaldo USB de `datos/` sí lo incluiría.

Límites: recordatorio 200 caracteres, nota 1000, elemento 100; hasta 20
elementos por vez, 200 por lista, 20 listas, 500 notas, 200 recordatorios
pendientes.

---

## 6. Para Claude (cómo está hecho)

| Pieza | Archivo |
|-------|---------|
| Fechas en español (determinista) | `nucleo/fechas.py` |
| Almacén (O_NOFOLLOW, escritura atómica, flock) | `nucleo/asistente.py` |
| Comandos, herramientas, propuestas, vencidos | `nucleo/asistente_chat.py` |
| Acciones `asistente.*` | `control/lista_blanca.py`, `control/ejecutor.py`, `control/__init__.py` (preguntas) |
| Conversación con herramientas | `nucleo/elton.py` (`conversar`), `nucleo/motores.py` (`chat_en_vivo` junta `tool_calls`) |
| App web | `web/servidor.py` (`/api/recordatorios`, `/api/notas`, `/api/listas`, `/api/asistente`), `web/estatico/app.js` |
| Pruebas | `pruebas/test_asistente.py`, `pruebas/test_web.py` (`PruebasAsistenteWeb`) |

- **Herramientas solo si hacen falta:** `asistente_chat.es_intencion()` busca
  palabras como *recuérdame, recordatorio, avísame, apunta, anota, nota,
  lista, compras, súper*. Solo entonces se manda `tools` a Ollama
  (`crear_recordatorio`, `crear_nota`, `agregar_a_lista`). El resto de
  mensajes no paga ese contexto extra.
- **El modelo no puede borrar ni marcar:** sus herramientas solo crean.
  Marcar y borrar son comandos o botones del dueño.
- **Llamadas a herramientas = datos no confiables:** nombre y claves exactas,
  tipos, largos, nombre de lista y fecha (con `fechas.interpretar(..., exigir_todo=True)`).
  Si algo falla, mensaje amable y ninguna propuesta. Solo se propone la
  primera llamada.
- Con y sin respuesta en vivo, y también cuando un motor remoto falla y
  responde la MacBook (la petición repetida lleva las mismas herramientas).
- Leer para avisar de vencidos no pasa por Control (no cambia nada y se
  consulta cada 10 s; registrarlo llenaría el registro). Lo mismo los avisos
  al teléfono (`nucleo/avisos.py`, cada 30 s). Ver listas por
  comando o panel sí pasa por Control (`asistente.consultar`, R1).

---

## 6 bis. Consultas del sistema desde el chat (2026-12-09) [C]

- **Herramientas:** `HERRAMIENTAS_LECTURA` en `nucleo/asistente_chat.py`.
  - Son 6 acciones R0 de Control: `sistema.memoria_ram`, `.cpu`, `.disco`, `.red`,
    `.servicio_estado` (`ssh`/`ollama`) y `.diagnostico_general`.
  - Solo se mandan al modelo si el mensaje lo sugiere (`es_intencion_sistema`, regla fija).
- **Validación:** `validar_lectura` descarta los argumentos inventados y rechaza valores fuera
  de lo permitido. Máximo 3 consultas por mensaje, sin repetir.
- **Ejecución:** con el solicitante `elton`. El motivo del registro no incluye el texto del dueño.
- **Respuesta:**
  - El motor recibe la salida marcada como datos, no instrucciones, y redacta sin herramientas,
    sin bucles.
  - `resumen_exacto` calcula en Python la RAM disponible y el espacio por partición.
  - La respuesta termina con los **Datos originales**.
- **Nombres escritos:** si el modelo escribe el nombre de la consulta en vez de llamarla,
  `llamadas_escritas_en_texto` la reconoce. Solo vale para consultas sin argumentos y siempre
  pasa por Control.
- **Respaldos:** también `respaldo_inventario(equipo, carpeta)`, que es R1. Ver `docs/RESPALDOS.md`.
- **Pruebas:** `pruebas/test_lecturas_chat.py` y `pruebas/test_respaldos.py`.

## 7. Límites de la v1 y siguientes pasos

- **Avisos en el teléfono:** `elton-web` revisa los vencidos cada 30 s y, si
  está configurado, manda una notificación al S23 por un servidor **ntfy**
  propio en la MacBook, solo por Tailscale. Sin configuración no hace nada.
  (La guía de instalación de los avisos no se incluye en la versión pública.)
- Sin recordatorios repetidos («cada lunes») ni «posponer 10 minutos».
- El modelo pequeño a veces traduce la hora a su manera (por ejemplo «a las
  9» → «09:00»). Por eso la pregunta siempre enseña la fecha completa:
  revísala antes de decir «sí».
- Un elemento por coma en `/lista … + …`; «leche y pan» sería un solo
  elemento.
