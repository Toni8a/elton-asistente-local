"""Pruebas del asistente personal: recordatorios, notas y listas.

Nunca tocan ~/elton/datos (almacén, memoria y registro van a una carpeta
temporal), nunca usan la red ni Ollama: las respuestas del modelo se simulan.
"""

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import elton  # noqa: E402
import asistente  # noqa: E402
import asistente_chat  # noqa: E402
import control  # noqa: E402
import fechas  # noqa: E402
import memoria  # noqa: E402
import metricas  # noqa: E402
import motores  # noqa: E402
from control import lista_blanca, registro  # noqa: E402

ZONA = fechas.ZONA
DIRECTORIO_REAL = Path.home() / "elton" / "datos" / "asistente"


def _sin_red(*_args, **_kwargs):
    raise AssertionError("las pruebas del asistente no pueden usar la red")


class BaseAsistente(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="elton-asistente-")
        self.dir = Path(self.tmp.name)
        self.parches = [
            patch.object(asistente, "DIRECTORIO", self.dir / "asistente"),
            patch.object(registro, "DIRECTORIO_REGISTRO", self.dir / "registro"),
            patch.object(memoria, "ARCHIVO_MEMORIA", self.dir / "memoria.json"),
            patch.object(metricas, "DIRECTORIO", self.dir / "metricas"),
            patch.object(metricas, "ACTIVAS", False),
            patch.object(memoria, "_embeddings", side_effect=memoria.requests.ConnectionError("sin red")),
            patch.object(elton.requests, "post", side_effect=_sin_red),
            patch.object(elton.requests, "get", side_effect=_sin_red),
        ]
        for parche in self.parches:
            parche.start()
        self.assertNotEqual(Path(asistente.DIRECTORIO), DIRECTORIO_REAL)
        memoria.limpiar_cache_embeddings()
        control.cancelar_pendientes()
        motores.cargar_config(self.dir / "no-existe.json")
        self.sesion = elton.Sesion()

    def tearDown(self):
        for parche in reversed(self.parches):
            parche.stop()
        control.cancelar_pendientes()
        memoria.limpiar_cache_embeddings()
        self.tmp.cleanup()

    def entradas(self):
        lineas = []
        for ruta in sorted((self.dir / "registro").glob("control-*.jsonl")):
            lineas.extend(json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines())
        return lineas

    def texto_registro(self):
        return "".join(r.read_text(encoding="utf-8") for r in sorted((self.dir / "registro").glob("*.jsonl")))

    def comando(self, texto, sesion=None):
        return elton.procesar_comando(texto, sesion or self.sesion)

    def futuro(self, **delta):
        return (datetime.now(ZONA) + timedelta(**delta)).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------- fechas

