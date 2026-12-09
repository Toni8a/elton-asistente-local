"""Estado de los equipos para la pestaña Equipos (solo lectura; pasa por Elton
Control como «sistema.equipos»).

- MacBook: memoria, disco, temperatura del procesador y batería, leídos de /proc y /sys.
- Teléfonos: una sola orden fija por SSH (sin datos del dueño): batería y
  temperatura con Termux:API, memoria (/proc/meminfo) y almacenamiento (df).
- Lo que manda un teléfono es un DATO NO CONFIABLE: se valida cada número y se
  descarta lo que no cuadra. Si falta Termux:API, se dice.
- Los dos teléfonos se consultan a la vez, con tiempo límite corto.
"""

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

HOSTS = {"tableta": "tableta", "s23": "s23"}
NOMBRES = {"macbook": "MacBook", "tableta": "Tableta", "s23": "Galaxy S23"}
TIEMPO_S = 14
SEPARADOR = "@@ELTON@@"
ORDEN_TELEFONO = (f"timeout 6 termux-battery-status 2>/dev/null; echo {SEPARADOR}; "
                  f"head -3 /proc/meminfo; echo {SEPARADOR}; df -k /storage/emulated/0 2>/dev/null | tail -1")
GB = 1024 ** 3


def _numero(valor, minimo, maximo):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return valor if minimo <= valor <= maximo else None


def _meminfo(texto):
    datos = {}
    for linea in texto.splitlines():
        nombre, _, resto = linea.partition(":")
        partes = resto.split()
        if partes and partes[0].isdigit():
            datos[nombre.strip()] = int(partes[0]) * 1024
    total, libre = datos.get("MemTotal"), datos.get("MemAvailable")
    if not total or libre is None or not 0 <= libre <= total or total > 64 * GB:
        return None
    return {"ram_total_gb": round(total / GB, 1), "ram_usada_gb": round((total - libre) / GB, 1)}


def _df(linea):
    partes = linea.split()
    if len(partes) < 4 or not all(p.isdigit() for p in partes[1:4]):
        return None
    total, usado, libre = (int(p) * 1024 for p in partes[1:4])
    if not total or usado > total:
        return None
    return {"disco_total_gb": round(total / GB), "disco_libre_gb": round(libre / GB, 1),
            "disco_usado_pct": round(usado * 100 / total)}


def interpretar_telefono(salida):
    """Convierte la salida de ORDEN_TELEFONO en datos validados."""
    trozos = salida.split(SEPARADOR)
    datos = {}
    try:
        bateria = json.loads(trozos[0]) if trozos[0].strip() else None
    except ValueError:
        bateria = None
    if isinstance(bateria, dict):
        nivel = _numero(bateria.get("percentage"), 0, 100)
        temperatura = _numero(bateria.get("temperature"), -20, 90)
        if nivel is not None:
            datos["bateria"] = int(nivel)
            datos["cargando"] = bateria.get("plugged") not in (None, "UNPLUGGED")
        if temperatura is not None:
            datos["temperatura"] = round(float(temperatura), 1)
    else:
        datos["falta"] = "Termux:API (batería y temperatura)"
    if len(trozos) > 1 and (memoria := _meminfo(trozos[1])):
        datos.update(memoria)
    if len(trozos) > 2 and (disco := _df(trozos[2].strip())):
        datos.update(disco)
    return datos


def _telefono(equipo):
    try:
        resultado = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", HOSTS[equipo],
                                    ORDEN_TELEFONO], capture_output=True, text=True, timeout=TIEMPO_S)
    except (OSError, subprocess.SubprocessError):
        return {"conectado": False}
    if resultado.returncode not in (0, 1) and not resultado.stdout:
        return {"conectado": False}
    return {"conectado": True, **interpretar_telefono(resultado.stdout[:20000])}


def _leer(ruta):
    try:
        return Path(ruta).read_text().strip()
    except OSError:
        return None


def _macbook(raiz="/"):
    datos = {"conectado": True}
    memoria = _meminfo(_leer("/proc/meminfo") or "")
    if memoria:
        datos.update(memoria)
    uso = shutil.disk_usage(raiz)
    datos.update({"disco_total_gb": round(uso.total / GB), "disco_libre_gb": round(uso.free / GB, 1),
                  "disco_usado_pct": round(uso.used * 100 / uso.total)})
    temperaturas = []
    for hwmon in Path("/sys/class/hwmon").glob("hwmon*"):
        if _leer(hwmon / "name") == "coretemp":
            for archivo in hwmon.glob("temp*_input"):
                valor = _leer(archivo)
                if valor and valor.isdigit():
                    temperaturas.append(int(valor) / 1000)
    if temperaturas:
        datos["temperatura"] = round(max(temperaturas), 1)
    nivel = _leer("/sys/class/power_supply/BAT0/capacity")
    if nivel and nivel.isdigit():
        datos["bateria"] = int(nivel)
        datos["cargando"] = _leer("/sys/class/power_supply/BAT0/status") in ("Charging", "Full")
    return datos


def leer():
    """Lista con el estado de los tres equipos (nunca lanza por un teléfono apagado)."""
    resultados = {}

    def consultar(equipo):
        resultados[equipo] = _telefono(equipo)
    hilos = [threading.Thread(target=consultar, args=(e,), daemon=True) for e in HOSTS]
    for hilo in hilos:
        hilo.start()
    macbook = _macbook()
    for hilo in hilos:
        hilo.join(TIEMPO_S + 2)
    return [{"equipo": "macbook", "nombre": NOMBRES["macbook"], **macbook}] + [
        {"equipo": e, "nombre": NOMBRES[e], **resultados.get(e, {"conectado": False})} for e in HOSTS]
