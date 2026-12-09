# Respaldos de los teléfonos a la MacBook

**Decisiones del dueño (2026-12-09):**
- Los respaldos son la siguiente prioridad.
- Carpetas autorizadas: las de abajo.
- Cifrar la carpeta de respaldos antes de copiar.
- Borrar del teléfono nunca es automático.


## Carpetas autorizadas (lista cerrada, en el código)

| Nombre | En el S23 y la tableta (`/storage/emulated/0/…`) | En la MacBook (`~/…`) |
|---|---|---|
| fotos | `DCIM` (cámara y capturas) | — |
| imagenes | `Pictures` | `Imágenes` |
| videos | `Movies` | `Vídeos` |
| descargas | `Download` | `Descargas` |
| documentos | `Documents` | `Documentos` |
| whatsapp | `Android/media/com.whatsapp/WhatsApp/Media` | — |

- Una carpeta nueva se añade solo con un cambio de código revisado, en
  `nucleo/respaldos.py` y `control/lista_blanca.py`. Un test comprueba que las dos listas
  coinciden.
- **Se ignoran** los archivos y carpetas ocultos (que empiezan por `.`) y los enlaces.

## Fase 1: inventario (hecha el 2026-12-09) [C]

**Qué se le puede preguntar:**
- «¿Cuántas fotos tiene el S23?»
- «Haz un inventario de WhatsApp del S23»
- «¿Qué hay en mis descargas de la MacBook?»

**Cómo funciona:**
1. El motor propone `respaldo_inventario(equipo, carpeta)`, con valores de una lista cerrada.
2. Elton valida la propuesta.
3. Elton Control la decide (`respaldo.inventario`, R1, lectura de datos personales) y la
   registra.
4. En los teléfonos se ejecuta por SSH una orden **fija de solo lectura**:
   `find <carpeta> -type f -printf tamaño, fecha, ruta`.
   - La ruta sale de la tabla, nunca de un texto.
   - En la MacBook se usa `os.walk`.

**El resultado:** archivos, tamaño, fechas, tipos y subcarpetas. Lo calcula Python, no el modelo.

**Lo que no hace:**
- **No copia ni borra nada.**
- Si pides «respalda…», Elton aclara que por ahora solo cuenta.

**Prueba real del 2026-12-09:**

| Equipo · carpeta | Resultado |
|---|---|
| S23 · fotos | 28 archivos, 12,9 MB (27 capturas y 1 foto de cámara) |
| S23 · whatsapp | 13 archivos |
| S23 · descargas | no existe la carpeta |
| MacBook · descargas | 23 archivos, 188 MB |
| Tableta | sin permiso todavía (ver abajo) |

**Fallos de los modelos corregidos durante la prueba:**
- elegían «imagenes» en vez de «fotos»;
- **escribían la consulta como texto e inventaban cifras**: ahora Elton la reconoce y la hace
  de verdad;
- añadían la firma «[Tu nombre]».

**Pruebas automáticas:** `pruebas/test_respaldos.py`.

## Fase 2: copia verificada (hecha el 2026-12-09) [C]

**Cómo se pide:**
- «Respalda las fotos del S23», o el comando `/respaldar <s23|tableta> <carpeta>`.
- Elton muestra el inventario y **Control pregunta**: «¿Copio a la MacBook (carpeta cifrada)…?».
  Es R2: no se copia nada sin el «sí» del dueño.
- Si el modelo solo pidió el inventario pero el dueño dijo «respalda», se convierte en esta
  misma propuesta.

**Cómo funciona** (`nucleo/respaldos.py`, `copiar`):
1. **Fallar cerrado:** si la carpeta cifrada no está montada (`~/elton/respaldos`), no se copia
   y Elton dice cómo abrirla.
2. **Lote:** lo nuevo o cambiado según el manifiesto. Como mucho 500 MB o 2.000 archivos por
   vez; si queda más, se pide otra vez. Necesita al menos 2 GB libres de margen.
3. **Huellas:** `sha256sum` **en el teléfono**. La lista de nombres viaja por la entrada estándar,
   sin comillas ni posibilidad de inyección.
4. **Transferencia:** `tar -cf - --null -T -` por SSH, en una sola conexión. En la MacBook,
   cada archivo:
   - se escribe como `.part` mientras se calcula su SHA-256;
   - si la huella coincide, se renombra; si no, se borra el `.part` y se reintentará;
   - si ya existía una versión distinta, se conserva como `.anterior-<fecha>`.

   Se ignoran los miembros del tar que no se pidieron o con rutas fuera de la carpeta, y los
   nombres raros (`..`, rutas absolutas, caracteres de control).
5. **Manifiesto:** `~/elton/respaldos/_manifiestos/<equipo>-<carpeta>.json`, con archivo,
   tamaño, fecha, sha256 y fecha de copia. **Historial:** `~/elton/respaldos/_historial.jsonl`.
   Los dos dentro de la carpeta cifrada.