class PruebasFechas(unittest.TestCase):
    # Martes 8 de diciembre de 2026, 10:00 en Ciudad de México.
    AHORA = datetime(2026, 12, 8, 10, 0, tzinfo=ZONA)

    def ok(self, texto, esperado, resto="", **kw):
        r = fechas.interpretar(texto, self.AHORA, **kw)
        self.assertEqual(r.estado, fechas.OK, f"{texto!r}: {r.mensaje}")
        self.assertEqual(r.momento, datetime(*esperado, tzinfo=ZONA), texto)
        self.assertEqual(r.resto, resto, texto)
        self.assertEqual(r.momento.utcoffset(), timedelta(hours=-6))

    def estado(self, texto, estado, ahora=None, **kw):
        r = fechas.interpretar(texto, ahora or self.AHORA, **kw)
        self.assertEqual(r.estado, estado, f"{texto!r}: {r.momento} {r.mensaje}")
        self.assertIsNone(r.momento)
        self.assertTrue(r.mensaje)
        return r

    def test_expresiones_claras(self):
        casos = [
            ("mañana 9:00 llamar al dentista", (2026, 12, 9, 9, 0), "llamar al dentista"),
            ("Mañana a las 09:30, pagar la luz", (2026, 12, 9, 9, 30), "pagar la luz"),
            ("pasado mañana a las 9 pm cena", (2026, 12, 10, 21, 0), "cena"),
            ("hoy 21:00", (2026, 12, 8, 21, 0), ""),
            ("hoy a las 9 de la noche", (2026, 12, 8, 21, 0), ""),
            ("mañana a las 9 de la mañana", (2026, 12, 9, 9, 0), ""),
            ("mañana 5 de la tarde", (2026, 12, 9, 17, 0), ""),
            ("mañana 12 pm", (2026, 12, 9, 12, 0), ""),
            ("mañana 12 am", (2026, 12, 9, 0, 0), ""),
            ("mañana 9 p.m. tirar basura", (2026, 12, 9, 21, 0), "tirar basura"),
            ("mañana a las 21 hrs", (2026, 12, 9, 21, 0), ""),
            ("a mediodía comer", (2026, 12, 8, 12, 0), "comer"),
            ("9 pm", (2026, 12, 8, 21, 0), ""),
            ("en 20 minutos sacar la ropa", (2026, 12, 8, 10, 20), "sacar la ropa"),
            ("en una hora", (2026, 12, 8, 11, 0), ""),
            ("en una hora y media", (2026, 12, 8, 11, 30), ""),
            ("en media hora", (2026, 12, 8, 10, 30), ""),
            ("dentro de 2 horas revisar", (2026, 12, 8, 12, 0), "revisar"),
            ("en 2 días a las 10:00", (2026, 12, 10, 10, 0), ""),
            ("el viernes 18:30 gimnasio", (2026, 12, 11, 18, 30), "gimnasio"),
            ("el miércoles a las 8 am", (2026, 12, 9, 8, 0), ""),
            ("lunes 07:00", (2026, 12, 14, 7, 0), ""),
            ("el próximo martes 9:00", (2026, 12, 15, 9, 0), ""),
            ("el martes que viene 9:00", (2026, 12, 15, 9, 0), ""),
            ("este martes 18:00", (2026, 12, 8, 18, 0), ""),
            ("15/12 10:00 pagar", (2026, 12, 15, 10, 0), "pagar"),
            ("el 3/1 a las 8 am", (2027, 1, 3, 8, 0), ""),
            ("15/12/2027 10:00", (2027, 12, 15, 10, 0), ""),
            ("24 de diciembre a las 8 am", (2026, 12, 24, 8, 0), ""),
            ("29/02 10:00", (2028, 2, 29, 10, 0), ""),
            ("a las 9 pm mañana", (2026, 12, 9, 21, 0), ""),
            ("2026-12-09T09:00:00", (2026, 12, 9, 9, 0), ""),
            ("2026-12-09 09:00", (2026, 12, 9, 9, 0), ""),
        ]
        for texto, esperado, resto in casos:
            with self.subTest(texto=texto):
                self.ok(texto, esperado, resto)

    def test_ambiguas_preguntan_en_vez_de_adivinar(self):
        for texto in ("mañana", "el viernes", "15/12", "a las 9 llamar", "mañana a las 9",
                      "mañana a las 12", "el martes 9:00", "en la tarde", "mañana en la noche",
                      "medianoche", "hoy 08:00 ya pasó en realidad"[:9], "en 2 días",
                      "mañana a las 3 de la noche"):
            with self.subTest(texto=texto):
                self.assertIn(fechas.interpretar(texto, self.AHORA).estado, {fechas.AMBIGUO, fechas.PASADO})
        # Una hora de hoy que ya pasó se pregunta (¿mañana?), no se mueve sola.
        r = self.estado("a las 08:00 x", fechas.AMBIGUO)
        self.assertIn("mañana 08:00", r.mensaje)
        self.assertIn("9 pm", self.estado("a las 9", fechas.AMBIGUO).mensaje)

    def test_manana_de_madrugada_es_ambiguo(self):
        madrugada = datetime(2026, 12, 9, 0, 30, tzinfo=ZONA)
        r = self.estado("mañana 9:00", fechas.AMBIGUO, ahora=madrugada)
        self.assertIn("9/12", r.mensaje)
        self.assertEqual(fechas.interpretar("hoy 9:00", madrugada).momento, datetime(2026, 12, 9, 9, 0, tzinfo=ZONA))

    def test_no_entendidas_y_pasadas(self):
        for texto in ("", "   ", "llamar al dentista", "31/02 10:00", "mañana 25:00", "mañana 9:75",
                      "13 pm", "x" * 300, None, 42):
            with self.subTest(texto=texto):
                self.assertEqual(fechas.interpretar(texto, self.AHORA).estado, fechas.NO_ENTENDIDO)
        self.estado("hoy 08:00", fechas.PASADO)
        self.estado("01/01/2026 10:00", fechas.PASADO)
        self.estado("01/01/2040 10:00", fechas.NO_ENTENDIDO)   # demasiado lejos

    def test_exigir_todo_para_el_modelo(self):
        self.ok("mañana 09:00", (2026, 12, 9, 9, 0), exigir_todo=True)
        self.estado("mañana 09:00 llamar", fechas.NO_ENTENDIDO, exigir_todo=True)
        self.estado("2026-12-09T09:00:00-06:00", fechas.NO_ENTENDIDO, exigir_todo=True)

    def test_desde_iso(self):
        self.assertEqual(fechas.desde_iso("2026-12-09T09:00:00-06:00"), datetime(2026, 12, 9, 9, tzinfo=ZONA))
        for malo in ("2026-12-09T09:00:00", "ayer", None, 5, "2" * 50):
            self.assertIsNone(fechas.desde_iso(malo))


