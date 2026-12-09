"""Pruebas de la app web: contraseña, sesiones, origen, API, en vivo, estáticos.

Nunca tocan ~/elton/datos (memoria, registro y clave van a una carpeta
temporal), nunca usan la red ni Ollama: el servidor escucha en 127.0.0.1 en
un puerto libre y la conversación se simula.
"""

import http.client
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import elton  # noqa: E402
import memoria  # noqa: E402
import metricas  # noqa: E402
import motores  # noqa: E402
from web import almacen  # noqa: E402
from web import clave as clave_web  # noqa: E402
from web import servidor  # noqa: E402

CLAVE = "clave-de-prueba-123"


def _sin_red(*_args, **_kwargs):
    raise AssertionError("las pruebas de la app web no pueden usar la red")


class BaseTemporal(unittest.TestCase):
    """Memoria, registro y clave en una carpeta temporal; sin red."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="elton-web-tests-")
        self.dir = Path(self.tmp.name)
        self.archivo_clave = self.dir / "web" / "clave.json"
        self.parches = [
            patch.object(memoria, "ARCHIVO_MEMORIA", self.dir / "memoria.json"),
            patch.object(elton.asistente_chat.asistente, "DIRECTORIO", self.dir / "asistente"),
            patch.object(elton.control.registro, "DIRECTORIO_REGISTRO", self.dir / "registro"),
            patch.object(metricas, "DIRECTORIO", self.dir / "metricas"),
            patch.object(clave_web, "ARCHIVO", self.archivo_clave),
            patch.object(almacen, "DIRECTORIO", self.dir / "web"),
            patch.object(clave_web, "N", 2 ** 14),   # más rápido en las pruebas
            patch.object(memoria, "_embeddings", side_effect=memoria.requests.ConnectionError("sin red")),
            patch.object(elton.requests, "post", side_effect=_sin_red),
            patch.object(elton.requests, "get", side_effect=_sin_red),
        ]
        for parche in self.parches:
            parche.start()
        memoria.limpiar_cache_embeddings()
        elton.control.cancelar_pendientes()
        motores.cargar_config(self.dir / "no-existe.json")   # solo la MacBook

    def tearDown(self):
        for parche in reversed(self.parches):
            parche.stop()
        memoria.limpiar_cache_embeddings()
        self.tmp.cleanup()


class PruebasClave(BaseTemporal):
    def test_huella_verifica_y_no_guarda_la_contrasena(self):
        datos = clave_web.crear_huella(CLAVE)
        self.assertTrue(clave_web.verificar(CLAVE, datos))
        self.assertFalse(clave_web.verificar(CLAVE + "x", datos))
        self.assertFalse(clave_web.verificar("", datos))
        self.assertFalse(clave_web.verificar(None, datos))
        self.assertNotIn(CLAVE, json.dumps(datos))
        # Dos huellas de la misma contraseña no se parecen (sal aleatoria).
        self.assertNotEqual(datos["huella"], clave_web.crear_huella(CLAVE)["huella"])

    def test_contrasena_corta_rechazada(self):
        with self.assertRaises(ValueError):
            clave_web.crear_huella("corta")
        self.assertIsNotNone(clave_web.validar_clave_nueva(" con espacios "))

    def test_archivo_600_en_carpeta_700(self):
        clave_web.guardar(clave_web.crear_huella(CLAVE))
        self.assertEqual(stat.S_IMODE(self.archivo_clave.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.archivo_clave.parent.stat().st_mode), 0o700)
        self.assertTrue(clave_web.verificar(CLAVE, clave_web.leer()))
        self.assertEqual(list(self.archivo_clave.parent.glob(".*.tmp")), [])

    def test_leer_rechaza_enlace_permisos_abiertos_y_parametros_raros(self):
        clave_web.guardar(clave_web.crear_huella(CLAVE))
        enlace = self.dir / "enlace.json"
        enlace.symlink_to(self.archivo_clave)
        with self.assertRaises(clave_web.ErrorClave):
            clave_web.leer(enlace)
        os.chmod(self.archivo_clave, 0o644)
        with self.assertRaises(clave_web.ErrorClave):
            clave_web.leer()
        os.chmod(self.archivo_clave, 0o600)
        datos = json.loads(self.archivo_clave.read_text())
        for campo, valor in (("n", 2 ** 30), ("n", 3), ("p", 99), ("r", True), ("sal", "zz")):
            with self.subTest(campo=campo):
                with self.assertRaises(clave_web.ErrorClave):
                    clave_web.verificar(CLAVE, {**datos, campo: valor})
        with self.assertRaises(clave_web.ErrorClave):
            clave_web.leer(self.dir / "no-existe.json")

    def test_main_pide_dos_veces(self):
        respuestas = iter(["corta", CLAVE, "otra-distinta-1", CLAVE, CLAVE])
        with patch.object(clave_web.getpass, "getpass", side_effect=lambda _p: next(respuestas)), \
             patch("builtins.print"):
            self.assertEqual(clave_web.main(), 0)
        self.assertTrue(clave_web.verificar(CLAVE, clave_web.leer()))


class BaseServidor(BaseTemporal):
    def setUp(self):
        super().setUp()
        clave_web.guardar(clave_web.crear_huella(CLAVE))
        self._parche_log = patch.object(servidor, "_log")
        self._parche_log.start()
        self.servidor = servidor.Servidor(0, archivo_clave=self.archivo_clave)
        self.puerto = self.servidor.app.puerto
        self.hilo = threading.Thread(target=self.servidor.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.hilo.start()

    def tearDown(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.hilo.join(5)
        self._parche_log.stop()
        super().tearDown()

    def pedir(self, metodo, ruta, cuerpo=None, cookie=None, host=None, cabeceras=None, tipo="application/json"):
        conexion = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        conexion.putrequest(metodo, ruta, skip_host=True, skip_accept_encoding=True)
        conexion.putheader("Host", host or f"127.0.0.1:{self.puerto}")
        if cookie:
            conexion.putheader("Cookie", f"{servidor.COOKIE}={cookie}")
        datos = b""
        if cuerpo is not None:
            datos = json.dumps(cuerpo).encode() if not isinstance(cuerpo, bytes) else cuerpo
            conexion.putheader("Content-Type", tipo)
            conexion.putheader("Content-Length", str(len(datos)))
        for nombre, valor in (cabeceras or {}).items():
            conexion.putheader(nombre, valor)
        conexion.endheaders(datos)
        respuesta = conexion.getresponse()
        respuesta.cuerpo = respuesta.read()
        conexion.close()
        return respuesta

    def entrar(self, clave=CLAVE):
        respuesta = self.pedir("POST", "/api/entrar", {"clave": clave})
        self.assertEqual(respuesta.status, 200, respuesta.cuerpo)
        cookie = respuesta.getheader("Set-Cookie")
        return cookie.split(";")[0].split("=", 1)[1]

    def json_de(self, respuesta):
        return json.loads(respuesta.cuerpo)

    def lineas(self, respuesta):
        return [json.loads(l) for l in respuesta.cuerpo.decode().splitlines() if l.strip()]

    def web_de(self, token):
        return self.servidor.app.buscar_sesion(token)


class PruebasEntrada(BaseServidor):
    def test_entrar_y_banderas_de_la_cookie(self):
        respuesta = self.pedir("POST", "/api/entrar", {"clave": CLAVE})
        self.assertEqual(respuesta.status, 200)
        cookie = respuesta.getheader("Set-Cookie")
        partes = [p.strip() for p in cookie.split(";")]
        nombre, token = partes[0].split("=", 1)
        self.assertEqual(nombre, servidor.COOKIE)
        self.assertGreaterEqual(len(token), 40)
        self.assertIn("HttpOnly", partes)
        self.assertIn("SameSite=Lax", partes)
        self.assertIn("Path=/", partes)
        self.assertNotIn("Secure", partes)   # http://127.0.0.1: ver docs/APP_WEB.md
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 200)

    def test_contrasena_incorrecta_y_limite_de_intentos(self):
        for _ in range(servidor.INTENTOS_MAX):
            respuesta = self.pedir("POST", "/api/entrar", {"clave": "incorrecta-123"})
            self.assertEqual(respuesta.status, 401)
            self.assertIsNone(respuesta.getheader("Set-Cookie"))
        # Bloqueado: ni siquiera la contraseña buena entra hasta que pase la ventana.
        respuesta = self.pedir("POST", "/api/entrar", {"clave": CLAVE})
        self.assertEqual(respuesta.status, 429)
        self.assertIn("Espera", self.json_de(respuesta)["error"])
        self.assertIsNotNone(respuesta.getheader("Retry-After"))
        ahora = servidor._ahora()
        with patch.object(servidor, "_ahora", return_value=ahora + servidor.VENTANA_INTENTOS_S + 1):
            self.assertEqual(self.pedir("POST", "/api/entrar", {"clave": CLAVE}).status, 200)

    def test_sin_clave_configurada_responde_503(self):
        self.archivo_clave.unlink()
        respuesta = self.pedir("POST", "/api/entrar", {"clave": CLAVE})
        self.assertEqual(respuesta.status, 503)
        self.assertIn("web.clave", self.json_de(respuesta)["error"])

    def test_cerrar_sesion_invalida_el_token(self):
        token = self.entrar()
        respuesta = self.pedir("POST", "/api/salir", {}, cookie=token)
        self.assertEqual(respuesta.status, 200)
        self.assertIn("Max-Age=0", respuesta.getheader("Set-Cookie"))
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)

    def test_sesion_caduca_por_inactividad(self):
        token = self.entrar()
        ahora = servidor._ahora()
        with patch.object(servidor, "_ahora", return_value=ahora + servidor.INACTIVIDAD_S + 1):
            self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)

    def test_sin_sesion_la_api_responde_401(self):
        for metodo, ruta in (("GET", "/api/estado"), ("GET", "/api/historial"), ("POST", "/api/mensaje"),
                             ("POST", "/api/nueva"), ("POST", "/api/confirmar")):
            with self.subTest(ruta=ruta):
                cuerpo = {"texto": "hola"} if metodo == "POST" else None
                self.assertEqual(self.pedir(metodo, ruta, cuerpo).status, 401)
                self.assertEqual(self.pedir(metodo, ruta, cuerpo, cookie="inventado").status, 401)
        respuesta = self.pedir("GET", "/")
        self.assertEqual(respuesta.status, 303)
        self.assertEqual(respuesta.getheader("Location"), "/entrar")

    def test_con_sesion_la_raiz_sirve_la_app(self):
        token = self.entrar()
        respuesta = self.pedir("GET", "/", cookie=token)
        self.assertEqual(respuesta.status, 200)
        self.assertIn(b"boton-enviar", respuesta.cuerpo)
        self.assertEqual(respuesta.getheader("Cache-Control"), "no-store")


class PruebasOrigen(BaseServidor):
    def test_host_ajeno_rechazado(self):
        token = self.entrar()
        for host in ("evil.example", f"evil.example:{self.puerto}", "127.0.0.1", f"0.0.0.0:{self.puerto}"):
            with self.subTest(host=host):
                self.assertEqual(self.pedir("GET", "/api/estado", cookie=token, host=host).status, 403)
                self.assertEqual(self.pedir("POST", "/api/nueva", {}, cookie=token, host=host).status, 403)
                self.assertEqual(self.pedir("GET", "/entrar", host=host).status, 403)
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token, host=f"localhost:{self.puerto}").status, 200)

    def test_origin_ajeno_rechazado(self):
        token = self.entrar()
        for origen in ("http://evil.example", "null", f"http://localhost:{self.puerto}",
                       f"https://127.0.0.1:{self.puerto}"):
            with self.subTest(origen=origen):
                respuesta = self.pedir("POST", "/api/nueva", {}, cookie=token, cabeceras={"Origin": origen})
                self.assertEqual(respuesta.status, 403)
        respuesta = self.pedir("POST", "/api/entrar", {"clave": CLAVE},
                               cabeceras={"Origin": "http://evil.example"})
        self.assertEqual(respuesta.status, 403)
        respuesta = self.pedir("POST", "/api/nueva", {}, cookie=token,
                               cabeceras={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(respuesta.status, 403)
        respuesta = self.pedir("POST", "/api/nueva", {}, cookie=token,
                               cabeceras={"Origin": f"http://127.0.0.1:{self.puerto}",
                                          "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(respuesta.status, 200)

    def test_get_no_cambia_nada(self):
        token = self.entrar()
        for ruta in ("/api/nueva", "/api/mensaje", "/api/confirmar", "/api/salir", "/api/modo", "/api/entrar"):
            with self.subTest(ruta=ruta):
                respuesta = self.pedir("GET", ruta, cookie=token)
                self.assertEqual(respuesta.status, 405)
                self.assertEqual(respuesta.getheader("Allow"), "POST")
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 200)   # sigue dentro
        for metodo in ("PUT", "DELETE", "OPTIONS"):
            self.assertEqual(self.pedir(metodo, "/api/nueva", cookie=token).status, 405)

    def test_post_sin_json_rechazado(self):
        token = self.entrar()
        respuesta = self.pedir("POST", "/api/mensaje", b"texto=hola", cookie=token,
                               tipo="application/x-www-form-urlencoded")
        self.assertEqual(respuesta.status, 415)
        respuesta = self.pedir("POST", "/api/entrar", b"clave=" + CLAVE.encode(),
                               tipo="application/x-www-form-urlencoded")
        self.assertEqual(respuesta.status, 415)
        self.assertEqual(self.pedir("POST", "/api/mensaje", b"[1]", cookie=token).status, 400)
        grande = {"texto": "x" * (servidor.MAX_CUERPO + 10)}
        self.assertEqual(self.pedir("POST", "/api/mensaje", grande, cookie=token).status, 413)


class PruebasConversacion(BaseServidor):
    def test_respuesta_en_vivo_por_fragmentos(self):
        token = self.entrar()

        def conversar_falso(mensaje, sesion, al_fragmento=None, al_reiniciar=None):
            for trozo in ("Hola, ", "soy ", "Elton."):
                al_fragmento(trozo)
            return "Hola, soy Elton."

        with patch.object(elton, "conversar", side_effect=conversar_falso) as falso:
            respuesta = self.pedir("POST", "/api/mensaje", {"texto": "  ¿quién eres?  "}, cookie=token)
        self.assertEqual(respuesta.status, 200)
        self.assertTrue(respuesta.getheader("Content-Type").startswith("application/x-ndjson"))
        self.assertEqual(respuesta.getheader("Cache-Control"), "no-store")
        lineas = self.lineas(respuesta)
        self.assertEqual([l["texto"] for l in lineas if l["tipo"] == "fragmento"], ["Hola, ", "soy ", "Elton."])
        self.assertEqual(lineas[-1], {"tipo": "fin", "pendiente": False, "tipo_pendiente": None,
                                      "modo": "auto", "vencidos": []})
        self.assertEqual(falso.call_args.args[0], "¿quién eres?")
        self.assertIs(falso.call_args.args[1], self.web_de(token).sesion)
        historial = self.json_de(self.pedir("GET", "/api/historial", cookie=token))["mensajes"]
        self.assertEqual(historial, [{"rol": "tu", "texto": "¿quién eres?"},
                                     {"rol": "elton", "texto": "Hola, soy Elton."}])

    def test_fuga_de_pensamiento_manda_reinicio_y_respuesta_final_limpia(self):
        token = self.entrar()

        def conversar_falso(mensaje, sesion, al_fragmento=None, al_reiniciar=None):
            al_fragmento("Borrador.")
            al_reiniciar()
            al_fragmento("Buena.")
            return "Buena."

        with patch.object(elton, "conversar", side_effect=conversar_falso):
            lineas = self.lineas(self.pedir("POST", "/api/mensaje", {"texto": "hola"}, cookie=token))
        self.assertEqual(lineas[:4], [{"tipo": "fragmento", "texto": "Borrador."}, {"tipo": "reinicio"},
                                      {"tipo": "fragmento", "texto": "Buena."},
                                      {"tipo": "respuesta", "texto": "Buena."}])
        self.assertEqual(lineas[-1]["tipo"], "fin")
        historial = self.json_de(self.pedir("GET", "/api/historial", cookie=token))["mensajes"]
        self.assertEqual(historial[-1], {"rol": "elton", "texto": "Buena."})

    def test_app_js_entiende_reinicio_y_respuesta_final(self):
        codigo = (servidor.ESTATICO / "app.js").read_text(encoding="utf-8")
        self.assertIn('dato.tipo === "reinicio"', codigo)
        self.assertNotIn("innerHTML", codigo)

    def test_errores_amables_sin_traza(self):
        token = self.entrar()
        casos = ((elton.ErrorConversacion("No pude comunicarme con Ollama: http://127.0.0.1:11434"),
                  servidor.ERROR_MOTOR),
                 (KeyError("detalle interno"), servidor.ERROR_INESPERADO))
        for error, esperado in casos:
            with self.subTest(error=type(error).__name__):
                with patch.object(elton, "conversar", side_effect=error), \
                     patch.object(servidor.traceback, "print_exc"):
                    respuesta = self.pedir("POST", "/api/mensaje", {"texto": "hola"}, cookie=token)
                lineas = self.lineas(respuesta)
                self.assertIn({"tipo": "error", "texto": esperado}, lineas)
                self.assertEqual(lineas[-1]["tipo"], "fin")
                self.assertNotIn(b"Traceback", respuesta.cuerpo)
                self.assertNotIn(b"11434", respuesta.cuerpo)
                self.assertNotIn(b"detalle interno", respuesta.cuerpo)

    def test_comandos_como_en_la_terminal(self):
        token = self.entrar()
        with patch.object(elton, "conversar", side_effect=AssertionError("no debe conversar")):
            lineas = self.lineas(self.pedir("POST", "/api/mensaje", {"texto": "/modo profundo"}, cookie=token))
            self.assertEqual(lineas[0], {"tipo": "respuesta", "texto": "Modo profundo activado."})
            self.assertEqual(lineas[-1]["modo"], "profundo")
            lineas = self.lineas(self.pedir("POST", "/api/mensaje", {"texto": "/salir"}, cookie=token))
            self.assertIn("Cerrar sesión", lineas[0]["texto"])
        respuesta = self.pedir("POST", "/api/modo", {"modo": "rapido"}, cookie=token)
        self.assertEqual(self.json_de(respuesta)["texto"], "Modo rápido activado.")
        self.assertEqual(self.web_de(token).sesion.modo_preferido, "rapido")
        self.assertEqual(self.pedir("POST", "/api/modo", {"modo": "/olvidar 1"}, cookie=token).status, 400)

    def test_una_peticion_a_la_vez_por_sesion(self):
        token = self.entrar()
        web = self.web_de(token)
        web.bloqueo.acquire()
        try:
            for ruta, cuerpo in (("/api/mensaje", {"texto": "hola"}), ("/api/nueva", {}),
                                 ("/api/modo", {"modo": "rapido"})):
                with self.subTest(ruta=ruta):
                    respuesta = self.pedir("POST", ruta, cuerpo, cookie=token)
                    self.assertEqual(respuesta.status, 409)
                    self.assertIn("Espera", self.json_de(respuesta)["error"])
        finally:
            web.bloqueo.release()

    def test_dos_sesiones_web_no_se_mezclan(self):
        token_a, token_b = self.entrar(), self.entrar()
        self.assertNotEqual(token_a, token_b)
        sesion_a, sesion_b = self.web_de(token_a).sesion, self.web_de(token_b).sesion
        self.assertIsNot(sesion_a, sesion_b)
        self.assertNotEqual(sesion_a.id, sesion_b.id)

        def conversar_falso(mensaje, sesion, al_fragmento=None, al_reiniciar=None):
            sesion.historial.append({"role": "user", "content": mensaje})
            al_fragmento("ok")
            return "ok"

        with patch.object(elton, "conversar", side_effect=conversar_falso):
            self.pedir("POST", "/api/mensaje", {"texto": "secreto de A"}, cookie=token_a)
            self.pedir("POST", "/api/mensaje", {"texto": "mensaje de B"}, cookie=token_b)
        self.assertEqual([m["content"] for m in sesion_a.historial], ["secreto de A"])
        self.assertEqual([m["content"] for m in sesion_b.historial], ["mensaje de B"])
        visto_b = self.pedir("GET", "/api/historial", cookie=token_b).cuerpo
        self.assertNotIn("secreto de A".encode(), visto_b)
        self.pedir("POST", "/api/modo", {"modo": "profundo"}, cookie=token_a)
        self.assertIsNone(sesion_b.modo_preferido)

    def test_conversacion_nueva_crea_otra_sesion(self):
        token = self.entrar()
        anterior = self.web_de(token).sesion
        anterior.historial.append({"role": "user", "content": "algo"})
        self.assertEqual(self.pedir("POST", "/api/nueva", {}, cookie=token).status, 200)
        nueva = self.web_de(token).sesion
        self.assertIsNot(nueva, anterior)
        self.assertEqual(nueva.historial, [])
        self.assertEqual(self.json_de(self.pedir("GET", "/api/historial", cookie=token))["mensajes"], [])


class PruebasConfirmacion(BaseServidor):
    FRASE = "Recuerda que el puerto ficticio es 2222"

    def proponer(self, token):
        lineas = self.lineas(self.pedir("POST", "/api/mensaje", {"texto": self.FRASE}, cookie=token))
        self.assertIn("¿Guardo este recuerdo?", lineas[0]["texto"])
        self.assertTrue(lineas[-1]["pendiente"])

    def test_guardar_pasa_por_control_con_la_sesion_correcta(self):
        token_a, token_b = self.entrar(), self.entrar()
        self.proponer(token_a)
        id_a = self.web_de(token_a).sesion.id
        # Otra sesión no puede confirmar: no tiene nada pendiente.
        respuesta = self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token_b)
        self.assertEqual(respuesta.status, 409)
        self.assertEqual(memoria.consultar_recuerdos(), [])
        self.assertTrue(self.json_de(self.pedir("GET", "/api/estado", cookie=token_a))["pendiente"])
        with patch.object(elton.control, "confirmar", wraps=elton.control.confirmar) as confirmar:
            respuesta = self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token_a)
        self.assertEqual(respuesta.status, 200)
        datos = self.json_de(respuesta)
        self.assertIn("guardado", datos["texto"])
        self.assertFalse(datos["pendiente"])
        self.assertEqual(confirmar.call_count, 1)
        self.assertEqual(confirmar.call_args.args[1], "sí")
        self.assertEqual(confirmar.call_args.kwargs["sesion"], id_a)
        self.assertEqual(len(memoria.consultar_recuerdos()), 1)
        # Ya no queda nada pendiente: un segundo «Guardar» no hace nada.
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token_a).status, 409)

    def test_control_deniega_el_pendiente_desde_otra_sesion(self):
        token_a, token_b = self.entrar(), self.entrar()
        self.proponer(token_a)
        # Aunque alguien copiara el id pendiente a la sesión B, Control lo deniega.
        web_b = self.web_de(token_b)
        web_b.sesion.recuerdo_pendiente = self.web_de(token_a).sesion.recuerdo_pendiente
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token_b))
        self.assertIn("No guardé nada", datos["texto"])
        self.assertEqual(memoria.consultar_recuerdos(), [])
        # La sesión A conserva su confirmación.
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token_a))
        self.assertIn("guardado", datos["texto"])

    def test_no_guardar(self):
        token = self.entrar()
        self.proponer(token)
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": False}, cookie=token))
        self.assertEqual(datos["texto"], "De acuerdo, no guardé nada.")
        self.assertEqual(memoria.consultar_recuerdos(), [])
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": "sí"}, cookie=token).status, 400)


class PruebasEstado(BaseTemporal):
    def describir(self, filas, velocidades, descanso=()):
        with patch.object(motores, "estado_motores", return_value=filas), \
             patch.object(motores, "velocidad", side_effect=lambda n: velocidades.get(n)), \
             patch.object(motores, "en_descanso", side_effect=lambda n: n in descanso):
            return servidor.describir_motores(elton.Sesion())

    def test_textos_de_la_barra(self):
        filas = [("tableta", True, "disponible", True), ("s23", True, "disponible", False),
                 ("macbook", True, "reserva local", False)]
        textos, aviso = self.describir(filas, {"tableta": (11.4, 30), "s23": (2.0, 30)})
        self.assertEqual([f["texto"] for f in textos],
                         ["Tableta · 11 tok/s · en uso", "S23 · dormido (lento)", "MacBook · reserva"])
        self.assertEqual(aviso, servidor.AVISO_S23)
        textos, aviso = self.describir(filas, {"s23": (12.0, 30)})
        self.assertEqual(textos[0]["texto"], "Tableta · sin medir · en uso")
        self.assertEqual(textos[1]["texto"], "S23 · 12 tok/s")
        self.assertIsNone(aviso)
        textos, aviso = self.describir(filas, {}, descanso={"tableta"})
        self.assertEqual(textos[0]["texto"], "Tableta · en descanso · en uso")
        self.assertEqual(textos[1]["texto"], "S23 · sin medir")
        self.assertEqual(aviso, servidor.AVISO_S23)
        textos, _ = self.describir([("tableta", False, "no responde", False),
                                    ("macbook", True, "reserva local", True)], {"macbook": (7.0, 5)})
        self.assertEqual([f["texto"] for f in textos],
                         ["Tableta · no disponible", "MacBook · 7 tok/s · reserva · en uso"])

    def test_sin_s23_no_hay_aviso(self):
        _, aviso = self.describir([("macbook", True, "reserva local", True)], {})
        self.assertIsNone(aviso)


class PruebasEstadoHTTP(BaseServidor):
    def test_estado_por_http(self):
        token = self.entrar()
        datos = self.json_de(self.pedir("GET", "/api/estado", cookie=token))
        self.assertEqual(datos["motores"][0]["texto"], "MacBook · reserva")
        self.assertEqual(datos["modo"], "auto")
        self.assertFalse(datos["pendiente"])


class PruebasComandosWeb(BaseServidor):
    def test_comandos_exige_entrar(self):
        self.assertEqual(self.pedir("GET", "/api/comandos").status, 401)
        self.assertEqual(self.pedir("GET", "/api/comandos", cookie="inventado").status, 401)
        self.assertEqual(self.pedir("POST", "/api/comandos", {}).status, 405)

    def test_comandos_devuelve_la_guia_troceada_en_json(self):
        token = self.entrar()
        respuesta = self.pedir("GET", "/api/comandos", cookie=token)
        self.assertEqual(respuesta.status, 200)
        self.assertTrue(respuesta.getheader("Content-Type").startswith("application/json"))
        self.assertEqual(respuesta.getheader("Cache-Control"), "no-store")
        self.assertEqual(respuesta.getheader("X-Content-Type-Options"), "nosniff")
        datos = self.json_de(respuesta)
        titulos = [s["titulo"] for s in datos["secciones"]]
        self.assertIn("App web", titulos)
        codigos = [b["texto"] for s in datos["secciones"] for b in s["bloques"] if b["tipo"] == "codigo"]
        self.assertIn("ssh -N -L 8765:127.0.0.1:8765 usuario@100.64.0.10", codigos)
        self.assertIn("ssh tableta", codigos)
        # Ni marcas de Markdown ni comentarios: solo texto que la página pinta con textContent.
        self.assertNotIn("```", respuesta.cuerpo.decode())
        self.assertNotIn("<!--", respuesta.cuerpo.decode())

    def test_comandos_sin_guia_responde_404_amable(self):
        token = self.entrar()
        with patch.object(elton.guia_comandos, "ARCHIVO", self.dir / "no-existe.md"):
            respuesta = self.pedir("GET", "/api/comandos", cookie=token)
        self.assertEqual(respuesta.status, 404)
        self.assertIn("COMANDOS.md", self.json_de(respuesta)["error"])

    def test_pregunta_de_comandos_por_la_app_no_usa_el_modelo(self):
        token = self.entrar()
        with patch.object(elton, "conversar", side_effect=AssertionError("no debe conversar")):
            lineas = self.lineas(self.pedir("POST", "/api/mensaje",
                                            {"texto": "¿Cómo abro la terminal de la tableta?"}, cookie=token))
        self.assertEqual(lineas[0]["tipo"], "respuesta")
        self.assertIn("ssh tableta", lineas[0]["texto"])

    def test_menu_y_ayuda_tienen_comandos(self):
        html = (servidor.ESTATICO / "app.html").read_text(encoding="utf-8")
        self.assertIn('id="menu-comandos"', html)
        self.assertIn('id="comandos"', html)
        self.assertIn("/comandos", html)
        js = (servidor.ESTATICO / "app.js").read_text(encoding="utf-8")
        self.assertIn("/api/comandos", js)
        self.assertIn("navigator.clipboard", js)


class PruebasAsistenteWeb(BaseServidor):
    """Paneles, botones y banner del asistente: login, origen y siempre por Elton Control."""

    def asistente(self):
        return elton.asistente_chat.asistente

    def test_paneles_exigen_entrar_y_solo_get(self):
        for ruta in ("/api/recordatorios", "/api/notas", "/api/listas"):
            with self.subTest(ruta=ruta):
                self.assertEqual(self.pedir("GET", ruta).status, 401)
                self.assertEqual(self.pedir("GET", ruta, cookie="inventado").status, 401)
                self.assertEqual(self.pedir("POST", ruta, {}).status, 405)
        self.assertEqual(self.pedir("POST", "/api/asistente", {"accion": "hecho", "id": 1}).status, 401)
        self.assertEqual(self.pedir("GET", "/api/asistente").status, 405)

    def test_post_asistente_exige_json_y_mismo_origen(self):
        token = self.entrar()
        respuesta = self.pedir("POST", "/api/asistente", b"accion=hecho&id=1", cookie=token,
                               tipo="application/x-www-form-urlencoded")
        self.assertEqual(respuesta.status, 415)
        respuesta = self.pedir("POST", "/api/asistente", {"accion": "hecho", "id": 1}, cookie=token,
                               cabeceras={"Origin": "http://evil.example"})
        self.assertEqual(respuesta.status, 403)
        respuesta = self.pedir("POST", "/api/asistente", {"accion": "hecho", "id": 1}, cookie=token,
                               host="evil.example")
        self.assertEqual(respuesta.status, 403)
        self.assertIsNone(self.web_de(token).sesion.asistente_pendiente)

    def test_post_asistente_valida_los_datos(self):
        token = self.entrar()
        for cuerpo in ({}, {"accion": "borrar_todo", "id": 1}, {"accion": "hecho"}, {"accion": "hecho", "id": "1"},
                       {"accion": "hecho", "id": True}, {"accion": "hecho", "id": 0},
                       {"accion": "tachar", "id": 1, "lista": "../x"}, {"accion": "tachar", "id": 1},
                       {"accion": "tachar", "id": 1, "lista": "Lista de compras"},
                       {"accion": "borrar_lista", "lista": "a b"}):
            with self.subTest(cuerpo=cuerpo):
                self.assertEqual(self.pedir("POST", "/api/asistente", cuerpo, cookie=token).status, 400)

    def test_nota_por_chat_confirmar_y_panel(self):
        token = self.entrar()
        lineas = self.lineas(self.pedir("POST", "/api/mensaje", {"texto": "/nota código del portón 4321"},
                                        cookie=token))
        self.assertIn("¿Guardo esta nota?", lineas[0]["texto"])
        self.assertEqual((lineas[-1]["pendiente"], lineas[-1]["tipo_pendiente"]), (True, "asistente"))
        estado = self.json_de(self.pedir("GET", "/api/estado", cookie=token))
        self.assertEqual(estado["tipo_pendiente"], "asistente")
        self.assertEqual(self.asistente().notas(), [])
        # Otra sesión web no puede confirmarla.
        otro = self.entrar()
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=otro).status, 409)
        self.assertEqual(self.asistente().notas(), [])
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token))
        self.assertIn("Nota 1 guardada", datos["texto"])
        self.assertFalse(datos["pendiente"])
        panel = self.json_de(self.pedir("GET", "/api/notas", cookie=token))
        self.assertEqual(panel["elementos"][0]["texto"], "código del portón 4321")
        # El botón «Borrar» solo propone.
        datos = self.json_de(self.pedir("POST", "/api/asistente", {"accion": "borrar_nota", "id": 1}, cookie=token))
        self.assertIn("¿Borro la nota 1?", datos["texto"])
        self.assertEqual(datos["tipo_pendiente"], "asistente")
        self.assertEqual(len(self.asistente().notas()), 1)
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": False}, cookie=token))
        self.assertEqual(datos["texto"], "De acuerdo, no hice nada.")
        self.assertEqual(len(self.asistente().notas()), 1)

    def test_listas_y_tachar(self):
        token = self.entrar()
        self.pedir("POST", "/api/mensaje", {"texto": "/lista compras + leche, pan"}, cookie=token)
        self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token)
        panel = self.json_de(self.pedir("GET", "/api/listas", cookie=token))
        self.assertEqual(panel["elementos"], [{"nombre": "compras", "elementos": [
            {"id": 1, "texto": "leche"}, {"id": 2, "texto": "pan"}]}])
        datos = self.json_de(self.pedir("POST", "/api/asistente", {"accion": "tachar", "id": 2, "lista": "compras"},
                                        cookie=token))
        self.assertIn("¿Quito el elemento 2", datos["texto"])
        self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token)
        self.assertEqual([e["texto"] for e in self.asistente().listas()["compras"]], ["leche"])

    def test_banner_de_vencidos_y_boton_hecho(self):
        from datetime import datetime, timedelta  # noqa: PLC0415
        zona = elton.asistente_chat.fechas.ZONA
        pasado = (datetime.now(zona) - timedelta(minutes=2)).replace(microsecond=0).isoformat()
        self.asistente().crear_recordatorio("regar las plantas", pasado)
        token = self.entrar()
        estado = self.json_de(self.pedir("GET", "/api/estado", cookie=token))
        self.assertEqual([v["texto"] for v in estado["vencidos"]], ["regar las plantas"])
        self.assertEqual(self.json_de(self.pedir("GET", "/api/historial", cookie=token))["vencidos"][0]["id"], 1)
        panel = self.json_de(self.pedir("GET", "/api/recordatorios", cookie=token))
        self.assertTrue(panel["elementos"][0]["vencido"])
        datos = self.json_de(self.pedir("POST", "/api/asistente", {"accion": "hecho", "id": 1}, cookie=token))
        self.assertIn("¿Marco como hecho el recordatorio 1?", datos["texto"])
        self.assertEqual(len(self.asistente().vencidos()), 1)    # aún no: falta confirmar
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token))
        self.assertIn("Hecho", datos["texto"])
        self.assertEqual(self.json_de(self.pedir("GET", "/api/estado", cookie=token))["vencidos"], [])

    def test_conversacion_nueva_descarta_la_propuesta(self):
        token = self.entrar()
        self.pedir("POST", "/api/mensaje", {"texto": "/nota x"}, cookie=token)
        self.pedir("POST", "/api/nueva", {}, cookie=token)
        self.assertFalse(self.json_de(self.pedir("GET", "/api/estado", cookie=token))["pendiente"])
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token).status, 409)
        self.assertEqual(self.asistente().notas(), [])

    def test_pagina_tiene_paneles_sin_html_dinamico(self):
        html = (servidor.ESTATICO / "app.html").read_text(encoding="utf-8")
        for id_ in ("menu-recordatorios", "menu-notas", "menu-listas", "panel", "vencidos"):
            self.assertIn(f'id="{id_}"', html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("onclick", html)
        js = (servidor.ESTATICO / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("insertAdjacentHTML", js)
        for ruta in ("/api/asistente", '"/api/" + tipo'):
            self.assertIn(ruta, js)

    def test_app_js_no_tapa_la_ultima_respuesta_con_la_barra(self):
        # Comprobado en el navegador: al aparecer «Confirmar/Cancelar» la zona de
        # la conversación encoge y la propuesta quedaba tapada. Ahora la vista
        # sigue al final si el dueño estaba al final.
        js = (servidor.ESTATICO / "app.js").read_text(encoding="utf-8")
        self.assertIn("new ResizeObserver(", js)
        self.assertIn("if (pegadoAbajo) bajar();", js)


class AyudasConversaciones:
    def conversar_falso(self, mensaje, sesion, al_fragmento=None, al_reiniciar=None):
        sesion.historial.append({"role": "user", "content": mensaje})
        al_fragmento("ok")
        return "ok"

    def lista(self, token):
        return self.json_de(self.pedir("GET", "/api/conversaciones", cookie=token))

    def nueva(self, token):
        return self.pedir("POST", "/api/conversaciones", {}, cookie=token)

    def mensaje(self, token, texto, conversacion=None):
        cuerpo = {"texto": texto}
        if conversacion:
            cuerpo["conversacion"] = conversacion
        return self.lineas(self.pedir("POST", "/api/mensaje", cuerpo, cookie=token))


class PruebasConversaciones(AyudasConversaciones, BaseServidor):
    """Hasta 3 conversaciones por sesión web, cada una con su Sesion de Elton."""

    def test_al_entrar_hay_una_conversacion_activa(self):
        token = self.entrar()
        datos = self.lista(token)
        self.assertEqual(datos["maximo"], 3)
        [conversacion] = datos["conversaciones"]
        self.assertRegex(conversacion["id"], r"^[0-9a-f]{16}$")
        self.assertEqual(datos["conversacion"], conversacion["id"])
        self.assertEqual((conversacion["titulo"], conversacion["activa"], conversacion["pendiente"]),
                         ("Conversación nueva", True, False))
        historial = self.json_de(self.pedir("GET", "/api/historial", cookie=token))
        self.assertEqual(historial["conversacion"], conversacion["id"])
        estado = self.json_de(self.pedir("GET", "/api/estado", cookie=token))
        self.assertEqual(estado["conversaciones"], datos["conversaciones"])

    def test_limite_de_tres_y_nunca_cierra_una_sola(self):
        token = self.entrar()
        for _ in range(2):
            self.assertEqual(self.nueva(token).status, 200)
        antes = self.lista(token)
        self.assertEqual(len(antes["conversaciones"]), 3)
        respuesta = self.nueva(token)
        self.assertEqual(respuesta.status, 409)
        datos = self.json_de(respuesta)
        self.assertTrue(datos["lleno"])
        self.assertIn("Cierra una", datos["error"])
        self.assertEqual(datos["conversaciones"], antes["conversaciones"])
        self.assertEqual(self.lista(token), antes)

    def test_historiales_aislados_titulo_y_cambio(self):
        token = self.entrar()
        primera = self.lista(token)["conversacion"]
        with patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "  ¿Qué tiempo\u202e hará\n mañana en Montevideo por la tarde y noche?")
            segunda = self.json_de(self.nueva(token))["conversacion"]
            self.assertNotEqual(primera, segunda)
            self.mensaje(token, "secreto de la segunda")
        web = self.web_de(token)
        sesion_1, sesion_2 = web.conversaciones[primera].sesion, web.conversaciones[segunda].sesion
        self.assertNotEqual(sesion_1.id, sesion_2.id)
        self.assertEqual([m["content"] for m in sesion_2.historial], ["secreto de la segunda"])
        self.assertNotIn("secreto", json.dumps(sesion_1.historial))
        historial = self.json_de(self.pedir("GET", "/api/historial", cookie=token))
        self.assertEqual(historial["conversacion"], segunda)
        self.assertEqual(historial["mensajes"][0]["texto"], "secreto de la segunda")
        respuesta = self.pedir("POST", "/api/conversaciones/activar", {"id": primera}, cookie=token)
        self.assertEqual(respuesta.status, 200)
        historial = self.json_de(self.pedir("GET", "/api/historial", cookie=token))
        self.assertEqual(historial["conversacion"], primera)
        self.assertNotIn("secreto", json.dumps(historial["mensajes"]))
        titulos = {c["id"]: c["titulo"] for c in historial["conversaciones"]}
        self.assertEqual(titulos[primera], "¿Qué tiempo hará mañana en Montevideo…")
        self.assertEqual(titulos[segunda], "secreto de la segunda")
        # El modo (y el motor) es de cada conversación.
        self.pedir("POST", "/api/modo", {"modo": "profundo"}, cookie=token)
        self.assertEqual(sesion_1.modo_preferido, "profundo")
        self.assertIsNone(sesion_2.modo_preferido)

    def test_titulo_automatico_limpio(self):
        self.assertEqual(servidor.titulo_desde("  hola\u202e\n\tmundo\x00 "), "hola mundo")
        self.assertEqual(servidor.titulo_desde("x" * 100), "x" * 39 + "…")
        self.assertEqual(servidor.titulo_desde("\u200b \n"), servidor.TITULO_INICIAL)
        self.assertLessEqual(len(servidor.titulo_desde("palabra " * 30)), servidor.LARGO_TITULO + 1)

    def test_confirmacion_queda_en_su_conversacion(self):
        token = self.entrar()
        conversacion_a = self.lista(token)["conversacion"]
        lineas = self.mensaje(token, "/nota código ficticio 1234")
        self.assertEqual(lineas[-1]["tipo_pendiente"], "asistente")
        conversacion_b = self.json_de(self.nueva(token))["conversacion"]
        resumen = {c["id"]: c["pendiente"] for c in self.lista(token)["conversaciones"]}
        self.assertEqual(resumen, {conversacion_a: True, conversacion_b: False})
        # Desde la conversación B (activa o nombrada) no se confirma lo de A.
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token).status, 409)
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True, "conversacion": conversacion_b},
                                    cookie=token).status, 409)
        # Ni copiando el id pendiente: Control solo acepta la Sesion que lo creó.
        web = self.web_de(token)
        sesion_a, sesion_b = web.conversaciones[conversacion_a].sesion, web.conversaciones[conversacion_b].sesion
        sesion_b.asistente_pendiente = sesion_a.asistente_pendiente
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token))
        self.assertIn("No hice nada", datos["texto"])
        self.assertEqual(elton.asistente_chat.asistente.notas(), [])
        # En su conversación sí, aunque no sea la activa.
        datos = self.json_de(self.pedir("POST", "/api/confirmar", {"guardar": True, "conversacion": conversacion_a},
                                        cookie=token))
        self.assertIn("Nota 1 guardada", datos["texto"])
        self.assertEqual(self.lista(token)["conversacion"], conversacion_b)

    def test_ids_validados_y_de_la_propia_sesion(self):
        token, otro = self.entrar(), self.entrar()
        ajena = self.lista(otro)["conversacion"]
        for ruta in ("/api/conversaciones/activar", "/api/conversaciones/cerrar"):
            for cuerpo, codigo in (({}, 400), ({"id": 1}, 400), ({"id": "../../datos"}, 400),
                                   ({"id": "A" * 16}, 400), ({"id": "0" * 16}, 404), ({"id": ajena}, 404)):
                with self.subTest(ruta=ruta, cuerpo=cuerpo):
                    self.assertEqual(self.pedir("POST", ruta, cuerpo, cookie=token).status, codigo)
        for cuerpo, codigo in (({"texto": "hola", "conversacion": "../x"}, 400),
                               ({"texto": "hola", "conversacion": ajena}, 404)):
            with self.subTest(cuerpo=cuerpo):
                self.assertEqual(self.pedir("POST", "/api/mensaje", cuerpo, cookie=token).status, codigo)
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True, "conversacion": ajena},
                                    cookie=token).status, 404)
        # La otra sesión sigue intacta.
        self.assertEqual(self.lista(otro)["conversaciones"][0]["id"], ajena)

    def test_exigen_entrar_json_y_mismo_origen(self):
        token = self.entrar()
        conversacion = self.lista(token)["conversacion"]
        self.assertEqual(self.pedir("GET", "/api/conversaciones").status, 401)
        for ruta in ("/api/conversaciones", "/api/conversaciones/activar", "/api/conversaciones/cerrar"):
            with self.subTest(ruta=ruta):
                self.assertEqual(self.pedir("POST", ruta, {"id": conversacion}).status, 401)
                self.assertEqual(self.pedir("POST", ruta, {"id": conversacion}, cookie=token,
                                            cabeceras={"Origin": "http://evil.example"}).status, 403)
                self.assertEqual(self.pedir("POST", ruta, {"id": conversacion}, cookie=token,
                                            cabeceras={"Sec-Fetch-Site": "cross-site"}).status, 403)
                self.assertEqual(self.pedir("POST", ruta, {"id": conversacion}, cookie=token,
                                            host="evil.example").status, 403)
                self.assertEqual(self.pedir("POST", ruta, b"id=x", cookie=token,
                                            tipo="application/x-www-form-urlencoded").status, 415)
        for ruta in ("/api/conversaciones/activar", "/api/conversaciones/cerrar"):
            self.assertEqual(self.pedir("GET", ruta, cookie=token).status, 405)
        self.assertEqual(self.lista(token)["conversaciones"][0]["id"], conversacion)
        self.assertEqual(len(self.lista(token)["conversaciones"]), 1)

    def test_cerrar_borra_su_historial_y_su_pendiente(self):
        token = self.entrar()
        primera = self.lista(token)["conversacion"]
        with patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "la primera")
            segunda = self.json_de(self.nueva(token))["conversacion"]
            self.mensaje(token, "/nota pendiente de la segunda")
            tercera = self.json_de(self.nueva(token))["conversacion"]
        self.pedir("POST", "/api/conversaciones/activar", {"id": segunda}, cookie=token)
        respuesta = self.pedir("POST", "/api/conversaciones/cerrar", {"id": segunda}, cookie=token)
        self.assertEqual(respuesta.status, 200)
        datos = self.json_de(respuesta)
        self.assertEqual([c["id"] for c in datos["conversaciones"]], [primera, tercera])
        self.assertEqual(datos["conversacion"], tercera)   # la usada más recientemente
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True, "conversacion": segunda},
                                    cookie=token).status, 404)
        self.assertEqual(elton.asistente_chat.asistente.notas(), [])
        # Ocupada (respondiendo): no se cierra.
        web = self.web_de(token)
        web.conversaciones[primera].bloqueo.acquire()
        try:
            respuesta = self.pedir("POST", "/api/conversaciones/cerrar", {"id": primera}, cookie=token)
            self.assertEqual(respuesta.status, 409)
        finally:
            web.conversaciones[primera].bloqueo.release()
        # Cerrar todas deja siempre una vacía.
        for identificador in (primera, tercera):
            self.assertEqual(self.pedir("POST", "/api/conversaciones/cerrar", {"id": identificador},
                                        cookie=token).status, 200)
        [ultima] = self.lista(token)["conversaciones"]
        self.assertNotIn(ultima["id"], {primera, segunda, tercera})
        self.assertEqual(self.json_de(self.pedir("GET", "/api/historial", cookie=token))["mensajes"], [])

    def test_pagina_tiene_fila_y_panel_de_conversaciones(self):
        html = (servidor.ESTATICO / "app.html").read_text(encoding="utf-8")
        for id_ in ("conversaciones", "menu-conversaciones", "panel-conversaciones", "menu-anteriores",
                    "panel-anteriores"):
            self.assertIn(f'id="{id_}"', html)
        js = (servidor.ESTATICO / "app.js").read_text(encoding="utf-8")
        for texto in ("/api/conversaciones/activar", "/api/conversaciones/cerrar", "conversacion: conversacionActual",
                      "/api/conversaciones/reabrir", "confirmo: true", "/api/conversaciones/anteriores"):
            self.assertIn(texto, js)
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("confirm(", js.replace("confirmar(", ""))   # sin diálogos nativos


class PruebasPersistencia(AyudasConversaciones, BaseServidor):
    """Sesiones y conversaciones sobreviven a un reinicio; cerrar guarda, borrar pide confirmación."""

    def reiniciar(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.hilo.join(5)
        self.servidor = servidor.Servidor(0, archivo_clave=self.archivo_clave)
        self.puerto = self.servidor.app.puerto
        self.hilo = threading.Thread(target=self.servidor.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.hilo.start()

    def permisos(self, ruta):
        return stat.S_IMODE(ruta.stat().st_mode)

    def test_la_sesion_sobrevive_al_reinicio_y_solo_se_guarda_la_huella(self):
        token = self.entrar()
        archivo = self.dir / "web" / "sesiones.json"
        contenido = archivo.read_text()
        self.assertNotIn(token, contenido)
        self.assertIn(servidor._huella_token(token), contenido)
        self.assertEqual(self.permisos(archivo), 0o600)
        self.assertEqual(self.permisos(archivo.parent), 0o700)
        self.reiniciar()
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 200)
        self.assertEqual(self.pedir("GET", "/", cookie=token).status, 200)
        # Cerrar sesión la revoca también en disco.
        self.pedir("POST", "/api/salir", {}, cookie=token)
        self.assertNotIn(servidor._huella_token(token), archivo.read_text())
        self.reiniciar()
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)

    def test_tras_el_reinicio_siguen_valiendo_los_limites_de_tiempo(self):
        token = self.entrar()
        self.reiniciar()
        ahora = servidor._ahora()
        with patch.object(servidor, "_ahora", return_value=ahora + servidor.INACTIVIDAD_S + 1):
            self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)
        token = self.entrar()
        datos = json.loads((self.dir / "web" / "sesiones.json").read_text())
        for item in datos["sesiones"]:
            item["creada"] -= servidor.DURACION_MAXIMA_S + 10
        (self.dir / "web" / "sesiones.json").write_text(json.dumps(datos))
        self.reiniciar()
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)

    def test_archivo_de_sesiones_inseguro_o_raro_se_ignora(self):
        token = self.entrar()
        archivo = self.dir / "web" / "sesiones.json"
        os.chmod(archivo, 0o644)
        with patch.object(servidor, "_log") as log:
            self.reiniciar()
        self.assertTrue(log.called)
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)
        archivo.unlink()
        archivo.write_text(json.dumps({"sesiones": [{"huella": "../x", "creada": 1, "ultimo_uso": 1}, 7]}))
        os.chmod(archivo, 0o600)
        self.reiniciar()
        self.assertEqual(self.servidor.app._sesiones, {})

    def test_conversaciones_abiertas_vuelven_tras_el_reinicio_sin_pendientes(self):
        token = self.entrar()
        with patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "hablemos del jardín")
            segunda = self.json_de(self.nueva(token))["conversacion"]
            self.mensaje(token, "/nota pendiente que no debe sobrevivir")
        antes = self.lista(token)
        archivos = list((self.dir / "web" / "conversaciones").glob("*.json"))
        self.assertEqual(len(archivos), 2)
        for archivo in archivos:
            self.assertEqual(self.permisos(archivo), 0o600)
        self.assertEqual(self.permisos(archivos[0].parent), 0o700)
        self.reiniciar()
        despues = self.lista(token)
        self.assertEqual([c["id"] for c in despues["conversaciones"]], [c["id"] for c in antes["conversaciones"]])
        self.assertEqual(despues["conversacion"], segunda)
        self.assertFalse(any(c["pendiente"] for c in despues["conversaciones"]))
        self.assertEqual(self.pedir("POST", "/api/confirmar", {"guardar": True}, cookie=token).status, 409)
        self.assertEqual(elton.asistente_chat.asistente.notas(), [])
        historial = self.json_de(self.pedir("GET", "/api/historial", cookie=token))
        self.assertEqual(historial["mensajes"][0]["texto"], "/nota pendiente que no debe sobrevivir")
        # El modelo recibe lo hablado para continuar (sin los comandos).
        web = self.web_de(token)
        primera = next(c for c in web.conversaciones.values() if c.id != segunda)
        self.assertEqual(primera.sesion.historial, [{"role": "user", "content": "hablemos del jardín"},
                                                    {"role": "assistant", "content": "ok"}])
        self.assertEqual(web.conversaciones[segunda].sesion.historial, [])

    def test_cerrar_guarda_en_anteriores_ver_y_continuar(self):
        token = self.entrar()
        with patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "receta de pan")
        primera = self.lista(token)["conversacion"]
        self.pedir("POST", "/api/conversaciones/cerrar", {"id": primera}, cookie=token)
        anteriores = self.json_de(self.pedir("GET", "/api/conversaciones/anteriores", cookie=token))["anteriores"]
        self.assertEqual([(c["id"], c["titulo"], c["mensajes"]) for c in anteriores], [(primera, "receta de pan", 2)])
        vista = self.json_de(self.pedir("GET", f"/api/conversaciones/ver?id={primera}", cookie=token))
        self.assertEqual(vista["mensajes"][0], {"rol": "tu", "texto": "receta de pan"})
        for ruta in ("/api/conversaciones/ver", "/api/conversaciones/ver?id=../../clave",
                     "/api/conversaciones/ver?id=" + "A" * 16):
            self.assertEqual(self.pedir("GET", ruta, cookie=token).status, 400)
        self.assertEqual(self.pedir("GET", "/api/conversaciones/ver?id=" + "0" * 16, cookie=token).status, 404)
        # Continuar: vuelve a estar abierta y activa, con su historial.
        respuesta = self.pedir("POST", "/api/conversaciones/reabrir", {"id": primera}, cookie=token)
        self.assertEqual(respuesta.status, 200)
        self.assertEqual(self.json_de(respuesta)["conversacion"], primera)
        self.assertEqual(len(self.lista(token)["conversaciones"]), 2)
        self.assertEqual(self.json_de(self.pedir("GET", "/api/conversaciones/anteriores", cookie=token))["anteriores"], [])
        # Abierta: no se puede leer como anterior ni abrir desde otra sesión.
        self.assertEqual(self.pedir("GET", f"/api/conversaciones/ver?id={primera}", cookie=token).status, 409)
        otro = self.entrar()
        self.assertEqual(self.pedir("POST", "/api/conversaciones/reabrir", {"id": primera}, cookie=otro).status, 409)

    def test_reabrir_cuenta_para_el_limite_de_tres(self):
        token = self.entrar()
        with patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "la vieja")
            vieja = self.lista(token)["conversacion"]
            self.nueva(token)
            self.pedir("POST", "/api/conversaciones/cerrar", {"id": vieja}, cookie=token)
            self.nueva(token)
            self.nueva(token)
        self.assertEqual(len(self.lista(token)["conversaciones"]), 3)
        respuesta = self.pedir("POST", "/api/conversaciones/reabrir", {"id": vieja}, cookie=token)
        self.assertEqual(respuesta.status, 409)
        self.assertTrue(self.json_de(respuesta)["lleno"])
        self.assertEqual(len(self.lista(token)["conversaciones"]), 3)

    def test_borrar_solo_con_confirmacion_y_solo_las_cerradas(self):
        token = self.entrar()
        with patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "para borrar")
        identificador = self.lista(token)["conversacion"]
        archivo = self.dir / "web" / "conversaciones" / f"{identificador}.json"
        self.assertEqual(self.pedir("POST", "/api/conversaciones/borrar", {"id": identificador, "confirmo": True},
                                    cookie=token).status, 409)   # abierta
        self.pedir("POST", "/api/conversaciones/cerrar", {"id": identificador}, cookie=token)
        for cuerpo in ({"id": identificador}, {"id": identificador, "confirmo": "sí"}):
            self.assertEqual(self.pedir("POST", "/api/conversaciones/borrar", cuerpo, cookie=token).status, 400)
        self.assertTrue(archivo.exists())
        for cuerpo, codigo in (({"id": "../sesiones", "confirmo": True}, 400),
                               ({"id": "0" * 16, "confirmo": True}, 404)):
            self.assertEqual(self.pedir("POST", "/api/conversaciones/borrar", cuerpo, cookie=token).status, codigo)
        self.assertEqual(self.pedir("POST", "/api/conversaciones/borrar", {"id": identificador, "confirmo": True},
                                    cookie=token, cabeceras={"Origin": "http://evil.example"}).status, 403)
        self.assertEqual(self.pedir("POST", "/api/conversaciones/borrar", {"id": identificador, "confirmo": True}).status,
                         401)
        respuesta = self.pedir("POST", "/api/conversaciones/borrar", {"id": identificador, "confirmo": True}, cookie=token)
        self.assertEqual(respuesta.status, 200)
        self.assertFalse(archivo.exists())
        self.assertTrue((self.dir / "web" / "sesiones.json").exists())

    def test_topes_con_mensaje_claro_y_sin_borrar_nada(self):
        token = self.entrar()
        with patch.object(servidor, "MAX_MENSAJES_CONVERSACION", 2), \
             patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "uno")
            respuesta = self.pedir("POST", "/api/mensaje", {"texto": "dos"}, cookie=token)
            self.assertEqual(respuesta.status, 409)
            self.assertIn("Empieza una conversación nueva", self.json_de(respuesta)["error"])
        self.assertEqual(len(self.json_de(self.pedir("GET", "/api/historial", cookie=token))["mensajes"]), 2)
        with patch.object(servidor, "MAX_CONVERSACIONES_GUARDADAS", 1):
            respuesta = self.nueva(token)
            self.assertEqual(respuesta.status, 409)
            datos = self.json_de(respuesta)
            self.assertTrue(datos["tope"])
            self.assertIn("Conversaciones anteriores", datos["error"])
        self.assertEqual(len(list((self.dir / "web" / "conversaciones").glob("*.json"))), 1)

    def test_vaciar_con_api_nueva_guarda_la_anterior(self):
        token = self.entrar()
        with patch.object(elton, "conversar", side_effect=self.conversar_falso):
            self.mensaje(token, "antes de vaciar")
        vieja = self.lista(token)["conversacion"]
        self.pedir("POST", "/api/nueva", {}, cookie=token)
        self.assertNotEqual(self.lista(token)["conversacion"], vieja)
        anteriores = self.json_de(self.pedir("GET", "/api/conversaciones/anteriores", cookie=token))["anteriores"]
        self.assertEqual([c["id"] for c in anteriores], [vieja])


class PruebasEstaticos(BaseServidor):
    def test_estaticos_con_cabeceras_estrictas(self):
        for ruta, tipo in (("/entrar", "text/html"), ("/estatico/app.js", "text/javascript"),
                           ("/estatico/estilo.css", "text/css"), ("/sw.js", "text/javascript"),
                           ("/manifest.webmanifest", "application/manifest+json"),
                           ("/estatico/icono-192.png", "image/png"), ("/estatico/icono.svg", "image/svg+xml")):
            with self.subTest(ruta=ruta):
                respuesta = self.pedir("GET", ruta)
                self.assertEqual(respuesta.status, 200)
                self.assertTrue(respuesta.getheader("Content-Type").startswith(tipo))
                csp = respuesta.getheader("Content-Security-Policy")
                self.assertIn("default-src 'self'", csp)
                self.assertIn("script-src 'self'", csp)
                self.assertNotIn("unsafe-inline", csp)
                self.assertEqual(respuesta.getheader("X-Content-Type-Options"), "nosniff")
                self.assertEqual(respuesta.getheader("Referrer-Policy"), "no-referrer")
                self.assertNotIn("Python", respuesta.getheader("Server"))

    def test_paginas_sin_scripts_en_linea_ni_recursos_externos(self):
        for archivo in servidor.ESTATICO.iterdir():
            if archivo.suffix in {".html", ".js", ".css", ".webmanifest"}:
                texto = archivo.read_text(encoding="utf-8")
                with self.subTest(archivo=archivo.name):
                    self.assertNotRegex(texto, r"https?://(?!www\.w3\.org)")
                    if archivo.suffix == ".html":
                        self.assertNotRegex(texto, r"<script(?![^>]*\bsrc=)")
                        self.assertNotRegex(texto, r"\son[a-z]+=")
                    if archivo.suffix == ".js":
                        self.assertNotIn("innerHTML", texto)

    def test_ruta_transversal_bloqueada(self):
        for ruta in ("/estatico/../servidor.py", "/estatico/..%2fservidor.py", "/estatico/%2e%2e/clave.py",
                     "/estatico/.%2e/servidor.py", "/estatico/", "/estatico/.oculto",
                     "/estatico/sub/app.js", "/estatico/..", "/estatico/app.js%00.png",
                     "/../../etc/passwd", "/estatico//etc/passwd", "/servidor.py"):
            with self.subTest(ruta=ruta):
                respuesta = self.pedir("GET", ruta)
                self.assertEqual(respuesta.status, 404)
                self.assertNotIn(b"import", respuesta.cuerpo)


class PruebasArranque(BaseTemporal):
    def test_main_sin_clave_no_arranca_ni_activa_metricas(self):
        with patch("builtins.print"), patch.object(metricas, "ACTIVAS", False), \
             patch.object(motores, "SONDEO_ACTIVO", False), \
             patch.object(servidor, "Servidor", side_effect=AssertionError("no debe arrancar")):
            self.assertEqual(servidor.main([]), 1)
            self.assertFalse(metricas.ACTIVAS)
            self.assertFalse(motores.SONDEO_ACTIVO)

    def test_solo_escucha_en_127_0_0_1(self):
        self.assertEqual(servidor.DIRECCION, "127.0.0.1")
        clave_web.guardar(clave_web.crear_huella(CLAVE))
        instancia = servidor.Servidor(0, archivo_clave=self.archivo_clave)
        try:
            self.assertEqual(instancia.server_address[0], "127.0.0.1")
        finally:
            instancia.server_close()


if __name__ == "__main__":
    unittest.main()


class PruebasCambioDeClave(BaseServidor):
    def test_cambiar_la_contrasena_cierra_todas_las_sesiones(self):
        uno, dos = self.entrar(), self.entrar()
        self.assertEqual(self.pedir("GET", "/api/estado", cookie=uno).status, 200)
        clave_web.guardar(clave_web.crear_huella("otra-clave-distinta-456"))
        for token in (uno, dos):
            self.assertEqual(self.pedir("GET", "/api/estado", cookie=token).status, 401)
        self.assertEqual(len(self.servidor.app._sesiones), 0)
        # Con la nueva contraseña se entra normal; la vieja ya no sirve.
        self.assertEqual(self.pedir("POST", "/api/entrar", {"clave": CLAVE}).status, 401)
        self.assertEqual(self.pedir("POST", "/api/entrar", {"clave": "otra-clave-distinta-456"}).status, 200)

    def test_sesiones_guardadas_sobreviven_al_reinicio_y_las_antiguas_valen(self):
        token = self.entrar()
        archivo = self.servidor.app.archivo_sesiones
        datos = almacen.leer(archivo)
        self.assertEqual(len(datos["sesiones"][0]["clave"]), 16)
        # Archivo de antes del cambio (sin «clave»): sigue valiendo con la contraseña actual.
        del datos["sesiones"][0]["clave"]
        almacen.escribir(archivo, datos)
        app = servidor.Aplicacion(self.puerto, archivo_clave=self.archivo_clave)
        self.assertIsNotNone(app.buscar_sesion(token))
