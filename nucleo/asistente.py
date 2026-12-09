"""Almacén del asistente personal: recordatorios, notas y listas.

Solo guarda y lee; NO decide nada. Cada escritura llega aquí desde el
ejecutor de Elton Control (control/ejecutor.py), después de que el dueño la
confirmara. Leer sí se puede sin Control (por ejemplo, para avisar de los
recordatorios vencidos), porque no cambia nada.

Archivos (en DIRECTORIO, carpeta 700, archivos 600):
  recordatorios.json  {"version": 1, "siguiente_id": n, "recordatorios": [...]}
  notas.json          {"version": 1, "siguiente_id": n, "notas": [...]}
  listas.json         {"version": 1, "listas": {"compras": {"siguiente_id": n, "elementos": [...]}}}

Seguridad:
- Nunca se siguen enlaces simbólicos (O_NOFOLLOW) ni en la carpeta ni en los archivos.
- Escritura atómica: archivo temporal en la misma carpeta, fsync y os.replace.
  Si algo falla a mitad, el archivo anterior queda intacto.
- Un bloqueo (flock) evita que dos procesos (terminal y app web) se pisen.
- Un archivo dañado no se sobrescribe: se avisa y no se toca.
"""

import fcntl
import json
import os
import re
import secrets
import stat
import threading
from datetime import datetime
from pathlib import Path

import fechas

DIRECTORIO = Path.home() / "elton" / "datos" / "asistente"
RECORDATORIOS = "recordatorios.json"
NOTAS = "notas.json"
LISTAS = "listas.json"
_BLOQUEO_ARCHIVO = ".bloqueo"
_PERMISOS_ARCHIVO = 0o600
_PERMISOS_DIRECTORIO = 0o700
MAX_BYTES = 1024 * 1024

# Límites. control/lista_blanca.py los repite (Control no importa nucleo/);
# un test comprueba que coinciden.
MAX_TEXTO_RECORDATORIO = 200
MAX_TEXTO_NOTA = 1000
MAX_TEXTO_ELEMENTO = 100
MAX_ELEMENTOS_POR_PETICION = 20
MAX_NOMBRE_LISTA = 30
MAX_RECORDATORIOS = 500       # pendientes + hechos; los hechos más viejos se descartan
MAX_RECORDATORIOS_PENDIENTES = 200
MAX_NOTAS = 500
MAX_LISTAS = 20
MAX_ELEMENTOS_POR_LISTA = 200
NOMBRE_LISTA = re.compile(r"^[a-z0-9ñáéíóúü_-]{1,%d}$" % MAX_NOMBRE_LISTA)

_bloqueo_hilos = threading.Lock()


class ErrorAsistente(RuntimeError):
    """No se pudo leer o guardar el almacén del asistente (o los datos no valen)."""


# ------------------------------------------------------------------ validación

def _sin_control(texto):
    return all(c.isprintable() or c == " " for c in texto)


def validar_texto(valor, maximo, que="El texto"):
    if not isinstance(valor, str):
        raise ErrorAsistente(f"{que} debe ser texto.")
    valor = valor.strip()
    if not valor:
        raise ErrorAsistente(f"{que} no puede estar vacío.")
    if len(valor) > maximo:
        raise ErrorAsistente(f"{que} supera {maximo} caracteres.")
    if not _sin_control(valor):
        raise ErrorAsistente(f"{que} contiene caracteres de control no permitidos.")
    return valor


def validar_nombre_lista(valor):
    if not isinstance(valor, str) or not NOMBRE_LISTA.fullmatch(valor):
        raise ErrorAsistente("El nombre de la lista solo puede tener letras minúsculas, números, «-» o «_» "
                             f"(hasta {MAX_NOMBRE_LISTA}), sin espacios. Por ejemplo: compras.")
    return valor


def validar_cuando(valor):
    momento = fechas.desde_iso(valor)
    if momento is None:
        raise ErrorAsistente("La fecha del recordatorio no es válida.")
    return momento


def _ahora_iso():
    return datetime.now(fechas.ZONA).isoformat(timespec="seconds")


