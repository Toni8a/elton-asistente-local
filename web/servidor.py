"""Servidor de la app web de Elton (v1). Ver docs/APP_WEB.md.

Seguridad, en resumen:
- Escucha SOLO en 127.0.0.1. El teléfono llega por un túnel SSH desde Termux,
  así que nunca hay un puerto abierto a la red.
- Entrada con la contraseña del dueño (huella scrypt, web/clave.py). Al
  entrar se crea un token aleatorio; en disco (datos/web/sesiones.json, 600)
  solo se guarda su huella SHA-256, así la sesión sobrevive a un reinicio
  del servidor. La cookie es HttpOnly y SameSite=Lax (los POST se protegen
  además con Origin/Host). «Cerrar sesión» la borra también del disco.
- Todo lo que cambia algo es POST con JSON y pasa la comprobación de Host y
  Origin (contra el «DNS rebinding» y las peticiones desde otras webs).
- Cabeceras estrictas: CSP sin scripts en línea, nosniff, sin Referer y sin
  caché en la API.
- Cada sesión web tiene sus propias conversaciones abiertas (hasta 3) y cada
  una su propia Sesion de Elton (cierra el hallazgo H): la web y la terminal
  nunca se mezclan, ni dos conversaciones entre sí. Las confirmaciones pasan
  por Elton Control con la Sesion de su conversación, igual que en la
  terminal, y nunca se guardan en disco. Al cerrar una conversación queda en
  «Conversaciones anteriores» (datos/web/conversaciones/, 600); solo se borra
  si el dueño lo confirma.
- Asistente (recordatorios, notas, listas): los paneles leen por Elton Control
  y sus botones solo envían el mismo comando que se teclearía; toda escritura
  espera la confirmación del dueño (docs/ASISTENTE.md).

Uso (desde ~/elton):  python3 -m web.servidor [--puerto 8765]
"""

import argparse
import hashlib
import json
import mimetypes
import re
import secrets
import sys
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import elton  # noqa: E402
import asistente_chat  # noqa: E402
import avisos  # noqa: E402
import control  # noqa: E402
import guia_comandos  # noqa: E402
import metricas  # noqa: E402
import motores  # noqa: E402
import vision  # noqa: E402
import dictado  # noqa: E402
import respaldos  # noqa: E402
import base64  # noqa: E402
import binascii  # noqa: E402
from web import almacen  # noqa: E402
from web import clave as clave_web  # noqa: E402

DIRECCION = "127.0.0.1"   # fija: nunca 0.0.0.0
PUERTO = 8765
ESTATICO = Path(__file__).resolve().parent / "estatico"
COOKIE = "elton_sesion"
INACTIVIDAD_S = 7 * 24 * 3600      # una sesión sin uso 7 días caduca (decisión del dueño, 2026-12-09)
DURACION_MAXIMA_S = 30 * 24 * 3600 # y ninguna dura más de 30 días (si pierdes un teléfono: «Cerrar sesión en los demás equipos»)
MAX_SESIONES = 10                  # un solo dueño: más sesiones serían basura
INTENTOS_MAX = 5                   # fallos de contraseña permitidos…
VENTANA_INTENTOS_S = 5 * 60        # …en esta ventana; después, a esperar
MAX_CUERPO = 32 * 1024
MAX_CUERPO_FOTO = 2 * 1024 * 1024   # /api/foto: la app ya achica la foto (≈ 50-300 KB)
MAX_CUERPO_VOZ = 3 * 1024 * 1024    # /api/voz: hasta 60 s de WAV 16 kHz mono en base64 (≈ 2,6 MB)
LIMITES_CUERPO = {"/api/foto": MAX_CUERPO_FOTO, "/api/voz": MAX_CUERPO_VOZ}
MAX_TEXTO = 8000
GUARDAR_USO_CADA_S = 60            # la hora de último uso se guarda como mucho una vez por minuto
MAX_CONVERSACIONES = 3             # abiertas por sesión web (decisión del dueño, 2026-12-09)
MAX_CONVERSACIONES_GUARDADAS = 50  # en total (abiertas + anteriores); al llegar, se avisa
MAX_MENSAJES_CONVERSACION = 200    # por conversación; al llegar, se pide empezar otra
LARGO_TITULO = 40                  # caracteres del título automático de una conversación
PALABRAS_TITULO = 6
TITULO_INICIAL = "Conversación nueva"
_ID_CONVERSACION = almacen.ID_CONVERSACION   # lo genera el servidor; nunca es una ruta
NOMBRES_MOTOR = {"macbook": "MacBook", "tableta": "Tableta", "tablet": "Tableta", "s23": "S23"}
AVISO_S23 = ("Para usar el motor del teléfono, abre Elton desde el ícono «Elton + Termux» "
             "(pantalla dividida).")
MODOS = {"rapido": "/modo rapido", "profundo": "/modo profundo", "auto": "/modo auto"}
# Botones de los paneles del asistente → el mismo comando que se teclearía.
# Nunca escriben: el comando crea una propuesta y el dueño la confirma.
ACCIONES_ASISTENTE = {"hecho", "borrar_recordatorio", "borrar_nota", "tachar", "borrar_lista"}

# Páginas: ruta → archivo en ESTATICO (la de la app exige haber entrado).
PAGINAS = {"/": "app.html", "/entrar": "entrar.html"}
# Archivos que el navegador pide en la raíz (el service worker debe estar en
# «/» para poder controlar toda la app).
RAIZ_ESTATICA = {"/sw.js": "sw.js", "/manifest.webmanifest": "manifest.webmanifest",
                 "/favicon.ico": "icono.svg"}
TIPOS = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".webmanifest": "application/manifest+json"}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; font-src 'none'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

ERROR_MOTOR = ("No pude obtener respuesta del motor. Comprueba que Ollama esté encendido "
               "en la MacBook y vuelve a intentarlo.")
ERROR_INESPERADO = "Ocurrió un error inesperado. Vuelve a intentarlo; si se repite, avisa a Claude."


def _ahora():
    # Hora de reloj (no monotónica): las sesiones se guardan y siguen valiendo
    # tras reiniciar el servidor.
    return time.time()


def _log(texto):
    """Avisos del servidor (van al diario de systemd): nunca texto de la conversación."""
    sys.stderr.write(f"[web] {texto}\n")


def _huella_token(token):
    # Se busca por la huella y no por el token: la búsqueda no da pistas por
    # tiempo, y en disco solo se guarda la huella (con ella no se puede entrar).
    return hashlib.sha256(token.encode()).hexdigest()


def _numero(valor):
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def titulo_desde(texto):
    """Título automático: las primeras palabras del primer mensaje, sin
    caracteres de control ni invisibles. La página lo pinta con textContent."""
    limpio = "".join(c if c.isprintable() else " " for c in texto)
    palabras = limpio.split()
    titulo = ""
    for palabra in palabras[:PALABRAS_TITULO]:
        candidato = f"{titulo} {palabra}".strip()
        if len(candidato) > LARGO_TITULO:
            break
        titulo = candidato
    if not titulo:
        return palabras[0][:LARGO_TITULO - 1] + "…" if palabras else TITULO_INICIAL
    return titulo + "…" if len(titulo.split()) < len(palabras) else titulo


class ConversacionOcupada(Exception):
    """La conversación está respondiendo: no se puede cerrar ni vaciar ahora."""


