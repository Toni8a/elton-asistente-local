# Comandos de Elton

Los comandos de terminal que necesitas, siempre a mano. Copia el que quieras y pégalo en la terminal.
También los ves en Elton con /comandos (por ejemplo /comandos s23) y en la app web, en Menú → Comandos.
Las marcas [?] señalan datos que Claude no pudo comprobar desde el código de Elton.

<!-- Las líneas «claves» de cada sección son palabras que Elton usa para encontrarla cuando le preguntas. Escríbelas sin tildes. -->

## Abrir terminales desde el S23 (Termux)
<!-- claves: terminal ssh consola abr entrar entro conect macbook tableta s23 termux -->

Entrar a la MacBook desde Termux del S23:

```bash
ssh usuario@100.64.0.10
```

Entrar a la tableta: primero entra a la MacBook (comando de arriba) y luego escribe:

```bash
ssh tableta
```

Entrar al S23 desde la MacBook:

```bash
ssh s23
```

Fuera de casa: usa Tailscale (sección siguiente).

## Buscar en internet
- `/buscar precio del dólar hoy`, o escribe «busca en internet …», «búscame … en google»
  o «investiga …».
- Elton **solo** manda texto a internet cuando se lo pides así; nunca por su cuenta.
- Busca en DuckDuckGo (sin cuenta ni rastreo), lee los 5 primeros resultados y te
  responde citando la fuente con [1], [2]… Debajo verás las **Fuentes** para comprobarlo.

## Fecha y hora
- «¿Qué hora es?», «¿qué día es hoy?»: responde al instante con el reloj de Elton.
- Si preguntas algo con fechas («¿cuántos días faltan para Navidad?»), Elton le pasa
  al modelo la fecha y hora reales.

## Respaldos y carpeta cifrada
<!-- claves: respaldo respaldar copia backup cifrada cifrado gocryptfs abrir carpeta cerrada fotos -->

Lo fácil: en la app, **Menú → 🔐 Abrir respaldos** y escribe la contraseña de los respaldos.

Desde la terminal de la MacBook (también desde Termux del S23 entrando primero con `ssh`):

```bash
bash ~/elton/herramientas/cifrado_respaldos.sh
```

Respaldar desde el chat de Elton (pregunta antes de copiar):

```text
/respaldar s23 fotos
```

Equipos: `s23`, `tableta`. Carpetas: `fotos`, `imagenes`, `videos`, `descargas`, `documentos`, `whatsapp`.

## Desde fuera de casa (Tailscale)
<!-- claves: fuera casa remoto vpn tailscale datos moviles calle trabajo -->

Requisito: la app Tailscale del S23 encendida.

Entrar a la terminal de la MacBook desde cualquier lugar:

```bash
ssh usuario@100.64.0.10
```

