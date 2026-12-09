"""Pruebas de la foto (V2/V4) y del botón 🔊 (V1). Sin red ni Ollama: los motores se simulan."""

import base64
import http.client
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ / "pruebas"))
sys.path.insert(0, str(RAIZ))

import motores  # noqa: E402
import vision  # noqa: E402
from test_web import BaseServidor, servidor  # noqa: E402

JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\0" * 200).decode()
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 50).decode()


class Respuesta:
    def __init__(self, datos, codigo=200):
        self.datos, self.status_code = datos, codigo

    def raise_for_status(self):
        if self.status_code >= 400:
            raise vision.requests.HTTPError(str(self.status_code))

    def json(self):
        return self.datos


def motor(nombre, url, prioridad, local=False):
    return motores.Motor(nombre, url, "elton-lfm3:latest", prioridad=prioridad, local=local)


TABLETA = motor("tableta", "http://127.0.0.2:11435", 10)
S23 = motor("s23", "http://127.0.0.3:11436", 20)
MAC = motor("macbook", "http://127.0.0.1:11434", 10**6, local=True)


class PruebasDecodificar(unittest.TestCase):
    def test_acepta_jpeg_y_png(self):
        self.assertTrue(vision.decodificar(JPEG).startswith(b"\xff\xd8\xff"))
        self.assertTrue(vision.decodificar(PNG).startswith(b"\x89PNG"))

    def test_rechaza_lo_que_no_es_foto(self):
        for malo in (None, "", 123, "no-es-base64!!", base64.b64encode(b"<html>hola</html>").decode(),
                     base64.b64encode(b"%PDF-1.7").decode()):
            with self.subTest(malo=malo), self.assertRaises(vision.ErrorFoto):
                vision.decodificar(malo)

    def test_rechaza_foto_demasiado_grande(self):
        grande = base64.b64encode(b"\xff\xd8\xff" + b"\0" * (vision.MAX_BYTES + 1)).decode()
        with self.assertRaises(vision.ErrorFoto):
            vision.decodificar(grande)

    def test_instruccion_por_modo_y_pregunta(self):
        self.assertIn("Describe", vision.instruccion("describir", ""))
        self.assertIn("Transcribe", vision.instruccion("leer", ""))
        self.assertIn("¿cuánto gasté?", vision.instruccion("leer", "¿cuánto gasté?"))
        self.assertLessEqual(len(vision.instruccion("leer", "x" * 5000)),
                             len(vision.MODOS["leer"]) + vision.MAX_PREGUNTA + 100)
        with self.assertRaises(vision.ErrorFoto):
            vision.instruccion("borrar", "")


class PruebasMirar(unittest.TestCase):
    def setUp(self):
        self.parches = [patch.object(motores, "_remotos", [S23, TABLETA]), patch.object(motores, "_local", MAC)]
        for p in self.parches:
            p.start()
        self.posts = []

    def tearDown(self):
        for p in reversed(self.parches):
            p.stop()

    def tags(self, con_modelo):
        def get(url, timeout):
            modelos = [{"name": "elton-lfm3:latest"}]
            if any(url.startswith(m.url) for m in con_modelo):
                modelos.append({"name": vision.MODELO})
            return Respuesta({"models": modelos})
        return get

    def post_ok(self, url, json, timeout):  # noqa: A002 - mismo nombre que requests
        self.posts.append((url, json))
        return Respuesta({"message": {"content": "Un ticket de $259.70."}})

    def test_nunca_usa_el_s23_y_prefiere_la_tableta(self):
        self.assertEqual([m.nombre for m in vision.candidatos()], ["tableta", "macbook"])
        with patch.object(vision.requests, "get", self.tags([S23, TABLETA, MAC])), \
                patch.object(vision.requests, "post", self.post_ok):
            texto, nombre, _ = vision.mirar(JPEG, "leer", "")
        self.assertEqual((texto, nombre), ("Un ticket de $259.70.", "tableta"))
        url, cuerpo = self.posts[0]
        self.assertTrue(url.startswith(TABLETA.url))
        self.assertEqual(cuerpo["model"], vision.MODELO)
        self.assertFalse(cuerpo["think"])
        self.assertEqual(cuerpo["options"]["num_thread"], 4)
        self.assertEqual(cuerpo["messages"][0]["images"], [JPEG])

    def test_reserva_en_la_macbook_y_la_descarga_al_terminar(self):
        def post(url, json, timeout):  # noqa: A002
            if url.startswith(TABLETA.url):
                raise vision.requests.ConnectionError("tableta apagada")
            return self.post_ok(url, json, timeout)
        with patch.object(vision.requests, "get", self.tags([TABLETA, MAC])), \
                patch.object(vision.requests, "post", post):
            _, nombre, _ = vision.mirar(JPEG)
        self.assertEqual(nombre, "macbook")
        cuerpo = self.posts[-1][1]
        self.assertEqual(cuerpo["keep_alive"], 0)
        self.assertNotIn("num_thread", cuerpo["options"])

    def test_salta_equipos_sin_el_modelo(self):
        with patch.object(vision.requests, "get", self.tags([MAC])), \
                patch.object(vision.requests, "post", self.post_ok):
            _, nombre, _ = vision.mirar(JPEG)
        self.assertEqual(nombre, "macbook")
        self.assertEqual(len(self.posts), 1)

    def test_sin_ningun_equipo_lanza_sin_motor(self):
        with patch.object(vision.requests, "get", self.tags([])), \
                patch.object(vision.requests, "post", self.post_ok):
            with self.assertRaises(vision.SinMotorVision):
                vision.mirar(JPEG)
        self.assertEqual(self.posts, [])

    def test_quita_el_pensamiento(self):
        def post(url, json, timeout):  # noqa: A002
            return Respuesta({"message": {"content": "<think>mmm</think>Un gato."}})
        with patch.object(vision.requests, "get", self.tags([TABLETA])), patch.object(vision.requests, "post", post):
            self.assertEqual(vision.mirar(JPEG)[0], "Un gato.")