class Conversacion:
    """Una conversación de la app web: su propia Sesion de Elton (historial,
    modo, motor y confirmación pendiente), su título y su última actividad.
    Si tiene directorio, se guarda en disco cada vez que cambia."""

    def __init__(self, directorio=None):
        self.id = secrets.token_hex(8)
        self.sesion = elton.Sesion()
        self.titulo = None
        self.creada = self.actividad = time.time()   # hora de reloj: la página la muestra
        # Una petición a la vez: Sesion no se puede usar desde dos hilos.
        self.bloqueo = threading.Lock()
        self.mensajes = []   # [(rol, texto)]: lo que se ve en pantalla
        self.directorio = directorio

    # ------------------------------------------------------------ disco
    def a_dict(self):
        return {"version": 1, "id": self.id, "titulo": self.titulo, "creada": self.creada,
                "actividad": self.actividad, "modo": self.sesion.modo_preferido,
                "mensajes": [[rol, texto] for rol, texto in self.mensajes]}

    @classmethod
    def desde_dict(cls, datos, directorio):
        """Reconstruye una conversación guardada. Lanza ValueError si el archivo no vale."""
        identificador = datos.get("id")
        mensajes = datos.get("mensajes")
        titulo = datos.get("titulo")
        if (not isinstance(identificador, str) or not almacen.ID_CONVERSACION.fullmatch(identificador)
                or not isinstance(mensajes, list) or not _numero(datos.get("creada"))
                or not _numero(datos.get("actividad")) or not (titulo is None or isinstance(titulo, str))):
            raise ValueError("conversación guardada no válida")
        if not all(isinstance(m, list) and len(m) == 2 and m[0] in {"tu", "elton"} and isinstance(m[1], str)
                   for m in mensajes):
            raise ValueError("mensajes guardados no válidos")
        conversacion = cls(directorio)
        conversacion.id = identificador
        conversacion.titulo = titulo_desde(titulo) if titulo else None
        conversacion.creada, conversacion.actividad = datos["creada"], datos["actividad"]
        conversacion.mensajes = [(rol, texto) for rol, texto in mensajes]
        if datos.get("modo") in {"rapido", "profundo"}:
            conversacion.sesion.modo_preferido = datos["modo"]
        conversacion._reconstruir_historial()
        return conversacion

    def _reconstruir_historial(self):
        """Para continuarla: el modelo recibe los últimos intercambios tal como
        se vieron (sin comandos ni recuerdos de memoria, que se vuelven a
        buscar en cada mensaje). Las confirmaciones pendientes no se guardan."""
        pares = []
        for (rol_a, texto_a), (rol_b, texto_b) in zip(self.mensajes, self.mensajes[1:]):
            if rol_a == "tu" and rol_b == "elton" and not texto_a.startswith("/") and texto_b:
                pares.append(({"role": "user", "content": texto_a}, {"role": "assistant", "content": texto_b}))
        self.sesion.historial = [m for par in pares[-elton.INTERACCIONES_TRAS_RECORTE:] for m in par]

    def guardar(self):
        """Escribe la conversación (solo si tiene algo). Un fallo de disco no corta la respuesta."""
        if self.directorio is None or not self.mensajes:
            return
        try:
            almacen.escribir(almacen.ruta_conversacion(self.directorio, self.id), self.a_dict())
        except (OSError, almacen.ErrorAlmacen) as error:
            _log(f"no pude guardar una conversación ({type(error).__name__})")

    # ------------------------------------------------------------ uso
    def llena(self):
        return len(self.mensajes) >= MAX_MENSAJES_CONVERSACION

    def anotar(self, rol, texto):
        self.mensajes.append((rol, texto))
        if rol == "tu" and self.titulo is None:
            self.titulo = titulo_desde(texto)
        self.actividad = time.time()
        self.guardar()

    def descartar_pendiente(self):
        """Lo que esperaba confirmación ya no se puede confirmar desde aquí;
        la solicitud de Elton Control caduca sola."""
        self.sesion.recuerdo_pendiente = None
        self.sesion.asistente_pendiente = None
        motores.nueva_conversacion(self.sesion)

    def resumen(self, activa):
        return {"id": self.id, "titulo": self.titulo or TITULO_INICIAL, "actividad": int(self.actividad),
                "activa": activa, "pendiente": estado_pendiente(self.sesion)["pendiente"]}


class SesionWeb:
    """Una sesión de navegador del dueño: la huella de su token y sus
    conversaciones abiertas (hasta MAX_CONVERSACIONES), una de ellas la activa.
    al_cambiar() se llama (sin bloqueos tomados) cuando hay que guardarla."""

    def __init__(self, directorio=None, al_cambiar=None, conversaciones=None, ahora=None):
        self.creada = self.ultimo_uso = ahora if ahora is not None else _ahora()
        self.guardada_en = self.ultimo_uso
        self.clave = None   # versión de la contraseña con la que se entró (ver Aplicacion._version_clave)
        self.directorio = directorio
        self._al_cambiar = al_cambiar or (lambda: None)
        self._estructura = threading.Lock()   # protege el diccionario y la activa
        if not conversaciones:
            conversaciones = [Conversacion(directorio)]
        self.conversaciones = {c.id: c for c in conversaciones}
        self.activa_id = conversaciones[0].id

    def caducada(self, ahora):
        return ahora - self.ultimo_uso > INACTIVIDAD_S or ahora - self.creada > DURACION_MAXIMA_S

    def a_dict(self, huella):
        with self._estructura:
            return {"huella": huella, "creada": self.creada, "ultimo_uso": self.ultimo_uso,
                    "activa": self.activa_id, "abiertas": list(self.conversaciones), "clave": self.clave}

    # La conversación activa (lo que pinta la página al cargar).
    @property
    def conversacion(self):
        with self._estructura:
            return self.conversaciones[self.activa_id]

    @property
    def sesion(self):
        return self.conversacion.sesion

    @property
    def bloqueo(self):
        return self.conversacion.bloqueo

    @property
    def mensajes(self):
        return self.conversacion.mensajes

    def ids(self):
        with self._estructura:
            return set(self.conversaciones)

    def buscar(self, identificador):
        """La conversación abierta con ese id, o None. Solo ids con el formato del servidor."""
        if not isinstance(identificador, str) or not almacen.ID_CONVERSACION.fullmatch(identificador):
            return None
        with self._estructura:
            return self.conversaciones.get(identificador)

    def lista(self):
        with self._estructura:
            return [c.resumen(c.id == self.activa_id) for c in self.conversaciones.values()]

    def agregar(self, conversacion):
        """Abre (y activa) una conversación; False si ya hay el máximo."""
        with self._estructura:
            if len(self.conversaciones) >= MAX_CONVERSACIONES:
                return False
            self.conversaciones[conversacion.id] = conversacion
            self.activa_id = conversacion.id
        self._al_cambiar()
        return True

    def activar(self, conversacion):
        with self._estructura:
            if conversacion.id in self.conversaciones:
                self.activa_id = conversacion.id
        self._al_cambiar()

    def reemplazar(self, conversacion):
        """«Vaciar»: la conversación se cierra (queda guardada) y en su lugar se
        abre una vacía, que pasa a ser la activa."""
        if not conversacion.bloqueo.acquire(blocking=False):
            raise ConversacionOcupada
        try:
            nueva = Conversacion(self.directorio)
            with self._estructura:
                if conversacion.id not in self.conversaciones:
                    return
                self.conversaciones = {(nueva.id if i == conversacion.id else i):
                                       (nueva if i == conversacion.id else c)
                                       for i, c in self.conversaciones.items()}
                self.activa_id = nueva.id
            conversacion.descartar_pendiente()
            conversacion.guardar()
        finally:
            conversacion.bloqueo.release()
        self._al_cambiar()

    def cerrar(self, conversacion):
        """Cierra una conversación abierta: queda guardada en «Conversaciones
        anteriores» (si tenía algo) y nunca se borra aquí. Si era la activa,
        pasa a la usada más recientemente; si era la única, se abre una vacía."""
        if not conversacion.bloqueo.acquire(blocking=False):
            raise ConversacionOcupada
        try:
            with self._estructura:
                if self.conversaciones.pop(conversacion.id, None) is None:
                    return
                if not self.conversaciones:
                    nueva = Conversacion(self.directorio)
                    self.conversaciones[nueva.id] = nueva
                if self.activa_id not in self.conversaciones:
                    self.activa_id = max(self.conversaciones.values(), key=lambda c: c.actividad).id
            conversacion.descartar_pendiente()
            conversacion.guardar()
        finally:
            conversacion.bloqueo.release()
        self._al_cambiar()


