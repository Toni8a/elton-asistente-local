# Recuperación manual de memoria persistente

Este procedimiento es manual y no se ejecuta al iniciar Elton. SHA-256 permite
detectar corrupción accidental; no autentica un respaldo frente a alguien que
pueda reemplazar el archivo y renombrarlo con otro digest. La limpieza de
temporales está protegida contra escritores que respeten `flock`; no es una
frontera frente a un actor con permiso para escribir en el directorio.

## Procedimiento

1. Detén Elton y confirma que no quedan procesos que escriban memoria. No uses
   `sudo` para esta operación; ejecuta los pasos como el propietario de los datos.
2. Comprueba que la memoria dañada es un archivo regular, no un enlace simbólico.
   Conserva una copia con nombre nuevo, sin sobrescribir una copia anterior. Para
   un archivo regular, como usuario propietario, puedes usar:

   ```bash
   cp --no-clobber --no-dereference --preserve=mode,timestamps -- \
     ~/elton/datos/memoria.json \
     ~/elton/datos/memoria.json.corrupto-AAAAMMDD-HHMMSS
   ```

   Verifica que la copia nueva exista antes de seguir. Si el archivo es un enlace,
   el directorio no es privado o hay dudas sobre cuál es el respaldo correcto,
   detente y pide revisión.
3. Elige un `.bak` del directorio `datos/memoria.json.backups` y verifica su ruta
   con `memoria.verificar_respaldo(ruta)`. Si devuelve `False`, no lo restaures.
4. Con Elton todavía detenido, ejecuta el siguiente script desde el entorno
   Python del proyecto, sustituyendo `RUTA_DEL_RESPALDO` por la ruta absoluta
   del respaldo elegido:

   ```python
   import hashlib
   import re
   import sys
   from pathlib import Path

   sys.path.insert(0, str(Path.home() / "elton" / "nucleo"))
   import memoria

   respaldo = Path("RUTA_DEL_RESPALDO")
   if not memoria.verificar_respaldo(respaldo):
       raise RuntimeError("Respaldo inválido; no se restauró nada")

   with memoria._bloquear_escrituras():
       directorio_fd = memoria._ESTADO_BLOQUEO.directorio_fd
       respaldos_fd = memoria._directorio_respaldos_fd(directorio_fd, crear=False)
       try:
           contenido = memoria._leer_bytes_en_directorio(
               respaldos_fd, respaldo.name, privado=True
           )
       except BaseException as error:
           memoria._cerrar_descriptor(
               respaldos_fd, error, "directorio de respaldos"
           )
           raise
       else:
           memoria._cerrar_descriptor(
               respaldos_fd, contexto="directorio de respaldos"
           )

       coincidencia = re.fullmatch(
           rf"{re.escape(memoria.ARCHIVO_MEMORIA.name)}\.\d+\.([0-9a-f]{{64}})(?:\.\d+)?\.bak",
           respaldo.name,
       )
       memoria._decodificar_memoria(contenido)
       if coincidencia is None or hashlib.sha256(contenido).hexdigest() != coincidencia.group(1):
           raise RuntimeError("El respaldo cambió o no coincide con su digest")

       memoria._reemplazar_memoria_atomico(contenido, directorio_fd)
       memoria._ESTADO_BLOQUEO.confirmado = True
   ```

5. Confirma que Elton puede cargar la memoria y que el archivo dañado conservado
   sigue disponible. No borres esa copia ni ningún `.bak` como parte de este
   procedimiento.

El test `test_recuperacion_manual_de_respaldo_solo_con_memoria_sintetica` prueba
el mismo flujo con archivos temporales: verifica el respaldo, conserva una copia
del JSON dañado, vuelve a validar hash y esquema bajo el bloqueo y reemplaza
atómicamente solo la memoria sintética.
