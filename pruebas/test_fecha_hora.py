"""Fecha y hora: Elton usa su reloj, nunca la inventa el modelo."""

import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))

import elton  # noqa: E402
import fechas  # noqa: E402
from sesion import Sesion  # noqa: E402

MOMENTO = datetime(2026, 12, 9, 15, 7, tzinfo=fechas.ZONA)


class PruebasFechaHora(unittest.TestCase):
    def test_texto_legible(self):
        self.assertEqual(fechas.ahora_legible(MOMENTO), "miércoles 9 de diciembre de 2026, 3:07 p. m.")
        self.assertEqual(fechas.ahora_legible(MOMENTO.replace(hour=0)), "miércoles 9 de diciembre de 2026, 12:07 a. m.")

    def test_preguntas_directas(self):
        for frase in ("¿Qué hora es?", "que dia es hoy", "Oye Elton, ¿qué fecha es hoy?", "¿A cuánto estamos?",
                      "¿me dices la hora?", "¿Qué horas son?", "¿en qué año estamos?"):
            with self.subTest(frase=frase):
                self.assertEqual(elton.respuesta_fecha_directa(frase, MOMENTO),
                                 "Hoy es miércoles 9 de diciembre de 2026 y son las 3:07 p. m. "
                                 "(hora del centro de México).")
        for frase in ("¿Qué hora es en Japón?", "¿Cuántos días faltan para Navidad?", "hola", ""):
            with self.subTest(frase=frase):
                self.assertIsNone(elton.respuesta_fecha_directa(frase, MOMENTO))

    def test_respuesta_directa_sin_modelo_y_en_el_historial(self):
        sesion = Sesion()
        trozos = []
        with patch.object(elton.motores, "chat", side_effect=AssertionError("no debe usar el modelo")), \
                patch.object(elton.motores, "chat_en_vivo", side_effect=AssertionError("no debe usar el modelo")):
            texto = elton.conversar("¿Qué hora es?", sesion, al_fragmento=trozos.append)
        self.assertTrue(texto.startswith("Hoy es "))
        self.assertEqual(trozos, [texto])
        self.assertEqual([m["role"] for m in sesion.historial], ["user", "assistant"])

    def test_preguntas_con_tiempo_llevan_la_fecha_al_modelo(self):
        sesion = Sesion()
        with patch.object(fechas, "ahora_legible", return_value="FECHA-REAL"):
            con = elton._contenido_turno(sesion, "¿Cuántos días faltan para Navidad?", "rapido", "")
            sesion.modo_en_historial = "rapido"
            sin = elton._contenido_turno(sesion, "Explícame qué es la fotosíntesis", "rapido", "")
        self.assertIn("FECHA-REAL", con)
        self.assertNotIn("FECHA-REAL", sin)


if __name__ == "__main__":
    unittest.main()