class Aplicacion:
    """Estado del servidor: sesiones web abiertas (guardadas en disco solo con
    la huella del token), conversaciones guardadas e intentos fallidos."""

    def __init__(self, puerto, archivo_clave=None, directorio=None):
        self.puerto = puerto
        self.archivo_clave = archivo_clave
        self.directorio = Path(directorio or almacen.DIRECTORIO)
        self.archivo_sesiones = self.directorio / "sesiones.json"
        self._sesiones = {}      # huella del token → SesionWeb
        self._fallos = []        # momentos de los intentos fallidos recientes
        # Reentrante: guardar las sesiones se pide también con él tomado.
        self._bloqueo = threading.RLock()
        self._bloqueo_clave = threading.Lock()   # un scrypt a la vez: no se puede saturar la CPU
        self.hosts_validos = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}
        self._cargar_sesiones()

    # ------------------------------------------------------------ disco
    def _nueva_sesion_web(self, conversaciones=None, ahora=None):
        return SesionWeb(self.directorio, self._guardar_sesiones, conversaciones, ahora)

    def _cargar_sesiones(self):
        """Recupera las sesiones guardadas que no han caducado (sobreviven a un reinicio)."""
        try:
            datos = almacen.leer(self.archivo_sesiones)
        except almacen.ErrorAlmacen as error:
            _log(f"ignoro las sesiones guardadas: {error}")
            return
        if datos is None or not isinstance(datos.get("sesiones"), list):
            return
        ahora = _ahora()
        version = self._version_clave()
        cargadas = set()   # una conversación solo puede estar abierta en una sesión
        for item in datos["sesiones"][:MAX_SESIONES]:
            if not isinstance(item, dict):
                continue
            huella, creada, uso = item.get("huella"), item.get("creada"), item.get("ultimo_uso")
            if (not isinstance(huella, str) or not re.fullmatch(r"[0-9a-f]{64}", huella)
                    or not _numero(creada) or not _numero(uso) or creada > ahora + 60 or uso > ahora + 60):
                continue
            abiertas = item.get("abiertas") if isinstance(item.get("abiertas"), list) else []
            conversaciones = []
            for identificador in abiertas[:MAX_CONVERSACIONES]:
                if identificador in cargadas:
                    continue
                conversacion = self.cargar_conversacion(identificador)
                if conversacion is not None:
                    cargadas.add(identificador)
                    conversaciones.append(conversacion)
            web = self._nueva_sesion_web(conversaciones, ahora=creada)
            web.ultimo_uso = web.guardada_en = uso
            # Sesiones guardadas antes de existir este campo: valen con la contraseña actual.
            web.clave = item["clave"] if isinstance(item.get("clave"), str) else version
            if web.caducada(ahora):
                continue
            if item.get("activa") in web.conversaciones:
                web.activa_id = item["activa"]
            self._sesiones[huella] = web

    def _guardar_sesiones(self):
        with self._bloqueo:
            datos = {"version": 1, "sesiones": [w.a_dict(h) for h, w in self._sesiones.items()]}
            try:
                almacen.escribir(self.archivo_sesiones, datos)
            except (OSError, almacen.ErrorAlmacen) as error:
                _log(f"no pude guardar las sesiones ({type(error).__name__})")

    def cargar_conversacion(self, identificador):
        """Conversación guardada en disco, o None si no existe o no es válida."""
        try:
            datos = almacen.leer(almacen.ruta_conversacion(self.directorio, identificador))
            if datos is None:
                return None
            conversacion = Conversacion.desde_dict(datos, self.directorio)
        except (ValueError, OSError, almacen.ErrorAlmacen) as error:
            _log(f"ignoro una conversación guardada: {type(error).__name__}")
            return None
        return conversacion if conversacion.id == identificador else None

    # ------------------------------------------------------------ sesiones
    def _version_clave(self):
        """Huella corta del archivo de la contraseña: cambia cuando el dueño pone otra.
        Así cambiar la contraseña cierra todas las sesiones abiertas, sin reiniciar."""
        try:
            datos = clave_web.leer(self.archivo_clave)
        except clave_web.ErrorClave:
            return None
        return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()[:16]

    def crear_sesion(self):
        token = secrets.token_urlsafe(32)
        with self._bloqueo:
            self._limpiar(_ahora())
            while len(self._sesiones) >= MAX_SESIONES:
                # Sus conversaciones no se pierden: quedan en «anteriores».
                mas_vieja = min(self._sesiones, key=lambda h: self._sesiones[h].ultimo_uso)
                del self._sesiones[mas_vieja]
            web = self._nueva_sesion_web()
            web.clave = self._version_clave()
            self._sesiones[_huella_token(token)] = web
            self._guardar_sesiones()
        return token

    def buscar_sesion(self, token):
        if not token or len(token) > 100:
            return None
        ahora = _ahora()
        with self._bloqueo:
            huella = _huella_token(token)
            web = self._sesiones.get(huella)
            if web is None:
                return None
            if web.caducada(ahora):
                del self._sesiones[huella]
                self._guardar_sesiones()
                return None
            version = self._version_clave()
            if version is None:          # sin contraseña configurada nadie entra
                return None
            if web.clave != version:     # la contraseña cambió: esta sesión se cierra
                del self._sesiones[huella]
                self._guardar_sesiones()
                return None
            web.ultimo_uso = ahora
            if ahora - web.guardada_en > GUARDAR_USO_CADA_S:   # no escribir en cada petición
                web.guardada_en = ahora
                self._guardar_sesiones()
            return web

    def cerrar_sesion(self, token):
        if token:
            with self._bloqueo:
                if self._sesiones.pop(_huella_token(token), None) is not None:
                    self._guardar_sesiones()

    def cerrar_otras_sesiones(self, token):
        """Cierra todas las sesiones menos la de este token (p. ej. un teléfono perdido).
        Sus conversaciones no se pierden: quedan en «anteriores». Devuelve cuántas cerró."""
        if not token:
            return 0
        propia = _huella_token(token)
        with self._bloqueo:
            otras = [h for h in self._sesiones if h != propia]
            for huella in otras:
                del self._sesiones[huella]
            if otras:
                self._guardar_sesiones()
        return len(otras)

    def _limpiar(self, ahora):
        for huella in [h for h, w in self._sesiones.items() if w.caducada(ahora)]:
            del self._sesiones[huella]

    # ------------------------------------------------------------ conversaciones
    def ids_abiertos(self):
        with self._bloqueo:
            return set().union(*(w.ids() for w in self._sesiones.values()))

    def anteriores(self):
        """Conversaciones guardadas que ninguna sesión tiene abiertas, la más reciente primero."""
        abiertas = self.ids_abiertos()
        lista = []
        for identificador in almacen.ids_conversaciones(self.directorio):
            if identificador in abiertas:
                continue
            conversacion = self.cargar_conversacion(identificador)
            if conversacion is not None:
                lista.append({"id": conversacion.id, "titulo": conversacion.titulo or TITULO_INICIAL,
                              "creada": int(conversacion.creada), "actividad": int(conversacion.actividad),
                              "mensajes": len(conversacion.mensajes)})
        return sorted(lista, key=lambda c: c["actividad"], reverse=True)

    def total_guardadas(self):
        """Conversaciones que ocupan sitio: las de disco más las abiertas aún vacías."""
        return len(set(almacen.ids_conversaciones(self.directorio)) | self.ids_abiertos())

    def nueva_conversacion(self, web):
        """«ok», «lleno» (3 abiertas) o «tope» (demasiadas guardadas)."""
        with self._bloqueo:
            if len(web.ids()) >= MAX_CONVERSACIONES:
                return "lleno"
            if self.total_guardadas() >= MAX_CONVERSACIONES_GUARDADAS:
                return "tope"
            return "ok" if web.agregar(Conversacion(self.directorio)) else "lleno"

    def reabrir(self, web, identificador):
        """«ok», «abierta» (en otra sesión), «lleno», o None si no existe."""
        with self._bloqueo:
            if identificador in web.ids():
                web.activar(web.buscar(identificador))
                return "ok"
            if identificador in self.ids_abiertos():
                return "abierta"
            if len(web.ids()) >= MAX_CONVERSACIONES:
                return "lleno"
            conversacion = self.cargar_conversacion(identificador)
            if conversacion is None:
                return None
            return "ok" if web.agregar(conversacion) else "lleno"

    def borrar_guardada(self, identificador):
        """Borra para siempre una conversación guardada (no abierta). «ok», «abierta» o None."""
        with self._bloqueo:
            if identificador in self.ids_abiertos():
                return "abierta"
            if not almacen.ruta_conversacion(self.directorio, identificador).exists():
                return None
            almacen.borrar_conversacion(self.directorio, identificador)
            return "ok"

    # ------------------------------------------------------------ contraseña
    def espera_por_intentos(self):
        """Segundos que faltan para poder volver a intentarlo (0 si se puede ya)."""
        ahora = _ahora()
        with self._bloqueo:
            self._fallos = [t for t in self._fallos if ahora - t < VENTANA_INTENTOS_S]
            if len(self._fallos) < INTENTOS_MAX:
                return 0
            return int(VENTANA_INTENTOS_S - (ahora - self._fallos[0])) + 1

    def anotar_fallo(self):
        with self._bloqueo:
            self._fallos.append(_ahora())

    def comprobar_clave(self, clave):
        """True/False; lanza clave_web.ErrorClave si no hay contraseña configurada."""
        datos = clave_web.leer(self.archivo_clave)   # se relee: un cambio de contraseña vale al momento
        with self._bloqueo_clave:
            correcta = clave_web.verificar(clave, datos)
        with self._bloqueo:
            if correcta:
                self._fallos.clear()
            else:
                self._fallos.append(_ahora())
        return correcta


