"""Elton Control: decide si una acción se permite. Código fijo, sin modelos.

Uso:
    from control import crear_solicitud, procesar, confirmar

    resultado = procesar(crear_solicitud("aiden", "sistema.memoria_ram"))
    if resultado.decision == "confirmar":
        print(resultado.pregunta)                       # la pregunta la redacta Control
        resultado = confirmar(resultado.id, input())    # la respuesta la teclea el dueño

Reglas: denegar por defecto (R1), ningún texto aprueba nada (R2), solo el dueño
confirma (R3), sin shell (R4), registrar antes de ejecutar (R5), fallar cerrado
(R6), sin red ni modelos al decidir (R7), sin sudo (R8), sin secretos en el
registro (R9). Ver docs/ELTON_CONTROL.md.

Sesiones (docs/SESIONES.md): quien conversa en varias entradas a la vez pasa
`sesion=<id>` a procesar() y confirmar(). Una solicitud que espera confirmación
solo puede confirmarla la misma sesión que la creó, y el registro anota el id
de la sesión (nunca su contenido). Sin sesión (Aiden) todo funciona como antes.
"""

import hashlib
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from . import registro
from .decision import CONFIRMAR, DENEGAR, PERMITIR, decidir
from .solicitud import ErrorSolicitud, crear as crear_solicitud, validar
from .registro import ErrorRegistro

__all__ = [
    "ErrorRegistro", "ErrorSolicitud", "Resultado", "confirmar", "crear_solicitud",
    "procesar", "es_afirmativa", "fecha_legible",
]

CADUCIDAD_CONFIRMACION_S = 120
CANCELADA = "cancelada"
_RESPUESTAS_SI = frozenset({"s", "si", "y", "yes", "vale", "ok", "guardalo", "autorizo", "adelante"})

_bloqueo = threading.Lock()
_pendientes = {}   # id -> (solicitud, accion, parametros, caduca_en, sesion)
_SESION_VALIDA = re.compile(r"^[0-9a-f]{16,64}$")
_ids_vistos = set()


@dataclass
class Resultado:
    id: str
    accion: str
    decision: str                 # permitir | confirmar | denegar | cancelada
    explicacion: str
    ejecutada: bool = False
    valor: object = None          # lo que devuelve la acción
    error: BaseException = None   # fallo de la solicitud, del registro o de la acción
    truncada: bool = False
    pregunta: str = None          # solo si decision == "confirmar"

    @property
    def ok(self):
        return self.ejecutada and self.error is None


def _normalizar_respuesta(texto):
    texto = unicodedata.normalize("NFD", str(texto).casefold())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"[¿?¡!.,;:\s]+", "", texto)


def es_afirmativa(texto):
    """True solo si el dueño respondió claramente que sí."""
    return _normalizar_respuesta(texto) in _RESPUESTAS_SI


def _mostrable(texto):
    return "".join(
        c if c.isprintable() or c == " " else c.encode("unicode_escape").decode("ascii")
        for c in str(texto)
    )


def _seguro(texto, maximo=80):
    return _mostrable(texto)[:maximo] if isinstance(texto, str) else type(texto).__name__


def _huella_texto(texto):
    return hashlib.sha256(str(texto).encode("utf-8")).hexdigest()[:16]


def _parametros_para_registro(accion, parametros):
    """Copia de los parámetros sin datos privados: solo huella y longitud (R9)."""
    salida = {}
    for nombre, valor in parametros.items():
        if accion.parametros[nombre].privado:
            salida[nombre] = {"sha256": _huella_texto(valor), "caracteres": len(str(valor))}
        else:
            salida[nombre] = valor
    return salida


_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def fecha_legible(iso):
    """«martes 9 de diciembre de 2026, 09:00» a partir de ISO 8601 (en su propia zona horaria)."""
    try:
        momento = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return _seguro(iso, 40)
    return (f"{_DIAS[momento.weekday()]} {momento.day} de {_MESES[momento.month - 1]} "
            f"de {momento.year}, {momento:%H:%M}")


def _resumen_valor(accion, valor):
    """Lo que el registro guarda del resultado: números e ids, nunca contenido (R9)."""
    if accion.startswith("asistente."):
        if accion == "asistente.consultar":
            return {"resultados": len(valor) if isinstance(valor, (list, dict)) else 0}
        if accion == "asistente.lista_agregar" and isinstance(valor, dict):
            return {"agregados": len(valor.get("agregados", []))}
        if isinstance(valor, dict) and isinstance(valor.get("id"), int):
            return {"elemento_id": valor["id"]}
        return {"encontrado": valor is not None}
    if accion.startswith("memoria.") and isinstance(valor, list):
        return {"resultados": len(valor)}
    if accion == "memoria.estado" and isinstance(valor, dict):
        return {"resultados": valor.get("recuerdos"), "sugerencias": len(valor.get("sugerencias", []))}
    if accion == "memoria.guardar" and isinstance(valor, dict):
        return {"recuerdo_id": valor.get("id")}
    if accion == "memoria.olvidar":
        return {"eliminado": bool(valor)}
    return {}


