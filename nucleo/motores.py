"""Motores de Elton: en qué equipo se ejecuta el modelo.

Un motor recibe texto y devuelve texto. No tiene autoridad: no ejecuta
acciones, no guarda memoria y no decide nada. Control, memoria y registro
siguen solo en la MacBook.

Reglas:
- El motor se elige con una regla fija (disponible, modelo instalado,
  batería, carga, temperatura, prioridad y velocidad medida), nunca con un
  modelo ni al azar. Ver elegir().
- Velocidad: tras cada respuesta correcta se anota la velocidad de
  generación del motor (eval_count / eval_duration, en tok/s) como media
  móvil. Una medida de más de VELOCIDAD_VIGENCIA_S cuenta como desconocida.
- Descanso: tras FALLOS_PARA_DESCANSO fallos seguidos (comprobación de salud o
  petición), el motor queda fuera DESCANSO_S en vez de CACHE_SALUD_S. Un
  acierto pone la cuenta a cero.
- La elección se mantiene durante toda la conversación: cambiar de motor
  obliga a releer el historial entero (medido en la Fase 3). El motor elegido
  vive en la sesión (sesion.motor, ver sesion.py): cada conversación tiene el
  suyo. La configuración y la caché de salud son comunes a todas las sesiones.
- Si un motor remoto falla a mitad de una petición, se repite en la MacBook.
- Solo se permiten direcciones IP dentro de `redes_permitidas` (por defecto,
  solo este equipo). La red de WireGuard se añade a mano: así la memoria
  nunca viaja sin cifrar por el wifi por un error de configuración.
- Lo que informa un dispositivo sobre su estado es un dato no confiable: se
  valida y, si no cuadra, el motor se descarta.
- `mantener_cargado: true` (para un equipo dedicado, como la tableta) pide a
  ese motor que no descargue nunca el modelo de su memoria: la primera
  respuesta no espera la carga. La MacBook conserva su tiempo normal porque
  necesita la RAM para todo lo demás.
- `hilos: 3` fija cuántos núcleos usa ese motor (num_thread). En el S23,
  Android solo deja 3 núcleos a Termux en segundo plano.
- `keep_alive_s: 300` (por ejemplo, el S23) pide a ese motor que libere el
  modelo de su memoria tras esos segundos sin uso. No se puede combinar con
  `mantener_cargado: true`.

Configuración opcional en ~/elton/datos/motores.json (fuera de git):

{
  "redes_permitidas": ["192.0.2.0/24"],
  "motores": [
    {"nombre": "tablet", "url": "http://192.0.2.3:11434",
     "modelo": "elton-lfm3:latest", "prioridad": 10,
     "url_estado": "http://192.0.2.3:8765/estado",
     "exigir_cargando": true, "bateria_min": 30, "temperatura_max": 42}
  ]
}
"""

import ipaddress
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import requests

ARCHIVO_CONFIG = Path.home() / "elton" / "datos" / "motores.json"
REDES_SIEMPRE_PERMITIDAS = ("127.0.0.0/8",)
CACHE_SALUD_S = 15
TIEMPO_SALUD_S = 2.0
# Elección por velocidad (constantes de módulo: los tests las cambian).
VELOCIDAD_MINIMA = 5.0            # tok/s; más lento (p. ej. S23 en segundo plano) se salta
MARGEN_VELOCIDAD = 1.25           # otro motor gana al preferido solo si es ≥ 1,25 veces más rápido
VELOCIDAD_VIGENCIA_S = 600        # una medida más antigua cuenta como desconocida
ALFA_VELOCIDAD = 0.5              # peso de la medida nueva en la media móvil
TOKENS_MIN_MEDIDA = 16            # respuestas más cortas no se miden (poco fiables)
VELOCIDAD_MAXIMA_CREIBLE = 1000.0  # dato del motor NO confiable: más que esto se descarta
# Descanso tras fallos seguidos (como un «circuit breaker»).
FALLOS_PARA_DESCANSO = 3
DESCANSO_S = 60
# Medición de prueba: un motor que nunca se usa (p. ej. el S23 con la tableta
# disponible) nunca se mediría. Al elegir motor, a cada remoto sin medida
# vigente se le manda en segundo plano una petición corta y fija; la
# conversación no la espera. Como mucho una por motor a la vez.
SONDEO_ACTIVO = False             # lo activa nucleo/elton.py al arrancar de verdad (no en tests)
SONDEO_TOKENS = 32
SONDEO_PROMPT = "Describe el mar en tres frases."  # siempre llega a SONDEO_TOKENS
_sondeando = set()
_NOMBRE_VALIDO = re.compile(r"^[a-z0-9_-]{1,20}$")