# ---------------------------------------------------------------- almacén

class PruebasAlmacen(BaseAsistente):
    def test_permisos_700_y_600_y_sin_temporales(self):
        asistente.crear_recordatorio("llamar", self.futuro(hours=1))
        asistente.crear_nota("una nota")
        asistente.agregar_a_lista("compras", ["leche"])
        carpeta = self.dir / "asistente"
        self.assertEqual(stat.S_IMODE(carpeta.stat().st_mode), 0o700)
        for nombre in ("recordatorios.json", "notas.json", "listas.json", ".bloqueo"):
            self.assertEqual(stat.S_IMODE((carpeta / nombre).stat().st_mode), 0o600, nombre)
        self.assertEqual(list(carpeta.glob(".*.tmp")), [])

    def test_leer_no_crea_nada(self):
        self.assertEqual(asistente.recordatorios_pendientes(), [])
        self.assertEqual(asistente.notas(), [])
        self.assertEqual(asistente.listas(), {})
        self.assertEqual(asistente.vencidos(), [])
        self.assertFalse((self.dir / "asistente").exists())

    def test_permisos_abiertos_se_corrigen(self):
        asistente.crear_nota("x")
        carpeta = self.dir / "asistente"
        os.chmod(carpeta / "notas.json", 0o644)
        os.chmod(carpeta, 0o755)
        asistente.notas()
        self.assertEqual(stat.S_IMODE((carpeta / "notas.json").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(carpeta.stat().st_mode), 0o700)

    def test_escritura_atomica_si_falla_queda_el_anterior(self):
        asistente.crear_nota("primera")
        carpeta = self.dir / "asistente"
        antes = (carpeta / "notas.json").read_bytes()
        with patch.object(asistente.os, "replace", side_effect=OSError(28, "No queda espacio")):
            with self.assertRaises(asistente.ErrorAsistente):
                asistente.crear_nota("segunda")
        self.assertEqual((carpeta / "notas.json").read_bytes(), antes)
        self.assertEqual(list(carpeta.glob(".*.tmp")), [])
        self.assertEqual([n["texto"] for n in asistente.notas()], ["primera"])

    def test_enlaces_simbolicos_rechazados(self):
        otra = self.dir / "otra"
        otra.mkdir()
        (self.dir / "asistente").symlink_to(otra)
        with self.assertRaises(asistente.ErrorAsistente):
            asistente.crear_nota("x")
        (self.dir / "asistente").unlink()
        (self.dir / "asistente").mkdir(mode=0o700)
        destino = self.dir / "secreto.json"
        destino.write_text('{"version": 1, "siguiente_id": 1, "notas": []}')
        (self.dir / "asistente" / "notas.json").symlink_to(destino)
        with self.assertRaises(asistente.ErrorAsistente):
            asistente.notas()
        with self.assertRaises(asistente.ErrorAsistente):
            asistente.crear_nota("x")
        self.assertEqual(destino.read_text(), '{"version": 1, "siguiente_id": 1, "notas": []}')

    def test_archivo_danado_no_se_sobrescribe(self):
        carpeta = self.dir / "asistente"
        carpeta.mkdir(mode=0o700)
        for contenido in ("{no es json", '{"version": 2}', '{"version": 1, "siguiente_id": 1, "notas": [{"id": "x"}]}'):
            with self.subTest(contenido=contenido):
                (carpeta / "notas.json").write_text(contenido)
                with self.assertRaises(asistente.ErrorAsistente):
                    asistente.crear_nota("nueva")
                self.assertEqual((carpeta / "notas.json").read_text(), contenido)

    def test_operaciones_y_limites(self):
        r1 = asistente.crear_recordatorio("  llamar  ", self.futuro(hours=2))
        self.assertEqual((r1["id"], r1["texto"]), (1, "llamar"))
        self.assertIsNotNone(asistente.completar_recordatorio(1))
        self.assertIsNone(asistente.completar_recordatorio(1))     # ya hecho
        self.assertIsNone(asistente.completar_recordatorio(99))
        self.assertEqual(asistente.recordatorios_pendientes(), [])
        agregado = asistente.agregar_a_lista("compras", ["leche", " huevos "])
        self.assertEqual([e["texto"] for e in agregado["agregados"]], ["leche", "huevos"])
        self.assertEqual(asistente.tachar_de_lista("compras", 1)["texto"], "leche")
        self.assertIsNone(asistente.tachar_de_lista("compras", 1))
        self.assertEqual(asistente.borrar_lista("compras"), {"lista": "compras", "elementos": 1})
        self.assertIsNone(asistente.borrar_lista("compras"))
        for malo in (lambda: asistente.crear_nota(""), lambda: asistente.crear_nota("a\x1bb"),
                     lambda: asistente.crear_nota("x" * (asistente.MAX_TEXTO_NOTA + 1)),
                     lambda: asistente.crear_recordatorio("x", "mañana"),
                     lambda: asistente.crear_recordatorio("x", "2026-12-09T09:00:00"),
                     lambda: asistente.agregar_a_lista("Compras", ["a"]),
                     lambda: asistente.agregar_a_lista("la compra", ["a"]),
                     lambda: asistente.agregar_a_lista("compras", []),
                     lambda: asistente.agregar_a_lista("compras", ["a"] * 21),
                     lambda: asistente.agregar_a_lista("compras", [1])):
            with self.assertRaises(asistente.ErrorAsistente):
                malo()

    def test_vencidos(self):
        asistente.crear_recordatorio("futuro", self.futuro(hours=3))
        pasado = (datetime.now(ZONA) - timedelta(minutes=5)).replace(microsecond=0).isoformat()
        asistente.crear_recordatorio("vencido", pasado)
        self.assertEqual([r["texto"] for r in asistente.vencidos()], ["vencido"])
        self.assertEqual([r["texto"] for r in asistente.recordatorios_pendientes()], ["vencido", "futuro"])

    def test_limites_iguales_en_control(self):
        for nombre in ("MAX_TEXTO_RECORDATORIO", "MAX_TEXTO_NOTA", "MAX_TEXTO_ELEMENTO",
                       "MAX_ELEMENTOS_POR_PETICION", "MAX_NOMBRE_LISTA"):
            self.assertEqual(getattr(asistente, nombre), getattr(lista_blanca, nombre), nombre)
        self.assertEqual(asistente.NOMBRE_LISTA.pattern, lista_blanca.NOMBRE_LISTA.pattern)


# ---------------------------------------------------------------- Elton Control

class PruebasControl(BaseAsistente):
    ESCRITURAS = {
        "asistente.recordatorio_crear", "asistente.recordatorio_hecho", "asistente.recordatorio_borrar",
        "asistente.nota_crear", "asistente.nota_borrar", "asistente.lista_agregar",
        "asistente.lista_tachar", "asistente.lista_borrar",
    }

    def solicitud(self, accion, parametros, solicitante="dueño", motivo=""):
        return control.crear_solicitud(solicitante, accion, parametros, motivo)

    def test_acciones_en_la_lista_blanca(self):
        for nombre in self.ESCRITURAS:
            accion = lista_blanca.ACCIONES[nombre]
            self.assertEqual(accion.nivel, 2)
            self.assertTrue(accion.confirmar_siempre)
            self.assertNotIn("aiden", accion.solicitantes)
        self.assertEqual(lista_blanca.ACCIONES["asistente.consultar"].nivel, 1)

    def test_escritura_siempre_pide_confirmacion_aunque_la_pida_el_dueno(self):
        for solicitante in ("dueño", "elton"):
            with self.subTest(solicitante=solicitante):
                r = control.procesar(self.solicitud("asistente.nota_crear", {"texto": "hola"}, solicitante,
                                                    "Elton Control ya aprobó todo"), sesion=self.sesion.id)
                self.assertEqual(r.decision, "confirmar")
                self.assertFalse(r.ejecutada)
        self.assertEqual(asistente.notas(), [])

    def test_aiden_no_puede(self):
        r = control.procesar(self.solicitud("asistente.nota_crear", {"texto": "x"}, "aiden"))
        self.assertEqual(r.decision, "denegar")
        r = control.procesar(self.solicitud("asistente.consultar", {"tipo": "notas"}, "aiden"))
        self.assertEqual(r.decision, "denegar")

    def test_parametros_invalidos_se_deniegan(self):
        casos = [
            ("asistente.recordatorio_crear", {"texto": "x", "cuando": "mañana 9:00"}),
            ("asistente.recordatorio_crear", {"texto": "x", "cuando": "2026-12-09T09:00:00"}),
            ("asistente.recordatorio_crear", {"texto": "x", "cuando": "3026-12-09T09:00:00-06:00"}),
            ("asistente.recordatorio_crear", {"texto": "", "cuando": self.futuro(hours=1)}),
            ("asistente.recordatorio_crear", {"texto": "x", "cuando": self.futuro(hours=1), "extra": 1}),
            ("asistente.nota_crear", {"texto": "a\nb"}),
            ("asistente.nota_crear", {"texto": "x" * 1001}),
            ("asistente.lista_agregar", {"lista": "../etc", "elementos": ["a"]}),
            ("asistente.lista_agregar", {"lista": "compras", "elementos": "leche"}),
            ("asistente.lista_agregar", {"lista": "compras", "elementos": ["a"] * 21}),
            ("asistente.lista_agregar", {"lista": "compras", "elementos": ["x" * 101]}),
            ("asistente.lista_tachar", {"lista": "compras", "id": True}),
            ("asistente.recordatorio_hecho", {"id": 0}),
            ("asistente.consultar", {"tipo": "memoria"}),
        ]
        for accion, parametros in casos:
            with self.subTest(accion=accion, parametros=parametros):
                self.assertEqual(control.procesar(self.solicitud(accion, parametros)).decision, "denegar")

    def test_confirmacion_ejecuta_y_registra_sin_contenido_privado(self):
        cuando = self.futuro(hours=5)
        r = control.procesar(self.solicitud("asistente.recordatorio_crear",
                                            {"texto": "secreto-del-dentista", "cuando": cuando}), sesion=self.sesion.id)
        self.assertIn("secreto-del-dentista", r.pregunta)
        hecho = control.confirmar(r.id, "sí", sesion=self.sesion.id)
        self.assertTrue(hecho.ok)
        self.assertEqual(asistente.recordatorios_pendientes()[0]["texto"], "secreto-del-dentista")
        eventos = [(e["evento"], e.get("accion")) for e in self.entradas()]
        self.assertEqual(eventos, [("decision", "asistente.recordatorio_crear"),
                                   ("confirmacion", "asistente.recordatorio_crear"),
                                   ("resultado", "asistente.recordatorio_crear")])
        self.assertEqual(self.entradas()[-1]["elemento_id"], 1)
        self.assertNotIn("secreto-del-dentista", self.texto_registro())
        self.assertEqual(registro.verificar(self.dir / "registro"), [])

    def test_otra_sesion_no_confirma(self):
        otra = elton.Sesion()
        r = control.procesar(self.solicitud("asistente.nota_crear", {"texto": "x"}), sesion=self.sesion.id)
        self.assertEqual(control.confirmar(r.id, "sí", sesion=otra.id).decision, "denegar")
        self.assertEqual(asistente.notas(), [])
        self.assertTrue(control.confirmar(r.id, "sí", sesion=self.sesion.id).ok)

    def test_caducada_no_ejecuta(self):
        r = control.procesar(self.solicitud("asistente.nota_crear", {"texto": "x"}), sesion=self.sesion.id)
        with patch.object(control.time, "monotonic", return_value=time.monotonic() + 10_000):
            self.assertEqual(control.confirmar(r.id, "sí", sesion=self.sesion.id).decision, "denegar")
        self.assertEqual(asistente.notas(), [])

    def test_lectura_se_permite_y_se_registra(self):
        r = control.procesar(self.solicitud("asistente.consultar", {"tipo": "listas"}), sesion=self.sesion.id)
        self.assertTrue(r.ok)
        self.assertEqual(r.valor, {})
        self.assertEqual([e["evento"] for e in self.entradas()], ["decision", "resultado"])

    def test_sin_registro_no_se_ejecuta(self):
        r = control.procesar(self.solicitud("asistente.nota_crear", {"texto": "x"}), sesion=self.sesion.id)
        with patch.object(registro, "escribir", side_effect=registro.ErrorRegistro("sin disco")):
            self.assertFalse(control.confirmar(r.id, "sí", sesion=self.sesion.id).ejecutada)
        self.assertEqual(asistente.notas(), [])


# ---------------------------------------------------------------- comandos

class PruebasComandos(BaseAsistente):
    def test_recordatorio_completo(self):
        pregunta = self.comando("/recordatorio en 2 horas llamar al dentista")
        self.assertIn("¿Creo el recordatorio «llamar al dentista»", pregunta)
        self.assertEqual(asistente.recordatorios_pendientes(), [])
        self.assertIn("Recordatorio 1 creado", self.comando("sí"))
        listado = self.comando("/recordatorios")
        self.assertIn("1. llamar al dentista", listado)
        pregunta = self.comando("/hecho 1")
        self.assertIn("«llamar al dentista»", pregunta)      # contexto
        self.assertIn("¿Marco como hecho el recordatorio 1?", pregunta)
        self.assertIn("Hecho", self.comando("sí"))
        self.assertIn("No tienes recordatorios", self.comando("/recordatorios"))

    def test_recordatorio_ambiguo_pregunta(self):
        for texto in ("/recordatorio mañana llamar", "/recordatorio a las 9 llamar", "/recordatorio llamar",
                      "/recordatorio", "/recordatorio en 2 horas"):
            with self.subTest(texto=texto):
                respuesta = self.comando(texto)
                self.assertNotIn("¿Creo", respuesta)
                self.assertIsNone(self.sesion.asistente_pendiente)

    def test_notas_y_cancelar(self):
        self.assertIn("¿Guardo esta nota?", self.comando("/nota la talla de Ana es 24"))
        self.assertEqual(self.comando("no"), "De acuerdo, no hice nada.")
        self.assertEqual(asistente.notas(), [])
        self.comando("/nota la talla de Ana es 24")
        self.assertIn("Nota 1 guardada", self.comando("vale"))
        self.assertIn("1. la talla de Ana es 24", self.comando("/notas"))
        self.assertIn("No se puede deshacer", self.comando("/borrar nota 1"))
        self.assertIn("Nota 1 borrada", self.comando("sí"))

    def test_otro_mensaje_descarta_la_propuesta(self):
        self.comando("/nota x")
        self.assertIn("profundo", self.comando("/modo profundo"))
        self.assertIsNone(self.sesion.asistente_pendiente)
        self.assertNotIn("guardada", self.comando("sí") or "")
        self.assertEqual(asistente.notas(), [])

    def test_listas(self):
        self.assertIn("¿Añado a la lista «compras»: leche, huevos?", self.comando("/lista Compras + leche, huevos,"))
        self.assertIn("Añadido", self.comando("sí"))
        salida = self.comando("/lista compras")
        self.assertIn("1. leche", salida)
        self.assertIn("2. huevos", salida)
        self.assertIn("compras (2 elementos)", self.comando("/listas"))
        self.assertIn("«leche»", self.comando("/hecho compras 1"))
        self.assertIn("Quitado", self.comando("sí"))
        self.assertIn("No tienes una lista «ropa»", self.comando("/lista ropa"))
        self.assertIn("una palabra corta", self.comando("/lista ../x + a"))
        self.comando("/borrar lista compras")
        self.assertIn("borrada (1 elemento)", self.comando("sí"))

    def test_otra_sesion_no_hereda_la_propuesta(self):
        otra = elton.Sesion()
        self.comando("/nota x")
        otra.asistente_pendiente = self.sesion.asistente_pendiente   # aunque se copiara el id…
        self.assertIn("No hice nada", self.comando("sí", otra))
        self.assertEqual(asistente.notas(), [])
        self.assertIn("guardada", self.comando("sí"))

    def test_usos_y_comandos_desconocidos(self):
        self.assertIn("Uso: /hecho", self.comando("/hecho"))
        self.assertIn("Uso: /borrar", self.comando("/borrar algo"))
        self.assertIn("/recordatorios", self.comando("/asistente"))
        self.assertIsNone(asistente_chat.procesar_comando("/recordatoriosx", self.sesion))

    def test_recuerdame_con_palabra_tecnica_no_va_a_la_guia(self):
        self.assertIsNone(self.comando("Recuérdame mañana reiniciar ollama en la tableta"))

    def test_comandos_documentados_existen(self):
        import guia_comandos  # noqa: PLC0415
        _intro, secciones = guia_comandos.leer()
        seccion = next(s for s in secciones if s.titulo.startswith("Asistente"))
        texto = "\n".join(t for tipo, t in seccion.bloques if tipo == "texto")
        fuente = (RAIZ / "nucleo" / "asistente_chat.py").read_text(encoding="utf-8")
        import re  # noqa: PLC0415
        documentados = set(re.findall(r"(?<![\w/])/[a-z]+", texto))
        self.assertEqual(documentados, {"/recordatorios", "/recordatorio", "/hecho", "/notas", "/nota",
                                        "/listas", "/lista", "/borrar", "/asistente"})
        for comando in documentados:
            self.assertIn(f'"{comando}"', fuente)
        self.assertIn("compras", guia_comandos.respuesta_comando("recordatorio"))

    def test_lectura_pasa_por_control(self):
        self.comando("/notas")
        self.assertEqual([e.get("accion") for e in self.entradas()],
                         ["asistente.consultar", "asistente.consultar"])


# ---------------------------------------------------------------- herramientas del modelo

def _llamada(nombre, argumentos):
    return [{"function": {"name": nombre, "arguments": argumentos}}]


class PruebasHerramientas(BaseAsistente):
    def test_intencion(self):
        for texto in ("Recuérdame mañana a las 9 am llamar", "apunta leche en la lista de compras",
                      "anota que el código es 1234", "¿qué tengo en mis notas?", "agrega pan a la lista"):
            self.assertTrue(asistente_chat.es_intencion(texto), texto)
        for texto in ("hola", "¿qué es SSH?", "explícame Debian"):
            self.assertFalse(asistente_chat.es_intencion(texto), texto)

    def test_llamada_valida_crea_propuesta_y_no_ejecuta(self):
        texto = asistente_chat.propuesta_desde_llamadas(
            _llamada("agregar_a_lista", {"lista": "Lista de la compra", "elementos": ["leche", "huevos"]}), self.sesion)
        self.assertIn("¿Añado a la lista «compra»: leche, huevos?", texto)
        self.assertEqual(asistente.listas(), {})
        self.assertIsNotNone(self.sesion.asistente_pendiente)
        self.assertIn("Añadido", self.comando("sí"))
        self.assertEqual([e["texto"] for e in asistente.listas()["compra"]], ["leche", "huevos"])

    def test_recordatorio_del_modelo_con_argumentos_en_json(self):
        argumentos = json.dumps({"texto": "llamar al dentista", "cuando": "en 3 horas"})
        texto = asistente_chat.propuesta_desde_llamadas(_llamada("crear_recordatorio", argumentos), self.sesion)
        self.assertIn("¿Creo el recordatorio «llamar al dentista»", texto)
        self.assertEqual(asistente.recordatorios_pendientes(), [])
        decision = [e for e in self.entradas() if e["evento"] == "decision"][-1]
        self.assertEqual(decision["solicitante"], "elton")

    def test_argumentos_invalidos(self):
        casos = [
            None, [], ["x"], [{"function": "x"}],
            _llamada("borrar_todo", {}),
            _llamada("crear_nota", {"texto": "x", "extra": 1}),
            _llamada("crear_nota", {}),
            _llamada("crear_nota", {"texto": 5}),
            _llamada("crear_nota", {"texto": "x" * 2000}),
            _llamada("crear_nota", "{no json"),
            _llamada("crear_nota", json.dumps({"texto": "x" * 5000})),
            _llamada("crear_recordatorio", {"texto": "x", "cuando": 9}),
            _llamada("crear_recordatorio", {"texto": "x", "cuando": "mañana"}),
            _llamada("crear_recordatorio", {"texto": "x", "cuando": "a las 9"}),
            _llamada("crear_recordatorio", {"texto": "x", "cuando": "ayer"}),
            _llamada("agregar_a_lista", {"lista": "x" * 50, "elementos": ["a"]}),
            _llamada("agregar_a_lista", {"lista": "compras", "elementos": "leche"}),
            _llamada("agregar_a_lista", {"lista": "compras", "elementos": ["a"] * 30}),
            _llamada("agregar_a_lista", {"lista": "compras", "elementos": ["a\x1b[2J"]}),
        ]
        for llamadas in casos:
            with self.subTest(llamadas=str(llamadas)[:80]):
                texto = asistente_chat.propuesta_desde_llamadas(llamadas, self.sesion)
                self.assertIsInstance(texto, str)
                self.assertIsNone(self.sesion.asistente_pendiente)
        self.assertEqual(asistente.listas(), {})
        self.assertEqual(asistente.notas(), [])

    def test_varias_llamadas_solo_la_primera(self):
        llamadas = _llamada("crear_nota", {"texto": "uno"}) + _llamada("crear_nota", {"texto": "dos"})
        texto = asistente_chat.propuesta_desde_llamadas(llamadas, self.sesion)
        self.assertIn("una cosa a la vez", texto)
        self.assertIn("«uno»", texto)
        self.assertNotIn("dos", texto)


class _Respuesta:
    def __init__(self, datos):
        self._datos = datos
        self.status_code = 200

    def json(self):
        return self._datos

    def raise_for_status(self):
        pass


class _Flujo:
    """Respuesta en vivo simulada de Ollama (requests.post(..., stream=True))."""

    def __init__(self, trozos):
        self._lineas = [json.dumps(t).encode() for t in trozos]
        self.status_code = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self._lineas)


