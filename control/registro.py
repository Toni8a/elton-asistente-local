"""Registro de Elton Control: una línea JSON por evento, solo se añade.

Cada línea lleva la huella (SHA-256) de la anterior. Si alguien cambia o borra
una línea intermedia, la cadena se rompe y `verificar()` lo detecta. La cadena
detecta cambios pero no los impide: quien usa la misma cuenta puede editar el
archivo; para impedirlo hace falta una copia fuera del equipo.

Este módulo no usa la red ni ningún modelo (regla R7).
"""

import fcntl
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

DIRECTORIO_REGISTRO = Path.home() / "elton" / "datos" / "registro"
PREFIJO = "control-"
SUFIJO = ".jsonl"
HUELLA_INICIAL = "0" * 64
_PERMISOS_ARCHIVO = 0o600
_PERMISOS_DIRECTORIO = 0o700
_MAX_LINEA = 64 * 1024


class ErrorRegistro(RuntimeError):
    """No se pudo escribir el registro. Elton Control no ejecuta nada sin registro (R5)."""


def _canonico(entrada):
    return json.dumps(entrada, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def calcular_huella(entrada):
    """Huella de una entrada sin su propio campo «huella»."""
    datos = {clave: valor for clave, valor in entrada.items() if clave != "huella"}
    return hashlib.sha256(_canonico(datos).encode("utf-8")).hexdigest()


def _archivo_del_mes(directorio, momento):
    return directorio / f"{PREFIJO}{momento:%Y-%m}{SUFIJO}"


def _archivos(directorio):
    if not directorio.is_dir():
        return []
    return sorted(
        ruta for ruta in directorio.iterdir()
        if ruta.name.startswith(PREFIJO) and ruta.name.endswith(SUFIJO) and ruta.is_file()
    )


def _ultima_linea(descriptor):
    """Lee la última línea completa de un archivo abierto (sin cargarlo entero)."""
    tamano = os.fstat(descriptor).st_size
    if tamano == 0:
        return None
    leer = min(tamano, _MAX_LINEA)
    contenido = os.pread(descriptor, leer, tamano - leer)
    lineas = contenido.rstrip(b"\n").split(b"\n")
    if not lineas or (leer < tamano and len(lineas) < 2):
        raise ErrorRegistro("La última línea del registro es demasiado larga o está dañada.")
    return lineas[-1].decode("utf-8")


def _ultima_entrada_anterior(directorio, actual):
    """Última entrada del archivo mensual anterior, para encadenar los meses."""
    anteriores = [ruta for ruta in _archivos(directorio) if ruta.name < actual.name]
    if not anteriores:
        return None
    descriptor = os.open(anteriores[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        linea = _ultima_linea(descriptor)
    finally:
        os.close(descriptor)
    return json.loads(linea) if linea else None


def _preparar_directorio(directorio):
    if directorio.is_symlink():
        raise ErrorRegistro(f"El directorio del registro es un enlace simbólico: {directorio}")
    directorio.mkdir(mode=_PERMISOS_DIRECTORIO, parents=True, exist_ok=True)
    os.chmod(directorio, _PERMISOS_DIRECTORIO)


def escribir(evento, datos, directorio=None):
    """Añade un evento encadenado y lo lleva al disco antes de volver.

    Lanza ErrorRegistro si no puede escribir: quien llama debe fallar cerrado.
    """
    directorio = Path(directorio or DIRECTORIO_REGISTRO)
    momento = datetime.now().astimezone()
    try:
        _preparar_directorio(directorio)
        ruta = _archivo_del_mes(directorio, momento)
        descriptor = os.open(
            ruta,
            os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
            _PERMISOS_ARCHIVO,
        )
    except ErrorRegistro:
        raise
    except OSError as error:
        raise ErrorRegistro(f"No pude abrir el registro de Elton Control: {error}") from error
    try:
        # Bloqueo exclusivo: Elton y Aiden pueden escribir a la vez sin romper la cadena.
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        os.fchmod(descriptor, _PERMISOS_ARCHIVO)
        linea = _ultima_linea(descriptor)
        anterior = json.loads(linea) if linea else _ultima_entrada_anterior(directorio, ruta)
        entrada = {
            "n": (anterior["n"] + 1) if anterior else 1,
            "hora": momento.isoformat(timespec="seconds"),
            "evento": evento,
            **datos,
            "anterior": anterior["huella"] if anterior else HUELLA_INICIAL,
        }
        entrada["huella"] = calcular_huella(entrada)
        contenido = (_canonico(entrada) + "\n").encode("utf-8")
        if len(contenido) > _MAX_LINEA:
            raise ErrorRegistro("La entrada del registro es demasiado grande.")
        escrito = os.write(descriptor, contenido)
        if escrito != len(contenido):
            raise ErrorRegistro("Escritura incompleta en el registro de Elton Control.")
        os.fsync(descriptor)
        return entrada
    except ErrorRegistro:
        raise
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ErrorRegistro(f"No pude escribir el registro de Elton Control: {error}") from error
    finally:
        os.close(descriptor)  # cerrar también libera el bloqueo


def verificar(directorio=None):
    """Recorre todos los archivos del registro y devuelve la lista de problemas.

    Una lista vacía significa que la cadena está completa. No detecta que se
    hayan quitado las últimas líneas del archivo más reciente.
    """
    directorio = Path(directorio or DIRECTORIO_REGISTRO)
    problemas = []
    anterior_huella, anterior_n = HUELLA_INICIAL, 0
    for ruta in _archivos(directorio):
        with open(ruta, encoding="utf-8") as archivo:
            for numero, linea in enumerate(archivo, start=1):
                lugar = f"{ruta.name}:{numero}"
                try:
                    entrada = json.loads(linea)
                except json.JSONDecodeError:
                    problemas.append(f"{lugar}: la línea no es JSON válido")
                    anterior_huella, anterior_n = None, None
                    continue
                if entrada.get("huella") != calcular_huella(entrada):
                    problemas.append(f"{lugar}: la línea fue modificada (huella incorrecta)")
                if anterior_huella is not None and entrada.get("anterior") != anterior_huella:
                    problemas.append(f"{lugar}: la cadena está rota (falta o cambió una línea anterior)")
                if anterior_n is not None and entrada.get("n") != anterior_n + 1:
                    problemas.append(f"{lugar}: numeración salta de {anterior_n} a {entrada.get('n')}")
                anterior_huella, anterior_n = entrada.get("huella"), entrada.get("n")
    return problemas
