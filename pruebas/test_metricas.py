"""Tests de métricas: qué se guarda, qué nunca, permisos, resumen y que no rompan nada."""

import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import metricas  # noqa: E402

AHORA = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


class BaseMetricas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directorio = Path(self.tmp.name) / "metricas"
        self.parches = [patch.object(metricas, "DIRECTORIO", self.directorio),
                        patch.object(metricas, "ACTIVAS", True)]
        for parche in self.parches:
            parche.start()

    def tearDown(self):
        for parche in self.parches:
            parche.stop()
        self.tmp.cleanup()

    def lineas(self):
        archivo = self.directorio / "metricas-2026-12.jsonl"
        return [json.loads(l) for l in archivo.read_text().splitlines()]


class PruebasGuardar(BaseMetricas):
    def test_guarda_solo_campos_permitidos_nunca_texto(self):
        metricas.guardar({"motor": "tableta", "tokens_s_por_segundo": 8.7, "tokens_salida": 120,
                          "mensaje": "texto privado", "respuesta": "otro texto", "contexto": "recuerdos"}, AHORA)
        (linea,) = self.lineas()
        self.assertEqual(set(linea), {"fecha", "motor", "tokens_s_por_segundo", "tokens_salida"})
        self.assertNotIn("privado", json.dumps(linea))

    def test_tipos_incorrectos_se_descartan_y_texto_largo_se_corta(self):
        metricas.guardar({"motor": "x" * 500, "tokens_salida": True, "truncada": "si",
                          "carga_modelo_s": 2}, AHORA)
        (linea,) = self.lineas()
        self.assertEqual(len(linea["motor"]), 40)
        self.assertNotIn("tokens_salida", linea)
        self.assertNotIn("truncada", linea)
        self.assertEqual(linea["carga_modelo_s"], 2.0)

    def test_permisos_privados(self):
        metricas.guardar({"motor": "macbook"}, AHORA)
        archivo = self.directorio / "metricas-2026-12.jsonl"
        self.assertEqual(stat.S_IMODE(os.stat(self.directorio).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(archivo).st_mode), 0o600)

    def test_inactivas_no_escriben(self):
        with patch.object(metricas, "ACTIVAS", False):
            self.assertFalse(metricas.guardar({"motor": "macbook"}, AHORA))
        self.assertFalse(self.directorio.exists())

    def test_un_fallo_al_escribir_no_lanza(self):
        with patch.object(metricas.os, "open", side_effect=PermissionError("sin permiso")):
            self.assertFalse(metricas.guardar({"motor": "macbook"}, AHORA))
        self.assertIn("PermissionError", metricas.ultimo_error)

    def test_no_sigue_enlaces_simbolicos(self):
        self.directorio.mkdir(mode=0o700)
        destino = Path(self.tmp.name) / "otro.txt"
        destino.write_text("")
        (self.directorio / "metricas-2026-12.jsonl").symlink_to(destino)
        self.assertFalse(metricas.guardar({"motor": "macbook"}, AHORA))
        self.assertEqual(destino.read_text(), "")


class PruebasResumen(BaseMetricas):
    def test_resumen_por_motor_con_medianas_relevos_y_errores(self):
        for velocidad in (8.0, 9.0, 10.0):
            metricas.guardar({"motor": "tableta", "tokens_s_por_segundo": velocidad,
                              "primera_palabra_s": 1.0, "api_wall_s": 12.0}, AHORA)
        metricas.guardar({"motor": "macbook", "tokens_s_por_segundo": 7.0, "relevo": True}, AHORA)
        metricas.guardar({"modo": "rapido", "error": "ConnectionError"}, AHORA)
        texto = metricas.resumen(7, AHORA)
        self.assertIn("5 respuestas", texto)
        self.assertIn("tableta: 3 respuestas, velocidad 9.0 tok/s, primera palabra 1.0 s, total 12.0 s", texto)
        self.assertIn("macbook: 1 respuestas, velocidad 7.0 tok/s, 1 relevos", texto)
        self.assertIn("sin motor: 0 respuestas, 1 errores", texto)

    def test_ignora_lineas_corruptas_y_antiguas(self):
        metricas.guardar({"motor": "tableta", "tokens_s_por_segundo": 8.0}, AHORA - timedelta(days=30))
        metricas.guardar({"motor": "tableta", "tokens_s_por_segundo": 9.0}, AHORA)
        with open(self.directorio / "metricas-2026-12.jsonl", "a") as archivo:
            archivo.write("esto no es json\n")
        self.assertEqual(len(metricas.leer(7, AHORA)), 1)

    def test_sin_datos(self):
        self.assertIn("Sin métricas", metricas.resumen(7, AHORA))


class PruebasEnElton(BaseMetricas):
    def setUp(self):
        import elton  # noqa: PLC0415
        self.elton = elton
        super().setUp()
        self.parches_elton = [
            patch.object(elton, "obtener_contexto_memoria", return_value=None),
            patch.object(elton.control.registro, "DIRECTORIO_REGISTRO", Path(self.tmp.name) / "reg"),
        ]
        for parche in self.parches_elton:
            parche.start()
        elton.motores.cargar_config(Path(self.tmp.name) / "no-existe.json")
        self.sesion = elton.Sesion()

    def tearDown(self):
        for parche in self.parches_elton:
            parche.stop()
        super().tearDown()

    def _post(self, contenido="Hola."):
        class Respuesta:
            def raise_for_status(self):
                pass

            def json(self):
                return {"message": {"content": contenido}, "done_reason": "stop",
                        "eval_count": 10, "eval_duration": 1_000_000_000}
        return Respuesta()

    def test_conversar_guarda_una_linea_sin_texto(self):
        with patch.object(self.elton.requests, "post", return_value=self._post("Respuesta secreta.")):
            self.elton.conversar("Mi pregunta privada", self.sesion)
        archivo = next(self.directorio.glob("*.jsonl"))
        (linea,) = [json.loads(l) for l in archivo.read_text().splitlines()]
        self.assertEqual(linea["motor"], "macbook")
        self.assertEqual(linea["tokens_s_por_segundo"], 10.0)
        self.assertFalse(linea["en_vivo"])
        self.assertNotIn("secreta", archivo.read_text())
        self.assertNotIn("privada", archivo.read_text())

    def test_error_guarda_solo_el_tipo(self):
        with patch.object(self.elton.requests, "post", side_effect=self.elton.requests.ConnectionError("detalle http://x")):
            with self.assertRaises(self.elton.ErrorConversacion):
                self.elton.conversar("Hola", self.sesion)
        archivo = next(self.directorio.glob("*.jsonl"))
        (linea,) = [json.loads(l) for l in archivo.read_text().splitlines()]
        self.assertEqual(linea["error"], "ConnectionError")
        self.assertNotIn("detalle", archivo.read_text())

    def test_comando_rendimiento(self):
        self.assertIn("Sin métricas", self.elton.procesar_comando("/rendimiento", self.sesion))
        self.assertIn("30 días", self.elton.procesar_comando("/rendimiento 30", self.sesion))


if __name__ == "__main__":
    unittest.main()
