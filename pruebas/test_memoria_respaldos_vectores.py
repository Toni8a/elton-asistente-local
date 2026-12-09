"""Rotación de respaldos (se conservan 20) y caché de vectores en disco.

Solo memorias SINTÉTICAS en carpetas temporales; nunca la red, Ollama ni
~/elton/datos (los vectores se simulan).
"""

import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

NUCLEO = Path(__file__).resolve().parents[1] / "nucleo"
sys.path.insert(0, str(NUCLEO))

import memoria  # noqa: E402

TEMAS = ("perro", "gato", "servidor", "cafe", "viaje", "madre", "coche", "tableta")


def vector_de(texto):
    bajo = texto.casefold().replace("é", "e")
    return [float(bajo.count(p)) + 0.01 for p in TEMAS]


class EmbeddingsFalsos:
    def __init__(self):
        self.textos = 0

    def __call__(self, textos):
        self.textos += len(textos)
        return [vector_de(t) for t in textos]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="elton-respaldos-vectores-")
        self.dir = Path(self.tmp.name)
        self.embeddings = EmbeddingsFalsos()
        self.parches = [
            patch.object(memoria, "ARCHIVO_MEMORIA", self.dir / "memoria.json"),
            patch.object(memoria, "_embeddings", side_effect=self.embeddings),
            patch.object(memoria, "PRECALENTAR_VECTORES", False),
            patch.object(memoria, "REGISTRAR_USO", False),
            patch.object(memoria, "GUARDAR_VECTORES_EN_DISCO", False),
        ]
        for parche in self.parches:
            parche.start()
        memoria.limpiar_cache_embeddings()
        memoria._RESPALDOS_VALIDOS.clear()

    def tearDown(self):
        for parche in reversed(self.parches):
            parche.stop()
        memoria.limpiar_cache_embeddings()
        memoria._RESPALDOS_VALIDOS.clear()
        self.tmp.cleanup()

    def respaldos(self):
        carpeta = self.dir / "memoria.json.backups"
        patron = memoria._patron_respaldo()

        def orden(ruta):
            c = patron.fullmatch(ruta.name)
            return int(c.group(1)), int(c.group(3) or 0)
        return sorted(carpeta.glob("*.bak"), key=orden)

    def llenar(self, n):
        memoria.guardar_memoria({"recuerdos": [
            {"id": i, "categoria": "sintetico", "fecha": "2026-12-01T00:00:00+00:00",
             "contenido": f"Dato sintético {i} sobre {TEMAS[i % len(TEMAS)]} número {i}"}
            for i in range(1, n + 1)]})

    def rotar(self, nombre, conservar=20):
        descriptor = memoria._abrir_directorio(self.dir, privado=True)
        try:
            return memoria._rotar_respaldos(descriptor, nombre, conservar)
        finally:
            os.close(descriptor)