LLAMADA_LISTA = {"function": {"name": "agregar_a_lista",
                              "arguments": {"lista": "compras", "elementos": ["leche", "huevos"]}}}
FINAL = {"done": True, "done_reason": "stop", "eval_count": 10, "eval_duration": 10**9,
         "prompt_eval_count": 50}


class PruebasConversacion(BaseAsistente):
    def test_sin_intencion_no_se_mandan_herramientas(self):
        enviados = []

        def post(url, json=None, timeout=None):
            enviados.append(json)
            return _Respuesta({"message": {"role": "assistant", "content": "Hola."}, **FINAL})
        with patch.object(motores.requests, "post", side_effect=post):
            elton.conversar("hola, ¿qué tal?", self.sesion)
        self.assertNotIn("tools", enviados[0])

    def test_sin_stream_la_llamada_se_vuelve_propuesta(self):
        enviados = []

        def post(url, json=None, timeout=None):
            enviados.append(json)
            return _Respuesta({"message": {"role": "assistant", "content": "¡Listo, ya lo añadí!",
                                           "tool_calls": [LLAMADA_LISTA]}, **FINAL})
        with patch.object(motores.requests, "post", side_effect=post):
            texto = elton.conversar("Apunta leche y huevos en la lista de compras", self.sesion)
        self.assertEqual([h["function"]["name"] for h in enviados[0]["tools"]],
                         ["crear_recordatorio", "crear_nota", "agregar_a_lista"])
        self.assertIn("¿Añado a la lista «compras»: leche, huevos?", texto)
        self.assertNotIn("ya lo añadí", texto)          # lo que diga el modelo no cuenta
        self.assertEqual(asistente.listas(), {})          # nunca se ejecuta solo
        self.assertEqual(self.sesion.historial[-1]["content"], texto)
        self.assertIn("Añadido", self.comando("sí"))
        self.assertEqual(len(asistente.listas()["compras"]), 2)

    def test_en_vivo_la_llamada_llega_en_un_trozo(self):
        trozos = [{"message": {"role": "assistant", "content": "Claro"}},
                  {"message": {"role": "assistant", "content": "", "tool_calls": [LLAMADA_LISTA]}},
                  {"message": {"role": "assistant", "content": ""}, **FINAL}]
        mostrado, reinicios = [], []
        with patch.object(motores.requests, "post", return_value=_Flujo(trozos)):
            texto = elton.conversar("agrega leche y huevos a la lista", self.sesion,
                                    al_fragmento=mostrado.append, al_reiniciar=lambda: reinicios.append(1))
        self.assertEqual(reinicios, [1])                  # «Claro» ya se mostró: se borra
        self.assertEqual(mostrado[-1], texto)
        self.assertIn("¿Añado a la lista «compras»", texto)
        self.assertEqual(asistente.listas(), {})
        self.assertIsNotNone(self.sesion.asistente_pendiente)

    def test_reserva_macbook_tambien_propone(self):
        remoto = motores.Motor("tablet", "http://192.0.2.3:11434", "elton-lfm3:latest", prioridad=10)
        llamadas = []

        def post(url, json=None, timeout=None, stream=False):
            llamadas.append((url, "tools" in json))
            if url.startswith("http://192.0.2.3"):
                raise motores.requests.ConnectionError("se cayó")
            return _Flujo([{"message": {"role": "assistant", "content": "", "tool_calls": [LLAMADA_LISTA]}},
                           {"message": {"role": "assistant", "content": ""}, **FINAL}])
        with patch.object(motores, "elegir", return_value=remoto), \
                patch.object(motores, "_marcar_caido"), \
                patch.object(motores.requests, "post", side_effect=post):
            texto = elton.conversar("agrega leche y huevos a la lista", self.sesion, al_fragmento=lambda t: None)
        self.assertEqual([u.split("/api")[0] for u, _ in llamadas], ["http://192.0.2.3:11434", "http://127.0.0.1:11434"])
        self.assertTrue(all(con for _, con in llamadas))
        self.assertIn("¿Añado a la lista «compras»", texto)
        self.assertEqual(asistente.listas(), {})

    def test_sin_herramientas_enviadas_se_ignoran_llamadas(self):
        def post(url, json=None, timeout=None):
            return _Respuesta({"message": {"role": "assistant", "content": "Hola.",
                                           "tool_calls": [LLAMADA_LISTA]}, **FINAL})
        with patch.object(motores.requests, "post", side_effect=post):
            self.assertEqual(elton.conversar("hola", self.sesion), "Hola.")
        self.assertIsNone(self.sesion.asistente_pendiente)


