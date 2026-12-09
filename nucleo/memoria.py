"""Memoria persistente de Elton y recuperación semántica local."""

import array
import fcntl
import hashlib
import inspect
import json
import math
import os
import re
import secrets
import stat
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import requests

ARCHIVO_MEMORIA = Path.home() / "elton" / "datos" / "memoria.json"
API_EMBEDDINGS = "http://127.0.0.1:11434/api/embed"
MODELO_EMBEDDINGS = "embeddinggemma:300m"
TIMEOUT_EMBEDDINGS = 25
# Igual que el modelo de chat: con 30 s se descargaba entre turnos y cada
# búsqueda pagaba ~3,4 s de recarga (medido en el banco del 2026-12-07).
KEEP_ALIVE_EMBEDDINGS = "10m"
MAX_RESULTADOS = 5
PUNTUACION_MINIMA = 0.22
# Cada recuerdo recuperado viaja al modelo y queda en el historial: un límite
# evita que un texto enorme dispare el tiempo de lectura o llene el contexto.
MAX_CARACTERES_RECUERDO = 500
MAX_CARACTERES_CATEGORIA = 40
# Respaldos completos que se conservan (docs/MEMORIA_AUTOMATICA.md, «Respaldos»).
# Uno viejo solo se borra si ya hay esta cantidad de respaldos MÁS NUEVOS y
# válidos (con contenido y huella SHA-256 correcta); los dañados no cuentan.
MAX_RESPALDOS = 20
_PERMISOS_PRIVADOS = 0o600
_PERMISOS_DIRECTORIO_PRIVADO = 0o700
_PALABRAS_VACIAS = {
    "a", "al", "algo", "como", "con", "de", "del", "el", "ella", "en",
    "es", "esta", "este", "la", "las", "lo", "los", "me", "mi", "mis",
    "para", "por", "que", "se", "su", "sus", "un", "una", "unos", "unas",
    "y", "o", "qué", "cual", "cuál", "donde", "dónde", "usa", "utiliza",
}

# Capacidad (docs/MEMORIA_AUTOMATICA.md, «Capacidad»). No hay un máximo duro de
# recuerdos; esta es la cifra medida con la que la búsqueda sigue siendo rápida.
CAPACIDAD_RECOMENDADA = 5000
# Recuerdos nuevos (sin vector) que se mandan a vectorizar como mucho en una
# búsqueda: así guardar un recuerdo nunca obliga a revectorizar toda la memoria
# y una memoria grande sin vectores no bloquea la respuesta. Los que aún no
# tienen vector se buscan por palabras mientras tanto.
# Medido en la MacBook (2026-12-09): ~0,18 s por texto (32 textos: 5,8 s). Con 4
# una búsqueda paga como mucho ~0,7 s extra; el lote de 8 (~1,5 s) es lo más que
# una consulta espera tras el precalentado, porque Ollama atiende de una en una.
MAX_VECTORES_POR_BUSQUEDA = 4
LOTE_PRECALENTADO = 8
# Lo activa el programa real (terminal o app web) con activar_programa_real():
# vectorizar en segundo plano y anotar el último uso de cada recuerdo.
PRECALENTAR_VECTORES = False
REGISTRAR_USO = False
INTERVALO_GUARDADO_USO_S = 600
NOMBRE_ARCHIVO_USO = "memoria_uso.json"

# Las representaciones (vectores) de los recuerdos no cambian entre consultas:
# viven en RAM, una por texto (huella SHA-256 de categoría y contenido). Si
# otro proceso añade o cambia recuerdos, solo se vectorizan los nuevos; los
# vectores de recuerdos borrados se descartan.
_VECTORES = {}                 # huella -> vector normalizado (tuple de floats)

# Caché de vectores en disco (docs/MEMORIA_AUTOMATICA.md, «Vectores en disco»):
# datos/memoria_vectores.bin (0600), junto a la memoria, para no recalcularlos
# al reiniciar. Solo lo activa el programa real (activar_programa_real); las
# pruebas que no lo piden nunca leen ni escriben ese archivo. Si está dañado o
# es de otro modelo se ignora y los vectores se recalculan como antes.
GUARDAR_VECTORES_EN_DISCO = False
NOMBRE_ARCHIVO_VECTORES = "memoria_vectores.bin"
INTERVALO_GUARDADO_VECTORES_S = 60
_MAGIA_VECTORES = b"ELTONVEC1\n"
_MAX_ARCHIVO_VECTORES = 512 * 1024 * 1024
_MAX_DIMENSION_VECTORES = 16384
_VECTORES_DISCO_CARGADO = None  # (ruta, modelo) ya leídos en este proceso
_VECTORES_SUCIOS = False        # hay vectores en RAM que el archivo no tiene
_VECTORES_ULTIMO_GUARDADO = 0.0
_VECTORES_DISCO_BLOQUEO = threading.Lock()
_PRECALENTANDO = threading.Event()
_CACHE_BLOQUEO = threading.RLock()
_ESTADO_BLOQUEO = threading.local()
try:
    _REPLACE_CON_DIR_FD = {"src_dir_fd", "dst_dir_fd"}.issubset(
        inspect.signature(os.replace).parameters
    )
except (TypeError, ValueError):
    _REPLACE_CON_DIR_FD = False
_OPERACIONES_DIR_FD_DISPONIBLES = all(
    funcion in getattr(os, "supports_dir_fd", set())
    for funcion in (os.open, os.stat, os.mkdir, os.unlink, os.link, os.rename)
)
_OPERACIONES_SIN_SEGUIR_ENLACES_DISPONIBLES = all(
    funcion in getattr(os, "supports_follow_symlinks", set())
    for funcion in (os.stat, os.link)
)
_LISTDIR_ACEPTA_DESCRIPTOR = os.listdir in getattr(os, "supports_fd", set())


class ErrorMemoriaAplicadaIncierta(OSError):
    """El reemplazo ocurrió, pero no se confirmó la durabilidad del directorio."""

    aplicada = True
    durable = False


class ErrorLiberacionPostConfirmacion(OSError):
    """La memoria quedó sincronizada; falló la liberación posterior del lock."""

    confirmada = True
    durable = True


def _comprobar_primitivas_seguridad():
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory = getattr(os, "O_DIRECTORY", 0)
    if not isinstance(nofollow, int) or nofollow == 0:
        raise RuntimeError("La plataforma no ofrece O_NOFOLLOW; se rechaza el acceso inseguro")
    if not isinstance(directory, int) or directory == 0:
        raise RuntimeError("La plataforma no ofrece O_DIRECTORY; se rechaza el acceso inseguro")
    if not _OPERACIONES_DIR_FD_DISPONIBLES:
        raise RuntimeError("La plataforma no ofrece las operaciones dir_fd requeridas")
    if not _OPERACIONES_SIN_SEGUIR_ENLACES_DISPONIBLES:
        raise RuntimeError("La plataforma no permite inspeccionar rutas sin seguir symlinks")
    if not _REPLACE_CON_DIR_FD:
        raise RuntimeError("os.replace no ofrece los descriptores de directorio requeridos")
    if not _LISTDIR_ACEPTA_DESCRIPTOR:
        raise RuntimeError("La plataforma no permite listar un directorio desde su descriptor")
    if any(not callable(getattr(os, nombre, None)) for nombre in ("fchmod", "fstat", "fsync", "write", "close")):
        raise RuntimeError("La plataforma no ofrece primitivas de descriptor requeridas")
    if not callable(getattr(fcntl, "flock", None)):
        raise RuntimeError("La plataforma no ofrece flock requerido")


