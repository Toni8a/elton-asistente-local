"""Preguntas de respaldo: Elton pregunta por umbral o por tiempo; nunca copia solo."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
sys.path.insert(0, str(RAIZ))

import respaldos  # noqa: E402

DIA = 86400
AHORA = 1_800_000_000


class BaseAviso(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        estado = Path(self.tmp.name) / "respaldos_avisos.json"
        for parche in (patch.object(respaldos, "_archivo_estado", return_value=estado),
                       patch.object(respaldos, "copiar", side_effect=AssertionError("nunca copia solo"))):
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(self.tmp.cleanup)

    def revisar_con(self, archivos_por_carpeta, manifiesto=None, abierta=True, ahora=AHORA):
        def listar(equipo, ruta):
            for carpeta, (ruta_android, _m) in respaldos.CARPETAS.items():
                if ruta_android == ruta and (equipo, carpeta) in archivos_por_carpeta:
                    return archivos_por_carpeta[(equipo, carpeta)]
            raise respaldos.ErrorRespaldo("no existe")
        with patch.object(respaldos, "_listar_android", side_effect=listar), \
                patch.object(respaldos, "carpeta_abierta", return_value=abierta), \
                patch.object(respaldos, "leer_manifiesto", return_value=manifiesto or {}):
            respaldos.revisar(ahora)


def _archivos(n, tamano=1000):
    return [(tamano, AHORA - 10, f"Camera/{i}.jpg") for i in range(n)]


class PruebasSugerencias(BaseAviso):
    def test_pocos_archivos_no_pregunta(self):
        self.revisar_con({("s23", "fotos"): _archivos(10)})
        self.assertEqual(respaldos.sugerencias(AHORA), [])

    def test_muchos_archivos_pequenos_no_pregunta(self):
        self.revisar_con({("s23", "fotos"): _archivos(500)})
        self.assertEqual(respaldos.sugerencias(AHORA), [])

    def test_tres_gb_pregunta(self):
        self.revisar_con({("s23", "fotos"): _archivos(60, tamano=60 * 1024**2)})
        [s] = respaldos.sugerencias(AHORA)
        self.assertEqual((s["equipo"], s["carpeta"], s["archivos"]), ("s23", "fotos", 60))
        self.assertIn("60 archivos nuevos", respaldos.texto_sugerencia(s))
        self.assertIn("Fotos del S23", respaldos.texto_sugerencia(s))

    def test_mucho_tamano_pregunta(self):
        self.revisar_con({("tableta", "videos"): _archivos(2, tamano=1600 * 1024**2)})
        [s] = respaldos.sugerencias(AHORA)
        self.assertEqual(s["carpeta"], "videos")

    def test_pocos_pero_mucho_tiempo_pregunta(self):
        self.revisar_con({("s23", "fotos"): _archivos(3)})
        self.assertEqual(respaldos.sugerencias(AHORA), [])
        self.assertEqual(respaldos.sugerencias(AHORA + 85 * DIA), [])
        self.assertEqual(len(respaldos.sugerencias(AHORA + 91 * DIA)), 1)

    def test_ahora_no_pospone_tres_semanas(self):
        self.revisar_con({("s23", "fotos"): _archivos(60, tamano=60 * 1024**2)})
        respaldos.posponer("s23", "fotos", AHORA)
        self.assertEqual(respaldos.sugerencias(AHORA + 20 * DIA), [])
        self.assertEqual(len(respaldos.sugerencias(AHORA + 22 * DIA)), 1)
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.posponer("s23", "../x")

    def test_tras_respaldar_deja_de_preguntar(self):
        self.revisar_con({("s23", "fotos"): _archivos(60, tamano=60 * 1024**2)})
        respaldos.anotar_respaldo("s23", "fotos", 0, AHORA)
        self.assertEqual(respaldos.sugerencias(AHORA), [])

    def test_carpeta_cerrada_solo_cuenta_el_tiempo(self):
        self.revisar_con({("s23", "fotos"): _archivos(500)}, abierta=False)
        self.assertEqual(respaldos.sugerencias(AHORA), [])
        [s] = respaldos.sugerencias(AHORA + 91 * DIA)
        self.assertIsNone(s["archivos"])
        self.assertIn("días que no se respalda", respaldos.texto_sugerencia(s))

    def test_estado_sin_nombres_de_archivo(self):
        self.revisar_con({("s23", "fotos"): _archivos(60)})
        texto = respaldos._archivo_estado().read_text()
        self.assertNotIn("Camera/", texto)
        self.assertEqual(oct(respaldos._archivo_estado().stat().st_mode & 0o777), "0o600")
        json.loads(texto)

    def test_equipo_apagado_no_rompe(self):
        self.revisar_con({})
        self.assertEqual(respaldos.sugerencias(AHORA), [])


if __name__ == "__main__":
    unittest.main()
