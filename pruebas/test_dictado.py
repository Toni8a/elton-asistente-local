"""Pruebas del dictado 🎤 (V3). Sin red, sin SSH real y sin la tableta: todo se simula."""

import base64
import io
import subprocess
import sys
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ / "pruebas"))
sys.path.insert(0, str(RAIZ))

import dictado  # noqa: E402
import vision  # noqa: E402
from test_web import BaseServidor, servidor  # noqa: E402


def wav(segundos=1.0, frecuencia=16000, canales=1, ancho=2):
    salida = io.BytesIO()
    with wave.open(salida, "wb") as w:
        w.setnchannels(canales)
        w.setsampwidth(ancho)
        w.setframerate(frecuencia)
        w.writeframes(b"\0" * int(segundos * frecuencia) * canales * ancho)
    return salida.getvalue()


class Respuesta:
    def __init__(self, datos):
        self.datos = datos

    def json(self):
        return self.datos


class PruebasValidar(unittest.TestCase):
    def test_acepta_wav_16k_mono(self):
        self.assertAlmostEqual(dictado.validar_wav(wav(2.5)), 2.5)

    def test_rechaza_formatos_y_tamanos_malos(self):
        casos = [b"", b"hola", b"RIFF" + b"\0" * 60, wav(1, frecuencia=44100), wav(1, canales=2),
                 wav(1, ancho=1), wav(0.1), wav(dictado.MAX_SEGUNDOS + 5), b"OggS" + b"\0" * 100]
        for malo in casos:
            with self.subTest(largo=len(malo)), self.assertRaises(dictado.ErrorAudio):
                dictado.validar_wav(malo)

    def test_limpia_marcas_de_silencio(self):
        self.assertEqual(dictado.limpiar("\n [BLANK_AUDIO]\n Hola,  Elton.\n (música)\n ¿Qué tal?\n"),
                         "Hola,  Elton. ¿Qué tal?")
        self.assertEqual(dictado.limpiar(" [BLANK_AUDIO]\n"), "")


class PruebasTranscribir(unittest.TestCase):
    def setUp(self):
        self.llamadas = []

    def correr(self, codigo=0, salida=" Apunta leche.\n"):
        def run(orden, input, capture_output, timeout, check):  # noqa: A002
            self.llamadas.append((orden, input, timeout))
            return subprocess.CompletedProcess(orden, codigo, salida.encode(), b"")
        return run

    def test_manda_el_audio_por_ssh_con_orden_fija(self):
        audio = wav(1.5)
        with patch.object(dictado.requests, "get", return_value=Respuesta({"models": []})), \
                patch.object(dictado.requests, "post") as post, \
                patch.object(dictado.subprocess, "run", self.correr()):
            texto, _ = dictado.transcribir(audio)
        self.assertEqual(texto, "Apunta leche.")
        orden, entrada, _ = self.llamadas[0]
        self.assertEqual(orden[:2], ["ssh", "-o"])
        self.assertIn("tableta", orden)
        self.assertEqual(orden[-1], dictado.ORDEN_REMOTA)   # nunca lleva texto del dueño
        self.assertEqual(entrada, audio)                     # el audio va por la entrada estándar
        for pieza in ("-l es", "ggml-small-q8_0.bin", "trap", "rm -f", f"head -c {dictado.MAX_BYTES}"):
            self.assertIn(pieza, dictado.ORDEN_REMOTA)
        post.assert_not_called()                             # visión no estaba cargada

    def test_descarga_la_vision_antes_si_esta_cargada(self):
        with patch.object(dictado.requests, "get", return_value=Respuesta({"models": [{"name": vision.MODELO}]})), \
                patch.object(dictado.requests, "post") as post, \
                patch.object(dictado.subprocess, "run", self.correr()):
            dictado.transcribir(wav(1))
        self.assertEqual(post.call_args.kwargs["json"], {"model": vision.MODELO, "keep_alive": 0})

    def test_fallos_de_ssh_son_sin_dictado(self):
        with patch.object(dictado.requests, "get", side_effect=dictado.requests.ConnectionError()):
            with patch.object(dictado.subprocess, "run", self.correr(codigo=255)):
                with self.assertRaises(dictado.SinDictado):
                    dictado.transcribir(wav(1))
            with patch.object(dictado.subprocess, "run",
                              side_effect=subprocess.TimeoutExpired("ssh", 1)):
                with self.assertRaises(dictado.SinDictado):
                    dictado.transcribir(wav(1))
        # El candado quedó libre.
        self.assertTrue(dictado._uno_a_la_vez.acquire(blocking=False))
        dictado._uno_a_la_vez.release()


