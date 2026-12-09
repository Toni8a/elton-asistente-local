"""Capacidad de la memoria: búsqueda que escala, último uso, /memoria estado y limpieza.

Solo almacenes SINTÉTICOS en carpetas temporales; nunca la red ni Ollama
(los vectores se simulan).
"""

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

NUCLEO = Path(__file__).resolve().parents[1] / "nucleo"
sys.path.insert(0, str(NUCLEO))

import elton  # noqa: E402
import limpieza_memoria  # noqa: E402
import memoria  # noqa: E402


def vector_de(texto):
    """Vector determinista y barato: cuenta de algunas palabras."""
    palabras = ("perro", "gato", "servidor", "cafe", "viaje", "madre", "coche", "tableta")
    bajo = texto.casefold().replace("é", "e")
    return [float(bajo.count(p)) + 0.01 for p in palabras]


class EmbeddingsFalsos:
    def __init__(self):
        self.llamadas = []

    def __call__(self, textos):
        self.llamadas.append(len(textos))
        return [vector_de(t) for t in textos]


class BaseCapacidad(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="elton-capacidad-")
        self.dir = Path(self.tmp.name)
        self.embeddings = EmbeddingsFalsos()
        self.parches = [
            patch.object(memoria, "ARCHIVO_MEMORIA", self.dir / "memoria.json"),
            patch.object(memoria, "_embeddings", side_effect=self.embeddings),
            patch.object(memoria, "PRECALENTAR_VECTORES", False),
            patch.object(memoria, "REGISTRAR_USO", False),
            patch.object(elton.control.registro, "DIRECTORIO_REGISTRO", self.dir / "registro"),
        ]
        for parche in self.parches:
            parche.start()
        memoria.limpiar_cache_embeddings()
        elton.control.cancelar_pendientes()
        self.sesion = elton.Sesion()

    def tearDown(self):
        for parche in reversed(self.parches):
            parche.stop()
        memoria.limpiar_cache_embeddings()
        with memoria._USO_BLOQUEO:
            memoria._USO, memoria._USO_RUTA, memoria._USO_SUCIO = {}, None, False
        self.tmp.cleanup()

    def llenar(self, n, fecha="2026-12-01T00:00:00+00:00"):
        temas = ("perro", "gato", "servidor", "cafe", "viaje", "madre", "coche", "tableta")
        memoria.guardar_memoria({"recuerdos": [
            {"id": i, "categoria": "sintetico", "fecha": fecha,
             "contenido": f"Dato sintético {i} sobre {temas[i % len(temas)]} número {i}"}
            for i in range(1, n + 1)]})


class PruebasBusquedaEscalable(BaseCapacidad):
    def test_vectoriza_poco_a_poco_y_mientras_busca_por_palabras(self):
        self.llenar(40)
        resultado = memoria.buscar_recuerdos("¿qué sé del perro?")
        self.assertEqual(self.embeddings.llamadas, [1 + memoria.MAX_VECTORES_POR_BUSQUEDA])
        self.assertTrue(resultado)
        self.assertTrue(all("perro" in r["contenido"] for r in resultado))
        self.assertEqual(memoria.vectores_en_cache(), memoria.MAX_VECTORES_POR_BUSQUEDA)

    def test_precalentar_por_lotes_y_luego_solo_la_consulta(self):
        self.llenar(30)
        self.assertEqual(memoria.precalentar_vectores(lote=8), 30)
        self.assertEqual(self.embeddings.llamadas, [8, 8, 8, 6])
        self.embeddings.llamadas.clear()
        memoria.buscar_recuerdos("gato")
        self.assertEqual(self.embeddings.llamadas, [1])
        # Guardar un recuerdo solo obliga a vectorizar ese recuerdo.
        memoria.guardar_recuerdo("El gato se llama Michi", "sintetico")
        memoria.buscar_recuerdos("gato")
        self.assertEqual(self.embeddings.llamadas, [1, 2])
        # Los vectores de recuerdos borrados se descartan.
        memoria.eliminar_recuerdo(1)
        memoria.buscar_recuerdos("gato")
        self.assertEqual(memoria.vectores_en_cache(), 30)

    def test_precalentado_en_segundo_plano_solo_en_el_programa_real(self):
        self.llenar(20)
        memoria.buscar_recuerdos("perro")
        self.assertFalse(memoria._PRECALENTANDO.is_set())
        self.assertEqual(memoria.vectores_en_cache(), memoria.MAX_VECTORES_POR_BUSQUEDA)
        with patch.object(memoria, "PRECALENTAR_VECTORES", True):
            memoria.buscar_recuerdos("perro")
            for _ in range(200):
                if not memoria._PRECALENTANDO.is_set():
                    break
                time.sleep(0.01)
        self.assertEqual(memoria.vectores_en_cache(), 20)

    def test_dos_mil_recuerdos_sinteticos_buscan_rapido(self):
        self.llenar(2000)
        memoria.precalentar_vectores(lote=500)
        inicio = time.perf_counter()
        resultado = memoria.buscar_recuerdos("viaje en coche")
        duracion = time.perf_counter() - inicio
        self.assertEqual(len(resultado), memoria.MAX_RESULTADOS)
        self.assertLess(duracion, 1.0)   # medido: ~0,05 s en la MacBook

    def test_si_falla_el_modelo_busca_por_palabras(self):
        self.llenar(10)
        with patch.object(memoria, "_embeddings", side_effect=memoria.requests.ConnectionError("sin red")):
            self.assertTrue(memoria.buscar_recuerdos("perro"))