def _validar_datos(datos):
    if not isinstance(datos, dict) or not isinstance(datos.get("recuerdos"), list):
        raise ValueError("Estructura de memoria no válida")
    ids = set()
    for recuerdo in datos["recuerdos"]:
        if not isinstance(recuerdo, dict):
            raise ValueError("Cada recuerdo debe ser un objeto")
        identificador = recuerdo.get("id")
        categoria = recuerdo.get("categoria")
        contenido = recuerdo.get("contenido")
        if type(identificador) is not int or identificador <= 0:
            raise ValueError("Cada recuerdo debe tener un identificador entero positivo")
        if identificador in ids:
            raise ValueError(f"Identificador de recuerdo duplicado: {identificador}")
        ids.add(identificador)
        if not isinstance(categoria, str) or not categoria.strip():
            raise ValueError(f"Categoría no válida en el recuerdo {identificador}")
        if not isinstance(contenido, str) or not contenido.strip():
            raise ValueError(f"Contenido no válido en el recuerdo {identificador}")
    return datos


def _cerrar_descriptor(descriptor, error=None, contexto="descriptor"):
    if descriptor is None:
        return
    try:
        os.close(descriptor)
    except OSError as error_cierre:
        if error is None:
            raise
        error.add_note(f"También falló el cierre del {contexto}: {error_cierre}")


def _cerrar_descriptores(descriptores, error=None):
    """Intenta cerrar todos los descriptores una sola vez y conserva errores."""
    errores = []
    for descriptor, contexto in descriptores:
        if descriptor is None:
            continue
        try:
            os.close(descriptor)
        except OSError as error_cierre:
            if error is not None:
                error.add_note(f"También falló el cierre del {contexto}: {error_cierre}")
            else:
                errores.append((contexto, error_cierre))
    if errores:
        contexto, principal = errores[0]
        for contexto_adicional, error_adicional in errores[1:]:
            principal.add_note(
                f"También falló el cierre del {contexto_adicional}: {error_adicional}"
            )
        raise principal


def _abrir_directorio(ruta, dir_fd=None, privado=False):
    _comprobar_primitivas_seguridad()
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    if dir_fd is None:
        descriptor = os.open(str(ruta), flags)
    else:
        descriptor = os.open(str(ruta), flags, dir_fd=dir_fd)
    try:
        estado = os.fstat(descriptor)
        if not stat.S_ISDIR(estado.st_mode):
            raise NotADirectoryError(f"La ruta {Path(ruta).name} no es un directorio")
        if privado and stat.S_IMODE(estado.st_mode) & 0o077:
            raise PermissionError(f"El directorio {Path(ruta).name} debe tener permisos privados")
    except BaseException as error:
        _cerrar_descriptor(descriptor, error, "directorio")
        raise
    return descriptor


def _leer_bytes_en_directorio(directorio_fd, nombre, privado=False):
    _comprobar_primitivas_seguridad()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(nombre, flags, dir_fd=directorio_fd)
    try:
        estado = os.fstat(descriptor)
        if not stat.S_ISREG(estado.st_mode):
            raise ValueError(f"El elemento {nombre} no es un archivo regular")
        if estado.st_nlink != 1:
            raise ValueError(f"El elemento {nombre} no debe tener enlaces duros adicionales")
        if privado and stat.S_IMODE(estado.st_mode) & 0o077:
            raise PermissionError(f"El archivo {nombre} debe tener permisos privados")
        partes = []
        while True:
            parte = os.read(descriptor, 1024 * 1024)
            if not parte:
                break
            partes.append(parte)
        contenido = b"".join(partes)
    except BaseException as error:
        _cerrar_descriptor(descriptor, error, f"archivo {nombre}")
        raise
    _cerrar_descriptor(descriptor, contexto=f"archivo {nombre}")
    return contenido


def _decodificar_memoria(contenido):
    datos = json.loads(contenido.decode("utf-8"))
    return _validar_datos(datos)


def _leer_archivo_validado(ruta, directorio_fd=None):
    ruta = Path(ruta)
    propio = directorio_fd is None
    if propio:
        directorio_fd = _abrir_directorio(ruta.parent, privado=True)
    try:
        contenido = _leer_bytes_en_directorio(directorio_fd, ruta.name, privado=True)
    except BaseException as error:
        if propio:
            _cerrar_descriptor(directorio_fd, error, "directorio de memoria")
        raise
    if propio:
        _cerrar_descriptor(directorio_fd, contexto="directorio de memoria")
    return contenido, _decodificar_memoria(contenido)


def cargar_memoria():
    try:
        directorio_fd = getattr(_ESTADO_BLOQUEO, "directorio_fd", None)
        _, datos = _leer_archivo_validado(ARCHIVO_MEMORIA, directorio_fd)
        return datos
    except FileNotFoundError:
        return {"recuerdos": []}
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError) as error:
        raise RuntimeError(f"No se pudo cargar la memoria: {error}") from error


def _sincronizar_descriptor(descriptor):
    os.fsync(descriptor)


def _sincronizar_directorio(directorio):
    descriptor = _abrir_directorio(directorio)
    try:
        _sincronizar_descriptor(descriptor)
    except BaseException as error:
        _cerrar_descriptor(descriptor, error, "directorio")
        raise
    _cerrar_descriptor(descriptor, contexto="directorio")


def _escribir_bytes(descriptor, contenido):
    vista = memoryview(contenido)
    while vista:
        escritos = os.write(descriptor, vista)
        if escritos <= 0:
            raise OSError("La escritura temporal no avanzó")
        vista = vista[escritos:]


def _crear_temporal(directorio_fd, prefijo, contenido):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = None
    nombre = None
    for _ in range(100):
        nombre = f"{prefijo}{secrets.token_hex(12)}.tmp"
        try:
            descriptor = os.open(
                nombre,
                flags,
                _PERMISOS_PRIVADOS,
                dir_fd=directorio_fd,
            )
            break
        except FileExistsError:
            continue
    if descriptor is None:
        raise FileExistsError("No se pudo reservar un nombre temporal único")

    try:
        os.fchmod(descriptor, _PERMISOS_PRIVADOS)
        _escribir_bytes(descriptor, contenido)
        _sincronizar_descriptor(descriptor)
        descriptor_a_cerrar = descriptor
        descriptor = None  # close() puede cerrar y aun así devolver un error.
        os.close(descriptor_a_cerrar)
        return nombre
    except BaseException as error:
        if descriptor is not None:
            descriptor_a_cerrar = descriptor
            descriptor = None
            _cerrar_descriptor(descriptor_a_cerrar, error, "temporal")
        try:
            os.unlink(nombre, dir_fd=directorio_fd)
        except FileNotFoundError:
            pass
        except OSError as error_limpieza:
            error.add_note(f"También falló la limpieza del temporal {nombre}: {error_limpieza}")
        raise


def _liberar_bloqueo(descriptor, bloqueado, directorio_fd=None):
    errores = []
    if bloqueado:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        except OSError as error:
            errores.append(error)
    try:
        os.close(descriptor)
    except OSError as error:
        errores.append(error)
    try:
        os.close(directorio_fd)
    except OSError as error:
        errores.append(error)
    return errores


