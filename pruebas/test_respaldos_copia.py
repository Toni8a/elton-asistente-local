"""Respaldos, fase 2: copia verificada. Teléfono simulado; nunca toca ~/elton/respaldos."""

import hashlib
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_asistente import BaseAsistente  # noqa: E402
from test_asistente import asistente_chat, control, elton  # noqa: E402
import respaldos  # noqa: E402

ARCHIVOS = {"Camera/a.jpg": b"foto-a" * 100, "Screenshots/b.png": b"captura-b" * 50}


def _tar(contenidos, extra=None):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as paquete:
        for nombre, datos in {**contenidos, **(extra or {})}.items():
            info = tarfile.TarInfo(nombre)
            info.size = len(datos)
            paquete.addfile(info, io.BytesIO(datos))
    return buffer.getvalue()


class _Hecho:
    def __init__(self, salida):
        self.stdout, self.returncode = salida, 0


class _Proceso:
    def __init__(self, datos):
        self.stdin, self.stdout = io.BytesIO(), io.BytesIO(datos)

    def kill(self):
        pass

    def wait(self):
        return 0


class Telefono:
    """Simula el S23: find, sha256sum y tar."""

    def __init__(self, archivos, hashes_malos=(), extra_tar=None):
        self.archivos, self.hashes_malos, self.extra_tar = dict(archivos), set(hashes_malos), extra_tar
        self.ordenes = []

    def run(self, args, **kw):
        orden = args[-1]
        self.ordenes.append(orden)
        if "find " in orden:
            texto = "".join(f"{len(d)}\t1796782924.0\t{n}\n" for n, d in self.archivos.items())
            return _Hecho(texto if kw.get("text") else texto.encode())
        if "sha256sum" in orden:
            nombres = kw["input"].decode().split("\0")
            lineas = []
            for n in nombres:
                h = hashlib.sha256(self.archivos[n]).hexdigest()
                lineas.append(f"{'0' * 64 if n in self.hashes_malos else h}  {n}")
            return _Hecho("\n".join(lineas).encode())
        raise AssertionError(f"orden inesperada: {orden}")

    def popen(self, args, **kw):
        self.ordenes.append(args[-1])
        self.assertTar(args[-1])
        return _Proceso(_tar(self.archivos, self.extra_tar))

    @staticmethod
    def assertTar(orden):
        assert "tar -cf - --null -T -" in orden, orden


