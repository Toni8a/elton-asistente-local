"""Agente de estado para la tableta o el S23 (se ejecuta en Termux).

Solo informa de batería, carga y temperatura para que Elton decida si usar
el dispositivo como motor. No ejecuta nada, no recibe órdenes y solo
responde a GET /estado. Necesita la app Termux:API y `pkg install termux-api`.

Uso (en Termux), escuchando SOLO en la dirección de WireGuard del dispositivo:
    python agente_estado.py 192.0.2.3
"""

import ipaddress
import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PUERTO = 8765


def interpretar_bateria(salida):
    """Convierte la salida de termux-battery-status en el formato que espera Elton."""
    datos = json.loads(salida)
    return {
        "bateria": int(datos["percentage"]),
        "cargando": datos.get("plugged", "UNPLUGGED") != "UNPLUGGED",
        "temperatura": round(float(datos["temperature"]), 1),
    }


def leer_estado():
    resultado = subprocess.run(["termux-battery-status"], capture_output=True, text=True, timeout=10, check=True)
    return interpretar_bateria(resultado.stdout)


class Manejador(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - nombre exigido por http.server
        if self.path != "/estado":
            self.send_error(404)
            return
        try:
            cuerpo = json.dumps(leer_estado()).encode()
            self.send_response(200)
        except Exception:  # noqa: BLE001 - nunca filtrar detalles del error
            cuerpo = b'{"error": "estado no disponible"}'
            self.send_response(503)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *args):
        pass  # sin registros: no hace falta guardar nada


def main():
    if len(sys.argv) != 2:
        sys.exit("Uso: python agente_estado.py <IP de WireGuard de este dispositivo>")
    ip = ipaddress.ip_address(sys.argv[1])
    if not ip.is_private or ip.is_unspecified:
        sys.exit("Usa la IP privada de WireGuard (nunca 0.0.0.0).")
    print(f"Agente de estado escuchando en {ip}:{PUERTO} (solo GET /estado). Ctrl+C para parar.")
    ThreadingHTTPServer((str(ip), PUERTO), Manejador).serve_forever()


if __name__ == "__main__":
    main()