def _limpiar_temporales_en_fd(directorio_fd):
    """Limpia temporales propios; flock protege frente a escritores cooperativos.

    La comprobación no protege contra un actor hostil con permiso para modificar
    el directorio entre stat y unlink. El directorio debe ser privado para esos
    actores; SHA-256 de los respaldos detecta corrupción accidental, no autentica
    su origen frente a un escritor que pueda sustituir respaldo y nombre.
    """
    if not stat.S_ISDIR(os.fstat(directorio_fd).st_mode):
        raise NotADirectoryError("El descriptor de temporales no apunta a un directorio")
    patron = re.compile(rf"^\.{re.escape(ARCHIVO_MEMORIA.name)}\.[A-Za-z0-9_]+\.tmp$")
    for nombre in os.listdir(directorio_fd):
        if patron.fullmatch(nombre) is None:
            continue
        try:
            estado_temporal = os.stat(nombre, dir_fd=directorio_fd, follow_symlinks=False)
            if not stat.S_ISREG(estado_temporal.st_mode):
                continue
            os.unlink(nombre, dir_fd=directorio_fd)
        except FileNotFoundError:
            continue
        except OSError as error:
            raise OSError(f"No se pudo limpiar el temporal {nombre}: {error}") from error


def _limpiar_temporales_en(directorio):
    descriptor = _abrir_directorio(directorio)
    try:
        _limpiar_temporales_en_fd(descriptor)
    except BaseException as error:
        _cerrar_descriptor(descriptor, error, "directorio de temporales")
        raise
    _cerrar_descriptor(descriptor, contexto="directorio de temporales")


def _directorio_respaldos_fd(directorio_fd, crear=False):
    nombre = ARCHIVO_MEMORIA.name + ".backups"
    creado = False
    try:
        os.stat(nombre, dir_fd=directorio_fd, follow_symlinks=False)
    except FileNotFoundError:
        if not crear:
            return None
        try:
            os.mkdir(nombre, mode=_PERMISOS_DIRECTORIO_PRIVADO, dir_fd=directorio_fd)
            creado = True
        except FileExistsError:
            pass
    descriptor = _abrir_directorio(nombre, dir_fd=directorio_fd, privado=True)
    if creado:
        try:
            _sincronizar_descriptor(directorio_fd)
        except BaseException as error:
            _cerrar_descriptor(descriptor, error, "directorio de respaldos")
            raise
    return descriptor


def _limpiar_temporales_abandonados(directorio_fd):
    _limpiar_temporales_en_fd(directorio_fd)
    respaldos_fd = _directorio_respaldos_fd(directorio_fd, crear=False)
    if respaldos_fd is not None:
        try:
            _limpiar_temporales_en_fd(respaldos_fd)
        except BaseException as error:
            _cerrar_descriptor(respaldos_fd, error, "directorio de respaldos")
            raise
        _cerrar_descriptor(respaldos_fd, contexto="directorio de respaldos")


@contextmanager
def _bloquear_escrituras():
    if getattr(_ESTADO_BLOQUEO, "activo", False):
        raise RuntimeError("No se permiten escrituras anidadas dentro de una transacción de memoria")
    ARCHIVO_MEMORIA.parent.mkdir(mode=_PERMISOS_DIRECTORIO_PRIVADO, parents=True, exist_ok=True)
    directorio_fd = _abrir_directorio(ARCHIVO_MEMORIA.parent, privado=True)
    ruta_bloqueo = ARCHIVO_MEMORIA.name + ".lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = None
    bloqueado = False
    try:
        descriptor = os.open(ruta_bloqueo, flags, _PERMISOS_PRIVADOS, dir_fd=directorio_fd)
        estado = os.fstat(descriptor)
        if not stat.S_ISREG(estado.st_mode):
            raise ValueError("El archivo de bloqueo no es regular")
        if estado.st_nlink != 1:
            raise ValueError("El archivo de bloqueo no debe tener enlaces duros adicionales")
        os.fchmod(descriptor, _PERMISOS_PRIVADOS)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        bloqueado = True
    except BaseException as error:
        if descriptor is not None:
            for error_liberacion in _liberar_bloqueo(descriptor, bloqueado, directorio_fd):
                error.add_note(f"También falló liberar el bloqueo: {error_liberacion}")
        else:
            _cerrar_descriptor(directorio_fd, error, "directorio de memoria")
        raise

    _ESTADO_BLOQUEO.activo = True
    _ESTADO_BLOQUEO.directorio_fd = directorio_fd
    _ESTADO_BLOQUEO.confirmado = False
    try:
        _limpiar_temporales_abandonados(directorio_fd)
        yield
    except BaseException as error:
        _ESTADO_BLOQUEO.activo = False
        _ESTADO_BLOQUEO.directorio_fd = None
        _ESTADO_BLOQUEO.confirmado = False
        for error_liberacion in _liberar_bloqueo(descriptor, bloqueado, directorio_fd):
            error.add_note(f"También falló liberar el bloqueo: {error_liberacion}")
        raise
    else:
        confirmado = getattr(_ESTADO_BLOQUEO, "confirmado", False)
        _ESTADO_BLOQUEO.activo = False
        _ESTADO_BLOQUEO.directorio_fd = None
        _ESTADO_BLOQUEO.confirmado = False
        errores = _liberar_bloqueo(descriptor, bloqueado, directorio_fd)
        if errores:
            principal = errores[0]
            for error_adicional in errores[1:]:
                principal.add_note(f"También falló liberar el bloqueo: {error_adicional}")
            if confirmado:
                error_confirmacion = ErrorLiberacionPostConfirmacion(
                    "La escritura quedó confirmada y sincronizada, pero falló la liberación "
                    "del bloqueo/descriptores. No repitas la operación sin consultar primero la memoria."
                )
                for nota in getattr(principal, "__notes__", ()):
                    error_confirmacion.add_note(nota)
                raise error_confirmacion from principal
            raise principal


def _directorio_respaldos(crear=False):
    propio = getattr(_ESTADO_BLOQUEO, "directorio_fd", None) is None
    directorio_fd = _abrir_directorio(ARCHIVO_MEMORIA.parent, privado=True) if propio else _ESTADO_BLOQUEO.directorio_fd
    respaldos_fd = None
    resultado = None
    error_principal = None
    try:
        respaldos_fd = _directorio_respaldos_fd(directorio_fd, crear=crear)
        if respaldos_fd is not None:
            resultado = ARCHIVO_MEMORIA.parent / (ARCHIVO_MEMORIA.name + ".backups")
    except BaseException as error:
        error_principal = error

    if respaldos_fd is not None:
        try:
            _cerrar_descriptor(respaldos_fd, error_principal, "directorio de respaldos")
        except OSError as error_cierre:
            error_principal = error_cierre
    if propio:
        try:
            _cerrar_descriptor(directorio_fd, error_principal, "directorio de memoria")
        except OSError as error_cierre:
            error_principal = error_cierre

    if error_principal is not None:
        raise error_principal
    return resultado


