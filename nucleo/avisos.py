"""Avisos en el teléfono: cuando vence un recordatorio, se publica en un
servidor ntfy propio y la app ntfy del S23 lo muestra como notificación.
Ver docs/AVISOS_TELEFONO.md.

Qué hace y qué no:
- Solo LEE los recordatorios (asistente.vencidos()). No crea, no marca y no
  borra nada: avisar de un recordatorio que el dueño ya confirmó no es una
  acción nueva, así que no pasa por Elton Control (igual que la franja
  amarilla de vencidos en la app web).
- Si no hay configuración, no hace nada (ni crea archivos).

Configuración (fuera del repo): ~/.config/elton/avisos.json, permisos 600:
  {"url": "http://127.0.0.1:2586", "tema": "<tema secreto>"}
  Opcional: "token": "tk_..." (si el servidor ntfy pide usuario).

Seguridad:
- El tema funciona como una contraseña: nunca va al registro ni al repo.
- Solo se publica a 127.0.0.1 o a una dirección de Tailscale (100.64.0.0/10),
  escrita como número (nada de nombres que haya que resolver).
- Sin proxies del entorno y sin seguir redirecciones: el texto nunca puede
  terminar en otro servidor.
- Tiempo de espera corto, en un hilo aparte (el chat nunca espera) y
  reintentos limitados.
- Recuerda qué recordatorios ya avisó (datos/asistente/avisos_enviados.json,
  600) para no repetirlos tras un reinicio.
"""

import ipaddress
import json
import os
import re
import stat
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import asistente
import fechas

CONFIG = Path.home() / ".config" / "elton" / "avisos.json"
ESTADO = "avisos_enviados.json"      # dentro de asistente.DIRECTORIO
INTERVALO_S = 30                      # cada cuánto se revisan los vencidos
TIEMPO_ESPERA_S = 5                   # por intento de envío
INTENTOS = 2                          # por recordatorio y revisión
PAUSA_REINTENTO_S = 1
MAX_RONDAS_FALLIDAS = 5               # después se deja de intentar ese recordatorio
MAX_POR_REVISION = 5                  # no inundar el teléfono de golpe
ANTIGUEDAD_MAXIMA = timedelta(hours=24)   # vencidos más viejos no se avisan
MAX_ESTADO = 1000
MAX_BYTES_CONFIG = 4096
TEMA = re.compile(r"^[A-Za-z0-9_-]{16,64}$")   # ntfy: hasta 64; aquí al menos 16 (secreto)
TOKEN = re.compile(r"^tk_[A-Za-z0-9_-]{1,125}$")
RED_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
LOCAL = ipaddress.ip_address("127.0.0.1")


class ErrorConfig(ValueError):
    """La configuración de avisos no vale (el mensaje nunca contiene el tema)."""


def _log(texto):
    """Al diario del servicio. Nunca el tema, el token ni el texto del recordatorio."""
    sys.stderr.write(f"[avisos] {texto}\n")
    sys.stderr.flush()


# ------------------------------------------------------------------ configuración

def host_permitido(host):
    """Solo 127.0.0.1 o una dirección IPv4 de Tailscale (100.64.0.0/10), como número."""
    try:
        direccion = ipaddress.IPv4Address(host or "")
    except ValueError:
        return False
    return direccion == LOCAL or direccion in RED_TAILSCALE


def validar_config(datos):
    """Comprueba la configuración y devuelve {"url_tema", "token"}; si no vale, ErrorConfig."""
    if not isinstance(datos, dict):
        raise ErrorConfig("el archivo no es un objeto JSON")
    url, tema, token = datos.get("url"), datos.get("tema"), datos.get("token")
    if not isinstance(url, str) or len(url) > 100:
        raise ErrorConfig("falta «url» o no es texto")
    try:
        partes = urlsplit(url.strip())
        puerto = partes.port
    except ValueError:
        raise ErrorConfig("la «url» no es válida") from None
    if partes.scheme not in ("http", "https"):
        raise ErrorConfig("la «url» debe empezar por http:// o https://")
    if partes.username or partes.password or partes.query or partes.fragment \
            or partes.path not in ("", "/"):
        raise ErrorConfig("la «url» debe ser solo esquema, dirección y puerto (sin ruta)")
    if not host_permitido(partes.hostname):
        raise ErrorConfig("la «url» debe apuntar a 127.0.0.1 o a una dirección 100.x de Tailscale")
    if not isinstance(tema, str) or not TEMA.fullmatch(tema):
        raise ErrorConfig("el «tema» debe tener de 16 a 64 letras, números, «-» o «_»")
    if token is not None and (not isinstance(token, str) or not TOKEN.fullmatch(token)):
        raise ErrorConfig("el «token» no tiene el formato tk_…")
    base = f"{partes.scheme}://{partes.hostname}" + (f":{puerto}" if puerto else "")
    return {"url_tema": f"{base}/{tema}", "token": token}


