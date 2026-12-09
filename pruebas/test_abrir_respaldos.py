"""Abrir la carpeta cifrada de respaldos desde la app. gocryptfs simulado."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_web import BaseServidor, servidor  # noqa: E402
import respaldos  # noqa: E402

SECRETO = "contraseña-de-respaldos-🙂-larga"


class _Hecho:
    def __init__(self, codigo):
        self.returncode, self.stdout, self.stderr = codigo, "", ""


class PruebasAbrirFuncion(unittest.TestCase):
    def test_contrasena_por_stdin_nunca_en_la_orden(self):
        vistos = []
        estado = {"montada": False}

        def correr(args, **kw):
            vistos.append((args, kw))
            estado["montada"] = kw["input"] == SECRETO + "\n"
            return _Hecho(0 if estado["montada"] else respaldos.GOCRYPTFS_CONTRASENA_MALA)
        with patch.object(respaldos, "carpeta_abierta", side_effect=lambda: estado["montada"]), \
                patch.object(respaldos.Path, "is_file", return_value=True), \
                patch.object(respaldos.Path, "mkdir"), \
                patch.object(respaldos.subprocess, "run", side_effect=correr):
            with self.assertRaisesRegex(respaldos.ErrorRespaldo, "incorrecta"):
                respaldos.abrir_carpeta("mala")
            self.assertFalse(respaldos.abrir_carpeta(SECRETO))
            self.assertTrue(respaldos.abrir_carpeta("da igual: ya está abierta"))
        for args, _kw in vistos:
            self.assertNotIn(SECRETO, " ".join(args))
            self.assertEqual(args[:3], ["systemd-run", "--user", "--scope"])
            self.assertIn("gocryptfs", args)

    def test_contrasenas_no_validas(self):
        with patch.object(respaldos, "carpeta_abierta", return_value=False):
            for mala in (None, "", "a\nb", "x" * 2000, 123):
                with self.assertRaises(respaldos.ErrorRespaldo):
                    respaldos.abrir_carpeta(mala)


class PruebasAbrirWeb(BaseServidor):
    def cabeceras(self):
        return {"Origin": f"http://127.0.0.1:{self.puerto}"}

    def test_sin_sesion_no_se_puede(self):
        with patch.object(respaldos, "abrir_carpeta") as abrir:
            respuesta = self.pedir("POST", "/api/respaldos/abrir", {"clave": SECRETO}, cabeceras=self.cabeceras())
            self.assertEqual(respuesta.status, 401)
            self.assertEqual(self.pedir("GET", "/api/respaldos/estado").status, 401)
        abrir.assert_not_called()

    def test_abre_y_no_registra_la_contrasena(self):
        token = self.entrar()
        with patch.object(respaldos, "abrir_carpeta", return_value=False) as abrir, \
                patch.object(respaldos, "carpeta_abierta", return_value=True):
            respuesta = self.pedir("POST", "/api/respaldos/abrir", {"clave": SECRETO}, cookie=token,
                                   cabeceras=self.cabeceras())
            self.assertEqual(respuesta.status, 200, respuesta.cuerpo)
            self.assertEqual(self.json_de(self.pedir("GET", "/api/respaldos/estado", cookie=token)), {"abierta": True})
        abrir.assert_called_once_with(SECRETO)
        for llamada in servidor._log.call_args_list:
            self.assertNotIn(SECRETO, str(llamada))
        self.assertNotIn(SECRETO.encode(), respuesta.cuerpo)

    def test_fallos_cuentan_como_intentos(self):
        token = self.entrar()
        with patch.object(respaldos, "abrir_carpeta",
                          side_effect=respaldos.ErrorRespaldo("Contraseña de los respaldos incorrecta.")):
            estados = [self.pedir("POST", "/api/respaldos/abrir", {"clave": "mala"}, cookie=token,
                                  cabeceras=self.cabeceras()).status for _ in range(servidor.INTENTOS_MAX + 1)]
        self.assertEqual(estados[0], 401)
        self.assertEqual(estados[-1], 429)


if __name__ == "__main__":
    unittest.main()