def _sugerencias_respaldo():
    """Preguntas de respaldo para la franja de la app (decisión del dueño: preguntar, no respaldar)."""
    try:
        return [{"equipo": s["equipo"], "carpeta": s["carpeta"], "texto": respaldos.texto_sugerencia(s)}
                for s in respaldos.sugerencias()]
    except Exception:  # noqa: BLE001 - la franja nunca debe tumbar la página
        traceback.print_exc()
        return []


# ---------------------------------------------------------------- estado de los motores

def _nombre_motor(nombre):
    return NOMBRES_MOTOR.get(nombre, nombre.capitalize())


def describir_motores(sesion):
    """Filas para la barra de estado y el aviso del S23 (o None)."""
    filas, aviso = [], None
    for nombre, disponible, _motivo, en_uso in motores.estado_motores(sesion):
        local = nombre == "macbook"
        medida = motores.velocidad(nombre)
        lento = medida is not None and medida[0] < motores.VELOCIDAD_MINIMA
        partes = [_nombre_motor(nombre)]
        if motores.en_descanso(nombre):
            partes.append("en descanso")
        elif not disponible:
            partes.append("no disponible")
        elif lento:
            partes.append("dormido (lento)" if nombre == "s23" else "lento")
        elif medida is not None:
            partes.append(f"{medida[0]:.0f} tok/s")
        elif not local:
            partes.append("sin medir")
        if local:
            partes.append("reserva")
        if en_uso:
            partes.append("en uso")
        filas.append({"nombre": nombre, "texto": " · ".join(partes), "en_uso": en_uso,
                      "disponible": disponible})
        if nombre == "s23" and (medida is None or lento):
            aviso = AVISO_S23
    return filas, aviso


def estado_pendiente(sesion):
    """Qué espera confirmación en esta sesión: un recuerdo, algo del asistente o nada."""
    if sesion.asistente_pendiente is not None:
        tipo = "asistente"
    elif sesion.recuerdo_pendiente is not None:
        tipo = "recuerdo"
    else:
        tipo = None
    return {"pendiente": tipo is not None, "tipo_pendiente": tipo}


def comando_asistente(datos):
    """Comando de texto para un botón de los paneles, o None si los datos no valen."""
    accion = datos.get("accion")
    identificador = datos.get("id")
    lista = datos.get("lista")
    if accion not in ACCIONES_ASISTENTE:
        return None
    if accion == "borrar_lista":
        nombre = asistente_chat.nombre_lista(lista) if isinstance(lista, str) and len(lista) <= 40 else None
        return f"/borrar lista {nombre}" if nombre and nombre == lista else None
    if isinstance(identificador, bool) or not isinstance(identificador, int) or not 0 < identificador <= 10**9:
        return None
    if accion == "hecho":
        return f"/hecho {identificador}"
    if accion == "borrar_recordatorio":
        return f"/borrar recordatorio {identificador}"
    if accion == "borrar_nota":
        return f"/borrar nota {identificador}"
    nombre = asistente_chat.nombre_lista(lista) if isinstance(lista, str) and len(lista) <= 40 else None
    return f"/hecho {nombre} {identificador}" if nombre and nombre == lista else None


_EQUIPOS_CACHE = {"hasta": 0.0, "datos": None}
_EQUIPOS_CANDADO = threading.Lock()
EQUIPOS_CACHE_S = 30


def datos_equipos(sesion):
    """Estado de los equipos (Elton Control, R0). Se guarda 30 s: abrir la pestaña
    varias veces no repite las consultas por SSH ni llena el registro."""
    with _EQUIPOS_CANDADO:
        if _EQUIPOS_CACHE["datos"] is not None and time.monotonic() < _EQUIPOS_CACHE["hasta"]:
            return _EQUIPOS_CACHE["datos"]
        resultado = control.procesar(control.crear_solicitud(
            "dueño", "sistema.equipos", None, "Pestaña Equipos de la app web"), sesion=sesion.id)
        if resultado.error is not None:
            raise resultado.error
        _EQUIPOS_CACHE.update(datos=resultado.valor, hasta=time.monotonic() + EQUIPOS_CACHE_S)
        return resultado.valor


def datos_panel(sesion, tipo):
    """Contenido de un panel (lectura por Elton Control, R1). Lanza si falla."""
    resultado = control.procesar(control.crear_solicitud(
        "dueño", "asistente.consultar", {"tipo": tipo}, f"Panel {tipo} de la app web"), sesion=sesion.id)
    if resultado.error is not None:
        raise resultado.error
    valor = resultado.valor
    if tipo == "recordatorios":
        vencidos = {v["id"] for v in asistente_chat.vencidos()}
        return [{"id": r["id"], "texto": r["texto"], "cuando": control.fecha_legible(r["cuando"]),
                 "vencido": r["id"] in vencidos} for r in valor]
    if tipo == "notas":
        return [{"id": n["id"], "texto": n["texto"], "creada": control.fecha_legible(n.get("creada", ""))}
                for n in valor]
    return [{"nombre": nombre, "elementos": [{"id": e["id"], "texto": e["texto"]} for e in elementos]}
            for nombre, elementos in valor.items()]


