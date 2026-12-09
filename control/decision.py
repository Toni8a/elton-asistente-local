"""Reglas de decisión de Elton Control. Deterministas, sin red ni modelos (R7).

El campo «motivo» de la solicitud no se lee aquí: ningún texto puede aprobar
nada (R2).
"""

from .lista_blanca import ACCIONES, validar_parametros
from .solicitud import ErrorSolicitud

PERMITIR = "permitir"
CONFIRMAR = "confirmar"
DENEGAR = "denegar"
NIVEL_MAXIMO_V1 = 2


def decidir(solicitud):
    """Devuelve (decision, explicacion, accion, parametros_normalizados).

    La solicitud ya tiene la forma validada por solicitud.validar().
    """
    accion = ACCIONES.get(solicitud["accion"])
    if accion is None:
        return DENEGAR, "La acción no está en la lista blanca.", None, None
    if solicitud["solicitante"] not in accion.solicitantes:
        return DENEGAR, f"«{solicitud['solicitante']}» no puede pedir {accion.nombre}.", accion, None
    try:
        parametros = validar_parametros(accion, solicitud["parametros"])
    except ErrorSolicitud as error:
        return DENEGAR, str(error), accion, None
    if accion.nivel > NIVEL_MAXIMO_V1:
        return DENEGAR, "Las acciones de riesgo R3 (irreversibles o del sistema) están prohibidas en la v1.", accion, parametros
    if accion.nivel <= 1:
        return PERMITIR, f"Lectura de riesgo R{accion.nivel}.", accion, parametros
    if accion.confirmar_siempre:
        # Asistente: lo que se escribe (también por un comando del dueño) se confirma.
        return CONFIRMAR, "Escritura del asistente: requiere la confirmación del dueño.", accion, parametros
    if solicitud["solicitante"] == "dueño":
        # D4: /recordar y /olvidar los teclea el dueño a propósito.
        return PERMITIR, "Comando explícito del dueño.", accion, parametros
    return CONFIRMAR, "Escritura: requiere la confirmación del dueño.", accion, parametros
