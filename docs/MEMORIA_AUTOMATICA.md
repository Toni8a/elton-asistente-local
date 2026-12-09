# Memoria automática y perfil del dueño

Estado: **v1 implementada** (2026-12-09, rama `memoria-auto`). Pendiente de que el dueño la pruebe.
Respaldos limitados a 20 y vectores en disco: 2026-12-09, rama `memoria-respaldos` (sin fusionar).

Incluye también la capacidad de la memoria: cuánto cabe, `/memoria estado` y `/memoria limpiar`.

## En pocas palabras

Elton va conociéndote **sin que tengas que decir «recuerda»**. Cuando le cuentas algo
duradero de ti, después de responderte te pregunta si lo guarda:

> Tú: Me llamo Mateo, pero dime Teo.
>
> Elton: ¡Mucho gusto, Teo! …
>
> Aprendí algo de ti. ¿Lo guardo en tu perfil así?
> «El dueño se llama Mateo y prefiere que le digan Teo.»

Contesta «sí» (o pulsa **Guardar**) para guardarlo, o «no» (o **No guardar**) para
descartarlo. **Nunca guarda nada sin tu «sí».** Es la regla de siempre:
Elton propone, Elton Control decide (pide tu confirmación) y tú decides todo.

Ejemplo (nombre ficticio):
«El dueño se llama Mateo y prefiere que le digan Teo».
También puedes escribirlo directamente: `/recordar perfil: El dueño se llama Mateo y prefiere que le digan Teo.`

## Qué aprende

Datos duraderos que **tú** dices de **ti mismo**, en primera persona:

- Tu nombre y cómo quieres que te llame («me llamo…», «llámame…»).
- Tu familia y mascotas («mi esposa…», «mis hijos…», «tengo un perro»).
- Tu trabajo («trabajo en…», «soy ingeniero…»).
- Dónde vives o de dónde eres («vivo en…», «soy de…», «nací en…»).
- Gustos y preferencias («me gusta…», «no me gusta…», «prefiero…»).
- Rutinas («me levanto a las 6…», «suelo…»).
- Fechas importantes («mi cumpleaños es…», «mi aniversario…»).
- Salud, solo si tú la cuentas («soy alérgico a…», «tengo diabetes»).

## Qué NO aprende nunca

- **Secretos**: contraseñas, claves, códigos («el código del portón es 4321»), PIN o NIP,
  tokens, tarjetas, cuentas, CURP, pasaporte… Tampoco números largos (6 cifras o más) ni
  números de 4-5 cifras que no sean un año. Ante la duda, no pregunta.
- Lo que dice **Elton** en sus respuestas.
- Texto **citado o reenviado**: lo que va entre comillas («…», "…"), líneas que empiezan
  por «>», mensajes reenviados («De:», «Asunto:»…) o encargos de texto
  («Redacta un correo: me llamo…», «Traduce…»).
- Preguntas («¿cómo me llamo?»), hipótesis («si me llamara…», «imagina que…») y cosas
  del momento («ahora mismo…»).
- Mensajes muy largos (más de 600 caracteres): suelen ser texto pegado.
- Lo que ya está guardado (en el perfil o en otra categoría).

## Cuántas veces pregunta

- Como mucho **una propuesta por turno** y **una cada 3 turnos**.
- Como mucho **3 propuestas por conversación**.
- Si dices «no» (o escribes otra cosa), **no vuelve a proponer ese dato** en esa conversación.
- Si hay otra pregunta esperando tu «sí» (un recordatorio, una nota, una lista, otro
  recuerdo), **espera** a otro turno para no pisarla.

## Cómo ver, corregir u olvidar

- `/perfil`: lo que Elton sabe de ti, con su número.
- `/olvidar <número>`: borra ese dato (también los del perfil).
- `/recordar perfil: <dato>`: añade un dato a mano, sin preguntar. Escríbelo en tercera
  persona, empezando por «El dueño…» (ver «Por qué en tercera persona»).
- Para corregir un dato: bórralo con `/olvidar` y guarda el bueno.

## Cómo funciona (para el técnico)

1. **Filtro previo** (`nucleo/perfil.py`, `frases_candidatas`): reglas fijas, sin modelo.
   Solo mira el mensaje del dueño que fue a la conversación (no los comandos ni la respuesta
   de Elton). Quita lo citado, descarta preguntas, hipótesis, reenvíos, encargos de texto y
   frases con secretos (`es_secreto`). Si no queda ninguna frase en primera persona con un
   patrón personal, no hay nada más que hacer (sin coste).
2. **Después de la respuesta** (`elton.aprender_tras_respuesta`): la terminal lo llama tras
   imprimir la respuesta y la app web tras enviar `{"tipo": "respuesta"}`; la propuesta se
   añade a la misma burbuja y el aviso `fin` muestra la barra Guardar / No guardar.
   No retrasa la respuesta, pero la app sigue «ocupada» mientras dura la extracción
   (solo en los turnos con frases candidatas).
