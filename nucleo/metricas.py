"""Métricas de rendimiento de Elton: qué motor respondió, a qué velocidad y cuánto tardó.

Solo números y nombres de motor o modo; nunca el texto de la conversación ni
los recuerdos. Se guardan aparte del registro de Elton Control (que es la
bitácora de decisiones, encadenada) en ~/elton/datos/metricas/metricas-AAAA-MM.jsonl.

Medir nunca puede romper una conversación: guardar() no lanza excepciones.
Solo se escribe si ACTIVAS es True, cosa que hace únicamente el programa
interactivo (elton.main); los tests y los bancos de pruebas no escriben nada.
"""

import json
import os
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

DIRECTORIO = Path.home() / "elton" / "datos" / "metricas"
ACTIVAS = False
ultimo_error = None

# Campos que se guardan y su tipo. Cualquier otro se descarta.
CAMPOS = {
    "motor": str,
    "modo": str,
    "tokens_entrada": int,
    "evaluacion_entrada_s": float,
    "tokens_salida": int,
    "generacion_s": float,
    "tokens_s_por_segundo": float,
    "carga_modelo_s": float,
    "primera_palabra_s": float,
    "api_wall_s": float,
    "recuperacion_memoria_s": float,
    "truncada": bool,
    "relevo": bool,
    "en_vivo": bool,
    "error": str,
}


def _limpiar(datos):
    limpio = {}
    for campo, tipo in CAMPOS.items():
        valor = datos.get(campo)
        if valor is None:
            continue
        if tipo is float and isinstance(valor, int) and not isinstance(valor, bool):
            valor = float(valor)
        if tipo is int and isinstance(valor, bool):
            continue
        if not isinstance(valor, tipo):
            continue
        if tipo is str:
            valor = valor[:40]
        limpio[campo] = valor
    return limpio


def _archivo(momento):
    return DIRECTORIO / f"metricas-{momento:%Y-%m}.jsonl"


def guardar(datos, momento=None):
    """Añade una línea de métricas. Devuelve True si se guardó. Nunca lanza."""
    global ultimo_error
    if not ACTIVAS:
        return False
    try:
        momento = momento or datetime.now(timezone.utc)
        linea = {"fecha": momento.isoformat(timespec="seconds"), **_limpiar(datos)}
        DIRECTORIO.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(DIRECTORIO, 0o700)
        descriptor = os.open(_archivo(momento), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(descriptor, (json.dumps(linea, ensure_ascii=False) + "\n").encode())
        finally:
            os.close(descriptor)
        return True
    except (OSError, ValueError, TypeError) as error:
        ultimo_error = f"{type(error).__name__}: {error}"
        return False


def leer(dias=7, ahora=None):
    """Líneas de los últimos `dias` días (las corruptas se ignoran)."""
    ahora = ahora or datetime.now(timezone.utc)
    desde = ahora - timedelta(days=dias)
    lineas = []
    if not DIRECTORIO.is_dir():
        return lineas
    for archivo in sorted(DIRECTORIO.glob("metricas-*.jsonl")):
        try:
            texto = archivo.read_text(encoding="utf-8")
        except OSError:
            continue
        for linea in texto.splitlines():
            try:
                dato = json.loads(linea)
                if datetime.fromisoformat(dato["fecha"]) >= desde:
                    lineas.append(dato)
            except (ValueError, KeyError, TypeError):
                continue
    return lineas


def _mediana(valores):
    valores = [v for v in valores if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
    return statistics.median(valores) if valores else None


def resumen(dias=7, ahora=None):
    """Texto para /rendimiento: por motor, respuestas, velocidad y esperas típicas."""
    lineas = leer(dias, ahora)
    if not lineas:
        return f"Sin métricas en los últimos {dias} días."
    por_motor = {}
    for dato in lineas:
        por_motor.setdefault(dato.get("motor", "sin motor"), []).append(dato)
    salida = [f"Rendimiento de los últimos {dias} días ({len(lineas)} respuestas):"]
    for motor, datos in sorted(por_motor.items()):
        ok = [d for d in datos if "error" not in d]
        partes = [f"{len(ok)} respuestas"]
        for etiqueta, campo, formato in (("velocidad", "tokens_s_por_segundo", "{:.1f} tok/s"),
                                         ("primera palabra", "primera_palabra_s", "{:.1f} s"),
                                         ("total", "api_wall_s", "{:.1f} s")):
            valor = _mediana(d.get(campo) for d in ok)
            if valor is not None:
                partes.append(f"{etiqueta} {formato.format(valor)}")
        relevos = sum(1 for d in datos if d.get("relevo"))
        errores = len(datos) - len(ok)
        if relevos:
            partes.append(f"{relevos} relevos")
        if errores:
            partes.append(f"{errores} errores")
        salida.append(f"- {motor}: " + ", ".join(partes))
    salida.append("(Valores típicos = mediana.)")
    return "\n".join(salida)