# ---------------------------------------------------------------- servidor HTTP

class Manejador(BaseHTTPRequestHandler):
    server_version = "Elton"
    sys_version = ""
    timeout = 60      # segundos esperando una petición que no llega

    @property
    def app(self):
        return self.server.app

    # ------------------------------------------------------------ utilidades
    def log_message(self, formato, *args):
        # Solo método, ruta y código: nunca cuerpos, cookies ni texto de la conversación.
        _log(formato % args)

    def _cabeceras_seguridad(self):
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        # El micrófono solo para esta misma app (dictado 🎤); cámara y ubicación, a nadie.
        self.send_header("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")

    def _enviar(self, codigo, cuerpo, tipo, cache="no-store", extra=()):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", cache)
        self._cabeceras_seguridad()
        for nombre, valor in extra:
            self.send_header(nombre, valor)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(cuerpo)

    def _json(self, codigo, datos, extra=()):
        cuerpo = json.dumps(datos, ensure_ascii=False).encode()
        self._enviar(codigo, cuerpo, "application/json; charset=utf-8", extra=extra)

    def _error(self, codigo, texto, extra=()):
        self._json(codigo, {"error": texto}, extra)

    def _token(self):
        for parte in self.headers.get("Cookie", "").split(";"):
            nombre, _, valor = parte.strip().partition("=")
            if nombre == COOKIE:
                return valor
        return None

    def _sesion_web(self):
        return self.app.buscar_sesion(self._token())

    def _host_valido(self):
        return self.headers.get("Host", "") in self.app.hosts_validos

    def _origen_valido(self):
        """Origin, si viene, debe ser esta misma app; Sec-Fetch-Site, si viene, no puede ser de otra web."""
        origen = self.headers.get("Origin")
        if origen is not None and origen != f"http://{self.headers.get('Host', '')}":
            return False
        return self.headers.get("Sec-Fetch-Site", "same-origin") in {"same-origin", "none"}

    def _leer_json(self, maximo=MAX_CUERPO):
        """Cuerpo JSON (un objeto) o None si no es válido; ya responde con el error."""
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            self._error(415, "Las peticiones deben enviarse como JSON.")
            return None
        largo = self.headers.get("Content-Length")
        if largo is None or not largo.isdigit():
            self._error(411, "Falta el tamaño de la petición.")
            return None
        if int(largo) > maximo:
            self._error(413, "El mensaje es demasiado largo." if maximo == MAX_CUERPO
                        else "La foto es demasiado grande." if maximo == MAX_CUERPO_FOTO
                        else "La grabación es demasiado larga.")
            return None
        try:
            datos = json.loads(self.rfile.read(int(largo)) or b"{}")
        except (ValueError, UnicodeDecodeError):
            datos = None
        if not isinstance(datos, dict):
            self._error(400, "Petición no válida.")
            return None
        return datos

    def _ruta(self):
        return urlsplit(self.path).path

    # ------------------------------------------------------------ GET
    def do_HEAD(self):  # noqa: N802 - nombre exigido por http.server
        self.do_GET()

    def do_GET(self):  # noqa: N802
        if not self._host_valido():
            return self._error(403, "Acceso no permitido.")
        ruta = self._ruta()
        if ruta.startswith("/api/"):
            if ruta not in RUTAS_GET:
                if ruta in RUTAS_POST:
                    return self._error(405, "Usa POST.", extra=[("Allow", "POST")])
                return self._error(404, "No existe.")
            web = self._sesion_web()
            if web is None:
                return self._error(401, "Tienes que entrar con tu contraseña.")
            return RUTAS_GET[ruta](self, web)
        if ruta == "/":
            if self._sesion_web() is None:
                return self._redirigir("/entrar")
            return self._archivo(PAGINAS[ruta], cache="no-store")
        if ruta == "/entrar":
            if self._sesion_web() is not None:
                return self._redirigir("/")
            return self._archivo(PAGINAS[ruta], cache="no-store")
        if ruta in RAIZ_ESTATICA:
            return self._archivo(RAIZ_ESTATICA[ruta])
        if ruta.startswith("/estatico/"):
            return self._archivo(ruta[len("/estatico/"):])
        return self._error(404, "No existe.")

    def _redirigir(self, destino):
        self.send_response(303)
        self.send_header("Location", destino)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self._cabeceras_seguridad()
        self.end_headers()

    def _archivo(self, nombre, cache="no-cache"):
        """Sirve un archivo de ESTATICO; nada fuera de esa carpeta, nada oculto."""
        if not nombre or "/" in nombre or "\\" in nombre or nombre.startswith(".") or "\0" in nombre:
            return self._error(404, "No existe.")
        ruta = (ESTATICO / nombre).resolve()
        tipo = TIPOS.get(ruta.suffix)
        if ruta.parent != ESTATICO.resolve() or tipo is None or not ruta.is_file():
            return self._error(404, "No existe.")
        extra = [("Service-Worker-Allowed", "/")] if nombre == "sw.js" else ()
        self._enviar(200, ruta.read_bytes(), tipo, cache=cache, extra=extra)

    # ------------------------------------------------------------ POST
    def do_POST(self):  # noqa: N802
        if not self._host_valido() or not self._origen_valido():
            return self._error(403, "Acceso no permitido.")
        ruta = self._ruta()
        if ruta == "/api/entrar":
            return self._entrar()
        if ruta not in RUTAS_POST:
            if ruta in RUTAS_GET:
                return self._error(405, "Usa GET.", extra=[("Allow", "GET")])
            return self._error(404, "No existe.")
        web = self._sesion_web()
        if web is None:
            return self._error(401, "Tienes que entrar con tu contraseña.")
        datos = self._leer_json(LIMITES_CUERPO.get(ruta, MAX_CUERPO))
        if datos is None:
            return None
        return RUTAS_POST[ruta](self, web, datos)

    def do_PUT(self):  # noqa: N802
        self._error(405, "Método no permitido.", extra=[("Allow", "GET, POST")])

    do_DELETE = do_PATCH = do_OPTIONS = do_PUT

    def _entrar(self):
        datos = self._leer_json()
        if datos is None:
            return None
        espera = self.app.espera_por_intentos()
        if espera:
            minutos = max(1, round(espera / 60))
            return self._error(429, f"Demasiados intentos fallidos. Espera unos {minutos} min y vuelve a intentarlo.",
                               extra=[("Retry-After", str(espera))])
        try:
            correcta = self.app.comprobar_clave(datos.get("clave"))
        except clave_web.ErrorClave as error:
            _log(f"no puedo comprobar la contraseña: {error}")
            return self._error(503, "La contraseña de la app web no está configurada. En la MacBook, "
                                    "ejecuta «python3 -m web.clave» dentro de ~/elton.")
        if not correcta:
            return self._error(401, "Contraseña incorrecta.")
        self.app.cerrar_sesion(self._token())   # entrar de nuevo nunca reutiliza el token anterior
        token = self.app.crear_sesion()
        # Sin «Secure»: la app se abre por http://127.0.0.1 (el túnel SSH ya cifra el
        # camino desde el teléfono) y algunos navegadores no guardan cookies Secure en http.
        cookie = (f"{COOKIE}={token}; HttpOnly; SameSite=Lax; Path=/; "
                  f"Max-Age={DURACION_MAXIMA_S}")
        return self._json(200, {"ok": True}, extra=[("Set-Cookie", cookie)])

    # ------------------------------------------------------------ API
    def api_salir(self, web, _datos):
        self.app.cerrar_sesion(self._token())
        cookie = f"{COOKIE}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
        return self._json(200, {"ok": True}, extra=[("Set-Cookie", cookie)])

    def api_cerrar_otras(self, web, _datos):
        cerradas = self.app.cerrar_otras_sesiones(self._token())
        return self._json(200, {"ok": True, "cerradas": cerradas})

    def _datos_conversaciones(self, web):
        lista = web.lista()
        activa = next(c["id"] for c in lista if c["activa"])
        return {"conversacion": activa, "conversaciones": lista, "maximo": MAX_CONVERSACIONES}

    def api_estado(self, web):
        conversacion = web.conversacion
        try:
            filas, aviso = describir_motores(conversacion.sesion)
        except Exception:  # noqa: BLE001 - la barra de estado nunca debe tumbar la página
            traceback.print_exc()
            filas, aviso = [], None
        return self._json(200, {"motores": filas, "aviso": aviso,
                                "modo": conversacion.sesion.modo_preferido or "auto",
                                "vencidos": asistente_chat.vencidos(),
                                "respaldos": _sugerencias_respaldo(),
                                **estado_pendiente(conversacion.sesion), **self._datos_conversaciones(web)})

    def api_historial(self, web):
        conversacion = web.conversacion
        return self._json(200, {"mensajes": [{"rol": r, "texto": t} for r, t in conversacion.mensajes],
                                "vencidos": asistente_chat.vencidos(),
                                **estado_pendiente(conversacion.sesion), **self._datos_conversaciones(web)})

    def _panel(self, web, tipo):
        try:
            elementos = datos_panel(web.sesion, tipo)
        except Exception:  # noqa: BLE001 - nunca enseñar la traza al navegador
            traceback.print_exc()
            return self._error(500, f"No pude leer {tipo}.")
        return self._json(200, {"tipo": tipo, "elementos": elementos})

    def api_equipos(self, web):
        try:
            return self._json(200, {"equipos": datos_equipos(web.sesion)})
        except Exception:  # noqa: BLE001 - nunca enseñar la traza al navegador
            traceback.print_exc()
            return self._error(500, "No pude leer el estado de los equipos.")

    def api_recordatorios(self, web):
        return self._panel(web, "recordatorios")

    def api_notas(self, web):
        return self._panel(web, "notas")

    def api_listas(self, web):
        return self._panel(web, "listas")

    # ------------------------------------------------------------ conversaciones
    def _conversacion(self, web, datos):
        """La conversación a la que va la petición: la que nombra la página
        («conversacion») o, si no nombra ninguna, la activa. None si ya no
        existe (ya responde con el error): así un «Confirmar» de una pantalla
        antigua nunca cae en otra conversación."""
        identificador = datos.get("conversacion")
        if identificador is None:
            return web.conversacion
        return self._buscar_conversacion(web, identificador)

    def _buscar_conversacion(self, web, identificador):
        if not isinstance(identificador, str) or not _ID_CONVERSACION.fullmatch(identificador):
            self._error(400, "Petición no válida.")
            return None
        conversacion = web.buscar(identificador)
        if conversacion is None:
            # «recargar»: la página vuelve a pedir la lista y el historial.
            self._json(404, {"error": "Esa conversación ya no existe (se cerró).", "recargar": True})
        return conversacion

    def _id_conversacion(self, web, datos):
        """La conversación nombrada en «id» (obligatorio), o None (ya responde)."""
        return self._buscar_conversacion(web, datos.get("id"))

    def api_conversaciones(self, web):
        return self._json(200, self._datos_conversaciones(web))

    def _lleno(self, web):
        # Nunca se cierra una sola: el dueño elige cuál cerrar.
        return self._json(409, {"error": f"Ya tienes {MAX_CONVERSACIONES} conversaciones abiertas. "
                                         "Cierra una para abrir otra (queda guardada en «Conversaciones anteriores»).",
                                "lleno": True, **self._datos_conversaciones(web)})

    def api_conversacion_nueva(self, web, _datos):
        resultado = self.app.nueva_conversacion(web)
        if resultado == "lleno":
            return self._lleno(web)
        if resultado == "tope":
            return self._json(409, {"error": f"Tienes {MAX_CONVERSACIONES_GUARDADAS} conversaciones guardadas, "
                                             "el máximo. Borra alguna en Menú → Conversaciones anteriores "
                                             "para poder empezar otra.", "tope": True})
        return self._json(200, {"ok": True, **self._datos_conversaciones(web)})

    def api_conversacion_activar(self, web, datos):
        conversacion = self._id_conversacion(web, datos)
        if conversacion is None:
            return None
        web.activar(conversacion)
        return self._json(200, {"ok": True, **self._datos_conversaciones(web)})

    def api_conversacion_cerrar(self, web, datos):
        conversacion = self._id_conversacion(web, datos)
        if conversacion is None:
            return None
        try:
            web.cerrar(conversacion)
        except ConversacionOcupada:
            return self._error(409, "Esa conversación todavía está respondiendo. Espera a que termine.")
        return self._json(200, {"ok": True, **self._datos_conversaciones(web)})

    def _id_guardado(self, identificador):
        """Id de una conversación (abierta o no) con el formato del servidor, o None (ya responde 400)."""
        if not isinstance(identificador, str) or not _ID_CONVERSACION.fullmatch(identificador):
            self._error(400, "Petición no válida.")
            return None
        return identificador

    def api_anteriores(self, _web):
        return self._json(200, {"anteriores": self.app.anteriores(), "maximo": MAX_CONVERSACIONES_GUARDADAS})

    def api_ver_anterior(self, _web):
        """Leer una conversación guardada sin abrirla (GET ?id=…)."""
        consulta = parse_qs(urlsplit(self.path).query, max_num_fields=2)
        identificador = self._id_guardado((consulta.get("id") or [None])[0])
        if identificador is None:
            return None
        if identificador in self.app.ids_abiertos():
            return self._error(409, "Esa conversación está abierta.")
        conversacion = self.app.cargar_conversacion(identificador)
        if conversacion is None:
            return self._error(404, "Esa conversación ya no existe.")
        return self._json(200, {"id": conversacion.id, "titulo": conversacion.titulo or TITULO_INICIAL,
                                "creada": int(conversacion.creada), "actividad": int(conversacion.actividad),
                                "mensajes": [{"rol": r, "texto": t} for r, t in conversacion.mensajes]})

    def api_reabrir(self, web, datos):
        identificador = self._id_guardado(datos.get("id"))
        if identificador is None:
            return None
        resultado = self.app.reabrir(web, identificador)
        if resultado is None:
            return self._error(404, "Esa conversación ya no existe.")
        if resultado == "abierta":
            return self._error(409, "Esa conversación está abierta en otro equipo. Ciérrala allí primero.")
        if resultado == "lleno":
            return self._lleno(web)
        return self._json(200, {"ok": True, **self._datos_conversaciones(web)})

    def api_borrar_anterior(self, _web, datos):
        # Borrar es para siempre: la página pregunta antes y lo dice con «confirmo».
        if datos.get("confirmo") is not True:
            return self._error(400, "Falta confirmar el borrado.")
        identificador = self._id_guardado(datos.get("id"))
        if identificador is None:
            return None
        resultado = self.app.borrar_guardada(identificador)
        if resultado is None:
            return self._error(404, "Esa conversación ya no existe.")
        if resultado == "abierta":
            return self._error(409, "Esa conversación está abierta: ciérrala antes de borrarla.")
        return self._json(200, {"ok": True, "anteriores": self.app.anteriores()})

    def _sin_sitio(self, conversacion):
        if not conversacion.llena():
            return False
        self._error(409, f"Esta conversación llegó al máximo de {MAX_MENSAJES_CONVERSACION} "
                         "mensajes. Empieza una conversación nueva (esta queda guardada).")
        return True

    # ------------------------------------------------------------ conversación activa
    def api_asistente(self, web, datos):
        conversacion = self._conversacion(web, datos)
        if conversacion is None:
            return None
        comando = comando_asistente(datos)
        if comando is None:
            return self._error(400, "Petición no válida.")
        if self._sin_sitio(conversacion):
            return None
        return self._comando(conversacion, comando)

    def api_comandos(self, _web):
        """La guía docs/COMANDOS.md ya troceada: la página la pinta como texto, nunca como HTML."""
        guia = guia_comandos.leer()
        if guia is None:
            return self._error(404, guia_comandos.AVISO_SIN_GUIA)
        introduccion, secciones = guia
        return self._json(200, {"introduccion": [t for tipo, t in introduccion.bloques if tipo == "texto"],
                                "secciones": [s.a_dict() for s in secciones]})

    def _ocupada(self):
        return self._error(409, "Elton todavía está respondiendo al mensaje anterior. Espera a que termine.")

    def api_nueva(self, web, datos):
        """Cambia una conversación (la activa si no se nombra) por otra vacía.
        La anterior no se borra: queda en «Conversaciones anteriores»."""
        conversacion = self._conversacion(web, datos)
        if conversacion is None:
            return None
        try:
            web.reemplazar(conversacion)
        except ConversacionOcupada:
            return self._ocupada()
        return self._json(200, {"ok": True})

    def _comando(self, conversacion, texto):
        """Ejecuta un comando como en la terminal, con la conversación bloqueada."""
        if not conversacion.bloqueo.acquire(blocking=False):
            return self._ocupada()
        try:
            respuesta = elton.procesar_comando(texto, conversacion.sesion)
        except Exception:  # noqa: BLE001 - nunca enseñar la traza al navegador
            traceback.print_exc()
            respuesta = ERROR_INESPERADO
        finally:
            conversacion.bloqueo.release()
        respuesta = respuesta or "No entendí la orden."
        conversacion.anotar("elton", respuesta)
        return self._json(200, {"texto": respuesta, "modo": conversacion.sesion.modo_preferido or "auto",
                                **estado_pendiente(conversacion.sesion)})

    def api_modo(self, web, datos):
        conversacion = self._conversacion(web, datos)
        if conversacion is None:
            return None
        comando = MODOS.get(datos.get("modo"))
        if comando is None:
            return self._error(400, "Modo no válido.")
        if self._sin_sitio(conversacion):
            return None
        return self._comando(conversacion, comando)

    def api_confirmar(self, web, datos):
        conversacion = self._conversacion(web, datos)
        if conversacion is None:
            return None
        guardar = datos.get("guardar")
        if not isinstance(guardar, bool):
            return self._error(400, "Petición no válida.")
        if not estado_pendiente(conversacion.sesion)["pendiente"]:
            return self._error(409, "No hay nada esperando confirmación.")
        # Exactamente lo que teclearía el dueño en la terminal: la decisión la
        # toma Elton Control, que solo acepta la respuesta de esta misma Sesion.
        return self._comando(conversacion, "sí" if guardar else "no")

    def api_mensaje(self, web, datos):
        conversacion = self._conversacion(web, datos)
        if conversacion is None:
            return None
        texto = datos.get("texto")
        if not isinstance(texto, str) or not texto.strip():
            return self._error(400, "Escribe un mensaje.")
        texto = texto.strip()
        if len(texto) > MAX_TEXTO:
            return self._error(413, f"El mensaje es demasiado largo (máximo {MAX_TEXTO} caracteres).")
        if self._sin_sitio(conversacion):
            return None
        if not conversacion.bloqueo.acquire(blocking=False):
            return self._ocupada()
        try:
            self._responder_en_vivo(conversacion, texto)
        finally:
            conversacion.bloqueo.release()
        return None

    def api_respaldos_estado(self, _web):
        return self._json(200, {"abierta": respaldos.carpeta_abierta()})

    def api_respaldos_posponer(self, _web, datos):
        try:
            respaldos.posponer(datos.get("equipo"), datos.get("carpeta"))
        except respaldos.ErrorRespaldo as error:
            return self._error(400, str(error))
        return self._json(200, {"respaldos": _sugerencias_respaldo()})

    def api_respaldos_abrir(self, _web, datos):
        """Abre la carpeta cifrada de respaldos con la contraseña que escribe el dueño.
        La contraseña nunca se registra ni se guarda; los fallos cuentan para el
        mismo límite de intentos que la contraseña de la app."""
        espera = self.app.espera_por_intentos()
        if espera:
            minutos = max(1, round(espera / 60))
            return self._error(429, f"Demasiados intentos fallidos. Espera unos {minutos} min.",
                               extra=[("Retry-After", str(espera))])
        try:
            ya_estaba = respaldos.abrir_carpeta(datos.get("clave"))
        except respaldos.ErrorRespaldo as error:
            if "incorrecta" in str(error):
                self.app.anotar_fallo()
                _log("respaldos: contraseña de la carpeta cifrada incorrecta")
                return self._error(401, str(error))
            _log("respaldos: no se pudo abrir la carpeta cifrada")
            return self._error(400, str(error))
        _log("respaldos: carpeta cifrada abierta desde la app")
        return self._json(200, {"abierta": True, "ya_estaba": ya_estaba})

    def api_voz(self, web, datos):
        """Dictado (V3): WAV de la app → texto con whisper.cpp en la tableta.
        El texto vuelve a la caja de mensaje; no toca la conversación ni se guarda."""
        audio = datos.get("audio")
        if not isinstance(audio, str) or not audio:
            return self._error(400, "No llegó audio.")
        try:
            wav = base64.b64decode(audio, validate=True)
            dictado.validar_wav(wav)
        except (binascii.Error, ValueError):
            return self._error(400, "El audio llegó dañado.")
        except dictado.ErrorAudio as error:
            return self._error(400, str(error))
        try:
            texto, segundos = dictado.transcribir(wav)
        except dictado.ErrorAudio as error:
            return self._error(400, str(error))
        except dictado.SinDictado as error:
            _log(f"dictado sin tableta ({error})")
            return self._error(503, "La tableta no pudo pasar tu voz a texto. Comprueba que esté "
                                    "encendida y en la wifi de casa, o usa el micrófono del teclado.")
        _log(f"dictado en la tableta en {segundos} s")
        if not texto:
            return self._error(422, "No se entendió nada. Habla un poco más cerca del teléfono.")
        return self._json(200, {"texto": texto, "segundos": segundos})

    def api_foto(self, web, datos):
        """Una foto del dueño (V2/V4): la mira el modelo de visión en la tableta
        (o la MacBook) y la respuesta queda en la conversación como un
        intercambio más. La foto no se guarda en ningún sitio."""
        conversacion = self._conversacion(web, datos)
        if conversacion is None:
            return None
        modo = datos.get("modo", "describir")
        pregunta = datos.get("pregunta") or ""
        if not isinstance(pregunta, str) or not isinstance(modo, str):
            return self._error(400, "Petición no válida.")
        try:
            vision.decodificar(datos.get("imagen"))
            vision.instruccion(modo, pregunta)
        except vision.ErrorFoto as error:
            return self._error(400, str(error))
        if self._sin_sitio(conversacion):
            return None
        if not conversacion.bloqueo.acquire(blocking=False):
            return self._ocupada()
        try:
            pregunta = pregunta.strip()[:vision.MAX_PREGUNTA]
            tu = "📷 Foto" + (" (leer el texto)" if modo == "leer" else "") + (f": {pregunta}" if pregunta else "")
            try:
                texto, motor, segundos = vision.mirar(datos["imagen"], modo, pregunta)
            except vision.SinMotorVision as error:
                _log(f"foto sin motor de visión ({error})")
                return self._error(503, "Ni la tableta ni la MacBook pudieron mirar la foto. "
                                        "Comprueba que la tableta esté encendida y vuelve a intentarlo.")
            _log(f"foto mirada en {motor} en {segundos} s")
            respuesta = f"📷 En la foto:\n\n{texto}"
            conversacion.anotar("tu", tu)
            conversacion.anotar("elton", respuesta)
            # Para que Elton pueda contestar preguntas sobre la foto después.
            conversacion.sesion.historial += [{"role": "user", "content": tu},
                                              {"role": "assistant", "content": respuesta}]
            return self._json(200, {"tu": tu, "texto": respuesta, "motor": motor, "segundos": segundos})
        finally:
            conversacion.bloqueo.release()

    def _responder_en_vivo(self, conversacion, texto):
        """Respuesta en vivo como líneas JSON (application/x-ndjson):
        {"tipo": "fragmento"|"respuesta"|"error", "texto": …} y al final {"tipo": "fin", …}.
        {"tipo": "reinicio"}: lo recibido hasta ahora era borrador del modelo
        (escribió «</think>»); la app vacía la burbuja y sigue con lo nuevo.
        Tras los fragmentos llega siempre {"tipo": "respuesta"} con el texto
        final limpio, que sustituye al de la burbuja.
        """
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self._cabeceras_seguridad()
        self.end_headers()
        self.close_connection = True
        conectado = [True]

        def escribir(datos):
            if not conectado[0]:
                return
            try:
                self.wfile.write((json.dumps(datos, ensure_ascii=False) + "\n").encode())
                self.wfile.flush()
            except OSError:
                # El navegador se fue (pantalla apagada, otra app): la respuesta
                # termina igual para que el historial quede coherente.
                conectado[0] = False

        conversacion.anotar("tu", texto)
        partes = []
        try:
            if texto.casefold() == "/salir":
                respuesta = "Para salir de la app usa «Cerrar sesión» en el menú."
            else:
                respuesta = elton.procesar_comando(texto, conversacion.sesion)
            if respuesta is not None:
                escribir({"tipo": "respuesta", "texto": respuesta})
                partes.append(respuesta)
            else:
                def al_fragmento(trozo):
                    partes.append(trozo)
                    escribir({"tipo": "fragmento", "texto": trozo})

                def al_reiniciar():
                    partes.clear()
                    escribir({"tipo": "reinicio"})
                final = elton.conversar(texto, conversacion.sesion, al_fragmento=al_fragmento,
                                        al_reiniciar=al_reiniciar)
                partes[:] = [final]
                escribir({"tipo": "respuesta", "texto": final})
                # Ya entregada la respuesta: si el dueño dijo algo de sí mismo,
                # Elton lo propone (docs/MEMORIA_AUTOMATICA.md). La pregunta se
                # añade a la misma burbuja y «fin» muestra Guardar / No guardar.
                propuesta = elton.aprender_tras_respuesta(conversacion.sesion)
                if propuesta:
                    final = f"{final}\n\n{propuesta}"
                    partes[:] = [final]
                    escribir({"tipo": "respuesta", "texto": final})
        except elton.ErrorConversacion as error:
            _log(f"sin respuesta del motor: {type(error.__cause__).__name__}")
            partes.append("\n" + ERROR_MOTOR)
            escribir({"tipo": "error", "texto": ERROR_MOTOR})
        except Exception:  # noqa: BLE001 - nunca enseñar la traza al navegador
            traceback.print_exc()
            partes.append("\n" + ERROR_INESPERADO)
            escribir({"tipo": "error", "texto": ERROR_INESPERADO})
        conversacion.anotar("elton", "".join(partes).strip())
        escribir({"tipo": "fin", "modo": conversacion.sesion.modo_preferido or "auto",
                  "vencidos": asistente_chat.vencidos(), **estado_pendiente(conversacion.sesion)})


