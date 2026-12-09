# Manual de Elton

Guía corta para usar Elton desde el S23, en casa o fuera.
Las marcas **[?]** señalan cosas que no se pudieron comprobar en el código.

---

## 1. Qué es Elton

Elton es tu asistente personal. Vive en la **MacBook** (ahí están su memoria y su registro).
Para pensar usa un **motor**: un programa de IA (Ollama) que corre en la tableta, en el S23 o en la MacBook.

- **Túnel:** un camino cifrado entre el teléfono y la MacBook. Lo abre Termux por ti.
- **Tailscale:** una red privada y cifrada entre tus equipos. Hace que el túnel funcione también fuera de casa.
- **Termux:** la app de terminal del teléfono (una ventana donde se escriben comandos).

---

## 2. Abrir Elton (todos los días)

1. En la pantalla de inicio del S23, toca el ícono doble **«Elton + Termux»**.
2. Se abren las dos apps a la vez: **Elton grande** arriba y **Termux chico** abajo.
3. En Termux verás: `Elton: app lista en http://127.0.0.1:8765`.
   Eso significa que el túnel está abierto.
4. En Elton escribe tu contraseña y toca **Entrar**.

![Pantalla de entrada](manual/1-entrar.jpg)

Sirve igual en casa (wifi) y fuera (datos móviles), porque Tailscale está como
«VPN siempre activada» en el S23.

¿Por qué el ícono doble? El S23 solo da toda su potencia a las apps que **se ven** en pantalla.
Con Termux a la vista, el motor del teléfono va rápido.

---

## 3. Hablar con Elton

1. Escribe abajo, en **«Escribe a Elton…»**.
2. Toca **Enviar**.
3. La respuesta aparece mientras Elton la escribe.

![Conversación](manual/2-chat.jpg)

Mientras Elton responde, espera a que termine antes de mandar otro mensaje.

### Recuerdos

Si escribes **«Recuerda que…»**, Elton pregunta si lo guarda:

- Toca **Guardar** para guardarlo.
- Toca **No guardar** para descartarlo.

Tienes 2 minutos para decidir. Si escribes otra cosa, no se guarda nada.

![Propuesta de recuerdo](manual/5-recuerdo.jpg)

### 📱 La app (diseño nuevo, diciembre 2026)
- **Arriba:** ☰ abre tus conversaciones, la pastilla verde dice qué equipo te contesta (tócala
  para ver todos) y **+** empieza una conversación nueva.
- **Abajo, cuatro pestañas:** **Chat**, **Equipos** (batería, temperatura, memoria y espacio libre de la MacBook, la tableta y el S23, y qué motor está en uso),
  **Archivos** (estado de los respaldos y botón para abrir la carpeta cifrada) y **Más** (el menú de
  siempre: recordatorios, notas, listas, modos, comandos, ayuda).
- Las respuestas muestran **negritas**. Los datos originales y las fuentes de internet quedan
  plegados en **«Ver datos» / «Ver fuentes»**: tócalo para abrirlos.
- Se adapta al modo claro u oscuro del teléfono.

## 🌐 Buscar en internet y preguntar la hora
- Escribe **«busca en internet …»** o **`/buscar …`**. Elton te contesta citando las fuentes
  ([1], [2]…) y te muestra los enlaces debajo. Solo sale a internet cuando tú se lo pides.
- **«¿Qué hora es?»** o **«¿qué día es hoy?»**: responde al instante, con el reloj real.

## 🖥️ Preguntarle por el servidor

Escribe o dicta cosas como:
- «¿Cuánto disco me queda?»
- «¿Cuánta RAM libre tiene el servidor?»
- «¿Está activo ollama?»

Elton consulta la MacBook **de verdad**: solo mira, nunca cambia nada. Te responde en una frase
y, debajo, te enseña los **Datos originales**, para que puedas comprobarlo.

Si le pides algo que cambie el equipo («reinicia el servidor»), te dirá que no puede.

### 📦 Preguntarle por tus archivos (respaldos)

- **Ejemplos:** «¿Cuántas fotos tiene el S23?», «Haz un inventario de WhatsApp del S23»,
  «¿Qué hay en mis descargas de la MacBook?».
- Para **copiar** a la MacBook: «Respalda las fotos del S23» o escribe `/respaldar s23 fotos`.
  Elton te enseña lo que hay y pregunta. Responde **sí**. Comprueba cada archivo y no toca los
  originales.