def _pregunta(accion, parametros):
    if accion.nombre == "memoria.guardar" and _normalizar_respuesta(parametros["categoria"]) == "perfil":
        # Dato que Elton aprendió solo (docs/MEMORIA_AUTOMATICA.md): se guarda
        # únicamente si el dueño dice que sí, como cualquier recuerdo.
        return (f"Aprendí algo de ti. ¿Lo guardo en tu perfil así?\n  «{_mostrable(parametros['contenido'])}»\n"
                "Responde «sí» para guardarlo o «no» para descartarlo "
                "(cualquier otro mensaje también lo descarta).")
    if accion.nombre == "memoria.guardar":
        return (f"¿Guardo este recuerdo?\n  «{_mostrable(parametros['contenido'])}»\n"
                "Responde «sí» para guardarlo o «no» para descartarlo "
                "(cualquier otro mensaje también lo descarta).")
    if accion.nombre == "memoria.olvidar":
        return (f"¿Elimino el recuerdo {parametros['id']}?\n"
                "Responde «sí» para eliminarlo o «no» para cancelar.")
    pregunta = _pregunta_asistente(accion.nombre, parametros)
    if pregunta is not None:
        return pregunta + "\nResponde «sí» para confirmar o «no» para cancelar."
    return (f"Elton Control: ¿Autorizas esta acción?\n  {accion.descripcion}\n"
            "Responde «sí» para autorizar o «no» para cancelar.")


def _pregunta_asistente(nombre, p):
    """Pregunta de las escrituras del asistente. La redacta Control, nunca el modelo."""
    if nombre == "asistente.recordatorio_crear":
        return f"¿Creo el recordatorio «{_mostrable(p['texto'])}» para el {fecha_legible(p['cuando'])}?"
    if nombre == "asistente.recordatorio_hecho":
        return f"¿Marco como hecho el recordatorio {p['id']}?"
    if nombre == "asistente.recordatorio_borrar":
        return f"¿Borro el recordatorio {p['id']}? (No se puede deshacer.)"
    if nombre == "asistente.nota_crear":
        return f"¿Guardo esta nota?\n  «{_mostrable(p['texto'])}»"
    if nombre == "asistente.nota_borrar":
        return f"¿Borro la nota {p['id']}? (No se puede deshacer.)"
    if nombre == "asistente.lista_agregar":
        elementos = ", ".join(_mostrable(e) for e in p["elementos"])
        return f"¿Añado a la lista «{_mostrable(p['lista'])}»: {elementos}?"
    if nombre == "asistente.lista_tachar":
        return f"¿Quito el elemento {p['id']} de la lista «{_mostrable(p['lista'])}»?"
    if nombre == "asistente.lista_borrar":
        return f"¿Borro la lista «{_mostrable(p['lista'])}» entera? (No se puede deshacer.)"
    if nombre == "respaldo.copiar":
        equipo = {"s23": "del S23", "tableta": "de la tableta"}.get(p["equipo"], p["equipo"])
        return (f"¿Copio a la MacBook (carpeta cifrada) lo nuevo de «{p['carpeta']}» {equipo}? "
                "Verifico cada archivo y los originales no se tocan.")
    return None


def _denegar(id_, accion, explicacion, error=None, datos_registro=None):
    resultado = Resultado(id_, accion, DENEGAR, explicacion, error=error or ErrorSolicitud(explicacion))
    try:
        registro.escribir("decision", {
            "id": _seguro(id_, 36), "accion": _seguro(accion), "decision": DENEGAR,
            "explicacion": _seguro(explicacion, 200), **(datos_registro or {}),
        })
    except ErrorRegistro:
        pass  # ya se deniega; no hay nada que ejecutar
    return resultado


def _ejecutar(solicitud, accion, parametros):
    from .ejecutor import contar_fallos, ejecutar  # noqa: PLC0415 - decision/registro no dependen del ejecutor

    valor, error, truncada, duracion_ms = ejecutar(accion.nombre, parametros)
    fallidas = contar_fallos(valor)
    explicacion = f"Ejecutada; {fallidas} parte(s) no disponibles." if fallidas else "Ejecutada."
    resultado = Resultado(solicitud["id"], accion.nombre, PERMITIR, explicacion, ejecutada=True,
                          valor=valor, error=error, truncada=truncada)
    extra = {"partes_fallidas": fallidas} if fallidas else {}
    try:
        registro.escribir("resultado", {
            "id": solicitud["id"], "accion": accion.nombre, "ok": error is None,
            "error": type(error).__name__ if error else None, "truncada": truncada,
            "duracion_ms": duracion_ms, **_resumen_valor(accion.nombre, valor), **extra,
        })
    except ErrorRegistro as fallo:
        # La acción ya ocurrió: se informa sin ocultar el resultado.
        if resultado.error is None:
            resultado.explicacion = f"Ejecutada, pero no pude registrar el resultado: {fallo}"
    return resultado


