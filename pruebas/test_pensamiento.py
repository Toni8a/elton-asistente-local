"""Tests de la limpieza del «pensamiento» (</think>) que a veces escribe el modelo."""

import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))

import pensamiento  # noqa: E402
from pensamiento import REINICIO, limpiar  # noqa: E402


def _en_vivo(trozos):
    """Eventos del filtro y texto que quedaría en pantalla (REINICIO lo borra)."""
    filtro = pensamiento.FiltroEnVivo()
    eventos = []
    for trozo in trozos:
        eventos.extend(filtro.agregar(trozo))
    eventos.extend(filtro.terminar())
    pantalla = ""
    for evento in eventos:
        pantalla = "" if evento is REINICIO else pantalla + evento
    return eventos, pantalla


class PruebasLimpiar(unittest.TestCase):
    def test_sin_etiquetas_no_cambia_nada(self):
        for texto in ("Hola.", "  con espacios  ", "", "a < b > c", "<thin"):
            with self.subTest(texto=texto):
                self.assertEqual(limpiar(texto), texto)

    def test_fuga_con_las_dos_etiquetas(self):
        self.assertEqual(limpiar("<think>borrador</think>\n\nRespuesta."), "Respuesta.")

    def test_solo_la_etiqueta_de_cierre(self):
        self.assertEqual(limpiar("La capital es Canberra.</think>Canberra es la capital de Australia."),
                         "Canberra es la capital de Australia.")

    def test_nada_tras_el_cierre_deja_el_texto_sin_etiquetas(self):
        self.assertEqual(limpiar("Respuesta buena.</think>"), "Respuesta buena.")
        self.assertEqual(limpiar("<think>Respuesta buena.</think>  \n"), "Respuesta buena.")
        self.assertEqual(limpiar("</think>"), "")

    def test_varias_etiquetas_se_queda_tras_la_ultima(self):
        self.assertEqual(limpiar("a</think>b</think> c "), "c")
        self.assertEqual(limpiar("a</think>b<think>c"), "bc")
        self.assertEqual(limpiar("<think>suelta"), "suelta")


class PruebasFiltroEnVivo(unittest.TestCase):
    CASOS = (
        ["Hola, ", "soy ", "Elton."],
        ["La capital es Canberra.</think>Canberra es la capital de Australia."],
        ["La capital", " es Canberra.</th", "ink>", "Canberra es ", "la capital."],
        ["<", "think>borrador<", "/", "think", ">\n\nBuena."],
        ["Buena.</think>", "  \n"],
        ["a</think>b</think> c "],
        ["a</think>b<thi", "nk>c"],
        ["termina en <"],
        ["termina en </thi"],
        ["x</think> ", "<"],
        ["3 < 4 y 5 > 2"],
    )

    def test_la_pantalla_coincide_con_limpiar(self):
        for trozos in self.CASOS:
            with self.subTest(trozos=trozos):
                eventos, pantalla = _en_vivo(trozos)
                self.assertEqual(pantalla.strip(), limpiar("".join(trozos)).strip())
                for evento in eventos:
                    if evento is not REINICIO:
                        self.assertNotIn("<think>", evento)
                        self.assertNotIn("</think>", evento)

    def test_sin_etiquetas_los_trozos_pasan_tal_cual(self):
        eventos, _ = _en_vivo(["Hola, ", "soy ", "Elton."])
        self.assertEqual(eventos, ["Hola, ", "soy ", "Elton."])

    def test_etiqueta_partida_entre_trozos_nunca_se_ve_y_avisa_reinicio(self):
        eventos, pantalla = _en_vivo(["Borrador.</", "think>", "Buena."])
        self.assertEqual(eventos, ["Borrador.", REINICIO, "Buena."])
        self.assertEqual(pantalla, "Buena.")

    def test_reinicio_solo_si_hay_texto_tras_el_cierre(self):
        eventos, pantalla = _en_vivo(["Buena.</think>", " \n"])
        self.assertNotIn(REINICIO, eventos)
        self.assertEqual(pantalla, "Buena.")

    def test_varios_cierres_varios_reinicios(self):
        eventos, pantalla = _en_vivo(["a</think>b</think>c"])
        self.assertEqual(eventos, ["a", REINICIO, "b", REINICIO, "c"])
        self.assertEqual(pantalla, "c")


if __name__ == "__main__":
    unittest.main()
