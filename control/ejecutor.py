"""Ejecutor de Elton Control: una función fija por acción de la lista blanca.

- Nunca usa la terminal (shell): cada comando es una lista escrita aquí (R4).
- Solo recibe parámetros ya validados por la lista blanca.
- La salida de un comando es un dato: nunca se interpreta como una orden.
- Un fallo nunca se disfraza de dato (hallazgo B): si el comando no se pudo
  ejecutar, una acción simple lanza ErrorConsulta (Control la registra y
  devuelve un Resultado con error); en un informe compuesto, esa parte queda
  marcada con Salida.fallo y se cuenta en el registro.
- Sin sudo (R8).
"""

import subprocess
import sys
import time
from pathlib import Path

TIEMPO_LIMITE = 10
MAX_SALIDA = 64 * 1024
_NUCLEO = Path(__file__).resolve().parents[1] / "nucleo"


class ErrorConsulta(RuntimeError):
    """El comando de consulta no se pudo ejecutar (no existe, tardó demasiado…)."""


class Salida(str):
    """Texto de un comando que recuerda si se cortó por tamaño o si falló."""

    truncada = False
    fallo = None  # motivo, si el comando no se pudo ejecutar


def consultar(comando, estricto=True):
    """Ejecuta un comando fijo de solo lectura y devuelve su salida como texto.

    Si no se puede ejecutar: con estricto lanza ErrorConsulta; si no, devuelve
    una Salida marcada con .fallo (para informes de varias partes).
    """
    try:
        resultado = subprocess.run(
            comando,
            capture_output=True,
            text=True,
            timeout=TIEMPO_LIMITE,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        motivo = f"no se pudo ejecutar «{comando[0]}» ({type(error).__name__})"
        if estricto:
            raise ErrorConsulta(motivo) from error
        salida = Salida(f"No disponible: {motivo}")
        salida.fallo = motivo
        return salida
    salida = resultado.stdout.strip()
    if resultado.returncode != 0:
        # «systemctl is-active» escribe «inactive» o «failed» con código distinto
        # de cero: esa salida es el dato y no debe perderse.
        salida = salida or resultado.stderr.strip() or "No disponible"
    truncada = len(salida) > MAX_SALIDA
    texto = Salida(salida[:MAX_SALIDA] + ("\n[… salida cortada]" if truncada else ""))
    texto.truncada = truncada
    return texto


def _memoria():
    """Importa nucleo/memoria.py con el mismo nombre que usa Elton (un solo módulo)."""
    if str(_NUCLEO) not in sys.path:
        sys.path.insert(0, str(_NUCLEO))
    import memoria  # noqa: PLC0415 - importación diferida: Aiden no la necesita

    return memoria


def _respaldos():
    """Importa nucleo/respaldos.py (inventario de carpetas autorizadas)."""
    _memoria()  # deja nucleo/ en sys.path
    import respaldos  # noqa: PLC0415 - importación diferida: Aiden no la necesita

    return respaldos


def _equipos():
    _memoria()  # deja nucleo/ en sys.path
    import equipos  # noqa: PLC0415

    return equipos.leer()


def _mapa(p):
    _memoria()  # deja nucleo/ en sys.path
    import mapas  # noqa: PLC0415

    try:
        return mapas.buscar(p["que"], p["cerca_de"])
    except mapas.ErrorMapa as error:
        raise ErrorConsulta(str(error)) from error


def _buscar(p):
    _memoria()  # deja nucleo/ en sys.path
    import buscador  # noqa: PLC0415  (nucleo/ ya está en sys.path, como respaldos)
    try:
        return buscador.como_texto(buscador.buscar(p["consulta"]))
    except buscador.ErrorBusqueda as error:
        raise ErrorConsulta(str(error)) from error


def _inventario(p):
    respaldos = _respaldos()
    try:
        return respaldos.inventario(p["equipo"], p["carpeta"])
    except respaldos.ErrorRespaldo as error:
        raise ErrorConsulta(str(error)) from error


def _copiar(p):
    respaldos = _respaldos()
    try:
        return respaldos.copiar(p["equipo"], p["carpeta"])
    except respaldos.ErrorRespaldo as error:
        raise ErrorConsulta(str(error)) from error


def _asistente():
    """Importa nucleo/asistente.py (recordatorios, notas y listas) como lo hace Elton."""
    _memoria()  # deja nucleo/ en sys.path
    import asistente  # noqa: PLC0415 - importación diferida: Aiden no la necesita

    return asistente


def _servicios():
    return {servicio: consultar(["systemctl", "is-active", servicio], estricto=False)
            for servicio in ("ssh", "ollama")}


def _red():
    return {"interfaces": consultar(["ip", "-brief", "address"], estricto=False),
            "rutas": consultar(["ip", "route"], estricto=False)}


def _diagnostico_general():
    return {
        "sistema": consultar(["hostnamectl"], estricto=False),
        "cpu": consultar(["lscpu"], estricto=False),
        "memoria": consultar(["free", "-h"], estricto=False),
        "disco": consultar(["df", "-h"], estricto=False),
        "servicios": _servicios(),
        "red": _red(),
    }


FUNCIONES = {
    "sistema.memoria_ram": lambda p: consultar(["free", "-h"]),
    "sistema.cpu": lambda p: consultar(["lscpu"]),
    "sistema.disco": lambda p: consultar(["df", "-h"]),
    "sistema.red": lambda p: _red(),
    "sistema.servicio_estado": lambda p: consultar(["systemctl", "is-active", p["servicio"]]),
    "sistema.diagnostico_general": lambda p: _diagnostico_general(),
    "sistema.equipos": lambda p: _equipos(),
    "memoria.consultar": lambda p: _memoria().buscar_recuerdos(p["texto"], limite=p["limite"]),
    "memoria.listar": lambda p: _memoria().consultar_recuerdos(),
    "memoria.estado": lambda p: _memoria().estado_memoria(),
    "memoria.guardar": lambda p: _memoria().guardar_recuerdo(p["contenido"], p["categoria"]),
    "memoria.olvidar": lambda p: _memoria().eliminar_recuerdo(p["id"]),
    "asistente.consultar": lambda p: _asistente().consultar(p["tipo"]),
    "asistente.recordatorio_crear": lambda p: _asistente().crear_recordatorio(p["texto"], p["cuando"]),
    "asistente.recordatorio_hecho": lambda p: _asistente().completar_recordatorio(p["id"]),
    "asistente.recordatorio_borrar": lambda p: _asistente().borrar_recordatorio(p["id"]),
    "asistente.nota_crear": lambda p: _asistente().crear_nota(p["texto"]),
    "asistente.nota_borrar": lambda p: _asistente().borrar_nota(p["id"]),
    "asistente.lista_agregar": lambda p: _asistente().agregar_a_lista(p["lista"], p["elementos"]),
    "asistente.lista_tachar": lambda p: _asistente().tachar_de_lista(p["lista"], p["id"]),
    "asistente.lista_borrar": lambda p: _asistente().borrar_lista(p["lista"]),
    "respaldo.inventario": _inventario,
    "web.buscar": _buscar,
    "mapa.buscar": _mapa,
    "respaldo.copiar": _copiar,
}


def _alguna_truncada(valor):
    if isinstance(valor, Salida):
        return valor.truncada
    if isinstance(valor, dict):
        return any(_alguna_truncada(v) for v in valor.values())
    return False


def contar_fallos(valor):
    """Partes de un informe que no se pudieron obtener (Salida.fallo)."""
    if isinstance(valor, Salida):
        return 1 if valor.fallo else 0
    if isinstance(valor, dict):
        return sum(contar_fallos(v) for v in valor.values())
    return 0


def ejecutar(nombre, parametros):
    """Ejecuta la acción. Devuelve (valor, error, truncada, duracion_ms)."""
    inicio = time.perf_counter()
    try:
        valor, error = FUNCIONES[nombre](parametros), None
    except Exception as fallo:  # noqa: BLE001 - quien llama decide cómo mostrarlo
        valor, error = None, fallo
    duracion_ms = round((time.perf_counter() - inicio) * 1000, 1)
    return valor, error, _alguna_truncada(valor), duracion_ms