def _crear_respaldo(contenido, directorio_fd=None):
    """Publica una copia de `contenido` en el directorio de respaldos y devuelve su ruta."""
    propio = directorio_fd is None
    if propio:
        directorio_fd = _abrir_directorio(ARCHIVO_MEMORIA.parent, privado=True)
    try:
        respaldos_fd = _directorio_respaldos_fd(directorio_fd, crear=True)
    except BaseException as error:
        if propio:
            _cerrar_descriptor(directorio_fd, error, "directorio de memoria")
        raise
    temporal = None
    nombre_respaldo = None
    publicado = False
    resultado = None
    error_principal = None
    try:
        digest = hashlib.sha256(contenido).hexdigest()
        temporal = _crear_temporal(respaldos_fd, f".{ARCHIVO_MEMORIA.name}.", contenido)
        marca_tiempo = time.time_ns()
        sufijo = 0
        while True:
            extra = f".{sufijo}" if sufijo else ""
            nombre_respaldo = f"{ARCHIVO_MEMORIA.name}.{marca_tiempo}.{digest}{extra}.bak"
            try:
                os.link(
                    temporal,
                    nombre_respaldo,
                    src_dir_fd=respaldos_fd,
                    dst_dir_fd=respaldos_fd,
                    follow_symlinks=False,
                )
                publicado = True
                break
            except FileExistsError:
                sufijo += 1
        _sincronizar_descriptor(respaldos_fd)
        os.unlink(temporal, dir_fd=respaldos_fd)
        temporal = None
        resultado = ARCHIVO_MEMORIA.parent / (ARCHIVO_MEMORIA.name + ".backups") / nombre_respaldo
    except BaseException as error:
        error_principal = error
        if publicado and nombre_respaldo is not None:
            try:
                os.unlink(nombre_respaldo, dir_fd=respaldos_fd)
                _sincronizar_descriptor(respaldos_fd)
                publicado = False
            except FileNotFoundError:
                publicado = False
            except OSError as error_retiro:
                error.add_note(f"También falló retirar el respaldo no confirmado {nombre_respaldo}: {error_retiro}")
        if temporal is not None:
            try:
                os.unlink(temporal, dir_fd=respaldos_fd)
            except FileNotFoundError:
                pass
            except OSError as error_limpieza:
                error.add_note(f"También falló la limpieza del temporal de respaldo {temporal}: {error_limpieza}")
    descriptores = [(respaldos_fd, "directorio de respaldos")]
    if propio:
        descriptores.append((directorio_fd, "directorio de memoria"))
    _cerrar_descriptores(descriptores, error_principal)
    if error_principal is not None:
        raise error_principal
    return resultado


def _patron_respaldo():
    return re.compile(rf"{re.escape(ARCHIVO_MEMORIA.name)}\.(\d+)\.([0-9a-f]{{64}})(?:\.(\d+))?\.bak")


# Respaldos ya comprobados en este proceso: nombre -> (inodo, tamaño, mtime_ns).
# Un respaldo no cambia nunca; si su archivo cambia, se vuelve a comprobar.
_RESPALDOS_VALIDOS = {}


def _respaldo_valido_en(respaldos_fd, nombre, huella):
    """True si el respaldo existe, es privado, tiene contenido y su SHA-256 es `huella`."""
    try:
        estado = os.stat(nombre, dir_fd=respaldos_fd, follow_symlinks=False)
    except OSError:
        return False
    if not stat.S_ISREG(estado.st_mode) or estado.st_size <= 0:
        return False
    firma = (estado.st_ino, estado.st_size, estado.st_mtime_ns)
    if _RESPALDOS_VALIDOS.get(nombre) == firma:
        return True
    try:
        contenido = _leer_bytes_en_directorio(respaldos_fd, nombre, privado=True)
    except (OSError, ValueError):
        return False
    if not contenido or hashlib.sha256(contenido).hexdigest() != huella:
        return False
    _RESPALDOS_VALIDOS[nombre] = firma
    return True


def _rotar_respaldos(directorio_fd, nombre_nuevo, conservar=None):
    """Borra los respaldos más viejos cuando ya hay `conservar` más nuevos y válidos.

    Regla 6 de CLAUDE.md: antes de borrar nada se comprueba que el respaldo
    recién escrito existe y tiene contenido (no basta con que «sea igual»). Los
    respaldos dañados no cuentan como copia buena y, si son de los más nuevos,
    no se borran (quedan para revisarlos). Devuelve los nombres borrados.
    """
    conservar = MAX_RESPALDOS if conservar is None else conservar
    if type(conservar) is not int or conservar < 1:
        raise ValueError("Hay que conservar al menos un respaldo")
    respaldos_fd = _directorio_respaldos_fd(directorio_fd, crear=False)
    if respaldos_fd is None:
        return []
    borrados = []
    error_principal = None
    try:
        borrados = _rotar_en(respaldos_fd, nombre_nuevo, conservar)
    except BaseException as error:
        error_principal = error
    _cerrar_descriptores([(respaldos_fd, "directorio de respaldos")], error_principal)
    if error_principal is not None:
        raise error_principal
    return borrados


def _rotar_en(respaldos_fd, nombre_nuevo, conservar):
    patron = _patron_respaldo()
    nuevo = patron.fullmatch(nombre_nuevo)
    if nuevo is None or not _respaldo_valido_en(respaldos_fd, nombre_nuevo, nuevo.group(2)):
        return []                               # sin copia nueva comprobada, no se borra nada
    respaldos = []
    for nombre in os.listdir(respaldos_fd):
        coincidencia = patron.fullmatch(nombre)
        if coincidencia is not None:
            orden = (int(coincidencia.group(1)), int(coincidencia.group(3) or 0))
            respaldos.append((orden, nombre, coincidencia.group(2)))
    if len(respaldos) <= conservar:
        return []
    respaldos.sort(reverse=True)                # el más nuevo primero
    borrados = []
    validos_mas_nuevos = 0
    try:
        for _orden, nombre, huella in respaldos:
            if validos_mas_nuevos >= conservar:
                estado = os.stat(nombre, dir_fd=respaldos_fd, follow_symlinks=False)
                if stat.S_ISREG(estado.st_mode):
                    os.unlink(nombre, dir_fd=respaldos_fd)
                    _RESPALDOS_VALIDOS.pop(nombre, None)
                    borrados.append(nombre)
            elif _respaldo_valido_en(respaldos_fd, nombre, huella):
                validos_mas_nuevos += 1
    finally:
        if borrados:
            _sincronizar_descriptor(respaldos_fd)
    return borrados


