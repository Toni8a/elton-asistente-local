"""Sugerencias de limpieza de la memoria (docs/MEMORIA_AUTOMATICA.md, «Si la memoria se llena»).

Código fijo, sin red ni modelos. Solo SUGIERE: nunca borra nada. El dueño
decide y borra con /olvidar <número>, que pasa por Elton Control.

- Repetidos: mismo texto (sin tildes, mayúsculas ni puntuación) o las mismas
  palabras con contenido. Se conserva el más antiguo (o el del perfil).
- Sustituidos: dato del perfil con el mismo tema exclusivo que uno más nuevo
  («El dueño vive en…» dos veces). Se sugiere el antiguo.
- Sin uso: recuerdos que no son del perfil, sin usarse como contexto (ni
  creados) desde hace DIAS_SIN_USO días.

Los datos del perfil están protegidos: solo se sugieren si uno más nuevo los
sustituye.
"""

import re
from datetime import datetime, timedelta, timezone

import perfil

DIAS_SIN_USO = 365
MAX_SUGERENCIAS = 50

# Temas de los que el dueño solo tiene un valor a la vez (texto sin tildes).
_TEMA_EXCLUSIVO = re.compile(
    r"^el dueno (se llama|vive en|trabaja (?:en|como|de)|nacio (?:el|en)|cumple anos|"
    r"prefiere que le (?:digan|llamen)|tiene \d+ anos)\b"
)


def _fecha(texto):
    try:
        momento = datetime.fromisoformat(texto)
    except (TypeError, ValueError):
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def _tema(recuerdo):
    coincidencia = _TEMA_EXCLUSIVO.match(perfil.clave(recuerdo["contenido"]))
    return coincidencia.group(1) if coincidencia else None


def sugerencias(recuerdos, uso=None, ahora=None):
    """Lista de {"id", "motivo", "relacionado"} ordenada por id. Nunca contenido nuevo."""
    uso = uso or {}
    ahora = ahora or datetime.now(timezone.utc)
    ordenados = sorted(recuerdos, key=lambda r: r["id"])
    sugeridos = {}

    # Repetidos: se conserva el primero (o el del perfil, que está protegido).
    grupos = {}
    for recuerdo in ordenados:
        raices = frozenset(perfil._raices(recuerdo["contenido"]))
        clave = raices or perfil.clave(recuerdo["contenido"])
        grupos.setdefault(clave, []).append(recuerdo)
    for grupo in grupos.values():
        if len(grupo) < 2:
            continue
        conservado = next((r for r in grupo if perfil.es_de_perfil(r)), grupo[0])
        for recuerdo in grupo:
            if recuerdo is not conservado and not perfil.es_de_perfil(recuerdo):
                sugeridos[recuerdo["id"]] = ("repetido", conservado["id"])

    # Perfil sustituido por un dato más nuevo del mismo tema.
    ultimo_por_tema = {}
    for recuerdo in ordenados:
        if perfil.es_de_perfil(recuerdo):
            tema = _tema(recuerdo)
            if tema is not None:
                anterior = ultimo_por_tema.get(tema)
                if anterior is not None and perfil.clave(anterior["contenido"]) != perfil.clave(recuerdo["contenido"]):
                    sugeridos.setdefault(anterior["id"], ("sustituido", recuerdo["id"]))
                elif anterior is not None:
                    sugeridos.setdefault(recuerdo["id"], ("repetido", anterior["id"]))
                ultimo_por_tema[tema] = recuerdo

    # Sin uso desde hace mucho (nunca el perfil).
    limite = ahora - timedelta(days=DIAS_SIN_USO)
    for recuerdo in ordenados:
        if perfil.es_de_perfil(recuerdo) or recuerdo["id"] in sugeridos:
            continue
        fechas = [f for f in (_fecha(recuerdo.get("fecha")), _fecha(uso.get(recuerdo["id"]))) if f]
        if fechas and max(fechas) < limite:
            sugeridos[recuerdo["id"]] = ("sin_uso", None)

    return [{"id": i, "motivo": motivo, "relacionado": relacionado}
            for i, (motivo, relacionado) in sorted(sugeridos.items())][:MAX_SUGERENCIAS]
