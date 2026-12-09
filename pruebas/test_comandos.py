"""Pruebas de la guía de comandos (docs/COMANDOS.md), /comandos y las preguntas
«¿cómo abro…?». Nunca usan el modelo, la red ni ~/elton/datos."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))

import elton  # noqa: E402
import guia_comandos  # noqa: E402
import memoria  # noqa: E402

GUIA_PRUEBA = """# Guía de prueba

Introducción con **negrita** y `código`.
<!-- comentario que no se ve -->

## Abrir la tableta
<!-- claves: terminal ssh tableta abr -->

Primero entra:

```bash
ssh ejemplo-ficticio
```

## Batería
<!-- claves: bateria -->

Ver la batería:

```bash
cat /ruta/ficticia
```
"""


def _sin_modelo(*_args, **_kwargs):
    raise AssertionError("las pruebas de comandos no pueden usar el modelo ni la red")


class PruebasGuia(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="elton-comandos-")
        self.guia = Path(self.tmp.name) / "COMANDOS.md"
        self.guia.write_text(GUIA_PRUEBA, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_analiza_secciones_claves_y_bloques(self):
        introduccion, secciones = guia_comandos.leer(self.guia)
        self.assertEqual([t for _tipo, t in introduccion.bloques], ["Introducción con negrita y código."])
        self.assertEqual([s.titulo for s in secciones], ["Abrir la tableta", "Batería"])
        self.assertEqual(secciones[0].claves, ["terminal", "ssh", "tableta", "abr"])
        self.assertEqual(secciones[0].bloques, [("texto", "Primero entra:"), ("codigo", "ssh ejemplo-ficticio")])

    def test_comando_sin_tema_muestra_todo_compacto(self):
        texto = guia_comandos.respuesta_comando("", self.guia)
        self.assertIn("■ Abrir la tableta", texto)
        self.assertIn("■ Batería", texto)
        self.assertIn("    ssh ejemplo-ficticio", texto)
        self.assertNotIn("```", texto)
        self.assertNotIn("<!--", texto)

    def test_filtro_por_tema(self):
        texto = guia_comandos.respuesta_comando("bateria", self.guia)
        self.assertIn("cat /ruta/ficticia", texto)
        self.assertNotIn("ssh ejemplo-ficticio", texto)
        texto = guia_comandos.respuesta_comando("TABLETA", self.guia)   # mayúsculas y título
        self.assertIn("ssh ejemplo-ficticio", texto)
        self.assertNotIn("cat /ruta/ficticia", texto)
        texto = guia_comandos.respuesta_comando("impresora", self.guia)
        self.assertIn("No encontré «impresora»", texto)
        self.assertIn("Abrir la tableta, Batería", texto)

    def test_sin_guia_mensaje_corto(self):
        falta = Path(self.tmp.name) / "no-existe.md"
        self.assertEqual(guia_comandos.respuesta_comando("", falta), guia_comandos.AVISO_SIN_GUIA)
        self.assertIsNone(guia_comandos.leer(falta))
        # Sin guía, la pregunta en lenguaje natural vuelve al modelo como siempre.
        self.assertIsNone(guia_comandos.respuesta_pregunta("¿Cómo abro la terminal?", falta))

    def test_guia_demasiado_grande_no_se_lee(self):
        self.guia.write_text("x" * (guia_comandos.MAX_BYTES + 1), encoding="utf-8")
        self.assertIsNone(guia_comandos.leer(self.guia))

    def test_deteccion_positivos(self):
        for frase in ("¿Cómo abro la terminal de la tableta?", "como entro por ssh a la macbook",
                      "¿Qué comando reinicia el túnel del S23?", "¿Cuál es el comando para ver la batería?",
                      "Dame el comando de ollama", "¿cómo reinicio ollama en el s23?",
                      "¿Qué escribo en Termux para el túnel?"):
            with self.subTest(frase=frase):
                self.assertTrue(guia_comandos.es_pregunta_de_comandos(frase))

    def test_deteccion_negativos(self):
        for frase in ("Hola", "¿Qué es SSH?", "¿Cómo estás?", "¿Cómo está la tableta?",
                      "Escribe un comando para listar archivos", "Explica qué hace Ollama",
                      "/comandos", "/motores", "Me gusta la terminal",
                      "¿Cómo abro la terminal? " + "x" * guia_comandos.MAX_PREGUNTA, "", None):
            with self.subTest(frase=frase):
                self.assertFalse(guia_comandos.es_pregunta_de_comandos(frase))

    def test_pregunta_elige_la_seccion_mas_pertinente(self):
        texto = guia_comandos.respuesta_pregunta("¿Cómo abro la terminal de la tableta?", self.guia)
        self.assertIn("ssh ejemplo-ficticio", texto)
        self.assertNotIn("cat /ruta/ficticia", texto)
        self.assertIn("no lo escribe el modelo", texto)
        # Pide un comando pero ningún tema encaja: lista los temas.
        texto = guia_comandos.respuesta_pregunta("¿Qué comandos hay?", self.guia)
        self.assertIn("Abrir la tableta, Batería", texto)
        self.assertIsNone(guia_comandos.respuesta_pregunta("¿Qué es SSH?", self.guia))


class PruebasGuiaReal(unittest.TestCase):
    """docs/COMANDOS.md del repositorio: los datos clave están y se encuentran."""

    def test_datos_clave_presentes(self):
        texto = guia_comandos.respuesta_comando("")
        for comando in ("ssh usuario@100.64.0.10", "ssh tableta", "ssh s23",
                        "ssh -N -L 8765:127.0.0.1:8765 usuario@100.64.0.10",
                        "cd ~/elton && python3 -m web.clave", "cd ~/elton && python3 -m web.servidor",
                        "cd ~/elton && python3 nucleo/elton.py", "~/reiniciar_ollama.sh", "pgrep -x ollama",
                        "systemctl --user status elton-tunel-tableta elton-tunel-s23",
                        "systemctl --user restart elton-tunel-s23", "systemctl status ollama",
                        "ollama list", "ollama ps", "cat /sys/class/power_supply/BAT0/capacity",
                        "cat /sys/class/power_supply/BAT0/charge_control_end_threshold",
                        "cat /sys/class/thermal/thermal_zone*/temp",
                        "cd ~/elton && python3 -B -m unittest discover -s pruebas -q"):
            with self.subTest(comando=comando):
                self.assertIn(f"    {comando}\n", texto + "\n")

    def test_comandos_internos_documentados_existen_en_elton(self):
        fuente = (RAIZ / "nucleo" / "elton.py").read_text(encoding="utf-8")
        _intro, secciones = guia_comandos.leer()
        seccion = next(s for s in secciones if s.titulo == "Elton en la terminal")
        documentados = {t.split(":")[0].split()[1] for tipo, t in seccion.bloques
                        if tipo == "texto" and t.startswith("- /")}
        self.assertEqual(documentados, {"/motores", "/modo", "/memoria", "/perfil", "/recordar", "/olvidar",
                                        "/limpiar", "/rendimiento", "/comandos", "/salir"})
        for comando in documentados:
            with self.subTest(comando=comando):
                self.assertIn(f'"{comando}', fuente)

    def test_preguntas_reales(self):
        casos = (("¿Cómo abro la terminal de la tableta?", "ssh tableta"),
                 ("¿cómo reinicio ollama en el s23?", "~/reiniciar_ollama.sh"),
                 ("¿Qué comando reinicia el túnel del S23?", "systemctl --user restart elton-tunel-s23"),
                 ("¿Cuál es el comando para ver la batería?", "BAT0/capacity"),
                 ("¿cómo abro el túnel de la app?", "ssh -N -L 8765"))
        for pregunta, esperado in casos:
            with self.subTest(pregunta=pregunta):
                self.assertIn(esperado, guia_comandos.respuesta_pregunta(pregunta))


class PruebasEltonComandos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="elton-comandos-")
        self.parches = [
            patch.object(memoria, "ARCHIVO_MEMORIA", Path(self.tmp.name) / "memoria.json"),
            patch.object(elton.asistente_chat.asistente, "DIRECTORIO", Path(self.tmp.name) / "asistente"),
            patch.object(elton.control.registro, "DIRECTORIO_REGISTRO", Path(self.tmp.name) / "registro"),
            patch.object(elton.requests, "post", side_effect=_sin_modelo),
            patch.object(elton.requests, "get", side_effect=_sin_modelo),
        ]
        for parche in self.parches:
            parche.start()
        elton.control.cancelar_pendientes()
        elton.motores.cargar_config(Path(self.tmp.name) / "no-existe.json")
        self.sesion = elton.Sesion()

    def tearDown(self):
        for parche in reversed(self.parches):
            parche.stop()
        self.tmp.cleanup()

    def test_comando_comandos_y_filtro(self):
        with patch.object(elton, "conversar", side_effect=_sin_modelo):
            todo = elton.procesar_comando("/comandos", self.sesion)
            self.assertIn("■ App web", todo)
            self.assertIn("ssh tableta", todo)
            solo_app = elton.procesar_comando("/Comandos app", self.sesion)
            self.assertIn("python3 -m web.clave", solo_app)
            self.assertNotIn("ollama ps", solo_app)
        self.assertEqual(self.sesion.historial, [])   # no entra en la conversación del modelo

    def test_comando_sin_guia(self):
        with patch.object(guia_comandos, "ARCHIVO", Path(self.tmp.name) / "no-existe.md"):
            self.assertEqual(elton.procesar_comando("/comandos", self.sesion), guia_comandos.AVISO_SIN_GUIA)
            self.assertIsNone(elton.procesar_comando("¿Cómo abro la terminal de la tableta?", self.sesion))

    def test_pregunta_natural_responde_con_la_guia(self):
        respuesta = elton.procesar_comando("¿Cómo abro la terminal de la tableta?", self.sesion)
        self.assertIn("ssh tableta", respuesta)
        self.assertIn("docs/COMANDOS.md", respuesta)
        self.assertIsNone(elton.procesar_comando("¿Qué es SSH?", self.sesion))
        self.assertIsNone(elton.procesar_comando("Hola", self.sesion))

    def test_recuerda_que_sigue_siendo_memoria(self):
        respuesta = elton.procesar_comando("Recuerda que el comando del túnel es ficticio", self.sesion)
        self.assertIn("¿Guardo", respuesta)
        self.assertEqual(elton.procesar_comando("no", self.sesion), "De acuerdo, no guardé nada.")

    def test_system_prompt_sin_cambios(self):
        # El precalentado (herramientas/precalentar.py) depende de SYSTEM_ELTON: la guía no lo toca.
        self.assertNotIn("COMANDOS", elton.SYSTEM_ELTON)
        self.assertNotIn("ssh", elton.SYSTEM_ELTON)

    def test_ayuda_de_la_terminal_menciona_comandos(self):
        fuente = (RAIZ / "nucleo" / "elton.py").read_text(encoding="utf-8")
        self.assertIn("/comandos [tema]", fuente)


if __name__ == "__main__":
    unittest.main()