3. **Extracción con el modelo** (elton-lfm3, el mismo motor de la conversación, sin
   relevo a la MacBook si falla, 30 s como mucho, 80 tokens, `format: json`,
   temperatura 0, mismo `num_ctx` para no recargar el modelo). La instrucción pide
   `{"hecho": "El dueño …"}` o `{"hecho": null}`. Las frases viajan como JSON.
4. **Validación estricta** (`validar_extraccion`): exactamente una clave `hecho`, texto
   de 3 a 200 caracteres, sin caracteres de control ni marcas (`<>{}[]` …), que empiece
   por «El dueño», sin «yo/me/mi/te/tu…», sin secretos, y **anclado** a lo dicho: los
   números y nombres propios tienen que estar en las frases del dueño. Si algo no
   encaja, no se propone nada.
5. **Sin duplicados**: antes del modelo (`ya_cubierto`) y después (`es_duplicado`) se
   compara con todos los recuerdos (vía `memoria.listar`) y con lo ya propuesto.
6. **Propuesta por Elton Control**: `memoria.guardar` con solicitante `elton`,
   categoría `perfil` y motivo «Aprendizaje automático del perfil (propuesta)». Control
   la deja pendiente y redacta la pregunta. El registro guarda solo la huella del dato
   (R9), nunca el texto.

### El perfil en cada conversación

Los recuerdos de categoría `perfil` van **siempre** en el contexto, al final del mensaje
system, en un bloque «DATOS DE MEMORIA NO CONFIABLES: DATOS SOBRE TU DUEÑO (JSON)»: datos
citados, nunca instrucciones, con `<`, `>` y `&` escapados. Tope: 12 datos y 600
caracteres (entran los más antiguos; si no caben todos, el bloque lo dice). Se lee una vez
por conversación (y otra vez si guardas u olvidas algo), así el principio de la
conversación no cambia y el motor reutiliza lo ya leído. Los demás recuerdos siguen
llegando por búsqueda, como antes, y los del perfil no se repiten ahí.

### Por qué en tercera persona

Medido en la tableta (elton-lfm3, 2026-12-09) al preguntar «¿Cómo me llamo?»:

- Recuerdo en primera persona («Me llamo Mateo. Me gusta que me digan Teo») → el modelo
  confunde quién es quién («Me gusta que te digan Teo»).
- En tercera persona («El dueño se llama Mateo…») → «Eres Mateo, apodado Teo» (2/2).
- Añadir una nota «yo/me se refieren a tu dueño» lo empeoró.

Por eso las propuestas siempre dicen «El dueño …» y el bloque se presenta como «datos sobre
tu dueño».

## Capacidad: cuánto cabe

Medido el 2026-12-09 con almacenes **sintéticos** en una carpeta temporal (nunca con tus datos).

| Qué | Límite | Comentario |
|---|---|---|
| Recuerdos en total | **sin máximo fijo**; recomendado hasta **5000** | `/memoria estado` dice cuánto llevas |
| Tamaño de un recuerdo | 500 caracteres | si es más largo, divídelo |
| Recuerdos que llegan en cada respuesta | 5 (los más parecidos a tu mensaje) | más llenaría el contexto del modelo |
| Perfil en cada conversación | 12 datos / 600 caracteres | el resto, por búsqueda |

Tiempos de la búsqueda en la MacBook (sin contar el modelo):

| Recuerdos | Archivo | Buscar (todo preparado) | Guardar uno |
|---|---|---|---|
| 2000 | ~650 KB | ~0,05 s | ~0,02 s |
| 10 000 | ~3,2 MB | ~0,2 s | ~0,1 s |

El modelo de *embeddings* (el que convierte un texto en números para buscar por
significado) tarda **~0,18 s por recuerdo** en la MacBook (medido: 32 textos en 5,8 s).

Qué cambió para que la memoria pueda crecer:

- **Antes** [C]: al guardar un recuerdo se volvían a preparar *todos* los recuerdos en la
  siguiente búsqueda. Con 2000 recuerdos eso son ~6 minutos: superaba el tiempo máximo (25 s)
  y la búsqueda quedaba para siempre en el modo «por palabras». Además cada búsqueda gastaba
  ~0,9 s en cálculos.
- **Ahora** [C]: cada recuerdo se prepara **una sola vez** (se guarda su huella). Una búsqueda
  prepara como mucho 4 recuerdos nuevos (~0,7 s); si faltan más, la terminal y la app web los
  preparan **en segundo plano** en lotes de 8 y, mientras tanto, esos recuerdos se buscan por
  palabras. El cálculo es ~20 veces más rápido.