class ErrorConfiguracion(ValueError):
    """motores.json no es válido: se ignora y Elton usa solo la MacBook."""


@dataclass(frozen=True)
class Motor:
    nombre: str
    url: str                      # base, p. ej. http://192.0.2.3:11434
    modelo: str
    prioridad: int = 100          # menor = preferido
    timeout: float = 180.0
    local: bool = False           # la reserva: no se comprueba su salud
    url_estado: str = None        # agente del dispositivo (batería, temperatura)
    exigir_cargando: bool = False
    bateria_min: int = None
    temperatura_max: float = None
    mantener_cargado: bool = False  # keep_alive=-1 en ese motor
    keep_alive_s: int = None      # segundos sin uso antes de liberar el modelo
    hilos: int = None             # num_thread fijo (S23: 3; ver docs/RENDIMIENTO_S23.md)


_bloqueo = threading.RLock()
_local = Motor("macbook", "http://127.0.0.1:11434", "elton-lfm3:latest", prioridad=10**6, local=True)
_remotos = []
_redes = [ipaddress.ip_network(r) for r in REDES_SIEMPRE_PERMITIDAS]
_salud = {}                       # nombre -> (disponible, motivo, caduca_en)
_fallos = {}                      # nombre -> fallos seguidos
_velocidad = {}                   # nombre -> (tok_s media móvil, medida_en monotonic)
avisos_configuracion = []


# ---------------------------------------------------------------- configuración

def establecer_local(url_base, modelo, timeout):
    """Elton declara su motor local (la reserva que siempre existe)."""
    global _local
    with _bloqueo:
        _local = Motor("macbook", url_base.rstrip("/"), modelo, prioridad=10**6, timeout=timeout, local=True)


def _validar_url(url, redes, campo):
    if not isinstance(url, str):
        raise ErrorConfiguracion(f"{campo}: debe ser texto")
    partes = urlsplit(url)
    if partes.scheme not in {"http", "https"} or (campo == "url" and partes.path not in {"", "/"}):
        raise ErrorConfiguracion(f"{campo}: debe ser http(s)://IP:puerto")
    try:
        ip = ipaddress.ip_address(partes.hostname or "")
    except ValueError:
        raise ErrorConfiguracion(f"{campo}: usa una dirección IP, no un nombre") from None
    if not any(ip in red for red in redes):
        raise ErrorConfiguracion(f"{campo}: {ip} está fuera de las redes permitidas")
    if partes.username or partes.password or partes.query or partes.fragment:
        raise ErrorConfiguracion(f"{campo}: no se admiten usuario, consulta ni fragmento")
    return url.rstrip("/") if campo == "url" else url


def _numero(valor, minimo, maximo, campo, entero=False):
    tipos = (int,) if entero else (int, float)
    if isinstance(valor, bool) or not isinstance(valor, tipos) or not minimo <= valor <= maximo:
        raise ErrorConfiguracion(f"{campo}: debe ser un número entre {minimo} y {maximo}")
    return valor


