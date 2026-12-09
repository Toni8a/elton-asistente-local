"""Archivos privados de la app web: sesiones de entrada y conversaciones.

Mismo patrón que web/clave.py: carpeta 700, archivos 600, escritura atómica
(archivo temporal + os.replace, nunca queda uno a medias), sin seguir
enlaces y con un tamaño máximo al leer. Todo vive en ~/elton/datos/web/:

- sesiones.json: las sesiones abiertas. Solo la huella SHA-256 del token de
  la cookie (nunca el token), sus horas y qué conversaciones tiene abiertas.
- conversaciones/<id>.json: una conversación (título, horas, modo y lo que se
  ve en pantalla). El id lo genera el servidor (16 cifras hexadecimales) y se
  valida antes de formar la ruta: nunca viene de fuera como ruta.
"""

import json
import os
import re
import secrets
import stat
from pathlib import Path

DIRECTORIO = Path.home() / "elton" / "datos" / "web"
MAX_ARCHIVO = 4 * 1024 * 1024
ID_CONVERSACION = re.compile(r"[0-9a-f]{16}")


class ErrorAlmacen(Exception):
    """Un archivo falta, no se puede leer o no es válido."""


def _carpeta_privada(carpeta):
    carpeta.mkdir(mode=0o700, parents=True, exist_ok=True)
    if carpeta.is_symlink() or not carpeta.is_dir():
        raise ErrorAlmacen(f"{carpeta.name} no es una carpeta")
    os.chmod(carpeta, 0o700)


def escribir(ruta, datos):
    """Escribe JSON con permisos 600 en una carpeta 700, de una vez y sin seguir enlaces."""
    ruta = Path(ruta)
    _carpeta_privada(ruta.parent)
    contenido = (json.dumps(datos, ensure_ascii=False) + "\n").encode()
    if len(contenido) > MAX_ARCHIVO:
        raise ErrorAlmacen(f"{ruta.name} sería demasiado grande")
    temporal = ruta.with_name(f".{ruta.name}.{secrets.token_hex(4)}.tmp")
    descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            os.write(descriptor, contenido)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temporal, ruta)
    except BaseException:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise


def leer(ruta):
    """Lee un objeto JSON. None si no existe; ErrorAlmacen si no es válido o es inseguro."""
    try:
        descriptor = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ErrorAlmacen(f"no puedo abrir {Path(ruta).name} ({type(error).__name__})") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ARCHIVO:
            raise ErrorAlmacen(f"{Path(ruta).name} no es válido")
        if info.st_mode & 0o077:
            raise ErrorAlmacen(f"{Path(ruta).name} tiene permisos demasiado abiertos (deben ser 600)")
        contenido = os.read(descriptor, MAX_ARCHIVO + 1)
    finally:
        os.close(descriptor)
    try:
        datos = json.loads(contenido)
    except ValueError as error:
        raise ErrorAlmacen(f"{Path(ruta).name} está dañado") from error
    if not isinstance(datos, dict):
        raise ErrorAlmacen(f"{Path(ruta).name} no es válido")
    return datos


def ruta_conversacion(directorio, identificador):
    """Ruta del archivo de una conversación; ValueError si el id no tiene el formato del servidor."""
    if not isinstance(identificador, str) or not ID_CONVERSACION.fullmatch(identificador):
        raise ValueError("id de conversación no válido")
    return Path(directorio) / "conversaciones" / f"{identificador}.json"


def ids_conversaciones(directorio):
    """Ids de las conversaciones guardadas (solo nombres con el formato del servidor)."""
    carpeta = Path(directorio) / "conversaciones"
    try:
        nombres = os.listdir(carpeta)
    except FileNotFoundError:
        return []
    return sorted(n[:-5] for n in nombres if n.endswith(".json") and ID_CONVERSACION.fullmatch(n[:-5]))


def borrar_conversacion(directorio, identificador):
    try:
        os.unlink(ruta_conversacion(directorio, identificador))
    except FileNotFoundError:
        pass
