"""Pestaña Equipos: datos validados, por Control, con caché y con sesión."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import equipos  # noqa: E402
from test_web import BaseServidor, servidor  # noqa: E402

S = equipos.SEPARADOR
MEM = "MemTotal:  8000000 kB\nMemFree:  100 kB\nMemAvailable:  3000000 kB\n"
DF = "/dev/fuse 100000000 40000000 60000000 40% /storage/emulated"


class PruebasInterpretar(unittest.TestCase):
    def test_salida_normal(self):
        bateria = json.dumps({"percentage": 67, "plugged": "UNPLUGGED", "temperature": 33.8})
        d = equipos.interpretar_telefono(f"{bateria}\n{S}\n{MEM}{S}\n{DF}\n")
        self.assertEqual((d["bateria"], d["cargando"], d["temperatura"]), (67, False, 33.8))
        self.assertEqual(d["disco_usado_pct"], 40)
        self.assertIn("ram_total_gb", d)
        self.assertNotIn("falta", d)

    def test_sin_termux_api(self):
        d = equipos.interpretar_telefono(f"\n{S}\n{MEM}{S}\n{DF}")
        self.assertIn("Termux:API", d["falta"])
        self.assertNotIn("bateria", d)

    def test_datos_absurdos_se_descartan(self):
        bateria = json.dumps({"percentage": 900, "temperature": "caliente", "plugged": "AC"})
        d = equipos.interpretar_telefono(f"{bateria}{S}MemTotal: x kB{S}basura")
        for clave in ("bateria", "temperatura", "ram_total_gb", "disco_libre_gb"):
            self.assertNotIn(clave, d)
        self.assertEqual(equipos.interpretar_telefono("{no es json"), {"falta": "Termux:API (batería y temperatura)"})

    def test_telefono_apagado(self):
        with patch.object(equipos.subprocess, "run", side_effect=equipos.subprocess.TimeoutExpired("ssh", 1)):
            self.assertEqual(equipos._telefono("s23"), {"conectado": False})

    def test_leer_da_los_tres_equipos(self):
        with patch.object(equipos, "_telefono", return_value={"conectado": False}):
            lista = equipos.leer()
        self.assertEqual([e["equipo"] for e in lista], ["macbook", "tableta", "s23"])
        self.assertIn("disco_libre_gb", lista[0])


class PruebasEquiposWeb(BaseServidor):
    def setUp(self):
        super().setUp()
        servidor._EQUIPOS_CACHE.update(hasta=0.0, datos=None)

    def test_requiere_sesion_y_usa_cache(self):
        self.assertEqual(self.pedir("GET", "/api/equipos").status, 401)
        token = self.entrar()
        with patch.object(equipos, "leer", return_value=[{"equipo": "macbook", "nombre": "MacBook"}]) as leer:
            for _ in range(3):
                respuesta = self.pedir("GET", "/api/equipos", cookie=token)
                self.assertEqual(respuesta.status, 200, respuesta.cuerpo)
        self.assertEqual(self.json_de(respuesta)["equipos"][0]["equipo"], "macbook")
        leer.assert_called_once()


if __name__ == "__main__":
    unittest.main()