class PruebasUltimoUso(BaseCapacidad):
    def test_sin_programa_real_no_se_anota_ni_se_escribe(self):
        self.llenar(5)
        memoria.buscar_recuerdos("perro")
        memoria.guardar_uso()
        self.assertEqual(memoria.leer_uso(), {})
        self.assertFalse((self.dir / memoria.NOMBRE_ARCHIVO_USO).exists())

    def test_anota_guarda_privado_y_olvida(self):
        self.llenar(8)
        with patch.object(memoria, "REGISTRAR_USO", True):
            usados = memoria.buscar_recuerdos("perro")
            self.assertTrue(usados)
            ids = {r["id"] for r in usados}
            self.assertEqual(set(memoria.leer_uso()), ids)
            self.assertFalse((self.dir / memoria.NOMBRE_ARCHIVO_USO).exists())   # aún en RAM
            memoria.guardar_uso()
        archivo = self.dir / memoria.NOMBRE_ARCHIVO_USO
        self.assertEqual(stat.S_IMODE(archivo.stat().st_mode), 0o600)
        datos = json.loads(archivo.read_text(encoding="utf-8"))
        self.assertEqual({int(k) for k in datos}, ids)
        self.assertNotIn("perro", archivo.read_text(encoding="utf-8"))   # solo ids y fechas
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.endswith(".tmp")], [])
        uno = min(ids)
        memoria.eliminar_recuerdo(uno)
        self.assertNotIn(uno, memoria.leer_uso())

    def test_guarda_solo_cada_intervalo(self):
        self.llenar(3)
        with patch.object(memoria, "REGISTRAR_USO", True), \
             patch.object(memoria, "_USO_ULTIMO_GUARDADO", time.monotonic() - memoria.INTERVALO_GUARDADO_USO_S - 1):
            self.assertTrue(memoria.buscar_recuerdos("gato"))
            self.assertTrue((self.dir / memoria.NOMBRE_ARCHIVO_USO).exists())


class PruebasLimpieza(unittest.TestCase):
    AHORA = datetime(2026, 12, 9, tzinfo=timezone.utc)

    def recuerdo(self, id_, contenido, categoria="general", dias=10):
        return {"id": id_, "categoria": categoria, "contenido": contenido,
                "fecha": (self.AHORA - timedelta(days=dias)).isoformat()}

    def test_sugerencias(self):
        recuerdos = [
            self.recuerdo(1, "El servidor usa Debian 13"),
            self.recuerdo(2, "el servidor usa debian 13."),                       # repetido de 1
            self.recuerdo(3, "El dueño vive en Oporto.", "perfil", dias=900),      # sustituido por 4
            self.recuerdo(4, "El dueño vive en Lisboa.", "perfil"),
            self.recuerdo(5, "El dueño se llama Mateo.", "perfil", dias=900),    # perfil: protegido
            self.recuerdo(6, "Contraseña del wifi vieja", dias=800),               # sin uso
            self.recuerdo(7, "Receta del pozole", dias=800),                       # usado hace poco
            self.recuerdo(8, "El dueño se llama Mateo", "general"),              # repite el 5 (perfil)
            self.recuerdo(9, "El dueño tiene un perro.", "perfil"),
            self.recuerdo(10, "El dueño tiene un gato.", "perfil"),                # no es tema exclusivo
        ]
        uso = {7: (self.AHORA - timedelta(days=3)).isoformat()}
        sugerencias = limpieza_memoria.sugerencias(recuerdos, uso, self.AHORA)
        self.assertEqual([(s["id"], s["motivo"], s["relacionado"]) for s in sugerencias], [
            (2, "repetido", 1), (3, "sustituido", 4), (6, "sin_uso", None), (8, "repetido", 5)])


class PruebasComandosEstado(BaseCapacidad):
    def test_memoria_estado(self):
        self.llenar(12)
        memoria.guardar_recuerdo("El dueño se llama Mateo.", "perfil")
        salida = elton.procesar_comando("/memoria estado", self.sesion)
        self.assertIn("Recuerdos: 13 de 5000", salida)
        self.assertIn("sintetico 12", salida)
        self.assertIn("perfil 1", salida)
        self.assertIn("Respaldos:", salida)
        self.assertNotIn("Mateo", salida)                         # solo cifras
        eventos = [json.loads(l) for p in sorted((self.dir / "registro").glob("*.jsonl"))
                   for l in p.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["evento"], e["accion"]) for e in eventos],
                         [("decision", "memoria.estado"), ("resultado", "memoria.estado")])
        self.assertEqual((eventos[0]["solicitante"], eventos[0]["nivel"]), ("dueño", 1))
        self.assertEqual(eventos[1]["resultados"], 13)

    def test_memoria_limpiar_sugiere_y_no_borra(self):
        self.assertIn("No veo nada que limpiar", elton.procesar_comando("/memoria limpiar", self.sesion))
        memoria.guardar_recuerdo("El servidor usa Debian 13", "general")
        memoria.guardar_recuerdo("El servidor usa Debian 13.", "general")
        salida = elton.procesar_comando("/memoria limpiar", self.sesion)
        self.assertIn("2. [general] «El servidor usa Debian 13.» — repite el 1", salida)
        self.assertIn("/olvidar", salida)
        self.assertEqual(len(memoria.consultar_recuerdos()), 2)     # nada borrado

    def test_aiden_no_puede_pedir_el_estado(self):
        resultado = elton.control.procesar(elton.control.crear_solicitud("aiden", "memoria.estado"))
        self.assertEqual(resultado.decision, "denegar")


if __name__ == "__main__":
    unittest.main()