def _vacio(nombre):
    if nombre == LISTAS:
        return {"version": 1, "listas": {}}
    clave = "recordatorios" if nombre == RECORDATORIOS else "notas"
    return {"version": 1, "siguiente_id": 1, clave: []}


def _es_entero(valor):
    return isinstance(valor, int) and not isinstance(valor, bool) and valor > 0


def _validar_forma(nombre, datos):
    """Comprobación de la forma del archivo: si no encaja, no se toca."""
    if not isinstance(datos, dict) or datos.get("version") != 1:
        return False
    if nombre == LISTAS:
        listas = datos.get("listas")
        if not isinstance(listas, dict):
            return False
        for clave, lista in listas.items():
            if not isinstance(clave, str) or not NOMBRE_LISTA.fullmatch(clave) or not isinstance(lista, dict):
                return False
            if not _es_entero(lista.get("siguiente_id")) or not isinstance(lista.get("elementos"), list):
                return False
            if not all(isinstance(e, dict) and _es_entero(e.get("id")) and isinstance(e.get("texto"), str)
                       for e in lista["elementos"]):
                return False
        return True
    clave = "recordatorios" if nombre == RECORDATORIOS else "notas"
    elementos = datos.get(clave)
    if not _es_entero(datos.get("siguiente_id")) or not isinstance(elementos, list):
        return False
    for elemento in elementos:
        if not isinstance(elemento, dict) or not _es_entero(elemento.get("id")) \
                or not isinstance(elemento.get("texto"), str):
            return False
        if nombre == RECORDATORIOS and (not isinstance(elemento.get("cuando"), str)
                                        or fechas.desde_iso(elemento["cuando"]) is None):
            return False
    return True


# ------------------------------------------------------------------ archivos