def interpretar_config(datos):
    """Valida la configuración y devuelve (redes, motores_remotos)."""
    if not isinstance(datos, dict) or set(datos) - {"redes_permitidas", "motores"}:
        raise ErrorConfiguracion("el archivo debe tener solo «redes_permitidas» y «motores»")
    redes = [ipaddress.ip_network(r) for r in REDES_SIEMPRE_PERMITIDAS]
    for texto in datos.get("redes_permitidas", []):
        try:
            red = ipaddress.ip_network(texto)
        except (TypeError, ValueError):
            raise ErrorConfiguracion(f"red no válida: {texto!r}") from None
        if not red.is_private:
            raise ErrorConfiguracion(f"solo se admiten redes privadas: {texto}")
        redes.append(red)
    motores, nombres = [], set()
    permitidos = {"nombre", "url", "modelo", "prioridad", "timeout", "url_estado",
                  "exigir_cargando", "bateria_min", "temperatura_max", "mantener_cargado",
                  "keep_alive_s", "hilos"}
    for item in datos.get("motores", []):
        if not isinstance(item, dict) or set(item) - permitidos:
            raise ErrorConfiguracion(f"motor con campos no permitidos: {sorted(set(item) - permitidos) if isinstance(item, dict) else item!r}")
        nombre = item.get("nombre")
        if not isinstance(nombre, str) or not _NOMBRE_VALIDO.match(nombre) or nombre == "macbook" or nombre in nombres:
            raise ErrorConfiguracion(f"nombre de motor no válido o repetido: {nombre!r}")
        nombres.add(nombre)
        modelo = item.get("modelo")
        if not isinstance(modelo, str) or not modelo or len(modelo) > 100:
            raise ErrorConfiguracion(f"{nombre}: modelo no válido")
        exigir = item.get("exigir_cargando", False)
        if not isinstance(exigir, bool):
            raise ErrorConfiguracion(f"{nombre}: exigir_cargando debe ser true o false")
        mantener = item.get("mantener_cargado", False)
        if not isinstance(mantener, bool):
            raise ErrorConfiguracion(f"{nombre}: mantener_cargado debe ser true o false")
        motor = Motor(
            nombre=nombre,
            url=_validar_url(item.get("url"), redes, "url"),
            modelo=modelo,
            prioridad=_numero(item.get("prioridad", 100), 0, 10**5, "prioridad", entero=True),
            timeout=_numero(item.get("timeout", 180), 5, 900, "timeout"),
            url_estado=_validar_url(item["url_estado"], redes, "url_estado") if "url_estado" in item else None,
            exigir_cargando=exigir,
            bateria_min=_numero(item["bateria_min"], 0, 100, "bateria_min", entero=True) if "bateria_min" in item else None,
            temperatura_max=_numero(item["temperatura_max"], 0, 100, "temperatura_max") if "temperatura_max" in item else None,
            mantener_cargado=mantener,
            keep_alive_s=_numero(item["keep_alive_s"], 0, 86400, "keep_alive_s", entero=True) if "keep_alive_s" in item else None,
            hilos=_numero(item["hilos"], 1, 16, "hilos", entero=True) if "hilos" in item else None,
        )
        if motor.mantener_cargado and motor.keep_alive_s is not None:
            raise ErrorConfiguracion(f"{nombre}: keep_alive_s y mantener_cargado no se pueden usar juntos")
        if (motor.exigir_cargando or motor.bateria_min is not None or motor.temperatura_max is not None) and not motor.url_estado:
            raise ErrorConfiguracion(f"{nombre}: los límites de batería o temperatura necesitan url_estado")
        motores.append(motor)
    return redes, sorted(motores, key=lambda m: m.prioridad)


