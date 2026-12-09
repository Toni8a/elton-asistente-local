"""Tests de motores: configuración, salud, elección y reserva. Sin red real."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))

import motores  # noqa: E402
from sesion import Sesion  # noqa: E402
import requests  # noqa: E402

TABLET = {"nombre": "tablet", "url": "http://192.0.2.3:11434", "modelo": "elton-lfm3:latest",
          "prioridad": 10, "url_estado": "http://192.0.2.3:8765/estado",
          "exigir_cargando": True, "bateria_min": 30, "temperatura_max": 42}
CONFIG = {"redes_permitidas": ["192.0.2.0/24"], "motores": [TABLET]}


def _http(datos, estado=200):
    respuesta = MagicMock()
    respuesta.status_code = estado
    respuesta.json.return_value = datos
    if estado >= 400:
        respuesta.raise_for_status.side_effect = requests.HTTPError(f"HTTP {estado}")
    return respuesta


class Red:
    """Simula los equipos: qué responde cada URL."""

    def __init__(self, tablet_encendida=True, estado=None, modelos=("elton-lfm3:latest",)):
        self.tablet_encendida = tablet_encendida
        self.estado = estado or {"bateria": 80, "cargando": True, "temperatura": 35}
        self.modelos = modelos
        self.posts = []
        self.fallar_post_tablet = False

    def get(self, url, timeout=None):
        if url.startswith("http://192.0.2.3") and not self.tablet_encendida:
            raise requests.ConnectionError("apagada")
        if url.endswith("/api/tags"):
            return _http({"models": [{"name": m} for m in self.modelos]})
        if url.endswith("/estado"):
            return _http(self.estado)
        raise AssertionError(f"URL inesperada {url}")

    def post(self, url, json=None, timeout=None):
        self.posts.append((url, json))
        if url.startswith("http://192.0.2.3") and (self.fallar_post_tablet or not self.tablet_encendida):
            raise requests.ConnectionError("se cayó")
        return _http({"message": {"content": f"respuesta de {url}"}, "done_reason": "stop"})


class BaseMotores(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name) / "motores.json"
        motores.establecer_local("http://127.0.0.1:11434", "elton-lfm3:latest", 180)
        self.sesion = Sesion()

    def tearDown(self):
        motores.cargar_config(Path(self.tmp.name) / "no-existe.json")
        self.tmp.cleanup()

    def cargar(self, datos=CONFIG):
        self.config.write_text(json.dumps(datos))
        motores.cargar_config(self.config)

    def con_red(self, red):
        return patch.multiple(motores.requests, get=red.get, post=red.post)


class PruebasConfiguracion(BaseMotores):
    def test_sin_archivo_solo_macbook(self):
        motores.cargar_config(Path(self.tmp.name) / "no-existe.json")
        self.assertEqual([f[0] for f in motores.estado_motores(self.sesion)], ["macbook"])
        self.assertEqual(motores.avisos_configuracion, [])

    def test_configuracion_valida(self):
        redes, remotos = motores.interpretar_config(CONFIG)
        self.assertEqual([m.nombre for m in remotos], ["tablet"])
        self.assertTrue(remotos[0].exigir_cargando)

    def test_configuraciones_invalidas(self):
        casos = {
            "ip fuera de la vpn": {"motores": [{**TABLET, "url": "http://192.168.1.50:11434"}],
                                   "redes_permitidas": ["192.0.2.0/24"]},
            "nombre de host": {**CONFIG, "motores": [{**TABLET, "url": "http://tablet.local:11434"}]},
            "red pública": {"redes_permitidas": ["8.8.8.0/24"], "motores": []},
            "campo de más": {**CONFIG, "motores": [{**TABLET, "shell": "rm"}]},
            "nombre macbook": {**CONFIG, "motores": [{**TABLET, "nombre": "macbook"}]},
            "límites sin estado": {**CONFIG, "motores": [{k: v for k, v in TABLET.items() if k != "url_estado"}]},
            "url con ruta": {**CONFIG, "motores": [{**TABLET, "url": "http://192.0.2.3:11434/otra"}]},
            "usuario en url": {**CONFIG, "motores": [{**TABLET, "url": "http://a:b@192.0.2.3:11434"}]},
            "prioridad texto": {**CONFIG, "motores": [{**TABLET, "prioridad": "1"}]},
            "clave raíz extra": {**CONFIG, "extra": 1},
        }
        for nombre, datos in casos.items():
            with self.subTest(caso=nombre):
                with self.assertRaises(motores.ErrorConfiguracion):
                    motores.interpretar_config(datos)

    def test_archivo_invalido_se_ignora_con_aviso(self):
        self.config.write_text("{ no es json")
        motores.cargar_config(self.config)
        self.assertEqual([f[0] for f in motores.estado_motores(self.sesion)], ["macbook"])
        self.assertEqual(len(motores.avisos_configuracion), 1)


class PruebasSalud(BaseMotores):
    def test_motivos_de_descarte(self):
        casos = [
            (Red(tablet_encendida=False), "no responde"),
            (Red(modelos=("otro:latest",)), "no tiene el modelo"),
            (Red(estado={"bateria": 80, "cargando": False, "temperatura": 30}), "no está cargando"),
            (Red(estado={"bateria": 10, "cargando": True, "temperatura": 30}), "batería"),
            (Red(estado={"bateria": 80, "cargando": True, "temperatura": 50}), "temperatura"),
            (Red(estado={"bateria": "80", "cargando": True, "temperatura": 30}), "inválido"),
            (Red(estado={"bateria": 80, "cargando": "sí", "temperatura": 30}), "inválido"),
            (Red(estado=["no", "es", "objeto"]), "inválido"),
        ]
        _, (tablet,) = motores.interpretar_config(CONFIG)
        for red, motivo in casos:
            with self.subTest(motivo=motivo), self.con_red(red):
                disponible, explicacion = motores.comprobar(tablet)
                self.assertFalse(disponible)
                self.assertIn(motivo, explicacion)

    def test_disponible(self):
        _, (tablet,) = motores.interpretar_config(CONFIG)
        with self.con_red(Red()):
            self.assertEqual(motores.comprobar(tablet), (True, "disponible"))


class PruebasEleccion(BaseMotores):
    def test_usa_la_tableta_si_esta_disponible(self):
        self.cargar()
        red = Red()
        with self.con_red(red):
            _, motor = motores.chat({"model": "x", "messages": []}, self.sesion)
        self.assertEqual(motor.nombre, "tablet")
        self.assertTrue(red.posts[0][0].startswith("http://192.0.2.3:11434/api/chat"))
        self.assertEqual(red.posts[0][1]["model"], "elton-lfm3:latest")

    def test_mantener_cargado_solo_en_ese_motor(self):
        self.cargar({"redes_permitidas": ["192.0.2.0/24"],
                     "motores": [{**TABLET, "mantener_cargado": True}]})
        red = Red()
        red.fallar_post_tablet = True
        with self.con_red(red):
            motores.chat({"messages": [], "keep_alive": "10m"}, self.sesion)
        (_, a_tableta), (_, a_macbook) = red.posts
        self.assertEqual(a_tableta["keep_alive"], -1)
        self.assertEqual(a_macbook["keep_alive"], "10m")

    def test_mantener_cargado_debe_ser_booleano(self):
        with self.assertRaises(motores.ErrorConfiguracion):
            motores.interpretar_config({"redes_permitidas": ["192.0.2.0/24"],
                                        "motores": [{**TABLET, "mantener_cargado": "si"}]})

    def test_sin_mantener_cargado_no_se_toca_keep_alive(self):
        self.cargar()
        red = Red()
        with self.con_red(red):
            motores.chat({"messages": [], "keep_alive": "10m"}, self.sesion)
        self.assertEqual(red.posts[0][1]["keep_alive"], "10m")

    def test_tableta_apagada_usa_la_macbook(self):
        self.cargar()
        with self.con_red(Red(tablet_encendida=False)):
            _, motor = motores.chat({"messages": []}, self.sesion)
        self.assertEqual(motor.nombre, "macbook")

    def test_si_la_tableta_falla_a_mitad_repite_en_la_macbook(self):
        self.cargar()
        red = Red()
        red.fallar_post_tablet = True
        with self.con_red(red):
            respuesta, motor = motores.chat({"messages": []}, self.sesion)
        self.assertEqual(motor.nombre, "macbook")
        self.assertEqual([url.split(":")[1] for url, _ in red.posts], ["//192.0.2.3", "//127.0.0.1"])
        self.assertFalse(dict((n, d) for n, d, *_ in motores.estado_motores(self.sesion))["tablet"])

    def test_se_mantiene_el_motor_durante_la_conversacion(self):
        self.cargar()
        red = Red(tablet_encendida=False)
        with self.con_red(red):
            self.assertEqual(motores.chat({}, self.sesion)[1].nombre, "macbook")
            red.tablet_encendida = True
            motores._salud.clear()
            self.assertEqual(motores.chat({}, self.sesion)[1].nombre, "macbook")  # no cambia a mitad
            motores.nueva_conversacion(self.sesion)
            self.assertEqual(motores.chat({}, self.sesion)[1].nombre, "tablet")   # nueva conversación

    def test_la_salud_se_guarda_en_cache(self):
        self.cargar()
        red = Red()
        llamadas = []
        original = red.get

        def contar(url, timeout=None):
            llamadas.append(url)
            return original(url, timeout)

        red.get = contar
        with self.con_red(red):
            for _ in range(5):
                motores.nueva_conversacion(self.sesion)
                motores.elegir(self.sesion)
        self.assertEqual(len(llamadas), 2)  # /api/tags y /estado una sola vez

    def test_error_del_motor_local_se_propaga(self):
        motores.cargar_config(Path(self.tmp.name) / "no-existe.json")
        with patch.object(motores.requests, "post", side_effect=requests.ConnectionError("ollama caído")):
            with self.assertRaises(requests.ConnectionError):
                motores.chat({}, self.sesion)


class PruebasSesiones(BaseMotores):
    """Hallazgo H: el motor «pegado» es de cada sesión, no global."""

    def test_cada_sesion_mantiene_su_motor(self):
        self.cargar()
        a, b = self.sesion, Sesion()
        red = Red(tablet_encendida=False)
        with self.con_red(red):
            self.assertEqual(motores.chat({}, a)[1].nombre, "macbook")   # A se queda en la MacBook
            red.tablet_encendida = True
            motores._salud.clear()
            self.assertEqual(motores.chat({}, b)[1].nombre, "tablet")    # B elige de cero
            self.assertEqual(motores.chat({}, a)[1].nombre, "macbook")   # A no cambia a mitad
            self.assertEqual(motores.elegir(b).nombre, "tablet")
            en_uso_a = {n: u for n, _, _, u in motores.estado_motores(a)}
            en_uso_b = {n: u for n, _, _, u in motores.estado_motores(b)}
        self.assertEqual(en_uso_a, {"tablet": False, "macbook": True})
        self.assertEqual(en_uso_b, {"tablet": True, "macbook": False})

    def test_nueva_conversacion_y_relevo_solo_afectan_a_su_sesion(self):
        self.cargar()
        a, b = self.sesion, Sesion()
        red = Red()
        with self.con_red(red):
            self.assertEqual(motores.elegir(a).nombre, "tablet")
            self.assertEqual(motores.elegir(b).nombre, "tablet")
            motores.nueva_conversacion(b)
            self.assertIsNone(b.motor)
            self.assertEqual(a.motor.nombre, "tablet")
            # La tableta falla en la petición de B: B pasa a la MacBook…
            red.fallar_post_tablet = True
            self.assertEqual(motores.chat({}, b)[1].nombre, "macbook")
        self.assertEqual(b.motor.nombre, "macbook")
        # …pero el motor de A no lo cambia otra sesión (la salud sí es común).
        self.assertEqual(a.motor.nombre, "tablet")

    def test_sin_sesion_ningun_motor_figura_en_uso(self):
        self.cargar()
        with self.con_red(Red()):
            motores.elegir(self.sesion)
            self.assertFalse(any(u for *_, u in motores.estado_motores()))

    def test_recargar_la_config_hace_elegir_de_nuevo(self):
        self.cargar()
        with self.con_red(Red()):
            self.assertEqual(motores.elegir(self.sesion).nombre, "tablet")
            motores.cargar_config(Path(self.tmp.name) / "no-existe.json")
            # La tableta ya no está configurada: no se sigue usando.
            self.assertEqual(motores.elegir(self.sesion).nombre, "macbook")


class PruebasElton(BaseMotores):
    def test_elton_usa_la_tableta_y_lo_registra_en_metricas(self):
        sys.path.insert(0, str(RAIZ))
        import elton  # noqa: PLC0415
        import memoria  # noqa: PLC0415

        archivo = memoria.ARCHIVO_MEMORIA
        memoria.ARCHIVO_MEMORIA = Path(self.tmp.name) / "memoria.json"
        try:
            self.cargar()
            sesion = elton.Sesion()
            with self.con_red(Red()), \
                    patch.object(elton.control.registro, "DIRECTORIO_REGISTRO", Path(self.tmp.name) / "reg"), \
                    patch.object(elton.asistente_chat.asistente, "DIRECTORIO", Path(self.tmp.name) / "asis"):
                texto = elton.conversar("Hola, ¿qué tal?", sesion)
                salida = elton.procesar_comando("/motores", sesion)
            self.assertIn("192.0.2.3", texto)
            self.assertEqual(sesion.metricas_ultima_respuesta["motor"], "tablet")
            self.assertIn("tablet: disponible", salida)
            self.assertIn("← en uso", salida)
        finally:
            memoria.ARCHIVO_MEMORIA = archivo



# ---------------------------------------------------------------- velocidad, elección y descanso

TABLETA_SIMPLE = {"nombre": "tablet", "url": "http://192.0.2.3:11434", "modelo": "elton-lfm3:latest",
                  "prioridad": 10}
S23 = {"nombre": "s23", "url": "http://192.0.2.4:11434", "modelo": "elton-lfm3:latest",
       "prioridad": 20, "timeout": 180, "keep_alive_s": 300}
CONFIG_DOS = {"redes_permitidas": ["192.0.2.0/24"], "motores": [TABLETA_SIMPLE, S23]}
IPS = {"tablet": "http://192.0.2.3", "s23": "http://192.0.2.4", "macbook": "http://127.0.0.1"}


class Reloj:
    """Reloj monótono falso: el tiempo solo avanza cuando el test lo dice."""

    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


class RedVarios:
    """Tableta, S23 y MacBook falsos; cada uno responde con su velocidad."""

    def __init__(self):
        self.encendidos = {"tablet": True, "s23": True}
        self.tok_s = {"tablet": 11.0, "s23": 18.0, "macbook": 7.0}
        self.gets, self.posts = [], []

    def _equipo(self, url):
        return next(n for n, ip in IPS.items() if url.startswith(ip))

    def get(self, url, timeout=None):
        equipo = self._equipo(url)
        self.gets.append(equipo)
        if not self.encendidos.get(equipo, True):
            raise requests.ConnectionError("apagado")
        return _http({"models": [{"name": "elton-lfm3:latest"}]})

    def post(self, url, json=None, timeout=None):
        equipo = self._equipo(url)
        self.posts.append((equipo, json))
        if not self.encendidos.get(equipo, True):
            raise requests.ConnectionError("se cayó")
        cuenta = 100
        return _http({"message": {"content": "ok"}, "done_reason": "stop", "eval_count": cuenta,
                      "eval_duration": int(cuenta / self.tok_s[equipo] * 1e9)})


class BaseRapido(BaseMotores):
    def setUp(self):
        super().setUp()
        self.reloj = Reloj()
        parche = patch.object(motores.time, "monotonic", self.reloj)
        parche.start()
        self.addCleanup(parche.stop)
        self.red = RedVarios()
        self.cargar(CONFIG_DOS)

    def medir(self, nombre, tok_s, cuenta=100):
        motor = next(m for m in [*motores._remotos, motores._local] if m.nombre == nombre)
        motores._medir(motor, {"eval_count": cuenta, "eval_duration": int(cuenta / tok_s * 1e9)})

    def elegir_nuevo(self, sesion=None):
        sesion = sesion or Sesion()
        with self.con_red(self.red):
            return motores.elegir(sesion).nombre


class PruebasKeepAlive(BaseMotores):
    def test_keep_alive_s_valido_y_en_la_peticion(self):
        self.cargar({"redes_permitidas": ["192.0.2.0/24"], "motores": [{**TABLETA_SIMPLE, "keep_alive_s": 300}]})
        red = RedVarios()
        with self.con_red(red):
            motores.chat({"messages": [], "keep_alive": "10m"}, self.sesion)
        (equipo, cuerpo), = red.posts
        self.assertEqual(equipo, "tablet")
        self.assertEqual(cuerpo["keep_alive"], 300)
        self.assertIsInstance(cuerpo["keep_alive"], int)

    def test_la_macbook_conserva_su_keep_alive(self):
        self.cargar({"redes_permitidas": ["192.0.2.0/24"], "motores": [{**TABLETA_SIMPLE, "keep_alive_s": 300}]})
        red = RedVarios()
        red.encendidos["tablet"] = False
        with self.con_red(red):
            motores.chat({"messages": [], "keep_alive": "10m"}, self.sesion)
        self.assertEqual(red.posts[-1], ("macbook", {"messages": [], "keep_alive": "10m",
                                                     "model": "elton-lfm3:latest"}))

    def test_hilos_en_la_peticion_sin_tocar_otras_opciones(self):
        self.cargar({"redes_permitidas": ["192.0.2.0/24"], "motores": [{**TABLETA_SIMPLE, "hilos": 3}]})
        red = RedVarios()
        datos = {"messages": [], "options": {"num_ctx": 4096}}
        with self.con_red(red):
            motores.chat(datos, self.sesion)
        (_equipo, cuerpo), = red.posts
        self.assertEqual(cuerpo["options"], {"num_ctx": 4096, "num_thread": 3})
        self.assertEqual(datos["options"], {"num_ctx": 4096})   # el original no cambia
        for valor in (0, 17, "3", 2.5, True):
            with self.subTest(valor=valor), self.assertRaises(motores.ErrorConfiguracion):
                motores.interpretar_config({"redes_permitidas": ["192.0.2.0/24"],
                                            "motores": [{**TABLETA_SIMPLE, "hilos": valor}]})

    def test_keep_alive_s_invalido(self):
        for valor in (True, "300", 1.5, -1, 86401, None):
            with self.subTest(valor=valor), self.assertRaises(motores.ErrorConfiguracion):
                motores.interpretar_config({"redes_permitidas": ["192.0.2.0/24"],
                                            "motores": [{**TABLETA_SIMPLE, "keep_alive_s": valor}]})
        for valor in (0, 86400):
            _, (motor,) = motores.interpretar_config({"redes_permitidas": ["192.0.2.0/24"],
                                                      "motores": [{**TABLETA_SIMPLE, "keep_alive_s": valor}]})
            self.assertEqual(motor.keep_alive_s, valor)

    def test_keep_alive_s_y_mantener_cargado_juntos_es_error(self):
        with self.assertRaises(motores.ErrorConfiguracion):
            motores.interpretar_config({"redes_permitidas": ["192.0.2.0/24"], "motores": [
                {**TABLETA_SIMPLE, "keep_alive_s": 300, "mantener_cargado": True}]})
        # mantener_cargado: false sí se puede combinar.
        _, (motor,) = motores.interpretar_config({"redes_permitidas": ["192.0.2.0/24"], "motores": [
            {**TABLETA_SIMPLE, "keep_alive_s": 300, "mantener_cargado": False}]})
        self.assertEqual(motor.keep_alive_s, 300)


class PruebasMedirVelocidad(BaseRapido):
    def test_se_mide_en_chat(self):
        with self.con_red(self.red):
            motores.chat({"messages": []}, self.sesion)
        tok_s, edad = motores.velocidad("tablet")
        self.assertAlmostEqual(tok_s, 11.0, places=3)
        self.assertEqual(edad, 0)
        self.assertIsNone(motores.velocidad("s23"))

    def test_se_mide_la_macbook(self):
        self.red.encendidos["tablet"] = self.red.encendidos["s23"] = False
        with self.con_red(self.red):
            _, motor = motores.chat({"messages": []}, self.sesion)
        self.assertEqual(motor.nombre, "macbook")
        self.assertAlmostEqual(motores.velocidad("macbook")[0], 7.0, places=3)

    def test_se_mide_en_vivo_con_el_trozo_final(self):
        import test_en_vivo as ev  # noqa: PLC0415
        final = {**ev.FINAL, "eval_count": 40, "eval_duration": 4_000_000_000}
        red = ev.Red(lambda: ev.Flujo(ev._trozos("Ho", "la", final=final)))
        with patch.multiple(motores.requests, get=red.get, post=red.post):
            resultado, motor = motores.chat_en_vivo({"messages": []}, self.sesion, lambda t: None)
        self.assertEqual((motor.nombre, resultado["message"]["content"]), ("tablet", "Hola"))
        self.assertAlmostEqual(motores.velocidad("tablet")[0], 10.0)

    def test_datos_invalidos_o_cortos_se_ignoran(self):
        casos = [{}, {"eval_count": 15, "eval_duration": 1_000_000_000},
                 {"eval_count": True, "eval_duration": 1_000_000_000},
                 {"eval_count": 100, "eval_duration": 0}, {"eval_count": 100, "eval_duration": -5},
                 {"eval_count": "100", "eval_duration": 1_000_000_000},
                 {"eval_count": 100, "eval_duration": None}, {"eval_count": 100, "eval_duration": False},
                 {"eval_count": 100, "eval_duration": 1},   # 1e11 tok/s: imposible
                 ["no", "es", "objeto"], None]
        tablet = motores._remotos[0]
        for caso in casos:
            with self.subTest(caso=caso):
                motores._medir(tablet, caso)   # nunca lanza
                self.assertIsNone(motores.velocidad("tablet"))

    def test_respuesta_sin_json_no_rompe_chat(self):
        respuesta = _http(None)
        respuesta.json.side_effect = ValueError("no es JSON")
        with patch.multiple(motores.requests, get=self.red.get, post=lambda *a, **k: respuesta):
            self.assertIs(motores.chat({}, self.sesion)[0], respuesta)
        self.assertIsNone(motores.velocidad("tablet"))

    def test_media_movil(self):
        self.medir("tablet", 10.0)
        self.reloj.ahora += 30
        self.medir("tablet", 20.0)
        self.assertAlmostEqual(motores.velocidad("tablet")[0], 15.0)   # 0,5·20 + 0,5·10
        self.medir("tablet", 11.0)
        self.assertAlmostEqual(motores.velocidad("tablet")[0], 13.0)   # 0,5·11 + 0,5·15

    def test_la_medida_caduca(self):
        self.medir("tablet", 10.0)
        self.reloj.ahora += 600
        self.assertAlmostEqual(motores.velocidad("tablet")[0], 10.0)
        self.assertEqual(motores.velocidad("tablet")[1], 600)
        self.reloj.ahora += 1
        self.assertIsNone(motores.velocidad("tablet"))
        # Una medida nueva tras caducar empieza de cero (no se mezcla con la vieja).
        self.medir("tablet", 20.0)
        self.assertAlmostEqual(motores.velocidad("tablet")[0], 20.0)

    def test_recargar_la_config_olvida_las_medidas(self):
        self.medir("tablet", 10.0)
        self.cargar(CONFIG_DOS)
        self.assertIsNone(motores.velocidad("tablet"))


class PruebasEleccionPorVelocidad(BaseRapido):
    def test_sin_medidas_manda_la_prioridad(self):
        self.assertEqual(self.elegir_nuevo(), "tablet")
        self.assertNotIn("s23", self.red.gets)   # ni se comprueba el S23

    def test_preferido_sin_medir_mantiene_la_prioridad(self):
        self.medir("s23", 18.0)
        self.assertEqual(self.elegir_nuevo(), "tablet")

    def test_s23_lento_se_salta_y_vuelve_al_caducar(self):
        self.cargar({"redes_permitidas": ["192.0.2.0/24"], "motores": [{**S23, "prioridad": 5}, TABLETA_SIMPLE]})
        self.medir("s23", 4.2)   # Samsung lo confinó a los núcleos pequeños
        self.assertEqual(self.elegir_nuevo(), "tablet")
        self.reloj.ahora += motores.VELOCIDAD_VIGENCIA_S + 1
        self.assertEqual(self.elegir_nuevo(), "s23")

    def test_todos_lentos_o_caidos_usa_la_macbook(self):
        self.medir("tablet", 4.0)
        self.red.encendidos["s23"] = False
        self.assertEqual(self.elegir_nuevo(), "macbook")
        motores.cargar_config(self.config)   # nada medido, nada en caché
        self.medir("tablet", 4.0)
        self.medir("s23", 4.9)
        self.assertEqual(self.elegir_nuevo(), "macbook")

    def test_s23_bastante_mas_rapido_gana(self):
        self.medir("tablet", 11.0)
        self.medir("s23", 11.0 * 1.25)
        self.assertEqual(self.elegir_nuevo(), "s23")

    def test_s23_algo_mas_rapido_no_gana(self):
        self.medir("tablet", 11.0)
        self.medir("s23", 11.0 * 1.25 - 0.01)
        self.assertEqual(self.elegir_nuevo(), "tablet")

    def test_s23_rapido_pero_caido_no_gana(self):
        self.medir("tablet", 11.0)
        self.medir("s23", 18.0)
        self.red.encendidos["s23"] = False
        self.assertEqual(self.elegir_nuevo(), "tablet")

    def test_tableta_caida_usa_el_s23(self):
        self.red.encendidos["tablet"] = False
        self.assertEqual(self.elegir_nuevo(), "s23")

    def test_el_mas_rapido_de_los_que_superan_el_margen(self):
        tercero = {**S23, "nombre": "otro", "url": "http://192.0.2.5:11434", "prioridad": 30}
        IPS["otro"] = "http://192.0.2.5"
        self.addCleanup(IPS.pop, "otro")
        self.cargar({"redes_permitidas": ["192.0.2.0/24"], "motores": [TABLETA_SIMPLE, S23, tercero]})
        self.medir("tablet", 10.0)
        self.medir("s23", 14.0)
        self.medir("otro", 20.0)
        self.assertEqual(self.elegir_nuevo(), "otro")

    def test_se_mantiene_el_motor_aunque_otro_sea_mas_rapido(self):
        sesion = Sesion()
        self.assertEqual(self.elegir_nuevo(sesion), "tablet")
        self.medir("tablet", 11.0)
        self.medir("s23", 18.0)
        self.assertEqual(self.elegir_nuevo(sesion), "tablet")      # misma conversación
        motores.nueva_conversacion(sesion)
        self.assertEqual(self.elegir_nuevo(sesion), "s23")         # nueva conversación

    def test_motor_que_se_vuelve_lento_se_abandona_a_mitad(self):
        sesion = Sesion()
        self.medir("tablet", 11.0)
        self.medir("s23", 18.0)
        self.assertEqual(self.elegir_nuevo(sesion), "s23")
        self.reloj.ahora += 1
        # El dueño esconde Termux: la media móvil baja de VELOCIDAD_MINIMA.
        for _ in range(4):
            self.medir("s23", 1.0)
        self.assertLess(motores.velocidad("s23")[0], motores.VELOCIDAD_MINIMA)
        self.assertEqual(self.elegir_nuevo(sesion), "tablet")      # misma conversación, otro motor
        self.assertEqual(sesion.motor.nombre, "tablet")

    def test_motor_lento_no_se_abandona_si_va_en_la_macbook(self):
        sesion = Sesion()
        self.red.encendidos["tablet"] = self.red.encendidos["s23"] = False
        self.assertEqual(self.elegir_nuevo(sesion), "macbook")
        self.medir("macbook", 2.0)
        self.assertEqual(self.elegir_nuevo(sesion), "macbook")

    def test_las_constantes_se_pueden_cambiar(self):
        self.medir("tablet", 11.0)
        self.medir("s23", 13.0)
        with patch.object(motores, "MARGEN_VELOCIDAD", 1.1):
            self.assertEqual(self.elegir_nuevo(), "s23")
        with patch.object(motores, "VELOCIDAD_MINIMA", 12.0):
            self.assertEqual(self.elegir_nuevo(), "s23")   # la tableta queda por debajo del mínimo


class PruebasSondeo(BaseRapido):
    """Medición de prueba de los motores sin medida (en los tests, sin hilos)."""

    def setUp(self):
        super().setUp()
        self.lanzados = []
        hilo = patch.object(motores.threading, "Thread",
                            side_effect=lambda target, args, **k: self.lanzados.append((target, args)) or MagicMock())
        hilo.start()
        self.addCleanup(hilo.stop)
        activo = patch.object(motores, "SONDEO_ACTIVO", True)
        activo.start()
        self.addCleanup(activo.stop)

    def ejecutar_lanzados(self):
        with self.con_red(self.red):
            for target, args in self.lanzados:
                target(*args)

    def test_apagado_por_defecto_en_tests(self):
        with patch.object(motores, "SONDEO_ACTIVO", False):
            self.elegir_nuevo()
        self.assertEqual(self.lanzados, [])

    def test_sondea_los_remotos_sin_medir_y_no_espera(self):
        self.assertEqual(self.elegir_nuevo(), "tablet")       # la conversación no espera
        self.assertEqual(sorted(a[0].nombre for _, a in self.lanzados), ["s23", "tablet"])
        self.ejecutar_lanzados()
        self.assertIsNotNone(motores.velocidad("s23"))
        self.assertIsNotNone(motores.velocidad("tablet"))

    def test_no_sondea_lo_ya_medido_ni_la_macbook(self):
        self.medir("tablet", 11.0)
        self.medir("s23", 18.0)
        self.elegir_nuevo()
        self.assertEqual(self.lanzados, [])

    def test_una_sola_prueba_por_motor_a_la_vez(self):
        self.elegir_nuevo()
        self.elegir_nuevo()
        self.assertEqual(len(self.lanzados), 2)              # no se duplican mientras siguen en curso
        self.ejecutar_lanzados()
        self.lanzados.clear()
        motores.cargar_config(self.config)                   # olvida las medidas
        self.elegir_nuevo()
        self.assertEqual(len(self.lanzados), 2)              # terminadas: se pueden volver a lanzar

    def test_tras_sondear_gana_el_mas_rapido_en_la_siguiente_conversacion(self):
        self.medir("tablet", 11.0)
        self.elegir_nuevo()
        self.assertEqual(self.red.tok_s["s23"], 18.0)       # la red falsa: S23 a 18 tok/s
        self.ejecutar_lanzados()
        self.assertAlmostEqual(motores.velocidad("s23")[0], 18.0, places=3)
        self.assertEqual(self.elegir_nuevo(), "s23")

    def test_sondeo_fallido_no_rompe_nada(self):
        self.elegir_nuevo()
        with patch.multiple(motores.requests, get=self.red.get,
                            post=MagicMock(side_effect=motores.requests.ConnectionError("x"))):
            for target, args in self.lanzados:
                target(*args)                                # nunca lanza
        self.assertIsNone(motores.velocidad("s23"))
        self.assertEqual(motores._sondeando, set())


class PruebasDescanso(BaseRapido):
    def fallar_salud(self):
        motores._salud.pop("tablet", None)
        with self.con_red(self.red):
            return motores._salud_en_cache(motores._remotos[0])[0]

    def caduca_en(self):
        return motores._salud["tablet"][2] - self.reloj.ahora

    def test_un_fallo_suelto_como_antes(self):
        self.red.encendidos["tablet"] = False
        self.assertFalse(self.fallar_salud())
        self.assertEqual(self.caduca_en(), motores.CACHE_SALUD_S)
        self.assertFalse(motores.en_descanso("tablet"))

    def test_tres_fallos_seguidos_descansa_60_s(self):
        self.red.encendidos["tablet"] = False
        self.fallar_salud()
        self.fallar_salud()
        self.assertEqual(self.caduca_en(), motores.CACHE_SALUD_S)
        self.fallar_salud()
        self.assertEqual(self.caduca_en(), 60)
        self.assertTrue(motores.en_descanso("tablet"))
        # Durante el descanso no se vuelve a comprobar aunque haya vuelto.
        self.red.encendidos["tablet"] = True
        self.reloj.ahora += 59
        self.assertEqual(self.elegir_nuevo(), "s23")
        self.reloj.ahora += 2
        self.assertFalse(motores.en_descanso("tablet"))
        self.assertEqual(self.elegir_nuevo(), "tablet")
        self.assertEqual(motores._fallos["tablet"], 0)

    def test_un_acierto_pone_la_cuenta_a_cero(self):
        self.red.encendidos["tablet"] = False
        self.fallar_salud()
        self.fallar_salud()
        self.red.encendidos["tablet"] = True
        self.assertTrue(self.fallar_salud())   # comprobación correcta
        self.red.encendidos["tablet"] = False
        self.fallar_salud()
        self.assertEqual(self.caduca_en(), motores.CACHE_SALUD_S)

    def test_peticion_correcta_pone_la_cuenta_a_cero(self):
        self.red.encendidos["tablet"] = False
        self.fallar_salud()
        self.fallar_salud()
        motores._salud.clear()
        self.red.encendidos["tablet"] = True
        with self.con_red(self.red):
            self.assertEqual(motores.chat({}, self.sesion)[1].nombre, "tablet")
        self.assertEqual(motores._fallos["tablet"], 0)

    def test_fallos_en_peticiones_tambien_cuentan(self):
        self.red.encendidos["tablet"] = False
        self.fallar_salud()
        self.fallar_salud()
        # La salud estaba en caché como buena, pero la petición falla: tercer fallo seguido.
        motores._salud["tablet"] = (True, "disponible", self.reloj.ahora + 15)
        sesion = Sesion()
        with self.con_red(self.red):
            self.assertEqual(motores.chat({}, sesion)[1].nombre, "macbook")
        self.assertTrue(motores.en_descanso("tablet"))
        self.assertEqual(self.caduca_en(), 60)


class PruebasComandoMotores(BaseRapido):
    def test_formato_de_motores(self):
        sys.path.insert(0, str(RAIZ))
        import elton  # noqa: PLC0415

        self.cargar(CONFIG_DOS)   # importar elton por primera vez recarga la configuración
        self.assertEqual(elton._texto_velocidad(None), "sin medir")
        self.assertEqual(elton._texto_velocidad((11.24, 45)), "11.2 tok/s, hace 45 s")
        self.assertEqual(elton._texto_velocidad((11.24, 180)), "11.2 tok/s, hace 3 min")

        self.medir("tablet", 11.2)
        self.reloj.ahora += 180
        self.red.encendidos["s23"] = False
        for _ in range(3):
            motores._marcar_caido(motores._remotos[1], "no responde (ConnectionError)")
        with self.con_red(self.red):
            motores.elegir(self.sesion)
            salida = elton.procesar_comando("/motores", self.sesion)
        lineas = salida.splitlines()
        self.assertIn("tablet: disponible (disponible) · 11.2 tok/s, hace 3 min ← en uso", lineas[1])
        self.assertIn("s23: no disponible (no responde (ConnectionError)), en descanso · sin medir", lineas[2])
        self.assertIn("macbook: disponible (reserva local) · sin medir", lineas[3])


class PruebasAgenteEstado(unittest.TestCase):
    def test_interpreta_termux_battery_status(self):
        sys.path.insert(0, str(RAIZ / "herramientas"))
        import agente_estado  # noqa: PLC0415

        salida = json.dumps({"health": "GOOD", "percentage": 76, "plugged": "PLUGGED_AC",
                             "status": "CHARGING", "temperature": 31.24, "current": 1200})
        self.assertEqual(agente_estado.interpretar_bateria(salida),
                         {"bateria": 76, "cargando": True, "temperatura": 31.2})
        sin_cargar = json.dumps({"percentage": 50, "plugged": "UNPLUGGED", "temperature": 29})
        self.assertFalse(agente_estado.interpretar_bateria(sin_cargar)["cargando"])

    def test_el_agente_no_acepta_0000(self):
        import subprocess  # noqa: PLC0415
        r = subprocess.run([sys.executable, str(RAIZ / "herramientas" / "agente_estado.py"), "0.0.0.0"],
                           capture_output=True, text=True, timeout=10)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
