"""Formato de las solicitudes a Elton Control y su validación.

Una solicitud son datos con campos fijos, nunca una frase. El campo «motivo» es
solo informativo: se guarda en el registro y jamás se usa para decidir (R2).
"""

import uuid
from datetime import datetime

VERSION = 1
SOLICITANTES = frozenset({"aiden", "elton", "dueño"})
CAMPOS = frozenset({"version", "id", "solicitante", "accion", "parametros", "motivo", "creada"})
MAX_MOTIVO = 200


class ErrorSolicitud(ValueError):
    """La solicitud no cumple el formato o las reglas: se deniega."""


def sin_control(texto):
    return not any(not c.isprintable() and c != " " for c in texto)


def crear(solicitante, accion, parametros=None, motivo=""):
    """Crea una solicitud nueva. El id y la hora los pone el código, no un modelo."""
    return {
        "version": VERSION,
        "id": str(uuid.uuid4()),
        "solicitante": solicitante,
        "accion": accion,
        "parametros": dict(parametros or {}),
        "motivo": motivo,
        "creada": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def validar(solicitud):
    """Comprueba la forma de la solicitud (no los parámetros de la acción)."""
    if not isinstance(solicitud, dict):
        raise ErrorSolicitud("La solicitud debe ser un diccionario de datos.")
    campos = set(solicitud)
    if campos != CAMPOS:
        sobran, faltan = sorted(campos - CAMPOS), sorted(CAMPOS - campos)
        raise ErrorSolicitud(f"Campos no válidos en la solicitud (sobran {sobran}, faltan {faltan}).")
    if solicitud["version"] != VERSION or isinstance(solicitud["version"], bool):
        raise ErrorSolicitud("Versión de solicitud no admitida.")
    try:
        if not isinstance(solicitud["id"], str) or str(uuid.UUID(solicitud["id"])) != solicitud["id"]:
            raise ValueError
    except ValueError:
        raise ErrorSolicitud("El identificador de la solicitud no es un UUID válido.") from None
    if solicitud["solicitante"] not in SOLICITANTES:
        raise ErrorSolicitud("Solicitante no reconocido.")
    if not isinstance(solicitud["accion"], str):
        raise ErrorSolicitud("La acción debe ser texto.")
    if not isinstance(solicitud["parametros"], dict):
        raise ErrorSolicitud("Los parámetros deben ser un diccionario.")
    motivo = solicitud["motivo"]
    if not isinstance(motivo, str) or len(motivo) > MAX_MOTIVO or not sin_control(motivo):
        raise ErrorSolicitud(f"El motivo debe ser texto de hasta {MAX_MOTIVO} caracteres, sin caracteres de control.")
    if not isinstance(solicitud["creada"], str):
        raise ErrorSolicitud("La fecha de creación debe ser texto.")
    return solicitud