def verificar_respaldo(ruta):
    """Verifica integridad actual del contenido, hash, permisos y esquema JSON."""
    directorio_fd = None
    respaldos_fd = None
    resultado = False
    fallo_cierre = False
    try:
        ruta = Path(ruta)
        directorio_esperado = ARCHIVO_MEMORIA.parent / (ARCHIVO_MEMORIA.name + ".backups")
        if ruta.parent.absolute() != directorio_esperado.absolute():
            return False
        coincidencia = re.fullmatch(
            rf"{re.escape(ARCHIVO_MEMORIA.name)}\.(\d+)\.([0-9a-f]{{64}})(?:\.\d+)?\.bak",
            ruta.name,
        )
        if coincidencia is None:
            return False
        directorio_fd = _abrir_directorio(ARCHIVO_MEMORIA.parent, privado=True)
        respaldos_fd = _directorio_respaldos_fd(directorio_fd, crear=False)
        if respaldos_fd is None:
            return False
        contenido = _leer_bytes_en_directorio(respaldos_fd, ruta.name, privado=True)
        if hashlib.sha256(contenido).hexdigest() != coincidencia.group(2):
            return False
        _decodificar_memoria(contenido)
        resultado = True
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError):
        resultado = False
    finally:
        error_cierre = None
        if respaldos_fd is not None:
            descriptor_a_cerrar = respaldos_fd
            respaldos_fd = None
            try:
                os.close(descriptor_a_cerrar)
            except OSError as error:
                error_cierre = error
        if directorio_fd is not None:
            descriptor_a_cerrar = directorio_fd
            directorio_fd = None
            try:
                os.close(descriptor_a_cerrar)
            except OSError as error:
                if error_cierre is None:
                    error_cierre = error
                else:
                    error_cierre.add_note(f"También falló cerrar el directorio padre: {error}")
        if error_cierre is not None:
            error_activo = sys.exc_info()[1]
            if error_activo is not None:
                error_activo.add_note(f"También falló el cierre del descriptor al verificar respaldo: {error_cierre}")
            else:
                fallo_cierre = True
    if fallo_cierre:
        return False
    return resultado


def _reemplazar_memoria_atomico(contenido, directorio_fd=None):
    propio = directorio_fd is None
    if propio:
        directorio_fd = _abrir_directorio(ARCHIVO_MEMORIA.parent, privado=True)

    temporal = None
    reemplazado = False
    error_principal = None
    try:
        temporal = _crear_temporal(directorio_fd, f".{ARCHIVO_MEMORIA.name}.", contenido)
        os.replace(
            temporal,
            ARCHIVO_MEMORIA.name,
            src_dir_fd=directorio_fd,
            dst_dir_fd=directorio_fd,
        )
        temporal = None
        reemplazado = True
        try:
            _sincronizar_descriptor(directorio_fd)
        except OSError as error:
            raise ErrorMemoriaAplicadaIncierta(
                "La memoria fue reemplazada, pero no se pudo sincronizar el directorio; "
                "la durabilidad del cambio es incierta. No repitas la operación sin consultar primero el estado."
            ) from error
    except BaseException as error:
        error_principal = error
        if temporal is not None:
            try:
                os.unlink(temporal, dir_fd=directorio_fd)
            except FileNotFoundError:
                pass
            except OSError as error_limpieza:
                error.add_note(f"También falló la limpieza del temporal de memoria {temporal}: {error_limpieza}")

    if propio:
        try:
            _cerrar_descriptores([(directorio_fd, "directorio de memoria")], error_principal)
        except OSError as error_cierre:
            if reemplazado and error_principal is None:
                raise ErrorLiberacionPostConfirmacion(
                    "La memoria fue reemplazada y sincronizada, pero falló el cierre posterior "
                    "del descriptor. No repitas la operación sin consultar primero el estado."
                ) from error_cierre
            raise

    if error_principal is not None:
        raise error_principal


def _guardar_memoria_bajo_bloqueo(datos):
    _validar_datos(datos)
    contenido_nuevo = json.dumps(datos, ensure_ascii=False, indent=2).encode("utf-8")
    directorio_fd = getattr(_ESTADO_BLOQUEO, "directorio_fd", None)
    if directorio_fd is None:
        raise RuntimeError("El guardado interno requiere el bloqueo de memoria")

    try:
        contenido_anterior, _ = _leer_archivo_validado(ARCHIVO_MEMORIA, directorio_fd)
    except FileNotFoundError:
        contenido_anterior = None
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError) as error:
        raise RuntimeError(f"No se reemplazó una memoria no válida: {error}") from error

    respaldo_nuevo = None
    if contenido_anterior is not None:
        respaldo_nuevo = _crear_respaldo(contenido_anterior, directorio_fd)
    _reemplazar_memoria_atomico(contenido_nuevo, directorio_fd)
    _ESTADO_BLOQUEO.confirmado = True
    if respaldo_nuevo is not None:
        # El guardado ya está confirmado: un fallo al rotar no lo deshace ni
        # se repite como error; como mucho quedan más copias de la cuenta.
        try:
            _rotar_respaldos(directorio_fd, respaldo_nuevo.name)
        except (OSError, ValueError):
            pass


def guardar_memoria(datos):
    """Sustituye la instantánea completa; no usar tras leer y modificar sin transacción."""
    _validar_datos(datos)
    with _bloquear_escrituras():
        _guardar_memoria_bajo_bloqueo(datos)


def actualizar_memoria(modificador):
    """Modifica y guarda la memoria bajo un único bloqueo exclusivo.

    El modificador recibe el diccionario actual y debe devolver el diccionario
    actualizado. No debe realizar escrituras de memoria anidadas ni delegarlas
    a otro hilo/proceso mientras esta transacción siga activa.
    """
    if not callable(modificador):
        raise TypeError("El modificador de memoria debe ser invocable")
    with _bloquear_escrituras():
        datos = cargar_memoria()
        actualizados = modificador(datos)
        if not isinstance(actualizados, dict):
            raise ValueError("El modificador debe devolver el diccionario de memoria actualizado")
        _guardar_memoria_bajo_bloqueo(actualizados)
        return actualizados


def guardar_recuerdo(contenido, categoria="general"):
    if not isinstance(contenido, str) or not contenido.strip():
        raise ValueError("El recuerdo no puede estar vacío")
    if not isinstance(categoria, str) or not categoria.strip():
        raise ValueError("La categoría no puede estar vacía")
    if len(contenido.strip()) > MAX_CARACTERES_RECUERDO:
        raise ValueError(
            f"El recuerdo supera {MAX_CARACTERES_RECUERDO} caracteres; divídelo en recuerdos más cortos"
        )
    if len(categoria.strip()) > MAX_CARACTERES_CATEGORIA:
        raise ValueError(f"La categoría supera {MAX_CARACTERES_CATEGORIA} caracteres")
    for texto in (contenido, categoria):
        # Caracteres de control (p. ej. secuencias de escape de terminal) no son texto legítimo.
        if any(not c.isprintable() and c not in " " for c in texto.strip()):
            raise ValueError("El recuerdo contiene caracteres de control no permitidos")
    with _bloquear_escrituras():
        datos = cargar_memoria()
        recuerdo = {
            "id": max((r["id"] for r in datos["recuerdos"]), default=0) + 1,
            "categoria": categoria.strip(),
            "contenido": contenido.strip(),
            "fecha": datetime.now(timezone.utc).isoformat(),
        }
        datos["recuerdos"].append(recuerdo)
        _guardar_memoria_bajo_bloqueo(datos)
    return recuerdo


def consultar_recuerdos():
    return cargar_memoria()["recuerdos"]


def _eliminar_recuerdo_bajo_bloqueo(identificador):
    datos = cargar_memoria()
    anteriores = len(datos["recuerdos"])
    datos["recuerdos"] = [r for r in datos["recuerdos"] if r["id"] != identificador]
    if len(datos["recuerdos"]) == anteriores:
        return False
    _guardar_memoria_bajo_bloqueo(datos)
    return True


def eliminar_recuerdo(identificador):
    if type(identificador) is not int or identificador <= 0:
        raise ValueError("El identificador debe ser un entero positivo")
    with _bloquear_escrituras():
        eliminado = _eliminar_recuerdo_bajo_bloqueo(identificador)
    if eliminado:
        olvidar_uso(identificador)
    return eliminado


