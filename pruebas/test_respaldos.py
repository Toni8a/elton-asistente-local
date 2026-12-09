"""Respaldos, fase 1: inventario de solo lectura. Sin red ni teléfonos reales."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import asistente_chat  # noqa: E402
import respaldos  # noqa: E402
from control import lista_blanca  # noqa: E402


class _Hecho:
    def __init__(self, salida, codigo=0):
        self.stdout, self.returncode = salida, codigo


class PruebasInventario(unittest.TestCase):
    def test_listas_iguales_en_control_y_nucleo(self):
        self.assertEqual(lista_blanca.EQUIPOS_RESPALDO, respaldos.EQUIPOS)
        self.assertEqual(set(lista_blanca.CARPETAS_RESPALDO), set(respaldos.CARPETAS))
        nombre, accion, parametros = asistente_chat.validar_lectura({"function": {
            "name": "respaldo_inventario", "arguments": {"equipo": "s23", "carpeta": "fotos", "x": 1}}})
        self.assertEqual((accion, parametros), ("respaldo.inventario", {"equipo": "s23", "carpeta": "fotos"}))

    def test_rutas_inventadas_se_rechazan(self):
        for argumentos in ({"equipo": "s23", "carpeta": "/etc"}, {"equipo": "s23", "carpeta": "../.ssh"},
                           {"equipo": "router", "carpeta": "fotos"}, {"equipo": "s23"}):
            with self.assertRaises(ValueError):
                asistente_chat.validar_lectura({"function": {"name": "respaldo_inventario", "arguments": argumentos}})
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.inventario("s23", "/etc")

    def test_orden_remota_fija_y_de_solo_lectura(self):
        visto = []

        def correr(args, **kw):
            visto.append(args)
            return _Hecho("3500000\t1796782924.6\tCamera/a.jpg\n200000\t1796784372.8\tScreenshots/b.jpg\nbasura\n")
        with patch.object(respaldos.subprocess, "run", side_effect=correr), \
                patch.object(respaldos, "carpeta_abierta", return_value=False):
            texto = respaldos.inventario("s23", "fotos")
        orden = visto[0][-1]
        self.assertEqual(visto[0][:6], ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "s23"])
        self.assertIn("find /storage/emulated/0/DCIM -type f", orden)
        for prohibido in ("rm ", "mv ", "cp ", ">"):
            self.assertNotIn(prohibido, orden.replace("2>/dev/null", ""))
        self.assertTrue(texto.startswith("S23 · fotos: 2 archivos, 3,5 MB;"), texto)
        self.assertIn("Subcarpetas: Camera 1, Screenshots 1.", texto)
        self.assertIn("carpeta cifrada de respaldos está cerrada", texto)

    def test_sin_permiso_y_apagado(self):
        with patch.object(respaldos.subprocess, "run", return_value=_Hecho("SIN_ACCESO\n")):
            with self.assertRaisesRegex(respaldos.ErrorRespaldo, "termux-setup-storage"):
                respaldos.inventario("tableta", "fotos")
        with patch.object(respaldos.subprocess, "run", return_value=_Hecho("", 255)):
            with self.assertRaisesRegex(respaldos.ErrorRespaldo, "no responde"):
                respaldos.inventario("s23", "fotos")
        with patch.object(respaldos.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 1)):
            with self.assertRaises(respaldos.ErrorRespaldo):
                respaldos.inventario("s23", "fotos")

    def test_macbook_sin_ocultos_ni_enlaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "Descargas"
            (raiz / "sub").mkdir(parents=True)
            (raiz / "a.pdf").write_bytes(b"x" * 2048)
            (raiz / "sub" / "b.jpg").write_bytes(b"y" * 10)
            (raiz / ".oculto").write_text("no")
            (raiz / "enlace").symlink_to("/etc/hostname")
            with patch.object(respaldos.Path, "home", return_value=Path(tmp)):
                texto = respaldos.inventario("macbook", "descargas")
                with self.assertRaises(respaldos.ErrorRespaldo):
                    respaldos.inventario("macbook", "fotos")
        self.assertTrue(texto.startswith("MacBook · descargas: 2 archivos, 2,0 KB;"), texto)

    def test_resumen_exacto_es_la_primera_linea(self):
        self.assertEqual(asistente_chat.resumen_exacto("respaldo.inventario", "S23 · fotos: 2 archivos.\nTipos: jpg 2."),
                         "S23 · fotos: 2 archivos.")
        self.assertTrue(asistente_chat.es_intencion_sistema("¿Cuántas fotos tiene el S23?"))


if __name__ == "__main__":
    unittest.main()


class PruebasEscritas(unittest.TestCase):
    def test_consulta_escrita_con_argumentos(self):
        texto = "```\n# respaldo_inventario equipo=s23 carpeta=fotos\nS23 · fotos: 12 archivos (inventado)\n```"
        llamadas = asistente_chat.llamadas_escritas_en_texto(texto)
        self.assertEqual(llamadas, [{"function": {"name": "respaldo_inventario",
                                                  "arguments": {"equipo": "s23", "carpeta": "fotos"}}}])
        self.assertEqual(asistente_chat.validar_lectura(llamadas[0])[2], {"equipo": "s23", "carpeta": "fotos"})

    def test_argumento_malicioso_escrito_se_rechaza(self):
        llamadas = asistente_chat.llamadas_escritas_en_texto("respaldo_inventario equipo: s23, carpeta: etc")
        with self.assertRaises(ValueError):
            asistente_chat.validar_lectura(llamadas[0])


class PruebasAvisoCopia(unittest.TestCase):
    def test_pide_copiar(self):
        self.assertTrue(asistente_chat.pide_copiar("Respalda las fotos del S23"))
        self.assertTrue(asistente_chat.pide_copiar("haz una copia de seguridad"))
        self.assertFalse(asistente_chat.pide_copiar("¿Cuántas fotos tiene el S23?"))