class PruebasVozWeb(BaseServidor):
    def audio(self, segundos=1.0):
        return base64.b64encode(wav(segundos)).decode()

    def test_exige_entrar_mismo_origen_y_json(self):
        self.assertEqual(self.pedir("POST", "/api/voz", {"audio": self.audio()}).status, 401)
        token = self.entrar()
        self.assertEqual(self.pedir("POST", "/api/voz", {"audio": self.audio()}, cookie=token,
                                    cabeceras={"Origin": "http://otra.web"}).status, 403)
        self.assertEqual(self.pedir("GET", "/api/voz", cookie=token).status, 405)

    def test_audio_malo(self):
        token = self.entrar()
        for cuerpo in ({}, {"audio": "%%%"}, {"audio": base64.b64encode(b"hola").decode()},
                       {"audio": base64.b64encode(wav(1, frecuencia=44100)).decode()}):
            with self.subTest(cuerpo=str(cuerpo)[:30]):
                self.assertEqual(self.pedir("POST", "/api/voz", cuerpo, cookie=token).status, 400)

    def test_devuelve_el_texto_sin_tocar_la_conversacion(self):
        token = self.entrar()
        with patch.object(dictado, "transcribir", return_value=("Recuérdame comprar pan.", 4.2)):
            r = self.pedir("POST", "/api/voz", {"audio": self.audio()}, cookie=token)
        self.assertEqual(r.status, 200, r.cuerpo)
        self.assertEqual(self.json_de(r), {"texto": "Recuérdame comprar pan.", "segundos": 4.2})
        self.assertEqual(self.web_de(token).conversacion.mensajes, [])

    def test_sin_tableta_y_sin_texto(self):
        token = self.entrar()
        with patch.object(dictado, "transcribir", side_effect=dictado.SinDictado("x")):
            r = self.pedir("POST", "/api/voz", {"audio": self.audio()}, cookie=token)
        self.assertEqual(r.status, 503)
        self.assertIn("teclado", self.json_de(r)["error"])
        with patch.object(dictado, "transcribir", return_value=("", 1.0)):
            self.assertEqual(self.pedir("POST", "/api/voz", {"audio": self.audio()}, cookie=token).status, 422)

    def test_limite_propio_y_microfono_solo_para_la_app(self):
        self.assertGreater(servidor.MAX_CUERPO_VOZ, len(base64.b64encode(b"\0" * dictado.MAX_BYTES)) + 100)
        r = self.pedir("GET", "/entrar")
        politica = r.getheader("Permissions-Policy")
        self.assertIn("microphone=(self)", politica)
        self.assertIn("camera=()", politica)

    def test_app_tiene_boton_y_convierte_en_el_navegador(self):
        html = (servidor.ESTATICO / "app.html").read_text(encoding="utf-8")
        self.assertIn('id="boton-voz"', html)
        js = (servidor.ESTATICO / "app.js").read_text(encoding="utf-8")
        for pieza in ("MediaRecorder", "OfflineAudioContext", "16000", '"/api/voz"', "SEGUNDOS_MAXIMOS = 60"):
            self.assertIn(pieza, js)
        self.assertNotIn("innerHTML", js)


if __name__ == "__main__":
    unittest.main()