def _normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _buscar_lexico(consulta, recuerdos, limite):
    terminos = set(re.findall(r"[\w]+", _normalizar(consulta))) - _PALABRAS_VACIAS
    if not terminos:
        return []
    puntuados = []
    consulta_normalizada = _normalizar(consulta).strip()
    for indice, recuerdo in enumerate(recuerdos):
        contenido = _normalizar(recuerdo["contenido"])
        categoria = _normalizar(recuerdo["categoria"])
        tokens_contenido = set(re.findall(r"[\w]+", contenido))
        tokens_categoria = set(re.findall(r"[\w]+", categoria))
        coincidencias = len(terminos & tokens_contenido)
        coincidencias_categoria = len(terminos & tokens_categoria)
        puntuacion = (coincidencias + coincidencias_categoria * 1.5) / len(terminos)
        if consulta_normalizada in contenido:
            puntuacion += 0.25
        if puntuacion > 0:
            puntuados.append((puntuacion, indice, recuerdo))
    puntuados.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [r for score, _, r in puntuados[:limite] if score >= 0.18]


def _embeddings(textos):
    respuesta = requests.post(
        API_EMBEDDINGS,
        json={"model": MODELO_EMBEDDINGS, "input": textos, "keep_alive": KEEP_ALIVE_EMBEDDINGS},
        timeout=TIMEOUT_EMBEDDINGS,
    )
    respuesta.raise_for_status()
    vectores = respuesta.json()["embeddings"]
    if len(vectores) != len(textos):
        raise ValueError("Cantidad inesperada de vectores")
    if any(
        not isinstance(vector, list)
        or not vector
        or any(not isinstance(valor, (int, float)) for valor in vector)
        for vector in vectores
    ):
        raise ValueError("Vectores de embeddings no válidos")
    return vectores


def _normalizado(vector):
    norma = math.sqrt(sum(float(x) * float(x) for x in vector))
    return tuple(float(x) / norma for x in vector) if norma else None


_producto = getattr(math, "sumprod", None) or (lambda a, b: sum(x * y for x, y in zip(a, b)))


def _similitud_coseno(a, b):
    if len(a) != len(b):
        raise ValueError("Dimensiones incompatibles en embeddings")
    norma_a = math.sqrt(sum(float(x) ** 2 for x in a))
    norma_b = math.sqrt(sum(float(x) ** 2 for x in b))
    if not norma_a or not norma_b:
        return 0.0
    return sum(float(x) * float(y) for x, y in zip(a, b)) / (norma_a * norma_b)


def _texto_documento(recuerdo):
    return f"title: {recuerdo['categoria']} | text: {recuerdo['contenido']}"


def _huella_documento(recuerdo):
    return hashlib.sha256(_texto_documento(recuerdo).encode("utf-8")).hexdigest()


def limpiar_cache_embeddings():
    """Libera los vectores en RAM y olvida lo leído del disco (no borra el archivo)."""
    global _VECTORES_DISCO_CARGADO, _VECTORES_SUCIOS
    with _CACHE_BLOQUEO:
        _VECTORES.clear()
        _VECTORES_DISCO_CARGADO = None
        _VECTORES_SUCIOS = False


def vectores_en_cache():
    with _CACHE_BLOQUEO:
        return len(_VECTORES)


def _anotar_vectores(documentos, vectores):
    """Guarda los vectores válidos; uno con otra dimensión que los demás se ignora."""
    global _VECTORES_SUCIOS
    with _CACHE_BLOQUEO:
        dimension = len(next(iter(_VECTORES.values()))) if _VECTORES else None
        for (huella, _texto), vector in zip(documentos, vectores):
            normalizado = _normalizado(vector)
            if normalizado is None:
                continue
            if dimension is None:
                dimension = len(normalizado)
            if len(normalizado) == dimension:
                _VECTORES[huella] = normalizado
                _VECTORES_SUCIOS = True


def _ruta_vectores():
    return ARCHIVO_MEMORIA.parent / NOMBRE_ARCHIVO_VECTORES


def _serializar_vectores(modelo, vectores):
    """Bytes del archivo: magia, cabecera JSON, huellas y float32, y SHA-256 final.

    Formato propio y sin dependencias: cabecera con modelo, dimensión y cantidad;
    luego, por recuerdo, la huella (32 bytes) y sus `dimension` float32
    (little-endian); al final la SHA-256 de todo lo anterior para detectar daños.
    """
    dimension = len(next(iter(vectores.values()))) if vectores else 0
    elegidos = sorted((h, v) for h, v in vectores.items() if len(v) == dimension)
    cabecera = json.dumps({"modelo": modelo, "dimension": dimension, "cantidad": len(elegidos),
                           "tipo": "float32-le"}, ensure_ascii=False).encode("utf-8")
    partes = [_MAGIA_VECTORES, len(cabecera).to_bytes(4, "little"), cabecera]
    for huella, vector in elegidos:
        numeros = array.array("f", vector)
        if sys.byteorder != "little":
            numeros.byteswap()
        partes.append(bytes.fromhex(huella))
        partes.append(numeros.tobytes())
    cuerpo = b"".join(partes)
    return cuerpo + hashlib.sha256(cuerpo).digest()