def _sesion_valida(sesion):
    return sesion is None or (isinstance(sesion, str) and _SESION_VALIDA.fullmatch(sesion) is not None)


def procesar(solicitud, sesion=None):
    """Valida, decide, registra y, si procede, ejecuta. Nunca lanza excepciones.

    sesion: id de la sesión de Elton que pide la acción (o None). Si la acción
    necesita confirmación, solo esa misma sesión podrá confirmarla.
    """
    id_ = solicitud.get("id") if isinstance(solicitud, dict) else None
    nombre = solicitud.get("accion") if isinstance(solicitud, dict) else None
    if not _sesion_valida(sesion):
        return _denegar(id_, nombre, "Identificador de sesión no válido.")
    try:
        validar(solicitud)
    except ErrorSolicitud as error:
        return _denegar(id_, nombre, str(error), error)

    with _bloqueo:
        repetido = solicitud["id"] in _ids_vistos
        _ids_vistos.add(solicitud["id"])
    if repetido:
        return _denegar(id_, nombre, "Identificador de solicitud repetido.")

    decision, explicacion, accion, parametros = decidir(solicitud)
    datos = {
        "id": solicitud["id"], "solicitante": solicitud["solicitante"], "accion": _seguro(nombre),
        "motivo": solicitud["motivo"], "decision": decision, "explicacion": _seguro(explicacion, 200),
    }
    if sesion is not None:
        datos["sesion"] = sesion
    if accion is not None:
        datos["nivel"] = accion.nivel
    if parametros is not None:
        datos["parametros"] = _parametros_para_registro(accion, parametros)
    if decision == DENEGAR:
        return _denegar(id_, nombre, explicacion, datos_registro={
            k: v for k, v in datos.items() if k not in {"id", "accion", "decision", "explicacion"}})

    try:
        registro.escribir("decision", datos)   # R5: primero se registra
    except ErrorRegistro as error:
        return Resultado(id_, nombre, DENEGAR, str(error), error=error)  # R6: fallar cerrado

    if decision == CONFIRMAR:
        with _bloqueo:
            _pendientes[id_] = (solicitud, accion, parametros,
                                time.monotonic() + CADUCIDAD_CONFIRMACION_S, sesion)
        return Resultado(id_, nombre, CONFIRMAR, explicacion, pregunta=_pregunta(accion, parametros))
    return _ejecutar(solicitud, accion, parametros)


def confirmar(id_, respuesta_del_dueno, sesion=None):
    """Aplica la respuesta tecleada por el dueño a una solicitud pendiente.

    La confirmación vale una sola vez, solo para esa solicitud (no se pueden
    cambiar sus parámetros), solo desde la sesión que la creó y caduca a los
    CADUCIDAD_CONFIRMACION_S segundos. Un intento desde otra sesión se deniega
    y no consume la solicitud: la sesión dueña aún puede responder.
    """
    with _bloqueo:
        pendiente = _pendientes.get(id_)
        de_otra_sesion = pendiente is not None and pendiente[4] != sesion
        if pendiente is not None and not de_otra_sesion:
            del _pendientes[id_]
    if pendiente is None:
        return _denegar(id_, None, "No hay ninguna confirmación pendiente con ese identificador.")
    if de_otra_sesion:
        extra = {"sesion": _seguro(sesion, 64)} if sesion is not None else {}
        return _denegar(id_, pendiente[1].nombre, "La confirmación pertenece a otra sesión.",
                        datos_registro=extra)
    solicitud, accion, parametros, caduca_en, _ = pendiente
    if time.monotonic() > caduca_en:
        respuesta, decision, explicacion = "caducada", DENEGAR, "La confirmación caducó."
    elif es_afirmativa(respuesta_del_dueno):
        respuesta, decision, explicacion = "aceptada", PERMITIR, "Confirmada por el dueño."
    else:
        respuesta, decision, explicacion = "rechazada", CANCELADA, "El dueño no la confirmó."
    try:
        extra = {"sesion": sesion} if sesion is not None else {}
        registro.escribir("confirmacion", {"id": id_, "accion": accion.nombre, "respuesta": respuesta, **extra})
    except ErrorRegistro as error:
        return Resultado(id_, accion.nombre, DENEGAR, str(error), error=error)
    if decision != PERMITIR:
        return Resultado(id_, accion.nombre, decision, explicacion,
                         error=ErrorSolicitud(explicacion) if decision == DENEGAR else None)
    return _ejecutar(solicitud, accion, parametros)


def cancelar_pendientes():
    """Descarta todas las confirmaciones pendientes (p. ej. al reiniciar la sesión)."""
    with _bloqueo:
        _pendientes.clear()
