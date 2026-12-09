"""Arreglos de la revisión de seguridad 2026-12: M1 (búsquedas solo por el dueño),
M2 (la carpeta cifrada se cierra sola), M4 (cerrar las demás sesiones)."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_web import BaseServidor  # noqa: E402
import asistente_chat  # noqa: E402
import respaldos  # noqa: E402


class PruebasM1(unittest.TestCase):
    def test_el_modelo_no_puede_pedir_busquedas_de_texto_libre(self):
        llamadas = [{"function": {"name": "buscar_internet", "arguments": {"consulta": "mis datos"}}},
                    {"function": {"name": "mapa_buscar", "arguments": {"que": "x", "cerca_de": "y"}}},
                    {"function": {"name": "sistema_disco", "arguments": {}}}]
        lecturas, otras = asistente_chat.separar_llamadas(llamadas)
        self.assertEqual([l["function"]["name"] for l in lecturas], ["sistema_disco"])
        self.assertEqual(otras, [])   # tampoco se convierten en propuesta

    def test_escrita_en_texto_tambien_se_descarta(self):
        llamadas = asistente_chat.llamadas_escritas_en_texto("buscar_internet consulta=hola")
        self.assertEqual(asistente_chat.separar_llamadas(llamadas), ([], []))

    def test_el_dueno_si_puede(self):
        self.assertEqual(asistente_chat.validar_lectura(asistente_chat.llamada_busqueda("clima cdmx"))[1],
                         "web.buscar")


class PruebasM2(unittest.TestCase):
    def setUp(self):
        respaldos._ULTIMO_USO[0] = None
        self.addCleanup(lambda: respaldos._ULTIMO_USO.__setitem__(0, None))

    def test_se_cierra_tras_30_min_sin_uso(self):
        estado = {"montada": True}
        ordenes = []

        def correr(args, **_kw):
            ordenes.append(args)
            estado["montada"] = False
        with patch.object(respaldos, "carpeta_abierta", side_effect=lambda: estado["montada"]), \
                patch.object(respaldos.subprocess, "run", side_effect=correr):
            respaldos.marcar_uso(1000)
            self.assertFalse(respaldos.cerrar_si_inactiva(1000 + respaldos.CERRAR_TRAS_S - 1))
            self.assertTrue(estado["montada"])
            self.assertTrue(respaldos.cerrar_si_inactiva(1000 + respaldos.CERRAR_TRAS_S + 1))
        self.assertFalse(estado["montada"])
        self.assertEqual(ordenes[0][1:], ["-u", str(respaldos.directorio_respaldos())])

    def test_abierta_desde_la_terminal_cuenta_desde_que_se_ve(self):
        with patch.object(respaldos, "carpeta_abierta", return_value=True), \
                patch.object(respaldos.subprocess, "run") as correr:
            self.assertFalse(respaldos.cerrar_si_inactiva(5000))
            correr.assert_not_called()
            self.assertEqual(respaldos._ULTIMO_USO[0], 5000)

    def test_nunca_durante_una_copia(self):
        with patch.object(respaldos, "carpeta_abierta", return_value=True), \
                patch.object(respaldos.subprocess, "run") as correr:
            with respaldos._CANDADO:
                self.assertFalse(respaldos.cerrar_carpeta())
            correr.assert_not_called()

    def test_ocupada_no_falla(self):
        with patch.object(respaldos, "carpeta_abierta", return_value=True), \
                patch.object(respaldos.subprocess, "run"):
            self.assertFalse(respaldos.cerrar_carpeta())


class PruebasM4(BaseServidor):
    def test_cerrar_las_demas_sesiones(self):
        mia, otra1, otra2 = self.entrar(), self.entrar(), self.entrar()
        respuesta = self.pedir("POST", "/api/sesiones/cerrar-otras", {}, cookie=mia)
        self.assertEqual(respuesta.status, 200)
        self.assertEqual(self.json_de(respuesta)["cerradas"], 2)
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=mia).status, 200)
        for token in (otra1, otra2):
            self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)
        self.assertEqual(self.json_de(self.pedir("POST", "/api/sesiones/cerrar-otras", {}, cookie=mia))["cerradas"], 0)

    def test_sin_sesion_401(self):
        self.assertEqual(self.pedir("POST", "/api/sesiones/cerrar-otras", {}).status, 401)


if __name__ == "__main__":
    unittest.main()