def _abrir_directorio(crear):
    """Abre la carpeta del almacén. Sin crear: None si no existe (leer nunca crea nada)."""
    directorio = Path(DIRECTORIO)
    try:
        if directorio.is_symlink():
            raise ErrorAsistente("La carpeta del asistente es un enlace simbólico; no la uso.")
        if not crear and not directorio.exists():
            return None
        directorio.mkdir(mode=_PERMISOS_DIRECTORIO, parents=True, exist_ok=True)
        descriptor = os.open(directorio, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as error:
        raise ErrorAsistente(f"No pude abrir la carpeta del asistente: {error.strerror}") from error
    try:
        datos = os.fstat(descriptor)
        if datos.st_uid != os.getuid():
            raise ErrorAsistente("La carpeta del asistente no es de tu usuario.")
        if stat.S_IMODE(datos.st_mode) != _PERMISOS_DIRECTORIO:
            os.fchmod(descriptor, _PERMISOS_DIRECTORIO)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _leer(directorio_fd, nombre):
    try:
        descriptor = os.open(nombre, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directorio_fd)
    except FileNotFoundError:
        return _vacio(nombre)
    except OSError as error:
        raise ErrorAsistente(f"No pude abrir {nombre}: {error.strerror}") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ErrorAsistente(f"{nombre} no es un archivo normal de tu usuario; no lo uso.")
        if info.st_size > MAX_BYTES:
            raise ErrorAsistente(f"{nombre} es demasiado grande; no lo uso.")
        if stat.S_IMODE(info.st_mode) != _PERMISOS_ARCHIVO:
            os.fchmod(descriptor, _PERMISOS_ARCHIVO)
        partes = []
        while True:
            trozo = os.read(descriptor, 65536)
            if not trozo:
                break
            partes.append(trozo)
    finally:
        os.close(descriptor)
    try:
        datos = json.loads(b"".join(partes).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ErrorAsistente(f"{nombre} está dañado; no lo toco. Revísalo o pide ayuda a Claude.") from None
    if not _validar_forma(nombre, datos):
        raise ErrorAsistente(f"{nombre} tiene un formato inesperado; no lo toco.")
    return datos


def _escribir(directorio_fd, nombre, datos):
    contenido = (json.dumps(datos, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    if len(contenido) > MAX_BYTES:
        raise ErrorAsistente(f"{nombre} sería demasiado grande; borra algo antes.")
    temporal = f".{nombre}.{secrets.token_hex(6)}.tmp"
    descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         _PERMISOS_ARCHIVO, dir_fd=directorio_fd)
    try:
        try:
            os.fchmod(descriptor, _PERMISOS_ARCHIVO)
            vista = memoryview(contenido)
            while vista:
                escritos = os.write(descriptor, vista)
                vista = vista[escritos:]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temporal, nombre, src_dir_fd=directorio_fd, dst_dir_fd=directorio_fd)
        os.fsync(directorio_fd)
    except BaseException:
        try:
            os.unlink(temporal, dir_fd=directorio_fd)
        except OSError:
            pass
        raise


def _con_bloqueo(nombre, modificador=None):
    """Lee (y, con modificador, cambia y guarda) un archivo bajo bloqueo exclusivo.

    modificador(datos) cambia `datos` en su sitio y devuelve el valor de la operación.
    """
    with _bloqueo_hilos:
        directorio_fd = _abrir_directorio(crear=modificador is not None)
        if directorio_fd is None:
            return _vacio(nombre)
        try:
            try:
                bloqueo = os.open(_BLOQUEO_ARCHIVO, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                                  _PERMISOS_ARCHIVO, dir_fd=directorio_fd)
            except OSError as error:
                raise ErrorAsistente(f"No pude bloquear el almacén del asistente: {error.strerror}") from error
            try:
                fcntl.flock(bloqueo, fcntl.LOCK_EX)
                datos = _leer(directorio_fd, nombre)
                if modificador is None:
                    return datos
                valor = modificador(datos)
                try:
                    _escribir(directorio_fd, nombre, datos)
                except OSError as error:
                    raise ErrorAsistente(f"No pude guardar {nombre}: {error.strerror}") from error
                return valor
            finally:
                os.close(bloqueo)
        finally:
            os.close(directorio_fd)


# ------------------------------------------------------------------ recordatorios

def crear_recordatorio(texto, cuando):
    texto = validar_texto(texto, MAX_TEXTO_RECORDATORIO, "El recordatorio")
    momento = validar_cuando(cuando)

    def modificar(datos):
        lista = datos["recordatorios"]
        if sum(1 for r in lista if not r.get("hecho")) >= MAX_RECORDATORIOS_PENDIENTES:
            raise ErrorAsistente(f"Ya tienes {MAX_RECORDATORIOS_PENDIENTES} recordatorios pendientes; "
                                 "marca o borra alguno antes.")
        nuevo = {"id": datos["siguiente_id"], "texto": texto,
                 "cuando": momento.isoformat(timespec="seconds"), "creado": _ahora_iso(), "hecho": None}
        datos["siguiente_id"] += 1
        lista.append(nuevo)
        # Si hay demasiados, se descartan los hechos más antiguos.
        while len(lista) > MAX_RECORDATORIOS:
            hechos = [r for r in lista if r.get("hecho")]
            if not hechos:
                break
            lista.remove(min(hechos, key=lambda r: r["hecho"]))
        return dict(nuevo)
    return _con_bloqueo(RECORDATORIOS, modificar)


def _buscar(lista, identificador):
    return next((e for e in lista if e["id"] == identificador), None)


def completar_recordatorio(identificador):
    """Marca un recordatorio como hecho. Devuelve el recordatorio o None si no está pendiente."""
    def modificar(datos):
        recordatorio = _buscar(datos["recordatorios"], identificador)
        if recordatorio is None or recordatorio.get("hecho"):
            return None
        recordatorio["hecho"] = _ahora_iso()
        return dict(recordatorio)
    return _con_bloqueo(RECORDATORIOS, modificar)


def borrar_recordatorio(identificador):
    def modificar(datos):
        recordatorio = _buscar(datos["recordatorios"], identificador)
        if recordatorio is not None:
            datos["recordatorios"].remove(recordatorio)
        return recordatorio
    return _con_bloqueo(RECORDATORIOS, modificar)


def recordatorios_pendientes():
    datos = _con_bloqueo(RECORDATORIOS)
    pendientes = [r for r in datos["recordatorios"] if not r.get("hecho")]
    return sorted(pendientes, key=lambda r: (fechas.desde_iso(r["cuando"]), r["id"]))


def vencidos(ahora=None):
    """Recordatorios pendientes cuya hora ya llegó (los más antiguos primero)."""
    ahora = ahora or datetime.now(fechas.ZONA)
    return [r for r in recordatorios_pendientes() if fechas.desde_iso(r["cuando"]) <= ahora]


# ------------------------------------------------------------------ notas

def crear_nota(texto):
    texto = validar_texto(texto, MAX_TEXTO_NOTA, "La nota")

    def modificar(datos):
        if len(datos["notas"]) >= MAX_NOTAS:
            raise ErrorAsistente(f"Ya tienes {MAX_NOTAS} notas; borra alguna antes.")
        nueva = {"id": datos["siguiente_id"], "texto": texto, "creada": _ahora_iso()}
        datos["siguiente_id"] += 1
        datos["notas"].append(nueva)
        return dict(nueva)
    return _con_bloqueo(NOTAS, modificar)


def borrar_nota(identificador):
    def modificar(datos):
        nota = _buscar(datos["notas"], identificador)
        if nota is not None:
            datos["notas"].remove(nota)
        return nota
    return _con_bloqueo(NOTAS, modificar)


def notas():
    return list(_con_bloqueo(NOTAS)["notas"])


# ------------------------------------------------------------------ listas

def validar_elementos(elementos):
    if not isinstance(elementos, list) or not elementos:
        raise ErrorAsistente("Indica al menos un elemento.")
    if len(elementos) > MAX_ELEMENTOS_POR_PETICION:
        raise ErrorAsistente(f"Como mucho {MAX_ELEMENTOS_POR_PETICION} elementos a la vez.")
    return [validar_texto(e, MAX_TEXTO_ELEMENTO, "Cada elemento") for e in elementos]


def agregar_a_lista(lista, elementos):
    lista = validar_nombre_lista(lista)
    elementos = validar_elementos(elementos)

    def modificar(datos):
        listas = datos["listas"]
        if lista not in listas:
            if len(listas) >= MAX_LISTAS:
                raise ErrorAsistente(f"Ya tienes {MAX_LISTAS} listas; borra alguna antes.")
            listas[lista] = {"siguiente_id": 1, "elementos": []}
        actual = listas[lista]
        if len(actual["elementos"]) + len(elementos) > MAX_ELEMENTOS_POR_LISTA:
            raise ErrorAsistente(f"La lista «{lista}» tendría más de {MAX_ELEMENTOS_POR_LISTA} elementos.")
        agregados = []
        for texto in elementos:
            nuevo = {"id": actual["siguiente_id"], "texto": texto, "agregado": _ahora_iso()}
            actual["siguiente_id"] += 1
            actual["elementos"].append(nuevo)
            agregados.append(dict(nuevo))
        return {"lista": lista, "agregados": agregados}
    return _con_bloqueo(LISTAS, modificar)


def tachar_de_lista(lista, identificador):
    """Quita un elemento (ya comprado o hecho). Devuelve el elemento o None."""
    lista = validar_nombre_lista(lista)

    def modificar(datos):
        actual = datos["listas"].get(lista)
        elemento = _buscar(actual["elementos"], identificador) if actual else None
        if elemento is not None:
            actual["elementos"].remove(elemento)
        return elemento
    return _con_bloqueo(LISTAS, modificar)


def borrar_lista(lista):
    """Borra una lista entera. Devuelve cuántos elementos tenía o None si no existía."""
    lista = validar_nombre_lista(lista)

    def modificar(datos):
        actual = datos["listas"].pop(lista, None)
        return None if actual is None else {"lista": lista, "elementos": len(actual["elementos"])}
    return _con_bloqueo(LISTAS, modificar)


def listas():
    """{nombre: [elementos]} ordenado por nombre."""
    datos = _con_bloqueo(LISTAS)["listas"]
    return {nombre: list(datos[nombre]["elementos"]) for nombre in sorted(datos)}


def consultar(tipo):
    if tipo == "recordatorios":
        return recordatorios_pendientes()
    if tipo == "notas":
        return notas()
    if tipo == "listas":
        return listas()
    raise ErrorAsistente("Tipo de consulta no válido.")