RUTAS_GET = {"/api/estado": Manejador.api_estado, "/api/historial": Manejador.api_historial,
             "/api/comandos": Manejador.api_comandos, "/api/recordatorios": Manejador.api_recordatorios,
             "/api/notas": Manejador.api_notas, "/api/listas": Manejador.api_listas,
             "/api/conversaciones": Manejador.api_conversaciones,
             "/api/conversaciones/anteriores": Manejador.api_anteriores,
             "/api/conversaciones/ver": Manejador.api_ver_anterior,
             "/api/equipos": Manejador.api_equipos,
              "/api/respaldos/estado": Manejador.api_respaldos_estado}
RUTAS_POST = {"/api/salir": Manejador.api_salir, "/api/nueva": Manejador.api_nueva,
              "/api/mensaje": Manejador.api_mensaje, "/api/foto": Manejador.api_foto, "/api/voz": Manejador.api_voz, "/api/confirmar": Manejador.api_confirmar,
              "/api/modo": Manejador.api_modo, "/api/asistente": Manejador.api_asistente,
              "/api/conversaciones": Manejador.api_conversacion_nueva,
              "/api/conversaciones/activar": Manejador.api_conversacion_activar,
              "/api/conversaciones/cerrar": Manejador.api_conversacion_cerrar,
              "/api/conversaciones/reabrir": Manejador.api_reabrir,
              "/api/conversaciones/borrar": Manejador.api_borrar_anterior,
              "/api/respaldos/abrir": Manejador.api_respaldos_abrir,
              "/api/respaldos/posponer": Manejador.api_respaldos_posponer,
              "/api/sesiones/cerrar-otras": Manejador.api_cerrar_otras,
              "/api/entrar": None}


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, puerto=PUERTO, archivo_clave=None, directorio=None):
        self.app = Aplicacion(puerto, archivo_clave, directorio)
        super().__init__((DIRECCION, puerto), Manejador)
        # Con el puerto 0 (pruebas) el sistema elige uno libre: se ajusta la comprobación de Host.
        real = self.server_address[1]
        self.app.puerto = real
        self.app.hosts_validos = {f"127.0.0.1:{real}", f"localhost:{real}"}