def cargar_config(ruta=None):
    """Lee motores.json. Si no existe, solo hay MacBook. Si es inválido, se avisa y se ignora."""
    global _redes, _remotos
    ruta = Path(ruta or ARCHIVO_CONFIG)
    avisos_configuracion.clear()
    redes, remotos = [ipaddress.ip_network(r) for r in REDES_SIEMPRE_PERMITIDAS], []
    if ruta.is_file():
        try:
            redes, remotos = interpretar_config(json.loads(ruta.read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            avisos_configuracion.append(f"Ignoré {ruta.name}: {error}. Uso solo la MacBook.")
    with _bloqueo:
        _redes, _remotos = redes, remotos
        _salud.clear()
        # Un nombre puede apuntar ahora a otro equipo: se mide y se cuenta de cero.
        _fallos.clear()
        _velocidad.clear()
    # No hace falta tocar las sesiones: elegir() descarta el motor de una
    # sesión que ya no está en la configuración vigente.


# ---------------------------------------------------------------- salud

def _leer_estado(motor):
    """Pide batería y temperatura al dispositivo. Dato NO confiable: se valida."""
    respuesta = requests.get(motor.url_estado, timeout=TIEMPO_SALUD_S)
    respuesta.raise_for_status()
    datos = respuesta.json()
    if not isinstance(datos, dict):
        raise ValueError("estado no es un objeto")
    bateria, cargando, temperatura = datos.get("bateria"), datos.get("cargando"), datos.get("temperatura")
    if isinstance(bateria, bool) or not isinstance(bateria, int) or not 0 <= bateria <= 100:
        raise ValueError("batería no válida")
    if not isinstance(cargando, bool):
        raise ValueError("«cargando» no válido")
    if isinstance(temperatura, bool) or not isinstance(temperatura, (int, float)) or not -20 <= temperatura <= 120:
        raise ValueError("temperatura no válida")
    return {"bateria": bateria, "cargando": cargando, "temperatura": temperatura}


def comprobar(motor):
    """Devuelve (disponible, motivo). Nunca lanza excepciones."""
    if motor.local:
        return True, "reserva local"
    try:
        respuesta = requests.get(f"{motor.url}/api/tags", timeout=TIEMPO_SALUD_S)
        respuesta.raise_for_status()
        modelos = {m.get("name") for m in respuesta.json().get("models", []) if isinstance(m, dict)}
    except (requests.RequestException, ValueError, AttributeError, TypeError) as error:
        return False, f"no responde ({type(error).__name__})"
    if motor.modelo not in modelos:
        return False, f"no tiene el modelo {motor.modelo}"
    if motor.url_estado:
        try:
            estado = _leer_estado(motor)
        except (requests.RequestException, ValueError) as error:
            return False, f"estado no disponible o inválido ({error})"
        if motor.exigir_cargando and not estado["cargando"]:
            return False, "no está cargando"
        if motor.bateria_min is not None and estado["bateria"] < motor.bateria_min:
            return False, f"batería {estado['bateria']} % < {motor.bateria_min} %"
        if motor.temperatura_max is not None and estado["temperatura"] > motor.temperatura_max:
            return False, f"temperatura {estado['temperatura']} °C > {motor.temperatura_max} °C"
    return True, "disponible"


def _anotar_salud(motor, disponible, motivo):
    """Guarda el resultado en la caché y lleva la cuenta de fallos seguidos."""
    with _bloqueo:
        ahora = time.monotonic()
        if disponible:
            _fallos[motor.nombre] = 0
            duracion = CACHE_SALUD_S
        else:
            _fallos[motor.nombre] = _fallos.get(motor.nombre, 0) + 1
            duracion = DESCANSO_S if _fallos[motor.nombre] >= FALLOS_PARA_DESCANSO else CACHE_SALUD_S
        _salud[motor.nombre] = (disponible, motivo, ahora + duracion)


def _salud_en_cache(motor):
    ahora = time.monotonic()
    with _bloqueo:
        guardado = _salud.get(motor.nombre)
        if guardado and guardado[2] > ahora:
            return guardado[0], guardado[1]
    disponible, motivo = comprobar(motor)
    if not motor.local:
        _anotar_salud(motor, disponible, motivo)
    return disponible, motivo


def _marcar_caido(motor, motivo):
    _anotar_salud(motor, False, motivo)


def _anotar_acierto(motor):
    """Una petición correcta: la cuenta de fallos seguidos vuelve a cero."""
    with _bloqueo:
        _fallos[motor.nombre] = 0


def en_descanso(nombre):
    """True si el motor está fuera por fallos seguidos y su descanso no ha terminado."""
    with _bloqueo:
        guardado = _salud.get(nombre)
        return (_fallos.get(nombre, 0) >= FALLOS_PARA_DESCANSO and guardado is not None
                and not guardado[0] and guardado[2] > time.monotonic())


# ---------------------------------------------------------------- velocidad

def _medir(motor, resultado):
    """Anota la velocidad de generación de una respuesta correcta. Nunca lanza excepciones.

    El dato viene del motor (NO confiable): si falta, no es un número válido o
    la respuesta es demasiado corta, se ignora.
    """
    try:
        if not isinstance(resultado, dict):
            return
        cuenta, duracion = resultado.get("eval_count"), resultado.get("eval_duration")
        if isinstance(cuenta, bool) or not isinstance(cuenta, int) or cuenta < TOKENS_MIN_MEDIDA:
            return
        if isinstance(duracion, bool) or not isinstance(duracion, (int, float)) or not duracion > 0:
            return
        tok_s = cuenta / duracion * 1e9
        if not 0 < tok_s <= VELOCIDAD_MAXIMA_CREIBLE:
            return
        with _bloqueo:
            ahora = time.monotonic()
            anterior = _velocidad.get(motor.nombre)
            if anterior is not None and ahora - anterior[1] <= VELOCIDAD_VIGENCIA_S:
                tok_s = ALFA_VELOCIDAD * tok_s + (1 - ALFA_VELOCIDAD) * anterior[0]
            _velocidad[motor.nombre] = (tok_s, ahora)
    except Exception:  # noqa: BLE001  medir nunca puede romper una respuesta
        return


def velocidad(nombre):
    """(tok/s, segundos desde la medida) si hay una medida vigente; si no, None."""
    with _bloqueo:
        guardado = _velocidad.get(nombre)
        if guardado is None:
            return None
        edad = time.monotonic() - guardado[1]
        return (guardado[0], edad) if edad <= VELOCIDAD_VIGENCIA_S else None


def _tok_s(motor):
    medida = velocidad(motor.nombre)
    return medida[0] if medida else None


# ---------------------------------------------------------------- elección

def nueva_conversacion(sesion):
    """La próxima petición de esa sesión vuelve a elegir motor (al empezar o recortar)."""
    with _bloqueo:
        sesion.motor = None


def _sondear(motor):
    """Mide un motor con una petición corta y fija. Nunca lanza excepciones."""
    try:
        if not _salud_en_cache(motor)[0]:
            return
        datos = {"messages": [{"role": "user", "content": SONDEO_PROMPT}], "stream": False,
                 "think": False, "options": {"num_predict": SONDEO_TOKENS}}
        respuesta = requests.post(f"{motor.url}/api/chat", json=_peticion(datos, motor),
                                  timeout=motor.timeout)
        respuesta.raise_for_status()
        _anotar_acierto(motor)
        _medir(motor, respuesta.json())
    except Exception:  # noqa: BLE001  una prueba fallida solo deja el motor sin medir
        return
    finally:
        with _bloqueo:
            _sondeando.discard(motor.nombre)


def _sondear_en_segundo_plano(motor):
    """Lanza _sondear en un hilo si está activo y no hay otra prueba en curso."""
    if not SONDEO_ACTIVO or motor.local:
        return
    with _bloqueo:
        if motor.nombre in _sondeando:
            return
        _sondeando.add(motor.nombre)
    threading.Thread(target=_sondear, args=(motor,), daemon=True,
                     name=f"elton-sondeo-{motor.nombre}").start()


def elegir(sesion):
    """Motor para la conversación de esa sesión: se mantiene mientras siga disponible."""
    with _bloqueo:
        actual, remotos, local = sesion.motor, list(_remotos), _local
    # Si la configuración cambió (cargar_config, establecer_local), el motor
    # guardado ya no es uno de los vigentes: se vuelve a elegir.
    if actual is not None and not any(actual is m for m in (*remotos, local)):
        actual = None
    # La MacBook también se mantiene hasta la próxima conversación aunque vuelva
    # la tableta: cambiar a mitad obligaría a releer todo el historial.
    # Excepción: un remoto que se volvió lento (p. ej. el S23 cuando el dueño
    # esconde Termux) se abandona; releer el historial cuesta menos que seguir
    # escribiendo a menos de VELOCIDAD_MINIMA.
    if actual is not None and not actual.local:
        medida = _tok_s(actual)
        if medida is not None and medida < VELOCIDAD_MINIMA:
            actual = None
    if actual is not None and (actual.local or _salud_en_cache(actual)[0]):
        return actual
    elegido = _elegir_nuevo(remotos, local)
    with _bloqueo:
        sesion.motor = elegido
    return elegido


def _elegir_nuevo(remotos, local):
    """Regla fija para una conversación que necesita motor.

    a) Se salta el remoto cuya velocidad vigente es menor que VELOCIDAD_MINIMA
       (vuelve a contar cuando su medida caduca).
    b) Preferido: el primer remoto disponible por prioridad. Otro remoto
       disponible gana solo si su velocidad vigente es ≥ MARGEN_VELOCIDAD veces
       la del preferido (el más rápido de ellos). Si el preferido no tiene
       medida vigente, se respeta la prioridad: nunca se salta por algo
       desconocido.
    c) Si no queda ninguno, la MacBook.
    La salud se comprueba solo de los motores que podrían ganar.
    """
    tok_s = {m.nombre: _tok_s(m) for m in remotos}   # una sola foto de las medidas
    for motor in remotos:
        if tok_s[motor.nombre] is None:
            _sondear_en_segundo_plano(motor)
    rapidos = [m for m in remotos if tok_s[m.nombre] is None or tok_s[m.nombre] >= VELOCIDAD_MINIMA]
    for posicion, preferido in enumerate(rapidos):
        if not _salud_en_cache(preferido)[0]:
            continue
        v_preferido = tok_s[preferido.nombre]
        if v_preferido is None:
            return preferido
        mejores = [(tok_s[m.nombre], -i, m) for i, m in enumerate(rapidos[posicion + 1:])
                   if tok_s[m.nombre] is not None and tok_s[m.nombre] >= MARGEN_VELOCIDAD * v_preferido]
        # Del más rápido al más lento; a igual velocidad, el de mejor prioridad.
        for _, _, motor in sorted(mejores, key=lambda t: (t[0], t[1]), reverse=True):
            if _salud_en_cache(motor)[0]:
                return motor
        return preferido
    return local


def _peticion(datos, motor):
    """El cuerpo que recibe este motor: su modelo y, si es dedicado, sin descargarlo."""
    cuerpo = {**datos, "model": motor.modelo}
    if motor.hilos is not None:
        # Android deja a Termux en segundo plano solo 3 núcleos: con más hilos
        # que núcleos, llama.cpp se atasca (medido en el S23: 4 hilos no terminó
        # en 200 s; 3 hilos, ~7 tok/s).
        cuerpo["options"] = {**(cuerpo.get("options") or {}), "num_thread": motor.hilos}
    if motor.mantener_cargado:
        cuerpo["keep_alive"] = -1
    elif motor.keep_alive_s is not None:
        cuerpo["keep_alive"] = motor.keep_alive_s
    return cuerpo


def chat(datos, sesion, timeout=None, relevo=True):
    """Envía la conversación al motor de la sesión; si un remoto falla, repite en la MacBook.

    Devuelve (respuesta_http, motor). Las excepciones del motor local se propagan.
    timeout: segundos como mucho (por defecto, los del motor). relevo=False: si
    el remoto falla no se repite en la MacBook y se propaga el error (tareas
    secundarias, como aprender el perfil, que no deben cargar la MacBook).
    """
    motor = elegir(sesion)
    while True:
        try:
            respuesta = requests.post(f"{motor.url}/api/chat", json=_peticion(datos, motor),
                                      timeout=min(timeout, motor.timeout) if timeout else motor.timeout)
            respuesta.raise_for_status()
            _anotar_acierto(motor)
            try:
                _medir(motor, respuesta.json())
            except Exception:  # noqa: BLE001  el cuerpo lo valida quien llama
                pass
            return respuesta, motor
        except requests.RequestException as error:
            if motor.local:
                raise
            _marcar_caido(motor, f"falló a mitad de petición ({type(error).__name__})")
            if not relevo:
                raise
            with _bloqueo:
                motor = sesion.motor = _local


class ErrorDelMotor(requests.RequestException):
    """Ollama avisó de un error dentro del flujo de la respuesta."""


def _flujo(motor, datos):
    """Trozos de la respuesta en vivo (stream) de un motor, tal como llegan."""
    cuerpo = {**_peticion(datos, motor), "stream": True}
    with requests.post(f"{motor.url}/api/chat", json=cuerpo, timeout=motor.timeout, stream=True) as respuesta:
        respuesta.raise_for_status()
        for linea in respuesta.iter_lines():
            if not linea:
                continue
            trozo = json.loads(linea)
            if not isinstance(trozo, dict):
                raise ValueError("un trozo de la respuesta no es un objeto JSON")
            if "error" in trozo:
                raise ErrorDelMotor(str(trozo["error"])[:200])
            yield trozo


def chat_en_vivo(datos, sesion, al_fragmento, al_relevo=None):
    """Como chat(), pero entrega el texto a medida que el motor lo escribe.

    Llama a al_fragmento(texto) con cada trozo. Si un motor remoto falla:
    - antes de escribir nada, se repite en la MacBook sin que se note;
    - a mitad de la respuesta, se llama a al_relevo() (para avisar al usuario)
      y la respuesta se repite entera en la MacBook.
    Devuelve (resultado, motor): el último trozo de Ollama (con sus métricas)
    con el texto completo en resultado["message"]["content"] y, si el modelo
    pidió herramientas, todas sus llamadas en resultado["message"]["tool_calls"]
    (nunca se ejecutan aquí). Las excepciones
    del motor local se propagan.
    """
    motor = elegir(sesion)
    while True:
        partes = []
        llamadas = []   # llamadas a herramientas: Ollama las manda en algún trozo
        try:
            for trozo in _flujo(motor, datos):
                mensaje = trozo.get("message") or {}
                texto = mensaje.get("content", "") if isinstance(mensaje, dict) else ""
                if not isinstance(texto, str):
                    raise ValueError("el contenido de un trozo no es texto")
                if texto:
                    partes.append(texto)
                    al_fragmento(texto)
                nuevas = mensaje.get("tool_calls") if isinstance(mensaje, dict) else None
                if isinstance(nuevas, list):
                    llamadas.extend(nuevas)
                if trozo.get("done"):
                    final = dict(trozo)
                    final["message"] = {"role": "assistant", "content": "".join(partes)}
                    if llamadas:
                        final["message"]["tool_calls"] = llamadas
                    _anotar_acierto(motor)
                    _medir(motor, trozo)
                    return final, motor
            raise ErrorDelMotor("la respuesta terminó sin cerrarse")
        except (requests.RequestException, ValueError) as error:
            if motor.local:
                raise
            _marcar_caido(motor, f"falló a mitad de petición ({type(error).__name__})")
            with _bloqueo:
                motor = sesion.motor = _local
            if partes and al_relevo is not None:
                al_relevo()


def estado_motores(sesion=None):
    """Lista para /motores: (nombre, disponible, motivo, en_uso).

    «en_uso» se refiere al motor de esa sesión; sin sesión, ninguno está en uso.
    """
    with _bloqueo:
        motores, actual = [*_remotos, _local], (sesion.motor if sesion is not None else None)
    filas = []
    for motor in motores:
        disponible, motivo = _salud_en_cache(motor)
        filas.append((motor.nombre, disponible, motivo, actual is motor))
    return filas
