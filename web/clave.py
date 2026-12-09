"""Contraseña del dueño para la app web: solo se guarda su huella scrypt.

La contraseña nunca se escribe en disco ni en el registro: solo una huella
scrypt con una sal aleatoria, en ~/elton/datos/web/clave.json (carpeta 700,
archivo 600). Para crearla o cambiarla, el dueño ejecuta desde ~/elton:

    python3 -m web.clave

Pide la contraseña dos veces (mínimo 8 caracteres) sin mostrarla en pantalla.
"""

import getpass
import hashlib
import hmac
import json
import os
import secrets
import stat
import sys
from pathlib import Path

ARCHIVO = Path.home() / "elton" / "datos" / "web" / "clave.json"
MINIMO = 8
MAXIMO = 1024          # una contraseña enorme solo serviría para gastar CPU
VERSION = 1
# Parámetros scrypt: n=2^15, r=8 → 32 MiB de memoria y ~0,2 s por intento.
N, R, P = 2 ** 15, 8, 1
LARGO_SAL = 16
LARGO_HUELLA = 32
_MAXMEM = 128 * 1024 * 1024
_MAX_ARCHIVO = 4096


class ErrorClave(Exception):
    """El archivo de la clave falta, no se puede leer o no es válido."""


def _derivar(clave, sal, n, r, p):
    return hashlib.scrypt(clave.encode("utf-8"), salt=sal, n=n, r=r, p=p,
                          maxmem=_MAXMEM, dklen=LARGO_HUELLA)


def validar_clave_nueva(clave):
    """Devuelve un mensaje de error en español, o None si la contraseña sirve."""
    if not isinstance(clave, str) or len(clave) < MINIMO:
        return f"La contraseña debe tener al menos {MINIMO} caracteres."
    if len(clave) > MAXIMO:
        return f"La contraseña no puede pasar de {MAXIMO} caracteres."
    if clave != clave.strip():
        return "La contraseña no puede empezar ni terminar con espacios."
    return None


def crear_huella(clave):
    """Datos que se guardan: algoritmo, parámetros, sal y huella (nunca la contraseña)."""
    error = validar_clave_nueva(clave)
    if error:
        raise ValueError(error)
    sal = secrets.token_bytes(LARGO_SAL)
    return {"version": VERSION, "algoritmo": "scrypt", "n": N, "r": R, "p": P,
            "sal": sal.hex(), "huella": _derivar(clave, sal, N, R, P).hex()}


def _validar_datos(datos):
    """Comprueba el formato para que un archivo alterado no pueda pedir parámetros absurdos."""
    if not isinstance(datos, dict) or datos.get("version") != VERSION or datos.get("algoritmo") != "scrypt":
        raise ErrorClave("formato de la clave no reconocido")
    n, r, p = datos.get("n"), datos.get("r"), datos.get("p")
    for valor in (n, r, p):
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise ErrorClave("parámetros de la clave no válidos")
    if not (2 ** 14 <= n <= 2 ** 20 and n & (n - 1) == 0 and 1 <= r <= 16 and 1 <= p <= 4):
        raise ErrorClave("parámetros de la clave fuera de rango")
    try:
        sal, huella = bytes.fromhex(datos["sal"]), bytes.fromhex(datos["huella"])
    except (KeyError, TypeError, ValueError) as error:
        raise ErrorClave("sal o huella no válidas") from error
    if len(sal) < 16 or len(huella) != LARGO_HUELLA:
        raise ErrorClave("sal o huella de largo no válido")
    return n, r, p, sal, huella


def verificar(clave, datos):
    """True si la contraseña coincide. Compara en tiempo constante. Nunca lanza por la contraseña."""
    n, r, p, sal, huella = _validar_datos(datos)
    if not isinstance(clave, str) or not 0 < len(clave) <= MAXIMO:
        return False
    return hmac.compare_digest(_derivar(clave, sal, n, r, p), huella)


def guardar(datos, ruta=None):
    """Escribe el archivo con permisos 600 en una carpeta 700, sin seguir enlaces."""
    ruta = Path(ruta or ARCHIVO)
    _validar_datos(datos)
    ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(ruta.parent, 0o700)
    temporal = ruta.with_name(f".{ruta.name}.{secrets.token_hex(4)}.tmp")
    descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            os.write(descriptor, (json.dumps(datos) + "\n").encode())
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temporal, ruta)   # sustituye de una vez: nunca queda un archivo a medias
    except BaseException:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise


def leer(ruta=None):
    """Lee y valida el archivo de la clave. Lanza ErrorClave si falta o no es válido."""
    ruta = Path(ruta or ARCHIVO)
    try:
        descriptor = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError as error:
        raise ErrorClave("todavía no hay contraseña: ejecuta «python3 -m web.clave» en ~/elton") from error
    except OSError as error:
        raise ErrorClave(f"no puedo abrir el archivo de la clave ({type(error).__name__})") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_ARCHIVO:
            raise ErrorClave("el archivo de la clave no es válido")
        if info.st_mode & 0o077:
            raise ErrorClave("el archivo de la clave tiene permisos demasiado abiertos (deben ser 600)")
        contenido = os.read(descriptor, _MAX_ARCHIVO + 1)
    finally:
        os.close(descriptor)
    try:
        datos = json.loads(contenido)
    except ValueError as error:
        raise ErrorClave("el archivo de la clave está dañado") from error
    _validar_datos(datos)
    return datos


def main():
    print("Contraseña de la app web de Elton")
    print(f"Se guardará solo su huella (scrypt) en {ARCHIVO}.")
    if ARCHIVO.exists():
        if input("Ya hay una contraseña. ¿Quieres reemplazarla? (s/n): ").strip().casefold() not in {"s", "si", "sí"}:
            print("No cambié nada.")
            return 1
    for _ in range(3):
        clave = getpass.getpass(f"Nueva contraseña (mínimo {MINIMO} caracteres): ")
        error = validar_clave_nueva(clave)
        if error:
            print(error)
            continue
        if getpass.getpass("Repítela: ") != clave:
            print("No coinciden. Vuelve a intentarlo.")
            continue
        guardar(crear_huella(clave))
        print("Listo: contraseña guardada. Si la app web estaba abierta, la nueva vale desde ya.")
        return 0
    print("No guardé nada.")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado: no guardé nada.")
        sys.exit(1)