class BaseCopia(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.destino = Path(self.tmp.name) / "respaldos"
        self.destino.mkdir()
        for parche in (patch.object(respaldos, "directorio_respaldos", return_value=self.destino),
                       patch.object(respaldos, "carpeta_abierta", return_value=True)):
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(self.tmp.cleanup)

    def con(self, telefono):
        return [patch.object(respaldos.subprocess, "run", side_effect=telefono.run),
                patch.object(respaldos.subprocess, "Popen", side_effect=telefono.popen)]

    def copiar(self, telefono, equipo="s23", carpeta="fotos"):
        parches = self.con(telefono)
        for p in parches:
            p.start()
        try:
            return respaldos.copiar(equipo, carpeta)
        finally:
            for p in parches:
                p.stop()


class PruebasCopia(BaseCopia):
    def test_copia_verificada_y_reanudable(self):
        telefono = Telefono(ARCHIVOS, hashes_malos={"Screenshots/b.png"})
        texto = self.copiar(telefono)
        self.assertIn("copiados y verificados 1 archivos", texto)
        self.assertIn("la huella no coincide", texto)
        self.assertEqual((self.destino / "s23/fotos/Camera/a.jpg").read_bytes(), ARCHIVOS["Camera/a.jpg"])
        self.assertFalse((self.destino / "s23/fotos/Screenshots/b.png").exists())
        self.assertEqual(list(self.destino.rglob("*.part")), [])
        manifiesto = json.loads((self.destino / "_manifiestos/s23-fotos.json").read_text())["archivos"]
        self.assertEqual(set(manifiesto), {"Camera/a.jpg"})
        # Segunda vez: solo lo que faltaba.
        telefono.hashes_malos.clear()
        texto = self.copiar(telefono)
        self.assertIn("copiados y verificados 1 archivos", texto)
        self.assertIn("Quedan 0", texto)
        self.assertIn("no hay nada nuevo", self.copiar(telefono))
        historial = respaldos.historial()
        self.assertEqual([h["copiados"] for h in historial], [1, 1])

    def test_solo_lectura_en_el_telefono(self):
        telefono = Telefono(ARCHIVOS)
        self.copiar(telefono)
        for orden in telefono.ordenes:
            for prohibido in ("rm ", "mv ", " > ", "chmod", "unlink"):
                self.assertNotIn(prohibido, orden)

    def test_miembros_maliciosos_del_tar_se_ignoran(self):
        telefono = Telefono(ARCHIVOS, extra_tar={"../../fuera.txt": b"malo", "/etc/x": b"malo"})
        self.copiar(telefono)
        self.assertFalse((Path(self.tmp.name) / "fuera.txt").exists())
        self.assertEqual(sorted(p.name for p in (self.destino / "s23").rglob("*") if p.is_file()),
                         ["a.jpg", "b.png"])
        self.assertFalse(Path("/etc/x").exists() and Path("/etc/x").read_bytes() == b"malo")

    def test_version_anterior_se_conserva(self):
        final = self.destino / "s23/fotos/Camera/a.jpg"
        final.parent.mkdir(parents=True)
        final.write_bytes(b"version vieja")
        self.copiar(Telefono(ARCHIVOS))
        self.assertEqual(final.read_bytes(), ARCHIVOS["Camera/a.jpg"])
        anteriores = list(final.parent.glob("a.jpg.anterior-*"))
        self.assertEqual(len(anteriores), 1)
        self.assertEqual(anteriores[0].read_bytes(), b"version vieja")

    def test_carpeta_cerrada_o_no_autorizada(self):
        with patch.object(respaldos, "carpeta_abierta", return_value=False):
            with self.assertRaisesRegex(respaldos.ErrorRespaldo, "cifrado_respaldos.sh"):
                respaldos.copiar("s23", "fotos")
        for equipo, carpeta in (("macbook", "descargas"), ("s23", "../.ssh"), ("router", "fotos")):
            with self.assertRaises(respaldos.ErrorRespaldo):
                respaldos.copiar(equipo, carpeta)

    def test_nombres_raros(self):
        for malo in ("../x", "/abs", "a/../b", "a\nb", "a\\b", ""):
            self.assertFalse(respaldos.nombre_seguro(malo), malo)
        self.assertTrue(respaldos.nombre_seguro("WhatsApp Voice Notes/2026/PTT-1.opus"))


class PruebasPropuesta(BaseAsistente):
    def setUp(self):
        super().setUp()
        self.copias = []
        parches = [patch.object(respaldos, "inventario", return_value="S23 · fotos: 2 archivos, 1 KB.\nPor copiar: 2."),
                   patch.object(respaldos, "copiar", side_effect=lambda e, c: self.copias.append((e, c)) or "copiado ok")]
        for p in parches:
            p.start()
            self.addCleanup(p.stop)

    def test_comando_pide_confirmacion_y_copia_con_si(self):
        texto = self.comando("/respaldar s23 fotos")
        self.assertIn("S23 · fotos: 2 archivos", texto)
        self.assertIn("¿Copio a la MacBook (carpeta cifrada)", texto)
        self.assertEqual(self.copias, [])                     # nada sin el «sí»
        self.assertEqual(self.comando("sí"), "copiado ok")
        self.assertEqual(self.copias, [("s23", "fotos")])

    def test_comando_mal_escrito(self):
        for argumento in ("", "s23", "macbook descargas", "s23 /etc", "s23 fotos extra"):
            self.assertIn("Uso: /respaldar", self.comando(f"/respaldar {argumento}".strip()))
        self.assertEqual(self.copias, [])

    def test_modelo_que_pide_inventario_al_respaldar_se_convierte_en_propuesta(self):
        llamada = {"function": {"name": "respaldo_inventario", "arguments": {"equipo": "s23", "carpeta": "fotos"}}}
        quedan, copias = asistente_chat.convertir_a_copia([llamada])
        self.assertEqual(quedan, [])
        self.assertEqual(copias[0]["function"]["name"], "respaldar")
        texto = asistente_chat.propuesta_desde_llamadas(copias, self.sesion)
        self.assertIn("¿Copio a la MacBook", texto)
        self.assertEqual(self.copias, [])
        self.assertIsNotNone(self.sesion.asistente_pendiente)


if __name__ == "__main__":
    unittest.main()