class PruebasRespaldos(Base):
    def test_se_conservan_los_20_mas_nuevos_y_validos(self):
        for i in range(26):
            memoria.guardar_recuerdo(f"recuerdo sintético {i}", "test")
        respaldos = self.respaldos()
        self.assertEqual(memoria.MAX_RESPALDOS, 20)
        self.assertEqual(len(respaldos), 20)
        self.assertTrue(all(memoria.verificar_respaldo(r) for r in respaldos))
        self.assertTrue(all(r.stat().st_mode & 0o777 == 0o600 for r in respaldos))
        # El más nuevo es el estado justo anterior al último guardado (25 recuerdos).
        import json
        self.assertEqual(len(json.loads(respaldos[-1].read_bytes())["recuerdos"]), 25)
        self.assertEqual(len(json.loads(respaldos[0].read_bytes())["recuerdos"]), 6)
        self.assertEqual(memoria.estado_memoria()["respaldos"], 20)

    def test_con_20_o_menos_no_se_borra_nada(self):
        for i in range(21):  # 20 respaldos (el primer guardado no tiene anterior)
            memoria.guardar_recuerdo(f"recuerdo {i}", "test")
        self.assertEqual(len(self.respaldos()), 20)

    def _veinticinco_sin_rotar(self):
        with patch.object(memoria, "MAX_RESPALDOS", 1000):
            for i in range(26):
                memoria.guardar_recuerdo(f"recuerdo {i}", "test")
        respaldos = self.respaldos()
        self.assertEqual(len(respaldos), 25)
        return respaldos

    def test_respaldo_nuevo_vacio_no_permite_borrar(self):
        respaldos = self._veinticinco_sin_rotar()
        respaldos[-1].write_bytes(b"")
        self.assertEqual(self.rotar(respaldos[-1].name), [])
        self.assertEqual(len(self.respaldos()), 25)

    def test_respaldo_nuevo_danado_no_permite_borrar(self):
        respaldos = self._veinticinco_sin_rotar()
        respaldos[-1].write_bytes(b'{"recuerdos": []}')  # contenido, pero huella distinta
        self.assertEqual(self.rotar(respaldos[-1].name), [])
        self.assertEqual(len(self.respaldos()), 25)

    def test_respaldo_nuevo_inexistente_no_permite_borrar(self):
        respaldos = self._veinticinco_sin_rotar()
        nombre = respaldos[-1].name
        respaldos[-1].unlink()
        self.assertEqual(self.rotar(nombre), [])
        self.assertEqual(len(self.respaldos()), 24)

    def test_danados_no_cuentan_como_copia_buena(self):
        respaldos = self._veinticinco_sin_rotar()
        for ruta in respaldos[-4:-1]:          # tres dañados entre los más nuevos
            ruta.write_bytes(b"{ roto")
        borrados = self.rotar(respaldos[-1].name)
        # 20 válidos + 3 dañados más nuevos se quedan; se borran los 2 más viejos.
        self.assertEqual(borrados, [respaldos[1].name, respaldos[0].name])
        quedan = self.respaldos()
        self.assertEqual(len(quedan), 23)
        self.assertEqual(sum(memoria.verificar_respaldo(r) for r in quedan), 20)

    def test_fallo_al_rotar_no_rompe_el_guardado(self):
        with patch.object(memoria, "_rotar_respaldos", side_effect=OSError("disco simulado")):
            for i in range(3):
                memoria.guardar_recuerdo(f"recuerdo {i}", "test")
        self.assertEqual(len(memoria.consultar_recuerdos()), 3)

    def test_rotacion_ignora_archivos_ajenos_y_enlaces(self):
        respaldos = self._veinticinco_sin_rotar()
        carpeta = respaldos[0].parent
        ajeno = carpeta / "nota.txt"
        ajeno.write_bytes(b"no es un respaldo")
        destino = self.dir / "fuera.json"
        destino.write_bytes(b"{}")
        enlace = carpeta / ("memoria.json.1." + "0" * 64 + ".bak")
        enlace.symlink_to(destino)
        self.rotar(respaldos[-1].name)
        self.assertTrue(ajeno.exists())
        self.assertTrue(destino.exists())       # nunca se sigue un enlace
        self.assertEqual(len([r for r in self.respaldos() if not r.is_symlink()]), 20)


class BaseVectores(Base):
    def setUp(self):
        super().setUp()
        self.parche_disco = patch.object(memoria, "GUARDAR_VECTORES_EN_DISCO", True)
        self.parche_disco.start()
        self.cache = self.dir / memoria.NOMBRE_ARCHIVO_VECTORES

    def tearDown(self):
        self.parche_disco.stop()
        super().tearDown()

    def reiniciar(self):
        """Simula reiniciar Elton: la RAM se vacía, el disco queda."""
        memoria.limpiar_cache_embeddings()
        self.embeddings.textos = 0