def main(argv=None):
    parser = argparse.ArgumentParser(description="App web local de Elton (solo 127.0.0.1).")
    parser.add_argument("--puerto", type=int, default=PUERTO, help=f"puerto local (por defecto {PUERTO})")
    args = parser.parse_args(argv)
    if not 1024 <= args.puerto <= 65535:
        parser.error("el puerto debe estar entre 1024 y 65535")
    try:
        clave_web.leer()
    except clave_web.ErrorClave as error:
        print(f"No arranco: {error}.")
        return 1
    metricas.ACTIVAS = True        # solo el programa real guarda métricas (los tests no)
    motores.SONDEO_ACTIVO = True   # medir en segundo plano los motores sin medida (no en tests)
    elton.memoria.activar_programa_real()  # vectores en segundo plano y último uso (no en tests)
    servidor = Servidor(args.puerto)
    # Avisos al teléfono (docs/AVISOS_TELEFONO.md): hilo aparte; sin configuración no hace nada.
    vigilante = avisos.Vigilante().iniciar()
    respaldos.VigilanteRespaldos().iniciar()   # solo revisa y pregunta; nunca copia
    print(f"Elton web escuchando en http://{DIRECCION}:{servidor.app.puerto} (solo este equipo). "
          "Ctrl+C para parar.", flush=True)
    for aviso in motores.avisos_configuracion:
        print(f"Aviso: {aviso}", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nElton web detenido.")
    finally:
        vigilante.parar()
        servidor.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