def _deserializar_vectores(contenido, modelo):
    """{huella: vector} o None si el archivo está dañado o es de otro modelo."""
    if len(contenido) < len(_MAGIA_VECTORES) + 4 + 32 or not contenido.startswith(_MAGIA_VECTORES):
        return None
    cuerpo, firma = contenido[:-32], contenido[-32:]
    if hashlib.sha256(cuerpo).digest() != firma:
        return None
    inicio = len(_MAGIA_VECTORES)
    largo = int.from_bytes(cuerpo[inicio:inicio + 4], "little")
    inicio += 4
    try:
        cabecera = json.loads(cuerpo[inicio:inicio + largo].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(cabecera, dict) or cabecera.get("modelo") != modelo \
            or cabecera.get("tipo") != "float32-le":
        return None
    dimension, cantidad = cabecera.get("dimension"), cabecera.get("cantidad")
    if type(dimension) is not int or type(cantidad) is not int or cantidad < 0 \
            or not 0 <= dimension <= _MAX_DIMENSION_VECTORES or (cantidad and not dimension):
        return None
    inicio += largo
    paso = 32 + 4 * dimension
    if len(cuerpo) - inicio != cantidad * paso:
        return None
    vectores = {}
    for posicion in range(inicio, len(cuerpo), paso):
        numeros = array.array("f")
        numeros.frombytes(cuerpo[posicion + 32:posicion + paso])
        if sys.byteorder != "little":
            numeros.byteswap()
        vector = tuple(numeros)
        if not all(math.isfinite(x) for x in vector):
            return None
        vectores[cuerpo[posicion:posicion + 32].hex()] = vector
    return vectores


def _leer_archivo_vectores(ruta):
    """Bytes del caché o None (no existe, no es archivo privado normal o es enorme)."""
    try:
        descriptor = os.open(ruta, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return None
    try:
        estado = os.fstat(descriptor)
        if (not stat.S_ISREG(estado.st_mode) or estado.st_nlink != 1
                or stat.S_IMODE(estado.st_mode) & 0o077 or estado.st_size > _MAX_ARCHIVO_VECTORES):
            return None
        with os.fdopen(descriptor, "rb") as archivo:
            descriptor = None
            return archivo.read(_MAX_ARCHIVO_VECTORES + 1)
    except OSError:
        return None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def cargar_vectores_disco():
    """Lee el caché de disco una vez por memoria y modelo. Devuelve cuántos añadió.

    Nunca lanza excepciones: un caché dañado, ajeno o de otro modelo se ignora
    y esos vectores se recalculan como siempre.
    """
    global _VECTORES_DISCO_CARGADO
    if not GUARDAR_VECTORES_EN_DISCO:
        return 0
    ruta, modelo = _ruta_vectores(), MODELO_EMBEDDINGS
    with _CACHE_BLOQUEO:
        if _VECTORES_DISCO_CARGADO == (ruta, modelo):
            return 0
        _VECTORES_DISCO_CARGADO = (ruta, modelo)
    contenido = _leer_archivo_vectores(ruta)
    leidos = _deserializar_vectores(contenido, modelo) if contenido is not None else None
    if not leidos:
        return 0
    anadidos = 0
    with _CACHE_BLOQUEO:
        dimension = len(next(iter(_VECTORES.values()))) if _VECTORES else None
        for huella, vector in leidos.items():
            if dimension is not None and len(vector) != dimension:
                return anadidos         # otro tamaño de vector: se ignora el disco
            if huella not in _VECTORES:
                _VECTORES[huella] = vector
                anadidos += 1
    return anadidos


def guardar_vectores_disco(forzar=False):
    """Escribe el caché si hay vectores nuevos. Atómico (temporal + rename). Nunca lanza."""
    global _VECTORES_SUCIOS, _VECTORES_ULTIMO_GUARDADO
    if not GUARDAR_VECTORES_EN_DISCO:
        return False
    with _VECTORES_DISCO_BLOQUEO:
        with _CACHE_BLOQUEO:
            if not (_VECTORES_SUCIOS or forzar) or not _VECTORES:
                return False
            copia = dict(_VECTORES)
            _VECTORES_SUCIOS = False
            _VECTORES_ULTIMO_GUARDADO = time.monotonic()
        ruta = _ruta_vectores()
        _limpiar_temporales_vectores(ruta.parent)
        temporal = ruta.parent / f".{NOMBRE_ARCHIVO_VECTORES}.{secrets.token_hex(8)}.tmp"
        try:
            contenido = _serializar_vectores(MODELO_EMBEDDINGS, copia)
            descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                                 | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
                                 _PERMISOS_PRIVADOS)
            with os.fdopen(descriptor, "wb") as archivo:
                os.fchmod(archivo.fileno(), _PERMISOS_PRIVADOS)
                archivo.write(contenido)
                archivo.flush()
                os.fsync(archivo.fileno())
            os.replace(temporal, ruta)
            try:
                _sincronizar_directorio(ruta.parent)
            except (OSError, RuntimeError):
                pass
            return True
        except (OSError, ValueError):
            with _CACHE_BLOQUEO:
                _VECTORES_SUCIOS = True     # se reintenta en el próximo guardado
            try:
                os.unlink(temporal)
            except OSError:
                pass
            return False


def _limpiar_temporales_vectores(directorio, antiguedad_s=600):
    """Borra temporales del caché abandonados (p. ej. Elton se apagó a mitad de escribir)."""
    patron = re.compile(rf"\.{re.escape(NOMBRE_ARCHIVO_VECTORES)}\.[0-9a-f]+\.tmp")
    try:
        with os.scandir(directorio) as entradas:
            for entrada in entradas:
                if patron.fullmatch(entrada.name) is None or not entrada.is_file(follow_symlinks=False):
                    continue
                if time.time() - entrada.stat(follow_symlinks=False).st_mtime >= antiguedad_s:
                    os.unlink(entrada.path)
    except OSError:
        pass


def _guardar_vectores_si_toca():
    if not GUARDAR_VECTORES_EN_DISCO or not _VECTORES_SUCIOS:
        return
    if time.monotonic() - _VECTORES_ULTIMO_GUARDADO >= INTERVALO_GUARDADO_VECTORES_S:
        guardar_vectores_disco()


def precalentar_vectores(lote=LOTE_PRECALENTADO):
    """Vectoriza por lotes los recuerdos que aún no tienen vector. Devuelve cuántos.

    Pensado para un hilo en segundo plano (lo lanza buscar_recuerdos si
    PRECALENTAR_VECTORES está activo): se detiene al primer fallo.
    """
    hechos = 0
    try:
        cargar_vectores_disco()
        recuerdos = consultar_recuerdos()
        with _CACHE_BLOQUEO:
            faltan = list({_huella_documento(r): _texto_documento(r) for r in recuerdos
                           if _huella_documento(r) not in _VECTORES}.items())
        for inicio in range(0, len(faltan), lote):
            parte = faltan[inicio:inicio + lote]
            _anotar_vectores(parte, _embeddings([texto for _, texto in parte]))
            hechos += len(parte)
            _guardar_vectores_si_toca()     # si Elton se apaga a medias, no se pierde todo
    except (OSError, requests.RequestException, KeyError, TypeError, ValueError):
        pass
    finally:
        _PRECALENTANDO.clear()
        guardar_vectores_disco()
    return hechos


def _guardar_vectores_en_segundo_plano():
    """Tras una búsqueda que vectorizó recuerdos nuevos: guarda sin retrasar la respuesta."""
    if (not GUARDAR_VECTORES_EN_DISCO or not _VECTORES_SUCIOS or _PRECALENTANDO.is_set()
            or time.monotonic() - _VECTORES_ULTIMO_GUARDADO < INTERVALO_GUARDADO_VECTORES_S):
        return
    threading.Thread(target=guardar_vectores_disco, name="elton-vectores-disco", daemon=True).start()


def _precalentar_en_segundo_plano():
    if not PRECALENTAR_VECTORES or _PRECALENTANDO.is_set():
        return
    _PRECALENTANDO.set()
    threading.Thread(target=precalentar_vectores, name="elton-vectores", daemon=True).start()


def buscar_recuerdos(consulta, limite=MAX_RESULTADOS):
    if not isinstance(consulta, str) or not consulta.strip():
        return []
    if type(limite) is not int or limite <= 0:
        raise ValueError("El límite debe ser un entero positivo")
    recuerdos = consultar_recuerdos()
    if not recuerdos:
        return []
    limite = min(limite, MAX_RESULTADOS)
    cargar_vectores_disco()
    huellas = [_huella_documento(r) for r in recuerdos]
    consulta_embedding = "task: search result | query: " + consulta.strip()
    with _CACHE_BLOQUEO:
        vigentes = set(huellas)
        for huella in [h for h in _VECTORES if h not in vigentes]:
            del _VECTORES[huella]            # recuerdo borrado o cambiado
        # Copia de los vectores de ESTA búsqueda: si otro hilo cambia la memoria
        # a la vez, esta búsqueda sigue usando los documentos que leyó.
        locales = {h: _VECTORES[h] for h in huellas if h in _VECTORES}
        faltan = {}
        for huella, recuerdo in zip(huellas, recuerdos):
            if huella not in locales and huella not in faltan:
                faltan[huella] = _texto_documento(recuerdo)
    nuevos = list(faltan.items())[:MAX_VECTORES_POR_BUSQUEDA]
    try:
        vectores = _embeddings([consulta_embedding, *[texto for _, texto in nuevos]])
        if len(vectores) != len(nuevos) + 1:
            raise ValueError("Cantidad inesperada de vectores")
        vector_consulta = _normalizado(vectores[0])
        _anotar_vectores(nuevos, vectores[1:])
        if vector_consulta is None:
            raise ValueError("Vector de consulta vacío")
        for (huella, _texto), vector in zip(nuevos, vectores[1:]):
            normalizado = _normalizado(vector)
            if normalizado is not None:
                locales[huella] = normalizado
        vectores_documentos = [locales.get(h) for h in huellas]
        puntuados = []
        sin_vector = []
        for indice, (vector, recuerdo) in enumerate(zip(vectores_documentos, recuerdos)):
            if vector is None or len(vector) != len(vector_consulta):
                sin_vector.append(recuerdo)
                continue
            puntuados.append((_producto(vector_consulta, vector), indice, recuerdo))
        puntuados.sort(key=lambda item: (item[0], item[1]), reverse=True)
        resultado = [r for puntuacion, _, r in puntuados if puntuacion >= PUNTUACION_MINIMA][:limite]
        if sin_vector:
            # Memoria grande aún sin vectorizar del todo: el resto, por palabras.
            if len(faltan) > len(nuevos):
                _precalentar_en_segundo_plano()
            ids = {r["id"] for r in resultado}
            resultado += [r for r in _buscar_lexico(consulta, sin_vector, limite)
                          if r["id"] not in ids][:limite - len(resultado)]
    except (requests.RequestException, KeyError, TypeError, ValueError, ZeroDivisionError):
        resultado = _buscar_lexico(consulta, recuerdos, limite)
    _guardar_vectores_en_segundo_plano()
    anotar_uso(r["id"] for r in resultado)
    return resultado


# ------------------------------------------------------------ último uso

# Fecha en que cada recuerdo se usó por última vez como contexto (solo ids y
# fechas, nunca contenido). Vive en RAM y se guarda como mucho cada
# INTERVALO_GUARDADO_USO_S en datos/memoria_uso.json (0600), y al salir. Solo
# con REGISTRAR_USO (programa real): las pruebas no escriben nada.
_USO = {}
_USO_RUTA = None
_USO_SUCIO = False
_USO_ULTIMO_GUARDADO = time.monotonic()
_USO_BLOQUEO = threading.Lock()


def _ruta_uso():
    return ARCHIVO_MEMORIA.parent / NOMBRE_ARCHIVO_USO


def _cargar_uso_bajo_bloqueo():
    global _USO, _USO_RUTA, _USO_SUCIO
    ruta = _ruta_uso()
    if _USO_RUTA == ruta:
        return
    _USO, _USO_RUTA, _USO_SUCIO = {}, ruta, False
    try:
        descriptor = os.open(ruta, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return
    try:
        with os.fdopen(descriptor, "rb") as archivo:
            datos = json.loads(archivo.read(4 * 1024 * 1024).decode("utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(datos, dict):
        for clave, fecha in datos.items():
            if clave.isdecimal() and isinstance(fecha, str) and len(fecha) <= 40:
                _USO[int(clave)] = fecha


def leer_uso():
    """{id: fecha ISO del último uso} (copia)."""
    with _USO_BLOQUEO:
        _cargar_uso_bajo_bloqueo()
        return dict(_USO)


def anotar_uso(ids):
    global _USO_SUCIO
    if not REGISTRAR_USO:
        return
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _USO_BLOQUEO:
        _cargar_uso_bajo_bloqueo()
        for identificador in ids:
            _USO[identificador] = ahora
            _USO_SUCIO = True
        toca = time.monotonic() - _USO_ULTIMO_GUARDADO >= INTERVALO_GUARDADO_USO_S
    if toca:
        guardar_uso()


def guardar_uso():
    """Escribe el archivo de uso si hay cambios. Nunca lanza excepciones."""
    global _USO_SUCIO, _USO_ULTIMO_GUARDADO
    with _USO_BLOQUEO:
        if not _USO_SUCIO or _USO_RUTA is None:
            return
        ruta = _USO_RUTA
        contenido = json.dumps({str(k): v for k, v in sorted(_USO.items())}).encode("utf-8")
        _USO_SUCIO = False
        _USO_ULTIMO_GUARDADO = time.monotonic()
    temporal = ruta.parent / f".{NOMBRE_ARCHIVO_USO}.{secrets.token_hex(8)}.tmp"
    try:
        descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                             _PERMISOS_PRIVADOS)
        with os.fdopen(descriptor, "wb") as archivo:
            archivo.write(contenido)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, ruta)
    except OSError:
        try:
            os.unlink(temporal)
        except OSError:
            pass


def olvidar_uso(identificador):
    global _USO_SUCIO
    with _USO_BLOQUEO:
        if _USO.pop(identificador, None) is not None:
            _USO_SUCIO = True


def activar_programa_real():
    """Lo llaman la terminal y la app web: vectores en segundo plano y último uso."""
    global PRECALENTAR_VECTORES, REGISTRAR_USO, GUARDAR_VECTORES_EN_DISCO
    PRECALENTAR_VECTORES = True
    REGISTRAR_USO = True
    GUARDAR_VECTORES_EN_DISCO = True
    import atexit  # noqa: PLC0415
    atexit.register(guardar_uso)
    atexit.register(guardar_vectores_disco)


# ------------------------------------------------------------ estado

def _tamano_respaldos():
    directorio = ARCHIVO_MEMORIA.parent / (ARCHIVO_MEMORIA.name + ".backups")
    cantidad, total = 0, 0
    try:
        with os.scandir(directorio) as entradas:
            for entrada in entradas:
                if entrada.name.endswith(".bak") and entrada.is_file(follow_symlinks=False):
                    cantidad += 1
                    total += entrada.stat(follow_symlinks=False).st_size
    except OSError:
        pass
    return cantidad, total


def estado_memoria():
    """Cifras de la memoria (nunca contenido) y sugerencias de limpieza para /memoria estado."""
    import limpieza_memoria  # noqa: PLC0415  (nucleo/, como este módulo)

    recuerdos = consultar_recuerdos()
    por_categoria = {}
    for recuerdo in recuerdos:
        categoria = recuerdo["categoria"].strip().casefold()
        por_categoria[categoria] = por_categoria.get(categoria, 0) + 1
    try:
        tamano = os.stat(ARCHIVO_MEMORIA, follow_symlinks=False).st_size
    except OSError:
        tamano = 0
    respaldos, tamano_respaldos = _tamano_respaldos()
    uso = leer_uso()
    return {
        "recuerdos": len(recuerdos),
        "por_categoria": dict(sorted(por_categoria.items(), key=lambda item: (-item[1], item[0]))),
        "caracteres": sum(len(r["contenido"]) for r in recuerdos),
        "bytes_archivo": tamano,
        "respaldos": respaldos,
        "bytes_respaldos": tamano_respaldos,
        "vectores_en_cache": vectores_en_cache(),
        "con_uso_anotado": sum(1 for r in recuerdos if r["id"] in uso),
        "capacidad_recomendada": CAPACIDAD_RECOMENDADA,
        "sugerencias": limpieza_memoria.sugerencias(recuerdos, uso),
    }