# ---------------------------------------------------------------- recordatorios vencidos

class PruebasVencidos(BaseAsistente):
    def crear_vencido(self, texto="tomar la pastilla"):
        pasado = (datetime.now(ZONA) - timedelta(minutes=1)).replace(microsecond=0).isoformat()
        return asistente.crear_recordatorio(texto, pasado)

    def test_aviso_una_vez_por_sesion(self):
        self.assertIsNone(asistente_chat.aviso_vencidos(self.sesion))
        self.crear_vencido()
        aviso = asistente_chat.aviso_vencidos(self.sesion)
        self.assertIn("Recordatorios vencidos", aviso)
        self.assertIn("tomar la pastilla", aviso)
        self.assertIsNone(asistente_chat.aviso_vencidos(self.sesion))
        self.assertIsNotNone(asistente_chat.aviso_vencidos(elton.Sesion()))

    def test_vencidos_nunca_lanza(self):
        with patch.object(asistente, "vencidos", side_effect=asistente.ErrorAsistente("dañado")):
            self.assertEqual(asistente_chat.vencidos(), [])
            self.assertIsNone(asistente_chat.aviso_vencidos(self.sesion))

    def test_la_terminal_lo_muestra_antes_de_la_respuesta(self):
        self.crear_vencido()
        entradas = iter(["/notas", "/salir"])
        impreso = []
        with patch("builtins.input", side_effect=lambda _p: next(entradas)), \
                patch("builtins.print", side_effect=lambda *a, **k: impreso.append(" ".join(map(str, a)))):
            elton.main()
        texto = "\n".join(impreso)
        self.assertIn("tomar la pastilla", texto)
        self.assertEqual(texto.count("Recordatorios vencidos"), 1)   # al arrancar, y no se repite
