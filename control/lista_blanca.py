"""Lista blanca de Elton Control: la única fuente de verdad de lo permitido.

Añadir una acción es un cambio de código revisado y con tests. Ningún texto,
modelo ni archivo de datos puede ampliar esta lista.

Niveles de riesgo (se nombran R0-R3 para no confundirlos con los niveles de
autonomía N0-N2; en el código y en el registro se guardan como número):
  R0 Lectura del sistema, sin datos personales.
  R1 Lectura de datos personales (memoria).
  R2 Escritura reversible (memoria, con respaldo).
  R3 Escritura irreversible o del sistema: prohibido en la v1.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime

from .solicitud import ErrorSolicitud, sin_control

SERVICIOS_CONSULTABLES = ("ssh", "ollama")
MAX_CARACTERES_RECUERDO = 500   # igual que nucleo/memoria.py
MAX_CARACTERES_CATEGORIA = 40   # igual que nucleo/memoria.py
MAX_TEXTO_BUSQUEDA = 2000
# Asistente personal (recordatorios, notas, listas). Iguales que nucleo/asistente.py;
# un test comprueba que coinciden.
MAX_TEXTO_RECORDATORIO = 200
MAX_TEXTO_NOTA = 1000
MAX_TEXTO_ELEMENTO = 100
MAX_ELEMENTOS_POR_PETICION = 20
MAX_NOMBRE_LISTA = 30
NOMBRE_LISTA = re.compile(r"^[a-z0-9ñáéíóúü_-]{1,%d}$" % MAX_NOMBRE_LISTA)
TIPOS_CONSULTA_ASISTENTE = ("recordatorios", "notas", "listas")
# Respaldos, fase 1 (inventario). Iguales que nucleo/respaldos.py; un test lo comprueba.
EQUIPOS_RESPALDO = ("s23", "tableta", "macbook")
EQUIPOS_COPIA = ("s23", "tableta")
CARPETAS_RESPALDO = ("fotos", "imagenes", "videos", "descargas", "documentos", "whatsapp")
TODOS = frozenset({"aiden", "elton", "dueño"})
ELTON_Y_DUENO = frozenset({"elton", "dueño"})


def _texto(maximo, mensaje_largo, vacio_permitido=False):
    def validar(valor):
        if not isinstance(valor, str):
            raise ErrorSolicitud("El valor debe ser texto.")
        if not vacio_permitido and not valor.strip():
            raise ErrorSolicitud("El texto no puede estar vacío.")
        if len(valor) > maximo:
            raise ErrorSolicitud(mensaje_largo)
        if not sin_control(valor):
            raise ErrorSolicitud("El recuerdo contiene caracteres de control no permitidos")
        return valor
    return validar


def _entero(minimo, maximo):
    def validar(valor):
        if isinstance(valor, bool) or not isinstance(valor, int) or not minimo <= valor <= maximo:
            raise ErrorSolicitud(f"Debe ser un número entero entre {minimo} y {maximo}.")
        return valor
    return validar


def _uno_de(opciones):
    def validar(valor):
        if valor not in opciones:
            raise ErrorSolicitud(f"Valor no permitido; opciones: {', '.join(opciones)}.")
        return valor
    return validar


def _texto_limpio(maximo, que):
    """Texto de una línea, sin caracteres de control; se le quitan los espacios de los extremos."""
    def validar(valor):
        if not isinstance(valor, str):
            raise ErrorSolicitud(f"{que} debe ser texto.")
        valor = valor.strip()
        if not valor:
            raise ErrorSolicitud(f"{que} no puede estar vacío.")
        if len(valor) > maximo:
            raise ErrorSolicitud(f"{que} supera {maximo} caracteres.")
        if not sin_control(valor):
            raise ErrorSolicitud(f"{que} contiene caracteres de control no permitidos.")
        return valor
    return validar


def _nombre_lista(valor):
    if not isinstance(valor, str) or not NOMBRE_LISTA.fullmatch(valor):
        raise ErrorSolicitud("Nombre de lista no válido (minúsculas, números, «-» o «_», sin espacios).")
    return valor


def _elementos(valor):
    if not isinstance(valor, list) or not valor:
        raise ErrorSolicitud("Los elementos deben ser una lista no vacía.")
    if len(valor) > MAX_ELEMENTOS_POR_PETICION:
        raise ErrorSolicitud(f"Como mucho {MAX_ELEMENTOS_POR_PETICION} elementos a la vez.")
    validar = _texto_limpio(MAX_TEXTO_ELEMENTO, "Cada elemento")
    return [validar(elemento) for elemento in valor]


def _momento(valor):
    """Fecha y hora ISO 8601 con zona horaria (la calcula nucleo/fechas.py, nunca el modelo)."""
    if not isinstance(valor, str) or len(valor) > 40:
        raise ErrorSolicitud("La fecha debe ser texto ISO 8601.")
    try:
        momento = datetime.fromisoformat(valor)
    except ValueError:
        raise ErrorSolicitud("La fecha no es ISO 8601 válida.") from None
    if momento.tzinfo is None or not 2000 <= momento.year <= 2100:
        raise ErrorSolicitud("La fecha debe llevar zona horaria y un año razonable.")
    return valor


@dataclass(frozen=True)
class Parametro:
    validar: object
    obligatorio: bool = True
    defecto: object = None
    privado: bool = False  # en el registro solo se guarda su huella (R9)


@dataclass(frozen=True)
class Accion:
    nombre: str
    nivel: int
    descripcion: str
    solicitantes: frozenset = TODOS
    parametros: dict = field(default_factory=dict)
    # Escrituras del asistente: el dueño confirma SIEMPRE, también sus comandos.
    confirmar_siempre: bool = False


def _escritura_asistente(nombre, descripcion, parametros):
    return Accion(nombre, 2, descripcion, ELTON_Y_DUENO, parametros, confirmar_siempre=True)


_ID = Parametro(_entero(1, 10**9))
_LISTA = Parametro(_nombre_lista, privado=True)


ACCIONES = {
    accion.nombre: accion
    for accion in (
        Accion("sistema.memoria_ram", 0, "Consultar la RAM (free -h)"),
        Accion("sistema.cpu", 0, "Consultar el procesador (lscpu)"),
        Accion("sistema.disco", 0, "Consultar el disco (df -h)"),
        Accion("sistema.red", 0, "Consultar interfaces y rutas (ip)"),
        Accion("sistema.equipos", 0, "Consultar el estado de los equipos (memoria, disco, batería, temperatura)"),
        Accion("sistema.servicio_estado", 0, "Consultar si un servicio está activo (systemctl is-active)",
               parametros={"servicio": Parametro(_uno_de(SERVICIOS_CONSULTABLES))}),
        Accion("sistema.diagnostico_general", 0, "Diagnóstico general de solo lectura"),
        Accion("memoria.consultar", 1, "Buscar recuerdos relacionados con un texto", ELTON_Y_DUENO, {
            "texto": Parametro(_texto(MAX_TEXTO_BUSQUEDA, "El texto de búsqueda es demasiado largo."), privado=True),
            "limite": Parametro(_entero(1, 20), obligatorio=False, defecto=5),
        }),
        Accion("memoria.listar", 1, "Listar todos los recuerdos (/memoria)", ELTON_Y_DUENO),
        Accion("memoria.estado", 1, "Cifras de la memoria y sugerencias de limpieza (/memoria estado)",
               ELTON_Y_DUENO),
        Accion("memoria.guardar", 2, "Guardar un recuerdo", ELTON_Y_DUENO, {
            "contenido": Parametro(_texto(
                MAX_CARACTERES_RECUERDO,
                f"El recuerdo supera {MAX_CARACTERES_RECUERDO} caracteres; divídelo en recuerdos más cortos",
            ), privado=True),
            "categoria": Parametro(_texto(
                MAX_CARACTERES_CATEGORIA, f"La categoría supera {MAX_CARACTERES_CATEGORIA} caracteres",
            ), obligatorio=False, defecto="general", privado=True),
        }),
        Accion("memoria.olvidar", 2, "Eliminar un recuerdo", ELTON_Y_DUENO, {
            "id": Parametro(_entero(1, 10**9)),
        }),
        # Asistente personal (docs/ASISTENTE.md). Leer: R1 sin preguntar.
        Accion("asistente.consultar", 1, "Ver recordatorios, notas o listas", ELTON_Y_DUENO, {
            "tipo": Parametro(_uno_de(TIPOS_CONSULTA_ASISTENTE)),
        }),
        _escritura_asistente("asistente.recordatorio_crear", "Crear un recordatorio", {
            "texto": Parametro(_texto_limpio(MAX_TEXTO_RECORDATORIO, "El recordatorio"), privado=True),
            "cuando": Parametro(_momento),
        }),
        _escritura_asistente("asistente.recordatorio_hecho", "Marcar un recordatorio como hecho", {"id": _ID}),
        _escritura_asistente("asistente.recordatorio_borrar", "Borrar un recordatorio", {"id": _ID}),
        _escritura_asistente("asistente.nota_crear", "Guardar una nota", {
            "texto": Parametro(_texto_limpio(MAX_TEXTO_NOTA, "La nota"), privado=True),
        }),
        _escritura_asistente("asistente.nota_borrar", "Borrar una nota", {"id": _ID}),
        _escritura_asistente("asistente.lista_agregar", "Añadir elementos a una lista", {
            "lista": _LISTA,
            "elementos": Parametro(_elementos, privado=True),
        }),
        _escritura_asistente("asistente.lista_tachar", "Quitar un elemento de una lista", {
            "lista": _LISTA, "id": _ID,
        }),
        _escritura_asistente("asistente.lista_borrar", "Borrar una lista entera", {"lista": _LISTA}),
        Accion("mapa.buscar", 0, "Buscar lugares en el mapa local de la CDMX (OpenStreetMap, sin internet)",
               ELTON_Y_DUENO, {"que": Parametro(_texto(100, "Lo que buscas es demasiado largo.")),
                               "cerca_de": Parametro(_texto(100, "El lugar es demasiado largo."))}),
        Accion("web.buscar", 1, "Buscar en internet (DuckDuckGo) lo que el dueño pidió; solo títulos y resúmenes",
               ELTON_Y_DUENO, {"consulta": Parametro(_texto(200, "La búsqueda es demasiado larga."), privado=True)}),
        Accion("respaldo.inventario", 1, "Contar los archivos de una carpeta autorizada (solo lectura)",
               ELTON_Y_DUENO, {"equipo": Parametro(_uno_de(EQUIPOS_RESPALDO)),
                               "carpeta": Parametro(_uno_de(CARPETAS_RESPALDO))}),
        Accion("respaldo.copiar", 2, "Copiar a la MacBook (carpeta cifrada) lo nuevo de una carpeta autorizada; "
               "verifica cada archivo y no toca los originales", ELTON_Y_DUENO,
               {"equipo": Parametro(_uno_de(EQUIPOS_COPIA)),
                "carpeta": Parametro(_uno_de(CARPETAS_RESPALDO))}, confirmar_siempre=True),
    )
}


def validar_parametros(accion, parametros):
    """Devuelve los parámetros normalizados o lanza ErrorSolicitud."""
    sobran = set(parametros) - set(accion.parametros)
    if sobran:
        raise ErrorSolicitud(f"Parámetros no permitidos para {accion.nombre}: {sorted(sobran)}.")
    normalizados = {}
    for nombre, regla in accion.parametros.items():
        if nombre not in parametros:
            if regla.obligatorio:
                raise ErrorSolicitud(f"Falta el parámetro «{nombre}» para {accion.nombre}.")
            normalizados[nombre] = regla.defecto
            continue
        normalizados[nombre] = regla.validar(parametros[nombre])
    return normalizados