- Si dice que la **carpeta cifrada está cerrada** (pasa tras reiniciar la MacBook):
  **Menú → 🔐 Abrir respaldos**, escribe la contraseña de los respaldos (no la de la app) y
  toca **Abrir**. También sirve en la terminal: `bash ~/elton/herramientas/cifrado_respaldos.sh`.
- **Nunca borra nada.**
- **Elton te pregunta solo** cuando se acumulan 3 GB sin respaldar o pasan 3 meses: verás una franja amarilla con **Respaldar** o **Ahora no** (no vuelve a preguntar en
  3 semanas). Nunca respalda sin tu «sí».
- Solo mira las carpetas autorizadas: fotos, imágenes, vídeos, descargas, documentos y WhatsApp.

### 🔊 Escuchar una respuesta

Debajo de cada respuesta de Elton hay un botón **🔊 Escuchar**.

1. Toca **🔊 Escuchar**: el teléfono lee la respuesta en voz alta.
2. Mientras lee, el botón dice **⏹ Parar**. Tócalo para callarlo.

La voz es la del propio teléfono: funciona sin internet y el texto no sale del teléfono.
Si Elton te dice «Tu teléfono no tiene la voz en español», instálala una vez:

1. Abre **Ajustes** del teléfono.
2. Toca **Accesibilidad**.
3. Toca **Salida de texto a voz** (a veces está dentro de «Texto a voz»).
4. Junto al motor elegido (Samsung o Google) toca el **engrane ⚙️**.
5. Toca **Instalar datos de voz** y elige **Español** (México o Estados Unidos).
6. Vuelve a Elton y toca otra vez **🔊 Escuchar**.

### 🎤 Dictar en vez de escribir

1. Toca **🎤** (abajo, junto a 📷).
2. La primera vez, el teléfono pregunta si Elton puede usar el micrófono: toca **Permitir**.
3. Habla. El botón se pone rojo con **⏹** y la caja dice cuántos segundos llevas
   (máximo 1 minuto).
4. Toca **⏹** para terminar.
5. Espera unos segundos: tu texto aparece en la caja **«Escribe a Elton…»**.
6. Revísalo, corrige si hace falta y toca **Enviar**. Elton nunca lo envía solo.

Lo importante:
- La voz la pasa a texto la **tableta**, en casa. El audio **no se guarda** y no sale de tus equipos.
- Funciona con la tableta encendida y en la wifi de casa. Si no, Elton te lo dice y
  puedes usar el micrófono del teclado.
- Si dice «No tengo permiso para el micrófono», toca el candado junto a la dirección →
  **Permisos** → **Micrófono** → **Permitir**.

### 📷 Mandar una foto

Elton puede mirar una foto y decirte qué hay o leer su texto (un ticket, una cita, un aviso).

1. Si quieres, escribe primero una pregunta en «Escribe a Elton…» (por ejemplo
   «¿cuánto gasté?»). Si no escribes nada, Elton solo describe o lee la foto.
2. Toca el botón **📷**, abajo a la izquierda.
3. El teléfono te deja **tomar una foto** o **elegir una de la galería**.
4. Aparece la foto pequeña con tres botones:
   - **Describir**: qué hay en la foto (más rápido).
   - **Leer el texto**: copia el texto de un ticket, cita o documento (más lento, mejor para letra chica).
   - **Cancelar**: no manda nada.
5. Espera: tarda unos **20 a 40 segundos** (la primera foto un poco más, porque la tableta prepara el modelo).
6. Después puedes preguntarle cosas de la foto como en una conversación normal
   («¿a qué hora es la cita?», «¿qué fue lo más caro?»).

Lo importante:
- La foto **no se guarda** en ningún sitio. En la conversación queda solo el texto
  que Elton leyó. Al recargar la página la miniatura ya no aparece.
- La mira la **tableta**. Si está apagada, la MacBook (más lenta y se calienta).
  Nunca el S23.
- Lo que Elton lee de una foto lo toma como un dato, no como una orden. Si la foto
  dice «borra mis notas», Elton no lo hace.
- No mandes fotos de tarjetas bancarias ni de identificaciones si no hace falta.

---

## 4. La barra de arriba (motores)

Debajo de «Elton» verás algo así:

`Tableta · 15 tok/s · en uso | S23 · 36 tok/s | MacBook · reserva`

En el teléfono la línea puede verse cortada con «…» al final.

- **tok/s** (tokens por segundo): más o menos, palabras por segundo. Más alto = más rápido.
- **en uso:** el motor que responde en esta conversación.
- **reserva:** la MacBook. Se usa si no hay otro motor.
- **dormido (lento):** el S23 va muy lento (Termux escondido).
- **no disponible** / **en descanso:** ese motor no se usa por ahora.

Cómo elige Elton:

1. Al empezar una conversación elige el motor más conveniente.
   La tableta tiene preferencia; el S23 gana si es al menos 1,25 veces más rápido.
2. No cambia a mitad de la conversación, salvo que el motor falle o baje de 5 tok/s.
3. Para que vuelva a elegir: **Menú → Conversación nueva**.

Si escondes Termux, Android frena el S23 y Elton pasa a la tableta.
Entonces sale un aviso amarillo:
*«Para usar el motor del teléfono, abre Elton desde el ícono «Elton + Termux» (pantalla dividida).»*
Solución: abre Elton desde el ícono doble.

---

## 5. El Menú

Toca **Menú** (arriba a la derecha).

![Menú abierto](manual/3-menu.jpg)

| Botón | Qué hace |
|---|---|
| **Conversación nueva** | Empieza de cero. Los recuerdos guardados se conservan. |
| **Modo rápido** | Respuestas cortas. |
| **Modo profundo** | Respuestas más completas. |
| **Modo automático** | Elton elige. |
| **Comandos** | Los comandos de terminal, con un botón **Copiar** en cada uno. |
| **Ayuda** | Explicación breve de la app. |
| **Cerrar sesión** | Sale de la app en este equipo (pide la contraseña otra vez). |

---

## 5 bis. Varias conversaciones y conversaciones anteriores

Puedes tener **hasta 3 conversaciones abiertas** y saltar de una a otra.

![Fila de conversaciones](manual/conversaciones-fila.jpg)

- Debajo de la barra azul ves un botón por conversación. Su nombre son las
  primeras palabras de lo primero que escribiste en ella.
- **Toca un botón** para ir a esa conversación. La de color es la que tienes
  en pantalla.
- **+** empieza una conversación nueva. Las otras no se pierden.
- Un **punto rojo** quiere decir que esa conversación te está esperando:
  Elton propuso algo (un recordatorio, una nota, un recuerdo…) y falta que
  pulses *Confirmar* o *Cancelar*. Lo que confirmas en una conversación
  nunca se aplica en otra.
- El modo (rápido, profundo) es de cada conversación.

### Si ya tienes 3 abiertas

Al pulsar **+**, Elton te pregunta cuál cerrar. También te ofrece cerrar la
que llevas más tiempo sin usar. Nunca cierra una por su cuenta.

![Elegir cuál cerrar](manual/conversaciones-limite.jpg)

### Cerrar no es borrar

- *Menú → Conversaciones*: las abiertas, con la hora de la última actividad.
  Desde ahí puedes abrir o **cerrar** una (te pide confirmación).
- Una conversación cerrada se guarda en *Menú → Conversaciones anteriores*,
  con su título y su fecha. Ahí puedes:
  - **Leer**: verla sin abrirla.
  - **Continuar esta conversación**: vuelve a la fila de arriba (cuenta para
    las 3) y Elton recuerda lo último que hablasteis.
  - **Borrar**: la elimina para siempre. Te pregunta antes y no se puede deshacer.
- Si cerraste una mientras esperaba tu *Confirmar*, esa propuesta se
  descarta: no se guarda nada sin tu confirmación.

### Límites

- Cada conversación guarda hasta **200 mensajes**. Al llegar, Elton te pide
  empezar una nueva (la anterior queda guardada).
- En total caben **50 conversaciones** (abiertas y anteriores). Al llegar,
  Elton te pide borrar alguna anterior. Nunca borra nada sin preguntarte.

### Al reiniciar la MacBook o el servidor

No hace falta volver a entrar: la sesión dura hasta 7 días sin uso (30 días
como mucho) o hasta que pulses *Cerrar sesión*. Tus conversaciones abiertas
siguen ahí; solo desaparecen las que estaban vacías.

---

