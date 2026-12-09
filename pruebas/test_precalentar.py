"""Tests del precalentado: el prefijo debe ser exactamente el inicio de toda conversación de Elton."""

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ / "herramientas"), str(RAIZ / "nucleo"), str(RAIZ)]

import precalentar  # noqa: E402


class PruebasPrecalentar(unittest.TestCase):
    def test_con_qwen_usa_la_instruccion_y_el_contexto_de_elton(self):
        import elton  # noqa: PLC0415
        with patch.object(elton, "MODELO", "qwen35-elton:latest"):
            cuerpo = precalentar.desde_elton()
        self.assertEqual(cuerpo["prompt"], f"<|im_start|>system\n{elton.SYSTEM_ELTON}<|im_end|>\n")
        self.assertEqual(cuerpo["options"]["num_ctx"], elton.NUM_CTX)
        self.assertEqual(cuerpo["model"], "qwen35-elton")
        self.assertTrue(cuerpo["raw"])
        self.assertEqual(cuerpo["keep_alive"], -1)

    def test_con_otro_modelo_no_hace_nada_y_lo_explica(self):
        import elton  # noqa: PLC0415
        with patch.object(elton, "MODELO", "elton-lfm3:latest"):
            self.assertIsNone(precalentar.desde_elton())
            salida = io.StringIO()
            with patch.object(precalentar, "enviar", side_effect=AssertionError("no debe enviar")), \
                 redirect_stdout(salida):
                self.assertEqual(precalentar.main(["--enviar", "tableta"]), 0)
        self.assertIn("solo es para modelos Qwen", salida.getvalue())
        with self.assertRaises(ValueError):
            precalentar.construir("x", 4096, "elton-lfm3")
        self.assertTrue(precalentar.es_qwen("qwen35-elton"))
        self.assertFalse(precalentar.es_qwen("elton-lfm3"))

    def test_alias_no_valido_se_rechaza(self):
        for alias in ("tableta; rm -rf ~", "-oProxyCommand=x", "", "a b"):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                precalentar.enviar({}, alias)


if __name__ == "__main__":
    unittest.main()