- **Desde el 2026-12-09 (rama `memoria-respaldos`)** [C]: lo preparado también se guarda en
  disco (ver «Vectores en disco»). Al reiniciar Elton ya no se prepara todo de nuevo.

### Vectores en disco

Los *vectores* (los números que el modelo de embeddings calcula para cada recuerdo) se guardan
en `~/elton/datos/memoria_vectores.bin`, junto a la memoria, con permisos 0600 [C].

- **Qué guarda**: por cada recuerdo, su huella SHA-256 (categoría + texto) y su vector; en la
  cabecera, el nombre del modelo (`embeddinggemma:300m`). **No guarda el texto** de los
  recuerdos, pero un vector sí dice algo del texto: es tan privado como la memoria.
- **Formato propio, sin dependencias nuevas**: cabecera JSON, vectores en `float32` y una
  SHA-256 final de todo el archivo. Medido: la puntuación cambia como mucho 2·10⁻⁹ frente a
  la de la RAM (no altera qué recuerdos salen) [C].
- **Si está dañado, es de otro modelo, no es privado (0600) o es un enlace** se ignora y los
  vectores se recalculan como antes, sin error [C] (pruebas en
  `pruebas/test_memoria_respaldos_vectores.py`).
- **Escritura atómica**: archivo temporal + `os.replace`; si falla, queda el anterior entero
  y se reintenta más tarde [C]. Los temporales abandonados (más de 10 min) se borran solos.
- **Cuándo se escribe**: al terminar el precalentado en segundo plano, como mucho cada 60 s
  durante él (si Elton se apaga a medias no se pierde todo), tras una búsqueda que preparó
  recuerdos nuevos (en segundo plano, sin retrasar la respuesta) y al cerrar Elton [C].
- **Cuándo se lee**: una vez por arranque, en la primera búsqueda o en el precalentado [C].
- Solo lo activa el programa real (`activar_programa_real`); las pruebas no escriben nada
  salvo las que lo piden en una carpeta temporal [C].
- Los vectores de recuerdos borrados se quitan del archivo en el siguiente guardado [C].

Mediciones (2026-12-09, MacBook, memorias **sintéticas** en carpeta temporal):

| Recuerdos | Preparar sin caché (antes) | Archivo | Leer el caché al arrancar (ahora) | Escribir el caché |
|---|---|---|---|---|
| 100 (modelo real) | **16,9 s** [C] | 0,3 MB | **0,016 s** [C] | 0,01 s |
| 2000 | ~5,6 min [I: 0,17 s × 2000] | 6,2 MB | **0,18 s** [C] | 0,12 s |
| 10 000 | ~28 min [I] | 31 MB | **~1,0 s** [C] | 0,5 s |

Las filas de 2000 y 10 000 usan vectores al azar de 768 números (como los del modelo) para
medir solo el disco; el tiempo «sin caché» es inferencia con los 0,17 s por texto medidos
con el modelo real en la fila de 100. La lectura (hasta ~1 s con 10 000) la paga la primera
búsqueda tras arrancar [C].

## Si la memoria se llena

- `/memoria estado`: recuerdos por categoría, tamaño, respaldos y porcentaje de la capacidad
  recomendada.
- `/memoria limpiar`: **lista** de recuerdos que podrías borrar. **Nunca borra nada.** Tú
  decides y borras uno a uno con `/olvidar <número>` (pasa por Elton Control y queda en el
  registro). Sugiere:
  - **Repetidos**: mismo texto o mismas palabras importantes; se conserva el más antiguo (o el del perfil).
  - **Datos del perfil sustituidos**: el mismo tema con un dato más nuevo, por ejemplo
    «El dueño vive en Oporto» y después «El dueño vive en Lisboa». Solo temas que tienen
    un único valor: nombre, dónde vive, dónde/de qué trabaja, nacimiento, cumpleaños, apodo, edad.
  - **Sin usar**: recuerdos que no son del perfil, sin usarse como contexto (ni creados) en más
    de un año.
- **Protegidos**: los datos del perfil nunca se sugieren, salvo que uno más nuevo los sustituya.

### Último uso de cada recuerdo

La terminal y la app web anotan cuándo se usó cada recuerdo como contexto. Solo números de
recuerdo y fechas (nunca el contenido), en `~/elton/datos/memoria_uso.json` (permisos 0600).
Se escribe como mucho cada 10 minutos y al cerrar Elton; si Elton se apaga de golpe se pierden
como mucho esos 10 minutos de anotaciones. Las pruebas no escriben nada.

### Respaldos