class PruebasVectoresEnDisco(BaseVectores):
    def test_al_reiniciar_no_se_recalculan(self):
        self.llenar(30)
        self.assertEqual(memoria.precalentar_vectores(), 30)
        self.assertTrue(self.cache.exists())
        self.assertEqual(stat.S_IMODE(self.cache.stat().st_mode), 0o600)
        antes = [r["id"] for r in memoria.buscar_recuerdos("el perro")]
        self.reiniciar()
        self.assertEqual(memoria.precalentar_vectores(), 0)
        self.assertEqual(memoria.vectores_en_cache(), 30)
        despues = [r["id"] for r in memoria.buscar_recuerdos("el perro")]
        self.assertEqual(self.embeddings.textos, 1)   # solo la consulta
        self.assertEqual(antes, despues)

    def test_la_busqueda_carga_el_disco_sin_precalentar(self):
        self.llenar(12)
        memoria.precalentar_vectores()
        self.reiniciar()
        memoria.buscar_recuerdos("gato")
        self.assertEqual(self.embeddings.textos, 1)
        self.assertEqual(memoria.vectores_en_cache(), 12)

    def test_otro_modelo_se_ignora_y_se_recalcula(self):
        self.llenar(10)
        memoria.precalentar_vectores()
        self.reiniciar()
        with patch.object(memoria, "MODELO_EMBEDDINGS", "otro-modelo:1b"):
            self.assertEqual(memoria.precalentar_vectores(), 10)
            self.reiniciar()
            self.assertEqual(memoria.precalentar_vectores(), 0)  # ya es del modelo nuevo

    def test_archivo_danado_se_ignora_y_se_rehace(self):
        self.llenar(10)
        memoria.precalentar_vectores()
        for danino in (b"", b"basura", self.cache.read_bytes()[:-5],
                       self.cache.read_bytes()[:60] + b"X" + self.cache.read_bytes()[61:]):
            with self.subTest(largo=len(danino)):
                self.cache.write_bytes(danino)
                self.reiniciar()
                self.assertEqual(memoria.precalentar_vectores(), 10)
                self.reiniciar()
                self.assertEqual(memoria.precalentar_vectores(), 0)

    def test_permisos_abiertos_o_enlace_se_ignoran(self):
        self.llenar(5)
        memoria.precalentar_vectores()
        os.chmod(self.cache, 0o644)
        self.reiniciar()
        self.assertEqual(memoria.precalentar_vectores(), 5)
        self.assertEqual(stat.S_IMODE(self.cache.stat().st_mode), 0o600)  # reescrito privado
        real = self.dir / "otro.bin"
        self.cache.rename(real)
        self.cache.symlink_to(real)
        self.reiniciar()
        self.assertEqual(memoria.cargar_vectores_disco(), 0)

    def test_sin_activar_no_se_escribe_nada(self):
        with patch.object(memoria, "GUARDAR_VECTORES_EN_DISCO", False):
            self.llenar(5)
            memoria.precalentar_vectores()
            memoria.buscar_recuerdos("perro")
            self.assertFalse(memoria.guardar_vectores_disco(forzar=True))
        self.assertFalse(self.cache.exists())

    def test_escritura_atomica_si_falla_queda_el_anterior(self):
        self.llenar(5)
        memoria.precalentar_vectores()
        bueno = self.cache.read_bytes()
        memoria.guardar_recuerdo("Dato nuevo sobre el coche", "sintetico")
        with patch.object(memoria.os, "replace", side_effect=OSError("disco lleno simulado")):
            self.assertEqual(memoria.precalentar_vectores(), 1)
        self.assertEqual(self.cache.read_bytes(), bueno)
        self.assertEqual(list(self.dir.glob(".memoria_vectores.bin.*.tmp")), [])
        self.assertTrue(memoria._VECTORES_SUCIOS)    # se reintentará
        self.assertTrue(memoria.guardar_vectores_disco())
        self.reiniciar()
        self.assertEqual(memoria.precalentar_vectores(), 0)

    def test_recuerdos_borrados_no_se_guardan(self):
        self.llenar(6)
        memoria.precalentar_vectores()
        memoria.eliminar_recuerdo(1)
        memoria.buscar_recuerdos("perro")           # descarta el vector del borrado
        memoria.guardar_vectores_disco(forzar=True)
        self.reiniciar()
        self.assertEqual(memoria.cargar_vectores_disco(), 5)

    def test_temporales_abandonados_se_limpian(self):
        viejo = self.dir / ".memoria_vectores.bin.abcd1234.tmp"
        viejo.write_bytes(b"a medias")
        hace_una_hora = time.time() - 3600
        os.utime(viejo, (hace_una_hora, hace_una_hora))
        reciente = self.dir / ".memoria_vectores.bin.beef.tmp"
        reciente.write_bytes(b"otro proceso escribiendo")
        self.llenar(3)
        memoria.precalentar_vectores()
        self.assertFalse(viejo.exists())
        self.assertTrue(reciente.exists())

    def test_formato_ida_y_vuelta(self):
        vectores = {("%064x" % i): memoria._normalizado([i + 1.0, 2.0, -3.5]) for i in range(4)}
        contenido = memoria._serializar_vectores("m", vectores)
        leidos = memoria._deserializar_vectores(contenido, "m")
        self.assertEqual(set(leidos), set(vectores))
        for huella, vector in vectores.items():
            for a, b in zip(vector, leidos[huella]):
                self.assertAlmostEqual(a, b, places=6)
        self.assertIsNone(memoria._deserializar_vectores(contenido, "otro"))
        self.assertEqual(memoria._deserializar_vectores(memoria._serializar_vectores("m", {}), "m"), {})


if __name__ == "__main__":
    unittest.main()
