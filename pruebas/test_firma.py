"""«[Tu nombre]» solo en textos que el dueño enviará."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "nucleo"))
import elton  # noqa: E402


class PruebasFirma(unittest.TestCase):
    def test_respuesta_normal_pierde_la_firma(self):
        texto = "Mateo. Y prefieres que te diga Teo. [Tu nombre]"
        self.assertEqual(elton.quitar_firma_sobrante(texto, "¿Cómo me llamo?"),
                         "Mateo. Y prefieres que te diga Teo.")

    def test_firma_en_linea_aparte_y_con_guion(self):
        self.assertEqual(elton.quitar_firma_sobrante("Hola.\n\n— [Tu Nombre]\n", "hola"), "Hola.")

    def test_redaccion_conserva_la_firma(self):
        texto = "Hola, Juan: nos vemos mañana.\n\n[Tu nombre]"
        for pedido in ("Redacta un mensaje para Juan", "escríbele un correo a mi jefe",
                       "contesta este WhatsApp"):
            self.assertEqual(elton.quitar_firma_sobrante(texto, pedido), texto)

    def test_no_toca_la_firma_en_medio(self):
        texto = "Pon [Tu nombre] al final del correo y listo."
        self.assertEqual(elton.quitar_firma_sobrante(texto, "¿qué hago?"), texto)

    def test_nunca_deja_vacio(self):
        self.assertEqual(elton.quitar_firma_sobrante("[Tu nombre]", "hola"), "[Tu nombre]")

    def test_firma_solo_en_el_turno_que_pide_redactar(self):
        # En la instrucción de sistema el modelo la mezclaba con respuestas normales.
        self.assertNotIn("[Tu nombre]", elton.SYSTEM_ELTON)
        sesion = elton.Sesion()
        sesion.modo_en_historial = "rapido"
        self.assertEqual(elton._contenido_turno(sesion, "¿Cuánto gasté?", "rapido", ""), "¿Cuánto gasté?")
        pedido = elton._contenido_turno(sesion, "Redacta un correo para Juan", "rapido", "")
        self.assertIn(elton.INSTRUCCION_FIRMA, pedido)
        self.assertTrue(pedido.endswith("Mensaje del usuario:\nRedacta un correo para Juan"))


if __name__ == "__main__":
    unittest.main()