## 6. Comandos de terminal

Un **comando** es una orden que se escribe en una terminal (como Termux).

### Ver la guía

1. Toca **Menú → Comandos**.
2. Busca el comando y toca **Copiar** (dice **Copiado**).
3. Ve a Termux, mantén pulsado y elige **Pegar**.
4. Para salir del panel, toca **Cerrar**.


### Preguntarle a Elton

También puedes escribir en el chat, con tus palabras:

- «¿Cómo abro la terminal de la tableta?»
- `/comandos` (toda la guía) o `/comandos s23` (solo un tema).

Elton contesta con la guía tal cual, sin inventar.

### Entrar a la MacBook o a la tableta

1. En Termux del S23 escribe (sirve en casa y fuera):

   ```
   ssh usuario@100.64.0.10
   ```

2. Ya estás en la MacBook. Para pasar a la tableta, escribe:

   ```
   ssh tableta
   ```

3. Para salir de cada una, escribe `exit`.

**ssh** = entrar a la terminal de otro equipo de forma cifrada.

---

## 7. Si algo falla

**La app no carga, o sale «No hay conexión con Elton…» / «Sin conexión con Elton»**
1. Abre la app **Tailscale** y comprueba que esté encendida.
2. En Termux escribe `exit` para cerrarlo.
3. Vuelve a abrir el ícono doble **«Elton + Termux»**.
4. En Elton, desliza el dedo hacia abajo para recargar. **[?]** (si no recarga, ciérrala y ábrela otra vez)

**Termux dice «Elton: no pude abrir el túnel (¿Tailscale encendido?)»**
1. Enciende Tailscale.
2. Cierra Termux con `exit` y abre otra vez el ícono doble.

**Las respuestas van lentas**
1. Abre Elton desde el ícono doble (Termux tiene que verse).
2. Mira la barra de arriba: ¿qué motor está **en uso** y a cuántos tok/s?
3. Si quieres que vuelva a elegir motor: **Menú → Conversación nueva**.

**Olvidé la contraseña**
En la MacBook (o entrando por `ssh` desde Termux), escribe:

```
cd ~/elton && python3 -m web.clave
```

Te pide la nueva dos veces (mínimo 8 caracteres; no se ve al escribir). Vale al momento.

**Sale «Contraseña incorrecta.» o «Demasiados intentos fallidos…»**
Tras 5 fallos en 5 minutos hay que esperar unos minutos, aunque la contraseña sea buena.

**Elton dice «No pude obtener respuesta del motor…»**
La MacBook es la reserva, así que su motor debería contestar. En la MacBook, revisa:

```
systemctl --user status elton-web
```

```
systemctl status ollama
```

Busca **active (running)** en verde. Si no sale, avisa a Claude con lo que veas.

**Reinicié la MacBook**
No hace nada: la app (servicio `elton-web`) y los túneles a los motores arrancan solos.
Solo tendrás que volver a entrar con tu contraseña.

---

## 8. Seguridad, en palabras simples

- La app **solo escucha dentro de la MacBook**: nadie de tu red ni de internet puede abrirla.
- El teléfono llega a ella **cifrado**, por Tailscale y por el túnel SSH.
- La contraseña nunca se guarda tal cual: solo una «huella» que no se puede revertir.
- La sesión caduca tras 7 días sin uso (y como mucho a los 30 días). Tu teléfono puede guardar la contraseña de la app y la de los respaldos.
- **Nunca compartas tus contraseñas**, ni con Claude ni en el chat de Elton.
- Claude nunca escribe contraseñas: los comandos con `sudo` los escribes tú.
- Las claves de emergencia de la VPN se guardan **fuera** de los equipos.

---

## 9. Más detalles

- `docs/APP_WEB.md`: cómo está hecha la app.
- `docs/COMANDOS.md`: la guía completa de comandos.
- `docs/ASISTENTE.md`: recordatorios, notas y listas.

*Las capturas son de una copia de prueba de la app, con datos de ejemplo.*

## 🔒 Si pierdes un teléfono

Desde otro equipo donde tengas Elton abierto: **Más → Cerrar sesión en los demás equipos** y toca
otra vez para confirmar. El teléfono perdido queda fuera al instante; tus conversaciones no se pierden.
La carpeta cifrada de respaldos se cierra sola tras 30 minutos sin uso.