class PruebasFotoWeb(BaseServidor):
    def test_foto_exige_entrar_mismo_origen_y_json(self):
        self.assertEqual(self.pedir("POST", "/api/foto", {"imagen": JPEG}).status, 401)
        token = self.entrar()
        self.assertEqual(self.pedir("POST", "/api/foto", {"imagen": JPEG}, cookie=token,
                                    cabeceras={"Origin": "http://otra.web"}).status, 403)
        self.assertEqual(self.pedir("POST", "/api/foto", b"x", cookie=token, tipo="image/jpeg").status, 415)
        self.assertEqual(self.pedir("GET", "/api/foto", cookie=token).status, 405)

    def test_foto_invalida_o_grande(self):
        token = self.entrar()
        r = self.pedir("POST", "/api/foto", {"imagen": base64.b64encode(b"hola").decode()}, cookie=token)
        self.assertEqual(r.status, 400)
        self.assertIn("foto", self.json_de(r)["error"])
        r = self.pedir("POST", "/api/foto", {"imagen": JPEG, "modo": "borrar"}, cookie=token)
        self.assertEqual(r.status, 400)
        # Solo se anuncia el tamaño: el servidor responde 413 sin leer el cuerpo.
        r = self.anunciar_tamano("/api/foto", servidor.MAX_CUERPO_FOTO + 1, token)
        self.assertEqual(r.status, 413)
        self.assertIn("foto", json.loads(r.read())["error"])
        self.assertEqual(self.anunciar_tamano("/api/foto", servidor.MAX_CUERPO_FOTO, token, cerrar=True).status, 400)
        # El límite normal de los demás mensajes no cambia.
        self.assertEqual(self.anunciar_tamano("/api/mensaje", servidor.MAX_CUERPO + 1, token).status, 413)

    def anunciar_tamano(self, ruta, largo, token, cerrar=False):
        conexion = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        conexion.putrequest("POST", ruta, skip_host=True, skip_accept_encoding=True)
        conexion.putheader("Host", f"127.0.0.1:{self.puerto}")
        conexion.putheader("Cookie", f"{servidor.COOKIE}={token}")
        conexion.putheader("Content-Type", "application/json")
        conexion.putheader("Content-Length", str(largo))
        conexion.endheaders()
        if cerrar:   # cuerpo del tamaño máximo permitido (JSON que no es foto)
            conexion.send(b'{"imagen": "' + b"A" * (largo - 14) + b'"}')
        respuesta = conexion.getresponse()
        self.addCleanup(conexion.close)
        return respuesta

    def test_foto_queda_en_la_conversacion_y_en_el_historial(self):
        token = self.entrar()
        with patch.object(vision, "mirar", return_value=("Ticket de OXXO, total $259.70.", "tableta", 9.5)) as mirar:
            r = self.pedir("POST", "/api/foto", {"imagen": JPEG, "modo": "leer", "pregunta": "¿cuánto fue?"},
                           cookie=token)
        self.assertEqual(r.status, 200, r.cuerpo)
        datos = self.json_de(r)
        self.assertEqual(datos["motor"], "tableta")
        self.assertIn("Ticket de OXXO", datos["texto"])
        mirar.assert_called_once_with(JPEG, "leer", "¿cuánto fue?")
        conversacion = self.web_de(token).conversacion
        self.assertEqual(conversacion.mensajes[-2], ("tu", "📷 Foto (leer el texto): ¿cuánto fue?"))
        self.assertIn("$259.70", conversacion.mensajes[-1][1])
        self.assertEqual(conversacion.sesion.historial[-1]["role"], "assistant")
        # La foto misma no se guarda: ni en la conversación ni en el disco.
        self.assertNotIn(JPEG, json.dumps(conversacion.a_dict()))

    def test_sin_motor_de_vision_responde_503_amable(self):
        token = self.entrar()
        with patch.object(vision, "mirar", side_effect=vision.SinMotorVision("nada")):
            r = self.pedir("POST", "/api/foto", {"imagen": JPEG}, cookie=token)
        self.assertEqual(r.status, 503)
        self.assertIn("tableta", self.json_de(r)["error"])
        self.assertEqual(self.web_de(token).conversacion.mensajes, [])

    def test_app_tiene_foto_y_leer_en_voz_sin_html_dinamico(self):
        html = (servidor.ESTATICO / "app.html").read_text(encoding="utf-8")
        for id_ in ("boton-foto", "archivo-foto", "barra-foto", "foto-describir", "foto-leer", "foto-cancelar"):
            self.assertIn(f'id="{id_}"', html)
        js = (servidor.ESTATICO / "app.js").read_text(encoding="utf-8")
        for pieza in ("speechSynthesis", "SpeechSynthesisUtterance", '"/api/foto"', "LADO_DESCRIBIR = 512",
                      'replace("_", "-")'):
            self.assertIn(pieza, js)
        self.assertNotIn("innerHTML", js)
        # La CSP no cambia: la miniatura es un <canvas>, no una imagen de otro origen.
        self.assertIn("img-src 'self';", servidor.CSP)


if __name__ == "__main__":
    unittest.main()
