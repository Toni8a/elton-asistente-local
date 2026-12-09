"""Pruebas de los avisos al teléfono (nucleo/avisos.py).

Sin red real: el «servidor ntfy» es un servidor HTTP simulado en 127.0.0.1
dentro de la propia prueba. Nunca tocan ~/elton/datos ni ~/.config/elton.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import asistente  # noqa: E402
import avisos  # noqa: E402
import fechas  # noqa: E402

ZONA = fechas.ZONA
TEMA = "tema_secreto_de_prueba_1234567890"
DIRECTORIO_REAL = Path.home() / "elton" / "datos" / "asistente"


class ServidorSimulado:
    """Imita a ntfy: guarda lo que recibe y responde con el código indicado."""

    def __init__(self, codigo=200, redirigir_a=None):
        self.recibidos = []
        exterior = self

        class Manejador(BaseHTTPRequestHandler):
            def do_POST(self):
                largo = int(self.headers.get("Content-Length", 0))
                exterior.recibidos.append({"ruta": self.path, "cabeceras": dict(self.headers),
                                           "cuerpo": self.rfile.read(largo).decode("utf-8")})
                if redirigir_a:
                    self.send_response(307)
                    self.send_header("Location", redirigir_a)
                else:
                    self.send_response(codigo)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args):
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Manejador)
        self.puerto = self.http.server_address[1]
        self.hilo = threading.Thread(target=self.http.serve_forever, args=(0.05,), daemon=True)
        self.hilo.start()

    def cerrar(self):
        self.http.shutdown()
        self.http.server_close()


class BaseAvisos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="elton-avisos-")
        self.dir = Path(self.tmp.name)
        self.parches = [patch.object(asistente, "DIRECTORIO", self.dir / "asistente"),
                        patch.object(avisos, "CONFIG", self.dir / "no-existe.json"),
                        patch.object(avisos, "PAUSA_REINTENTO_S", 0),
                        patch.object(avisos, "_log")]
        for parche in self.parches:
            parche.start()
        self.assertNotEqual(Path(asistente.DIRECTORIO), DIRECTORIO_REAL)
        self.servidor = None

    def tearDown(self):
        for parche in reversed(self.parches):
            parche.stop()
        if self.servidor:
            self.servidor.cerrar()
        self.tmp.cleanup()

    def escribir_config(self, datos, permisos=0o600):
        archivo = self.dir / "avisos.json"
        archivo.write_text(json.dumps(datos), encoding="utf-8")
        os.chmod(archivo, permisos)
        return archivo

    def con_servidor(self, **opciones):
        self.servidor = ServidorSimulado(**opciones)
        return self.escribir_config({"url": f"http://127.0.0.1:{self.servidor.puerto}", "tema": TEMA})


class PruebasConfig(BaseAvisos):
    def test_sin_archivo_no_hace_nada(self):
        self.assertIsNone(avisos.leer_config())
        asistente.crear_recordatorio("regar", (datetime.now(ZONA) - timedelta(minutes=1)).isoformat())
        self.assertEqual(avisos.Vigilante().revisar(), 0)
        self.assertFalse((self.dir / "asistente" / avisos.ESTADO).exists())

    def test_hosts_permitidos(self):
        for host in ("127.0.0.1", "100.64.0.10", "100.64.0.1", "100.127.255.254"):
            self.assertTrue(avisos.host_permitido(host), host)
        for host in ("ntfy.sh", "localhost", "192.0.2.19", "10.0.0.1", "100.128.0.1",
                     "100.63.255.255", "8.8.8.8", "0.0.0.0", "", None, "::1", "127.0.0.2"):
            self.assertFalse(avisos.host_permitido(host), host)

    def test_urls_rechazadas(self):
        malas = ["https://ntfy.sh", "http://ntfy.sh.100.64.0.10.nip.io", "ftp://127.0.0.1",
                 "http://127.0.0.1:2586/otro", "http://user:x@127.0.0.1:2586", "http://127.0.0.1:2586?x=1",
                 "http://127.0.0.1:99999", "http://192.0.2.19:2586", 5, None]
        for url in malas:
            with self.assertRaises(avisos.ErrorConfig, msg=url):
                avisos.validar_config({"url": url, "tema": TEMA})

    def test_tema_y_token(self):
        for tema in ("corto", "con espacio 1234567890", "a/b_1234567890123456", "x" * 65, None):
            with self.assertRaises(avisos.ErrorConfig):
                avisos.validar_config({"url": "http://127.0.0.1:2586", "tema": tema})
        with self.assertRaises(avisos.ErrorConfig):
            avisos.validar_config({"url": "http://127.0.0.1:2586", "tema": TEMA, "token": "sin-prefijo"})
        config = avisos.validar_config({"url": "http://100.64.0.10:2586/", "tema": TEMA,
                                        "token": "tk_abc123"})
        self.assertEqual(config["url_tema"], f"http://100.64.0.10:2586/{TEMA}")

    def test_el_error_nunca_muestra_el_tema(self):
        try:
            avisos.validar_config({"url": "https://ntfy.sh", "tema": TEMA})
        except avisos.ErrorConfig as error:
            self.assertNotIn(TEMA, str(error))

    def test_permisos_abiertos_se_rechazan(self):
        archivo = self.escribir_config({"url": "http://127.0.0.1:2586", "tema": TEMA}, permisos=0o644)
        with self.assertRaises(avisos.ErrorConfig):
            avisos.leer_config(archivo)
        os.chmod(archivo, 0o600)
        self.assertIsNotNone(avisos.leer_config(archivo))

    def test_enlace_simbolico_se_rechaza(self):
        real = self.escribir_config({"url": "http://127.0.0.1:2586", "tema": TEMA})
        enlace = self.dir / "enlace.json"
        enlace.symlink_to(real)
        with self.assertRaises(avisos.ErrorConfig):
            avisos.leer_config(enlace)

    def test_json_danado(self):
        archivo = self.dir / "avisos.json"
        archivo.write_text("{no es json", encoding="utf-8")
        os.chmod(archivo, 0o600)
        with self.assertRaises(avisos.ErrorConfig):
            avisos.leer_config(archivo)
        # El vigilante no se cae: solo no avisa.
        self.assertEqual(avisos.Vigilante(archivo).revisar(), 0)


class PruebasEnvio(BaseAvisos):
    def test_publica_titulo_prioridad_y_texto(self):
        archivo = self.con_servidor()
        config = avisos.leer_config(archivo)
        self.assertTrue(avisos.publicar(config, "Elton: recordatorio", "llamar al dentista ñ"))
        recibido = self.servidor.recibidos[0]
        self.assertEqual(recibido["ruta"], f"/{TEMA}")
        self.assertEqual(recibido["cuerpo"], "llamar al dentista ñ")
        self.assertEqual(recibido["cabeceras"]["Title"], "Elton: recordatorio")
        self.assertEqual(recibido["cabeceras"]["Priority"], "high")
        self.assertNotIn("Authorization", recibido["cabeceras"])

    def test_token_va_como_bearer(self):
        self.servidor = ServidorSimulado()
        archivo = self.escribir_config({"url": f"http://127.0.0.1:{self.servidor.puerto}", "tema": TEMA,
                                        "token": "tk_prueba"})
        self.assertTrue(avisos.publicar(avisos.leer_config(archivo), "t", "m"))
        self.assertEqual(self.servidor.recibidos[0]["cabeceras"]["Authorization"], "Bearer tk_prueba")

    def test_no_sigue_redirecciones(self):
        destino = ServidorSimulado()
        try:
            archivo = self.con_servidor(redirigir_a=f"http://127.0.0.1:{destino.puerto}/fuera")
            self.assertFalse(avisos.publicar(avisos.leer_config(archivo), "t", "secreto"))
            self.assertEqual(destino.recibidos, [])
        finally:
            destino.cerrar()

    def test_ignora_proxy_del_entorno(self):
        archivo = self.con_servidor()
        with patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}):
            self.assertTrue(avisos.publicar(avisos.leer_config(archivo), "t", "m"))

    def test_reintento_limitado_en_error_5xx(self):
        archivo = self.con_servidor(codigo=503)
        self.assertFalse(avisos.publicar(avisos.leer_config(archivo), "t", "m", intentos=2))
        self.assertEqual(len(self.servidor.recibidos), 2)

    def test_4xx_no_se_reintenta(self):
        archivo = self.con_servidor(codigo=403)
        self.assertFalse(avisos.publicar(avisos.leer_config(archivo), "t", "m", intentos=3))
        self.assertEqual(len(self.servidor.recibidos), 1)

    def test_servidor_apagado_no_lanza_ni_muestra_el_tema(self):
        self.servidor = ServidorSimulado()
        puerto = self.servidor.puerto
        self.servidor.cerrar()
        self.servidor = None
        config = avisos.validar_config({"url": f"http://127.0.0.1:{puerto}", "tema": TEMA})
        self.assertFalse(avisos.publicar(config, "t", "m", intentos=2, tiempo_espera=1))
        for llamada in avisos._log.call_args_list:
            self.assertNotIn(TEMA, str(llamada))


class PruebasVigilante(BaseAvisos):
    def setUp(self):
        super().setUp()
        self.ahora = datetime.now(ZONA).replace(microsecond=0)

    def crear(self, texto, minutos):
        return asistente.crear_recordatorio(texto, (self.ahora + timedelta(minutes=minutos)).isoformat())

    def test_avisa_una_sola_vez_y_sobrevive_a_reinicios(self):
        archivo = self.con_servidor()
        self.crear("regar las plantas", -1)
        self.crear("futuro", 60)
        self.assertEqual(avisos.Vigilante(archivo).revisar(self.ahora), 1)
        self.assertEqual(avisos.Vigilante(archivo).revisar(self.ahora), 0)   # otro proceso: no repite
        self.assertEqual(len(self.servidor.recibidos), 1)
        self.assertIn("regar las plantas", self.servidor.recibidos[0]["cuerpo"])
        estado = self.dir / "asistente" / avisos.ESTADO
        self.assertEqual(estado.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(TEMA, estado.read_text(encoding="utf-8"))
        # Cuando llega la hora del segundo, se avisa ese.
        self.assertEqual(avisos.Vigilante(archivo).revisar(self.ahora + timedelta(minutes=61)), 1)

    def test_solo_lee_no_cambia_los_recordatorios(self):
        archivo = self.con_servidor()
        self.crear("regar", -1)
        antes = (self.dir / "asistente" / asistente.RECORDATORIOS).read_bytes()
        avisos.Vigilante(archivo).revisar(self.ahora)
        self.assertEqual((self.dir / "asistente" / asistente.RECORDATORIOS).read_bytes(), antes)
        self.assertEqual(len(asistente.vencidos(self.ahora)), 1)    # sigue pendiente

    def test_hecho_no_se_avisa(self):
        archivo = self.con_servidor()
        r = self.crear("regar", -1)
        asistente.completar_recordatorio(r["id"])
        self.assertEqual(avisos.Vigilante(archivo).revisar(self.ahora), 0)
        self.assertEqual(self.servidor.recibidos, [])

    def test_muy_viejos_no_se_avisan(self):
        archivo = self.con_servidor()
        self.crear("viejo", -60 * 25)
        self.assertEqual(avisos.Vigilante(archivo).revisar(self.ahora), 0)
        self.assertEqual(self.servidor.recibidos, [])

    def test_maximo_por_revision(self):
        archivo = self.con_servidor()
        for n in range(avisos.MAX_POR_REVISION + 2):
            self.crear(f"r{n}", -1 - n)
        vigilante = avisos.Vigilante(archivo)
        self.assertEqual(vigilante.revisar(self.ahora), avisos.MAX_POR_REVISION)
        self.assertEqual(vigilante.revisar(self.ahora), 2)

    def test_fallos_limitados_y_reintento_en_otra_ronda(self):
        archivo = self.con_servidor(codigo=500)
        self.crear("regar", -1)
        vigilante = avisos.Vigilante(archivo)
        for _ in range(avisos.MAX_RONDAS_FALLIDAS + 3):
            self.assertEqual(vigilante.revisar(self.ahora), 0)
        self.assertEqual(len(self.servidor.recibidos), avisos.MAX_RONDAS_FALLIDAS * avisos.INTENTOS)
        self.assertFalse((self.dir / "asistente" / avisos.ESTADO).exists())

    def test_almacen_danado_no_rompe(self):
        archivo = self.con_servidor()
        with patch.object(asistente, "vencidos", side_effect=asistente.ErrorAsistente("dañado")):
            self.assertEqual(avisos.Vigilante(archivo).revisar(self.ahora), 0)
        with patch.object(asistente, "vencidos", side_effect=RuntimeError("raro")):
            self.assertEqual(avisos.Vigilante(archivo).revisar(self.ahora), 0)

    def test_hilo_no_bloquea_y_se_para(self):
        vigilante = avisos.Vigilante(self.dir / "no-existe.json", intervalo=0.01).iniciar()
        vigilante.parar()
        vigilante._hilo.join(timeout=2)
        self.assertFalse(vigilante._hilo.is_alive())


class PruebasHerramienta(BaseAvisos):
    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(RAIZ / "herramientas"))
        import avisos_telefono
        self.herramienta = avisos_telefono
        self.archivo = self.dir / "config" / "avisos.json"
        parche = patch.object(avisos, "CONFIG", self.archivo)
        parche.start()
        self.parches.append(parche)

    def ejecutar(self, *argumentos):
        with patch("builtins.print") as impreso:
            codigo = self.herramienta.main(list(argumentos))
        return codigo, " ".join(str(c) for c in impreso.call_args_list)

    def test_crear_tema_y_estado(self):
        codigo, salida = self.ejecutar("crear")
        self.assertEqual(codigo, 0)
        self.assertEqual(self.archivo.stat().st_mode & 0o777, 0o600)
        config = avisos.leer_config(self.archivo)
        tema = config["url_tema"].rsplit("/", 1)[1]
        self.assertIn(tema, salida)                       # se muestra solo en la terminal del dueño
        self.assertTrue(config["url_tema"].startswith("http://127.0.0.1:2586/"))
        codigo, salida = self.ejecutar("estado")
        self.assertEqual(codigo, 0)
        self.assertNotIn(tema, salida)
        self.assertEqual(self.ejecutar("crear")[0], 1)    # no sobrescribe

    def test_crear_rechaza_servidor_externo(self):
        codigo, _ = self.ejecutar("crear", "--url", "https://ntfy.sh")
        self.assertEqual(codigo, 1)
        self.assertFalse(self.archivo.exists())

    def test_probar(self):
        self.servidor = ServidorSimulado()
        self.ejecutar("crear", "--url", f"http://127.0.0.1:{self.servidor.puerto}")
        self.assertEqual(self.ejecutar("probar")[0], 0)
        self.assertEqual(len(self.servidor.recibidos), 1)


if __name__ == "__main__":
    unittest.main()