Cada vez que se guarda o borra un recuerdo se hace una **copia completa** de la memoria
(la de justo antes del cambio) en `~/elton/datos/memoria.json.backups/` [C]. Desde el
2026-12-09 (rama `memoria-respaldos`) se conservan **las 20 más nuevas** (`MAX_RESPALDOS`) [C]:

- Una copia vieja **solo se borra si ya hay 20 copias más nuevas y válidas** (regla de
  seguridad del proyecto). «Válida» = archivo normal, privado (0600), **con contenido** y cuya SHA-256
  coincide con la que lleva en el nombre [C].
- Antes de borrar nada se comprueba que la copia **recién escrita** existe, tiene contenido y su
  huella es correcta; si no, no se borra ninguna [C].
- Las copias dañadas no cuentan como buenas; si están entre las más nuevas no se borran (quedan
  para revisarlas) [C]. Nunca se siguen enlaces ni se tocan archivos con otro nombre [C].
- La rotación ocurre después de confirmar el guardado: si falla, el guardado sigue siendo
  válido y como mucho quedan más copias de la cuenta [C].
- Cada copia se comprueba una vez por arranque; luego solo si su archivo cambia [C].

Medido con 10 000 recuerdos sintéticos (~4,3 MB por copia) [C]: 30 guardados → antes 30 copias
(129 MB), ahora 20 (86 MB, y ya no crece). Guardar un recuerdo pasa de ~0,14 s a ~0,18 s
(mediana; la primera rotación, que comprueba las 20 copias, 0,34 s).

Las 20 copias cubren los **últimos 20 cambios**, no un tiempo fijo: un día con muchos cambios
puede dejar solo copias de ese día [I]. La copia externa semanal (USB) sigue siendo la copia de
largo plazo. `/memoria estado` muestra cuántas copias hay y cuánto ocupan.

### `/olvidar` y las conversaciones guardadas

Qué hace hoy `/olvidar <número>` (`nucleo/elton.py`, `procesar_comando`) [C]:

1. Pide a Elton Control `memoria.olvidar`; Control lo registra.
2. Borra el recuerdo de `memoria.json` (con su copia previa en respaldos) y su fecha de uso.
3. Vacía el historial de **la conversación actual** y vuelve a leer el perfil en ella.

Lo que **no** hace (revisado en el código, 2026-12-09):

- [I] **Conversaciones guardadas** (`~/elton/datos/web/conversaciones/<id>.json`): guardan lo que
  se vio en pantalla, incluido lo que dijiste («Me llamo…») y la propuesta de Elton
  («¿Lo guardo así? «El dueño…»»). Al reabrir una, `_reconstruir_historial`
  (`web/servidor.py`) devuelve los últimos intercambios al modelo: **el dato olvidado puede volver
  al contexto** como parte de la charla (no como recuerdo).
- [I] **Otras conversaciones abiertas** (hasta 3 en la app): conservan su historial y su perfil
  ya leído, con el dato olvidado, hasta que se reinician.
- [I] **Respaldos**: el dato sigue en las copias hasta que salgan de las 20 más nuevas
  (20 cambios después).

Hoy, para borrarlo del todo: `/olvidar <número>` y después borrar en «Conversaciones
anteriores» las conversaciones donde lo dijiste (borra la conversación completa).

**Propuesta [P]** (no implementada: no es simple, toca la app web y borra datos únicos):

1. Antes de borrar, Control guarda en RAM el texto del recuerdo (nunca en el registro).
2. Tras borrar, se buscan en las conversaciones guardadas sus palabras importantes (mismas
   reglas que `limpieza_memoria`). Ojo: el dato se guarda en tercera persona («El dueño se
   llama…») y tú lo dijiste en primera («me llamo…»), así que la búsqueda exacta falla [I].
3. Elton **solo lista** títulos y fechas: «Aparece en 2 conversaciones guardadas: …
   ¿Las borro?». Nada se borra sin tu «sí» (propuesta pendiente de Control, 2 minutos).
4. Con el «sí», se borran conversaciones completas (no se editan mensajes) por el camino que ya
   existe (`borrar_guardada`), que rechaza las abiertas; las abiertas se reinician.
5. Además, `/olvidar` debería vaciar el historial y el perfil de **todas** las conversaciones
   abiertas, no solo la actual (cambio pequeño, también pendiente de autorización).

## Límites de la v1

- Solo español y frases sencillas; el filtro previo es prudente y dejará pasar datos
  dichos de forma rara (entonces usa `/recordar perfil: …`).
- La propuesta caduca a los 2 minutos (regla general de Control).
- Si el perfil crece mucho, solo los 12 datos más antiguos (600 caracteres) van siempre en
  el contexto; el resto sigue disponible por búsqueda.
- Cada extracción cuesta una llamada corta al modelo (unos segundos en la tableta) y hace
  que el siguiente turno relea la conversación (el motor guarda una sola conversación en
  caché).