Abrir la app de Elton desde fuera (en Termux; luego http://127.0.0.1:8765 en Chrome):

```bash
ssh -N -L 8765:127.0.0.1:8765 usuario@100.64.0.10
```

Ver los equipos de tu red de Tailscale (en la MacBook):

```bash
tailscale status
```


## App web
<!-- claves: app web navegador chrome pagina contrasena clave servidor tunel abr -->

En el S23, abre el túnel en Termux (se queda abierto mientras Termux viva):

```bash
ssh -N -L 8765:127.0.0.1:8765 usuario@100.64.0.10
```

Después abre http://127.0.0.1:8765 en Chrome. En la MacBook, abre directamente http://127.0.0.1:8765 en el navegador.

Poner o cambiar la contraseña de la app (en la MacBook):

```bash
cd ~/elton && python3 -m web.clave
```

Arrancar el servidor a mano (se para con Ctrl+C):

```bash
cd ~/elton && python3 -m web.servidor
```

Opcional, para que arranque solo con la MacBook (servicio de usuario, sin sudo; instalado y activo desde 2026-12-08). Son cuatro pasos, una vez:

```bash
mkdir -p ~/.config/systemd/user
```

```bash
cp ~/elton/herramientas/elton-web.service ~/.config/systemd/user/
```

```bash
systemctl --user daemon-reload
```

```bash
systemctl --user enable --now elton-web
```

Ver si el servicio de la app funciona:

```bash
systemctl --user status elton-web
```

Ver los avisos del servicio de la app:

```bash
journalctl --user -u elton-web
```

## Elton en la terminal
<!-- claves: elton terminal arranc empez chat -->

Abrir Elton en la terminal de la MacBook:

```bash
cd ~/elton && python3 nucleo/elton.py
```

Comandos que se escriben dentro de Elton (no en la terminal normal):

- /motores: qué motores hay, si están disponibles, su velocidad y cuál está en uso.
- /modo: muestra el modo; /modo rapido, /modo profundo o /modo auto lo cambian.
- /memoria: lista los recuerdos guardados.
- /perfil: lo que Elton sabe de ti (tu perfil). Más en la sección «Tu perfil y la memoria».
- /recordar <texto>: guarda un recuerdo sin preguntar (admite «categoría: texto»).
- /olvidar <número>: borra ese recuerdo y reinicia la conversación.
- /limpiar: empieza la conversación de cero (los recuerdos se conservan).
- /rendimiento [días]: velocidad y esperas de cada motor (7 días si no pones número).
- /comandos [tema]: esta guía (por ejemplo /comandos tableta).
- Recordatorios, notas y listas (/recordatorios, /notas, /listas…): sección «Asistente: recordatorios, notas y listas».
- /salir: cierra Elton (en la app web se usa Menú → Cerrar sesión).

## Asistente: recordatorios, notas y listas
<!-- claves: asistente recordatorio recuerdame aviso nota notas apunta anota lista listas compras super hecho borrar -->

Se escriben dentro de Elton (terminal o app web), no en la terminal normal. Todo lo que guarda, marca o borra te pregunta antes: contesta «sí» (o pulsa Confirmar) para hacerlo.

- /recordatorios: tus recordatorios pendientes, con su fecha.
- /recordatorio <cuándo> <texto>: por ejemplo /recordatorio mañana 9:00 llamar al dentista.
- /hecho <número>: marca ese recordatorio como hecho.
- /notas: tus notas. /nota <texto>: guarda una nota.
- /listas: tus listas. /lista compras: muestra la lista «compras».
- /lista compras + leche, huevos: añade a la lista (sepáralos con comas).
- /hecho compras <número>: quita ese elemento de la lista.
- /borrar recordatorio <número>, /borrar nota <número>, /borrar lista <nombre>: borra (no se puede deshacer).
- /asistente: este resumen.

Cuándo: «hoy 21:00», «mañana 9:00», «pasado mañana 9 pm», «en 20 minutos», «el viernes 18:30», «15/12 10:00». Con dos puntos es reloj de 24 h; «a las 9» sin am/pm se pregunta. Más en docs/ASISTENTE.md.

También puedes pedirlo con tus palabras: «Recuérdame mañana a las 9 am llamar al dentista» o «Apunta leche y huevos en la lista de compras».

## Tu perfil y la memoria
<!-- claves: perfil memoria recuerdo recuerdos aprend olvid nombre llamo capacidad llena limpiar -->

Se escriben dentro de Elton (terminal o app web), no en la terminal normal.

- /perfil: lo que Elton sabe de ti (tu nombre, cómo quieres que te llame, tu trabajo, tus gustos…).
- /recordar perfil: El dueño se llama Mateo y prefiere que le digan Teo. Guarda un dato en tu perfil sin preguntar.
- /memoria: todos los recuerdos guardados, con su número.
- /olvidar <número>: borra ese recuerdo (también uno del perfil).
- /memoria estado: cuántos recuerdos hay (por categoría), cuánto ocupan y cuánto queda de la capacidad recomendada.
- /memoria limpiar: lista de recuerdos que podrías borrar (repetidos, datos del perfil ya sustituidos, sin usar en más de un año). No borra nada: tú borras con /olvidar <número>.

Cuando le cuentas algo de ti («Me llamo Mateo, dime Teo»), Elton te pregunta después de responder:
«Aprendí algo de ti. ¿Lo guardo en tu perfil así?». Nada se guarda sin tu «sí» (o el botón Guardar).
Más en docs/MEMORIA_AUTOMATICA.md.

## Motor del S23 y de la tableta (Ollama en Termux)
<!-- claves: motor ollama termux s23 tableta reinici arranc lento velocidad rapid -->

Al abrir Termux en el S23 arrancan solos sshd y ollama (lo hace ~/.bashrc).

Reiniciar ollama en el S23 o en la tableta (en su Termux):

```bash
~/reiniciar_ollama.sh
```

Ver si ollama está corriendo (si sale un número, sí):

```bash
pgrep -x ollama
```

Consejo: con Termux a la vista (ventana emergente, o el par de apps «Elton grande + Termux chico») el S23 va rápido.
Con Termux escondido va a unos 4 tok/s y Elton cambia solo a la tableta.

## Túneles de la MacBook a los motores
<!-- claves: tunel systemctl motor tableta s23 reinici -->

Ver cómo están los túneles hacia la tableta y el S23:

```bash
systemctl --user status elton-tunel-tableta elton-tunel-s23
```

Reiniciar el túnel del S23 (para la tableta, cambia s23 por tableta):

```bash
systemctl --user restart elton-tunel-s23
```

## Ollama de la MacBook
<!-- claves: ollama macbook modelo -->

Ver si el servicio de Ollama funciona:

```bash
systemctl status ollama
```

Ver los modelos instalados:

```bash
ollama list
```

Ver qué modelo está cargado ahora en memoria:

```bash
ollama ps
```

## Batería de la MacBook
<!-- claves: bateria carga macbook -->

Ver el porcentaje de batería:

```bash
cat /sys/class/power_supply/BAT0/capacity
```

Ver el límite de carga (debería decir 85):

```bash
cat /sys/class/power_supply/BAT0/charge_control_end_threshold
```

Hay aviso al llegar a 25 % y a 15 % (~/.local/bin/elton-aviso-bateria, cada 2 minutos).

## Temperatura de la MacBook
<!-- claves: temperatura calor caliente macbook -->

Ver las temperaturas (en milésimas de °C: 45000 son 45 °C):

```bash
cat /sys/class/thermal/thermal_zone*/temp
```

## Pruebas de Elton
<!-- claves: prueba test unittest -->

Pasar todas las pruebas de Elton:

```bash
cd ~/elton && python3 -B -m unittest discover -s pruebas -q
```

## Seguridad
<!-- claves: sudo seguridad contrasena -->

Claude nunca escribe contraseñas.
Los comandos con sudo los escribe siempre el dueño.

## 🗺️ Lugares en la Ciudad de México (sin internet)

Pregunta con naturalidad o usa el comando:

- «¿Dónde hay una farmacia cerca de Coyoacán?»
- «¿Cuál es el metro más cercano a Polanco?»
- `/mapa cajero cerca de Zócalo`

Elton busca en un mapa guardado en el servidor (OpenStreetMap, ~38 000 lugares: farmacias,
hospitales, metro, Metrobús, bancos, tiendas, restaurantes, colonias…). La pregunta **no sale
de casa**. Para actualizar el mapa: `python3 herramientas/mapas_cdmx.py`.
Datos © colaboradores de OpenStreetMap (licencia ODbL).