def leer_config(archivo=None):
    """La configuración validada, o None si no existe. ErrorConfig si existe pero no vale.

    Se exige: archivo normal (sin enlaces simbólicos), del propio usuario y
    sin permisos para nadie más (600 o 400).
    """
    archivo = Path(archivo or CONFIG)
    try:
        fd = os.open(archivo, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ErrorConfig(f"no pude abrir la configuración ({error.strerror})") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ErrorConfig("la configuración no es un archivo normal")
        if info.st_uid != os.getuid():
            raise ErrorConfig("la configuración no es de tu usuario")
        if info.st_mode & 0o077:
            raise ErrorConfig("la configuración tiene permisos abiertos: usa chmod 600")
        if info.st_size > MAX_BYTES_CONFIG:
            raise ErrorConfig("la configuración es demasiado grande")
        with os.fdopen(fd, "rb") as entrada:
            fd = None
            contenido = entrada.read(MAX_BYTES_CONFIG + 1)
    finally:
        if fd is not None:
            os.close(fd)
    try:
        datos = json.loads(contenido.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ErrorConfig("la configuración no es JSON válido") from None
    return validar_config(datos)


# ------------------------------------------------------------------ envío

class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None    # una redirección se trata como error: nunca se sigue


# Sin ProxyHandler del entorno (http_proxy…): la petición va directa al host validado.
_ABRIDOR = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SinRedirecciones())


def publicar(config, titulo, mensaje, intentos=None, tiempo_espera=None, pausa=None):
    """Publica un aviso. Devuelve True si el servidor lo aceptó. Nunca lanza.

    El título debe ser ASCII (va en una cabecera); el mensaje puede llevar
    acentos (va en el cuerpo, UTF-8).
    """
    intentos = intentos or INTENTOS
    tiempo_espera = tiempo_espera or TIEMPO_ESPERA_S
    pausa = PAUSA_REINTENTO_S if pausa is None else pausa
    cabeceras = {"Title": titulo, "Priority": "high", "Tags": "alarm_clock",
                 "Content-Type": "text/plain; charset=utf-8"}
    if config.get("token"):
        cabeceras["Authorization"] = f"Bearer {config['token']}"
    for intento in range(1, intentos + 1):
        peticion = urllib.request.Request(config["url_tema"], data=mensaje.encode("utf-8"),
                                          headers=cabeceras, method="POST")
        try:
            with _ABRIDOR.open(peticion, timeout=tiempo_espera) as respuesta:
                if 200 <= respuesta.status < 300:
                    return True
                motivo = f"respuesta {respuesta.status}"
        except urllib.error.HTTPError as error:
            motivo = f"respuesta {error.code}"
            if 300 <= error.code < 500 and error.code != 429:
                _log(f"el servidor rechazó el aviso ({motivo}); no se reintenta ahora")
                return False
        except (urllib.error.URLError, OSError, ValueError) as error:
            # Solo el tipo de error: su texto podría incluir la dirección con el tema.
            motivo = type(getattr(error, "reason", error)).__name__
        _log(f"no se pudo enviar el aviso (intento {intento} de {intentos}: {motivo})")
        if intento < intentos:
            time.sleep(pausa)
    return False


def texto_aviso(recordatorio):
    momento = fechas.desde_iso(recordatorio["cuando"])
    cuando = momento.strftime("%d/%m/%Y %H:%M") if momento else ""
    return f"{recordatorio['texto']}\n({cuando} · márcalo con /hecho {recordatorio['id']})"


# ------------------------------------------------------------------ estado (ya avisados)

def _clave(recordatorio):
    return f"{recordatorio['id']}|{recordatorio['cuando']}"


def _archivo_estado():
    return Path(asistente.DIRECTORIO) / ESTADO


def leer_estado():
    """Claves ya avisadas → momento del aviso. Un archivo dañado se trata como vacío."""
    try:
        fd = os.open(_archivo_estado(), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return {}
    try:
        with os.fdopen(fd, "rb") as entrada:
            datos = json.loads(entrada.read(1024 * 1024).decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        _log("el archivo de avisos enviados está dañado; lo empiezo de nuevo")
        return {}
    enviados = datos.get("enviados") if isinstance(datos, dict) else None
    if not isinstance(enviados, dict):
        return {}
    return {k: v for k, v in enviados.items() if isinstance(k, str) and isinstance(v, str)}


def guardar_estado(enviados):
    """Escritura atómica, archivo 600, sin seguir enlaces simbólicos."""
    if len(enviados) > MAX_ESTADO:
        enviados = dict(sorted(enviados.items(), key=lambda kv: kv[1])[-MAX_ESTADO:])
    directorio = Path(asistente.DIRECTORIO)
    directorio.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directorio.is_symlink():
        raise OSError("la carpeta del asistente es un enlace simbólico")
    temporal = directorio / f".{ESTADO}.{os.getpid()}.tmp"
    fd = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as salida:
            json.dump({"version": 1, "enviados": enviados}, salida, ensure_ascii=False)
            salida.flush()
            os.fsync(salida.fileno())
        os.replace(temporal, directorio / ESTADO)
    except BaseException:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise


# ------------------------------------------------------------------ revisión periódica

class Vigilante:
    """Revisa los vencidos cada INTERVALO_S en un hilo aparte y avisa de los nuevos."""

    def __init__(self, archivo_config=None, intervalo=INTERVALO_S):
        self.archivo_config = archivo_config
        self.intervalo = intervalo
        self._fallos = {}            # clave → rondas fallidas (solo en memoria)
        self._parar = threading.Event()
        self._hilo = None
        self._ultimo_error_config = None

    def revisar(self, ahora=None):
        """Una revisión. Devuelve cuántos avisos se enviaron. Nunca lanza."""
        try:
            return self._revisar(ahora or datetime.now(fechas.ZONA))
        except Exception as error:   # el hilo nunca debe morir
            _log(f"error inesperado al revisar los recordatorios ({type(error).__name__})")
            return 0

    def _revisar(self, ahora):
        try:
            config = leer_config(self.archivo_config)
        except ErrorConfig as error:
            if str(error) != self._ultimo_error_config:     # avisar una vez, no cada 30 s
                _log(f"avisos desactivados: {error}")
                self._ultimo_error_config = str(error)
            return 0
        self._ultimo_error_config = None
        if config is None:
            return 0
        try:
            vencidos = asistente.vencidos(ahora)
        except (asistente.ErrorAsistente, OSError, ValueError):
            return 0
        enviados = leer_estado()
        cambiado = False
        nuevos = []
        for recordatorio in vencidos:
            clave = _clave(recordatorio)
            if clave in enviados or self._fallos.get(clave, 0) >= MAX_RONDAS_FALLIDAS:
                continue
            momento = fechas.desde_iso(recordatorio["cuando"])
            if momento is None or ahora - momento > ANTIGUEDAD_MAXIMA:
                enviados[clave] = ahora.isoformat(timespec="seconds")   # demasiado viejo: no se avisa
                cambiado = True
                continue
            nuevos.append((clave, recordatorio))
        cuenta = 0
        for clave, recordatorio in nuevos[:MAX_POR_REVISION]:
            if publicar(config, "Elton: recordatorio", texto_aviso(recordatorio)):
                enviados[clave] = ahora.isoformat(timespec="seconds")
                self._fallos.pop(clave, None)
                cambiado = True
                cuenta += 1
            else:
                self._fallos[clave] = self._fallos.get(clave, 0) + 1
                if self._fallos[clave] >= MAX_RONDAS_FALLIDAS:
                    _log(f"dejo de intentar el aviso del recordatorio {recordatorio['id']}")
                break    # si el servidor no responde, no insistir con los demás en esta ronda
        if cambiado:
            try:
                guardar_estado(enviados)
            except OSError as error:
                _log(f"no pude guardar los avisos enviados ({type(error).__name__})")
        if cuenta:
            _log(f"{cuenta} aviso(s) enviado(s) al teléfono")
        return cuenta

    def _bucle(self):
        while not self._parar.wait(self.intervalo):
            self.revisar()

    def iniciar(self):
        if self._hilo is None:
            self._hilo = threading.Thread(target=self._bucle, name="elton-avisos", daemon=True)
            self._hilo.start()
        return self

    def parar(self):
        self._parar.set()