6. **En el teléfono solo se ejecutan órdenes de lectura:** `find`, `sha256sum` y `tar -c`.
   Los originales no se tocan.

**Prueba real del 2026-12-09:**
- S23 · whatsapp: 13 archivos (453 KB) copiados y verificados en 2 s. La comprobación a mano
  de una huella entre el teléfono y la MacBook coincidió.
- Al repetirlo: «no hay nada nuevo».
- En el disco solo se ven nombres y contenidos cifrados.

**Pruebas automáticas:** `pruebas/test_respaldos_copia.py`, con un teléfono simulado:
- huella mala → no se guarda y se reintenta;
- reanudación;
- tar malicioso;
- versión anterior conservada;
- carpeta cerrada;
- propuesta con «sí» y «no».

## Abrir la carpeta desde la app (2026-12-09) [C]
- **Menú → 🔐 Abrir respaldos** muestra si está abierta o cerrada. Si está cerrada, pide la
  contraseña de los respaldos.
- Ruta `POST /api/respaldos/abrir`, que exige sesión y origen. La contraseña va **por la
  entrada estándar** de `gocryptfs`: nunca en la línea de órdenes, en archivos ni en el registro.
  El campo se vacía al enviar.
- Los fallos cuentan para el **mismo límite de intentos** que la contraseña de la app.
- `gocryptfs` corre en su propia unidad de systemd (`systemd-run --user --scope`), así que
  reiniciar `elton-web` no cierra la carpeta.
- Probado con una carpeta cifrada desechable: contraseña mala → «incorrecta»; buena → abierta;
  la carpeta real no se tocó. Pruebas: `pruebas/test_abrir_respaldos.py`.

## Preguntar en vez de respaldar solo (decisión del dueño, 2026-12-09) [C]
- **No hay respaldos automáticos.** `VigilanteRespaldos` revisa cada 12 horas (la primera vez,
  2 minutos después de arrancar). Solo lee: hace el inventario y lo compara con el manifiesto.
- **Pregunta con una franja en la app** («📦 Fotos del S23: 900 archivos nuevos (3,2 GB) sin
  respaldar. ¿Los respaldamos?») si se cumple alguna de estas condiciones:
  - **3 GB o más** sin respaldar;
  - **90 días** (3 meses) desde el último respaldo con algo pendiente.
- **Si la carpeta cifrada está cerrada,** solo cuenta el tiempo.
- **Los botones:**
  - **Respaldar** manda `/respaldar <equipo> <carpeta>`, que propone, y tú dices «sí».
  - **Ahora no** deja de preguntar por esa carpeta durante **21 días**.
- **Estado:** `~/elton/datos/respaldos_avisos.json` (600). Solo guarda cifras y fechas, **nunca
  nombres de archivo**.
- **Pruebas:** `pruebas/test_respaldos_aviso.py`. Comprueban también que nunca llama a `copiar`.

## Pendiente [P]
- **Restaurar desde un manifiesto** (R2).
- Copia de la MacBook a la carpeta cifrada.
- Segunda copia en la tableta.
- **Borrar del teléfono:** R3, prohibido.

## Lo que tiene que hacer el dueño

### A. Dar permiso de archivos a Termux en la tableta (1 minuto)
1. En la tableta, abre **Termux**.
2. Escribe `termux-setup-storage` y pulsa Enter.
3. En el aviso, toca **Permitir**. Si te lleva a Ajustes, activa **«Permitir acceso para
   gestionar todos los archivos»** o **«Archivos y multimedia»** para Termux.
4. Si Termux pregunta algo con `(y/n)`, escribe `y`.

### B. Instalar Termux:API en la tableta y el S23 (opcional, 5 minutos)
Estado el 2026-12-09:
- S23: instalada y funcionando.
- Tableta: falta la app (el paquete `termux-api` ya está instalado dentro de Termux).

Sirve para que Elton pueda consultar la batería, la temperatura y el estado del teléfono.
1. Instala la app **Termux:API desde el mismo sitio donde instalaste Termux**, probablemente
   **F-Droid**. Si las dos apps vienen de sitios distintos, no funcionan juntas.
2. Avísame: yo instalo el paquete `termux-api` dentro de Termux por SSH.

### C. Cifrar la carpeta de respaldos (antes de la fase 2, unos 5 minutos)
Usa `gocryptfs`, gratuito y del repositorio de Debian. Solo cifra la carpeta de respaldos,
no el disco entero. **Un solo comando**, la primera vez y después de cada reinicio:

```bash
bash ~/elton/herramientas/cifrado_respaldos.sh
```

**La primera vez:**
1. Instala `gocryptfs`: te pide tu contraseña de `sudo`.
2. Crea la carpeta cifrada: te pide **una contraseña nueva** para los respaldos y muestra una
   **master key**. **Apunta las dos en papel.** No se las pases a nadie.
3. La abre.

**Después de un reinicio:** solo pide la contraseña de los respaldos.

**Si ya está abierta:** no hace nada.

Elton comprobará que la carpeta está abierta antes de copiar.
