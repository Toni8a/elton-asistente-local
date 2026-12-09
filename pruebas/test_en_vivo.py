"""Tests de la respuesta en vivo (stream): trozos, relevo a la MacBook y Elton. Sin red real."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import motores  # noqa: E402
from sesion import Sesion  # noqa: E402
import requests  # noqa: E402

TABLETA = {"nombre": "tablet", "url": "http://192.0.2.3:11434", "modelo": "elton-lfm3:latest", "prioridad": 10}
CONFIG = {"redes_permitidas": ["192.0.2.0/24"], "motores": [TABLETA]}
FINAL = {"done": True, "done_reason": "stop", "eval_count": 3, "eval_duration": 3_000_000_000,
         "prompt_eval_count": 7, "prompt_eval_duration": 100_000_000, "total_duration": 3_200_000_000}


def _trozos(*textos, final=None):
    lineas = [{"message": {"role": "assistant", "content": t}, "done": False} for t in textos]
    lineas.append({"message": {"role": "assistant", "content": ""}, **(final or FINAL)})
    return lineas


class Flujo:
    """Respuesta HTTP en vivo falsa: entrega líneas y puede cortarse a mitad."""

    def __init__(self, lineas, cortar_tras=None, estado=200):
        self.lineas, self.cortar_tras, self.estado = lineas, cortar_tras, estado

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.estado >= 400:
            raise requests.HTTPError(f"HTTP {self.estado}")

    def iter_lines(self):
        for i, linea in enumerate(self.lineas):
            if self.cortar_tras is not None and i >= self.cortar_tras:
                raise requests.ConnectionError("se cayó la tableta")
            yield json.dumps(linea).encode()


class Red:
    """Qué responde cada equipo. tableta/macbook: función que devuelve un Flujo."""

    def __init__(self, tableta, macbook=None, tableta_encendida=True):
        self.tableta, self.macbook, self.encendida = tableta, macbook, tableta_encendida
        self.posts = []

    def get(self, url, timeout=None):
        if url.startswith("http://192.0.2.3") and not self.encendida:
            raise requests.ConnectionError("apagada")
        respuesta = Flujo([])
        respuesta.json = lambda: {"models": [{"name": "elton-lfm3:latest"}]}
        return respuesta

    def post(self, url, json=None, timeout=None, stream=False):
        self.posts.append((url, json, stream))
        return (self.tableta if url.startswith("http://192.0.2.3") else self.macbook)()


class BaseEnVivo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        motores.establecer_local("http://127.0.0.1:11434", "elton-lfm3:latest", 180)
        config = Path(self.tmp.name) / "motores.json"
        config.write_text(json.dumps(CONFIG))
        motores.cargar_config(config)
        self.sesion = Sesion()

    def tearDown(self):
        motores.cargar_config(Path(self.tmp.name) / "no-existe.json")
        self.tmp.cleanup()

    def con_red(self, red):
        return patch.multiple(motores.requests, get=red.get, post=red.post)


class PruebasMotoresEnVivo(BaseEnVivo):
    def test_entrega_los_trozos_en_orden_y_el_texto_completo(self):
        red = Red(lambda: Flujo(_trozos("Ho", "la", ".")))
        recibidos = []
        with self.con_red(red):
            final, motor = motores.chat_en_vivo({"messages": []}, self.sesion, recibidos.append)
        self.assertEqual(recibidos, ["Ho", "la", "."])
        self.assertEqual(final["message"]["content"], "Hola.")
        self.assertEqual(final["eval_count"], 3)
        self.assertEqual(motor.nombre, "tablet")
        self.assertTrue(red.posts[0][1]["stream"])
        self.assertTrue(red.posts[0][2])

    def test_si_la_tableta_falla_antes_de_escribir_no_se_nota(self):
        red = Red(lambda: Flujo(_trozos("x"), estado=500), lambda: Flujo(_trozos("Desde la Mac.")))
        recibidos, relevos = [], []
        with self.con_red(red):
            final, motor = motores.chat_en_vivo({"messages": []}, self.sesion, recibidos.append, lambda: relevos.append(1))
        self.assertEqual(motor.nombre, "macbook")
        self.assertEqual(recibidos, ["Desde la Mac."])
        self.assertEqual(relevos, [])

    def test_si_la_tableta_cae_a_mitad_avisa_y_repite_entera_en_la_macbook(self):
        red = Red(lambda: Flujo(_trozos("Primera ", "parte"), cortar_tras=1),
                  lambda: Flujo(_trozos("Respuesta ", "completa.")))
        recibidos = []
        with self.con_red(red):
            final, motor = motores.chat_en_vivo({"messages": []}, self.sesion, recibidos.append,
                                                lambda: recibidos.append("[RELEVO]"))
        self.assertEqual(recibidos, ["Primera ", "[RELEVO]", "Respuesta ", "completa."])
        self.assertEqual(final["message"]["content"], "Respuesta completa.")
        self.assertEqual(motor.nombre, "macbook")
        self.assertFalse(dict((n, d) for n, d, *_ in motores.estado_motores(self.sesion))["tablet"])

    def test_error_dentro_del_flujo_cuenta_como_fallo(self):
        red = Red(lambda: Flujo([{"error": "sin memoria"}]), lambda: Flujo(_trozos("Mac.")))
        with self.con_red(red):
            final, motor = motores.chat_en_vivo({"messages": []}, self.sesion, lambda t: None)
        self.assertEqual(motor.nombre, "macbook")

    def test_error_del_motor_local_se_propaga(self):
        red = Red(lambda: Flujo([]), lambda: Flujo([{"error": "modelo no encontrado"}]), tableta_encendida=False)
        with self.con_red(red), self.assertRaises(motores.ErrorDelMotor):
            motores.chat_en_vivo({"messages": []}, self.sesion, lambda t: None)

    def test_flujo_que_termina_sin_cerrarse_es_un_fallo(self):
        sin_cierre = [{"message": {"content": "a medias"}, "done": False}]
        red = Red(lambda: Flujo([]), lambda: Flujo(sin_cierre), tableta_encendida=False)
        with self.con_red(red), self.assertRaises(motores.ErrorDelMotor):
            motores.chat_en_vivo({"messages": []}, self.sesion, lambda t: None)

    def test_mantener_cargado_tambien_en_vivo(self):
        config = Path(self.tmp.name) / "motores.json"
        config.write_text(json.dumps({**CONFIG, "motores": [{**TABLETA, "mantener_cargado": True}]}))
        motores.cargar_config(config)
        red = Red(lambda: Flujo(_trozos("ok")))
        with self.con_red(red):
            motores.chat_en_vivo({"messages": [], "keep_alive": "10m"}, self.sesion, lambda t: None)
        self.assertEqual(red.posts[0][1]["keep_alive"], -1)


class PruebasEltonEnVivo(BaseEnVivo):
    def setUp(self):
        import elton  # noqa: PLC0415  (al importarse carga su propia configuración de motores)
        self.elton = elton
        super().setUp()
        self.parches = [
            patch.object(elton, "obtener_contexto_memoria", return_value=None),
            patch.object(elton.control.registro, "DIRECTORIO_REGISTRO", Path(self.tmp.name) / "reg"),
        ]
        for parche in self.parches:
            parche.start()

    def tearDown(self):
        for parche in self.parches:
            parche.stop()
        super().tearDown()

    def test_conversar_en_vivo_guarda_el_texto_completo(self):
        recibidos = []
        with self.con_red(Red(lambda: Flujo(_trozos("Hola, ", "soy Elton.")))):
            texto = self.elton.conversar("Hola", self.sesion, al_fragmento=recibidos.append)
        self.assertEqual(texto, "Hola, soy Elton.")
        self.assertEqual("".join(recibidos), "Hola, soy Elton.")
        self.assertEqual(self.sesion.historial[-1], {"role": "assistant", "content": "Hola, soy Elton."})
        self.assertEqual(self.sesion.metricas_ultima_respuesta["motor"], "tablet")
        self.assertEqual(self.sesion.metricas_ultima_respuesta["tokens_salida"], 3)

    def test_relevo_a_mitad_guarda_solo_la_respuesta_de_la_macbook(self):
        red = Red(lambda: Flujo(_trozos("Medio ", "texto"), cortar_tras=1), lambda: Flujo(_trozos("Entera.")))
        recibidos = []
        with self.con_red(red):
            texto = self.elton.conversar("Hola", self.sesion, al_fragmento=recibidos.append)
        self.assertEqual(texto, "Entera.")
        self.assertIn(self.elton.AVISO_RELEVO, recibidos)
        self.assertEqual(self.sesion.historial[-1]["content"], "Entera.")

    def test_respuesta_truncada_en_vivo_tambien_avisa(self):
        recibidos = []
        corte = {**FINAL, "done_reason": "length"}
        with self.con_red(Red(lambda: Flujo(_trozos("Cortad", final=corte)))):
            texto = self.elton.conversar("Hola", self.sesion, al_fragmento=recibidos.append)
        self.assertIn("Respuesta incompleta", recibidos[-1])
        self.assertTrue(texto.startswith("Cortad"))
        self.assertEqual(self.sesion.historial[-1]["content"], "Cortad")

    def test_fallo_total_en_vivo_retira_el_mensaje(self):
        red = Red(lambda: Flujo([]), lambda: Flujo([], estado=500), tableta_encendida=False)
        with self.con_red(red), self.assertRaises(self.elton.ErrorConversacion):
            self.elton.conversar("Hola", self.sesion, al_fragmento=lambda t: None)
        self.assertEqual(self.sesion.historial, [])


    # --- Fuga de «pensamiento» (</think>) de LFM3 ---

    FUGA = ("La capital es ", "Canberra.</th", "ink>", "Canberra es la capital ", "de Australia.")
    LIMPIO = "Canberra es la capital de Australia."

    def test_fuga_en_vivo_avisa_reinicio_y_guarda_solo_el_texto_limpio(self):
        eventos = []
        with self.con_red(Red(lambda: Flujo(_trozos(*self.FUGA)))):
            texto = self.elton.conversar("¿Capital de Australia?", self.sesion,
                                         al_fragmento=eventos.append,
                                         al_reiniciar=lambda: eventos.append("[REINICIO]"))
        self.assertEqual(texto, self.LIMPIO)
        self.assertEqual(eventos, ["La capital es ", "Canberra.", "[REINICIO]",
                                   "Canberra es la capital ", "de Australia."])
        mostrado = "".join(eventos).split("[REINICIO]")[-1]
        self.assertEqual(mostrado, self.LIMPIO)
        self.assertEqual(self.sesion.historial[-1], {"role": "assistant", "content": self.LIMPIO})
        self.assertNotIn("think", json.dumps(self.sesion.historial))

    def test_sin_al_reiniciar_llega_la_marca_como_fragmento(self):
        recibidos = []
        with self.con_red(Red(lambda: Flujo(_trozos(*self.FUGA)))):
            self.elton.conversar("Hola", self.sesion, al_fragmento=recibidos.append)
        self.assertIn(self.elton.MARCA_REINICIO, recibidos)
        self.assertFalse(any("think>" in r for r in recibidos))

    def test_la_peticion_pide_think_false(self):
        red = Red(lambda: Flujo(_trozos("ok")))
        with self.con_red(red):
            self.elton.conversar("Hola", self.sesion, al_fragmento=lambda t: None)
        self.assertIs(red.posts[0][1]["think"], False)
        self.assertEqual(red.posts[0][1]["model"], "elton-lfm3:latest")

    def test_relevo_tras_una_fuga_empieza_limpio_en_la_macbook(self):
        red = Red(lambda: Flujo(_trozos("Borrador</th", "ink>", "medio"), cortar_tras=1),
                  lambda: Flujo(_trozos("Entera.")))
        eventos = []
        with self.con_red(red):
            texto = self.elton.conversar("Hola", self.sesion, al_fragmento=eventos.append,
                                         al_reiniciar=lambda: eventos.append("[REINICIO]"))
        self.assertEqual(texto, "Entera.")
        self.assertEqual(eventos, ["Borrador", self.elton.AVISO_RELEVO, "Entera."])

    def test_fuga_sin_en_vivo_tambien_se_limpia(self):
        class Respuesta:
            def raise_for_status(self):
                pass

            def json(self):
                return {"message": {"role": "assistant", "content": "Borrador.</think>Buena."}, **FINAL}

        red = Red(Respuesta)
        with self.con_red(red):
            texto = self.elton.conversar("Hola", self.sesion)
        self.assertEqual(texto, "Buena.")
        self.assertEqual(self.sesion.historial[-1]["content"], "Buena.")
        self.assertIs(red.posts[0][1]["think"], False)

    def test_terminal_marca_el_reinicio_y_no_muestra_etiquetas(self):
        import io
        from contextlib import redirect_stdout
        entradas = iter(["¿Capital de Australia?"])

        def leer(_prompt=""):
            try:
                return next(entradas)
            except StopIteration:
                raise EOFError from None

        salida = io.StringIO()
        with self.con_red(Red(lambda: Flujo(_trozos(*self.FUGA)))), \
             patch("builtins.input", side_effect=leer), \
             patch.object(self.elton.control, "procesar",
                          return_value=type("R", (), {"error": None, "valor": []})()), \
             redirect_stdout(salida):
            self.elton.main()
        texto = salida.getvalue()
        self.assertIn("Elton: La capital es Canberra.\n↺ Canberra es la capital de Australia.", texto)
        self.assertNotIn("think>", texto)


if __name__ == "__main__":
    unittest.main()
