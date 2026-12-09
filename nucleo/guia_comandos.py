"""Guía de comandos de terminal (docs/COMANDOS.md), sin pasar por el modelo.

docs/COMANDOS.md es la única fuente: aquí solo se lee, se trocea en secciones
y se muestra tal cual. Nada se genera ni se inventa, así que los comandos
salen exactos aunque el modelo pequeño no los recuerde.

Formato que entiende (el de docs/COMANDOS.md):
- «## Título» empieza una sección; lo que va antes es la introducción.
- «<!-- claves: a b c -->» justo debajo: palabras (sin tildes) para encontrarla.
- Bloques ```bash … ``` = comandos; el resto de líneas = texto explicativo.
"""

import re
import unicodedata
from pathlib import Path

ARCHIVO = Path(__file__).resolve().parent.parent / "docs" / "COMANDOS.md"
MAX_BYTES = 64 * 1024          # la guía es pequeña; algo mayor sería un error
MAX_PREGUNTA = 200             # un texto largo pegado no es una pregunta rápida
MAX_SECCIONES_RESPUESTA = 2

AVISO_SIN_GUIA = ("No encuentro la guía de comandos (docs/COMANDOS.md). "
                  "Debería estar en la carpeta docs de Elton.")

# Para la pregunta en lenguaje natural hacen falta DOS cosas: una palabra
# técnica de terminal y una forma de pedir instrucciones. Así «¿qué es SSH?»
# o «¿cómo está la tableta?» siguen yendo al modelo.
_PALABRAS_TECNICAS = ("terminal", "consola", "comando", "ssh", "tunel", "termux",
                      "ollama", "systemctl", "sudo")
# «comando» solo no basta: «escribe un comando para…» es trabajo para el modelo.
_FORMAS_DE_PEDIR = ("como", "cual", "dime", "dame", "muestrame", "ensename", "recuerdame",
                    "necesito", "que comando", "que escribo", "que pongo", "que tecleo")
# Palabras tan generales que casi no distinguen una sección de otra.
_GENERICAS = {"terminal", "consola", "comando"}


class Seccion:
    def __init__(self, titulo):
        self.titulo = titulo
        self.claves = []
        self.bloques = []      # [("texto"|"codigo", contenido)]

    def a_dict(self):
        return {"titulo": self.titulo,
                "bloques": [{"tipo": tipo, "texto": texto} for tipo, texto in self.bloques]}


def normalizar(texto):
    """Minúsculas y sin tildes, para comparar palabras."""
    texto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _limpiar_texto(linea):
    """Quita el marcado de Markdown que no se ve bien en texto plano."""
    linea = linea.replace("**", "").replace("`", "")
    return re.sub(r"<!--.*?-->", "", linea).strip()


def leer(archivo=None):
    """(introducción, [Seccion]) o None si la guía no existe o no se puede leer."""
    ruta = Path(archivo or ARCHIVO)
    try:
        if not ruta.is_file() or ruta.stat().st_size > MAX_BYTES:
            return None
        contenido = ruta.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return analizar(contenido)


def analizar(contenido):
    introduccion = Seccion("")
    secciones = []
    actual = introduccion
    codigo = None              # líneas del bloque de código abierto
    for linea in contenido.splitlines():
        if codigo is not None:
            if linea.strip().startswith("```"):
                if codigo:
                    actual.bloques.append(("codigo", "\n".join(codigo)))
                codigo = None
            else:
                codigo.append(linea.rstrip())
            continue
        if linea.strip().startswith("```"):
            codigo = []
            continue
        claves = re.match(r"^\s*<!--\s*claves:(.*?)-->\s*$", linea)
        if claves:
            actual.claves.extend(normalizar(claves.group(1)).split())
            continue
        if linea.startswith("## "):
            actual = Seccion(linea[3:].strip())
            secciones.append(actual)
            continue
        if linea.startswith("# "):
            continue           # el título del documento
        texto = _limpiar_texto(linea)
        if texto:
            actual.bloques.append(("texto", texto))
    if codigo:                 # bloque sin cerrar: se muestra igual
        actual.bloques.append(("codigo", "\n".join(codigo)))
    return introduccion, secciones


def formatear(secciones):
    """Texto compacto para la terminal: títulos y comandos con sangría."""
    partes = []
    for seccion in secciones:
        lineas = [f"■ {seccion.titulo}"]
        for tipo, texto in seccion.bloques:
            if tipo == "codigo":
                lineas.extend(f"    {linea}" for linea in texto.splitlines())
            else:
                lineas.append(texto)
        partes.append("\n".join(lineas))
    return "\n\n".join(partes)


def _palabras(texto):
    return re.findall(r"[a-z0-9/]+", normalizar(texto))


def _coincide(palabra, clave):
    """«reinicio» encaja con la clave «reinici»; «s23» solo con «s23»."""
    return palabra.startswith(clave) or (len(palabra) >= 4 and clave.startswith(palabra))


def filtrar(secciones, tema):
    """Secciones cuyo título o claves contienen TODAS las palabras del tema."""
    palabras = _palabras(tema)
    if not palabras:
        return list(secciones)
    elegidas = []
    for seccion in secciones:
        titulo = normalizar(seccion.titulo)
        if all(p in titulo or any(_coincide(p, c) for c in seccion.claves) for p in palabras):
            elegidas.append(seccion)
    return elegidas


def _temas(secciones):
    return ", ".join(s.titulo for s in secciones)


def respuesta_comando(argumento="", archivo=None):
    """Texto de /comandos [tema]."""
    guia = leer(archivo)
    if guia is None:
        return AVISO_SIN_GUIA
    _introduccion, secciones = guia
    tema = argumento.strip()
    elegidas = filtrar(secciones, tema) if tema else secciones
    if not elegidas:
        return (f"No encontré «{tema[:60]}» en la guía de comandos. Temas: {_temas(secciones)}.\n"
                "Prueba, por ejemplo, /comandos tableta o /comandos app.")
    cabecera = ("Guía de comandos (docs/COMANDOS.md). Para un solo tema: /comandos <tema>, "
                "por ejemplo /comandos s23.") if not tema else f"Comandos sobre «{tema[:60]}»:"
    return f"{cabecera}\n\n{formatear(elegidas)}"


def es_pregunta_de_comandos(mensaje):
    """True si el mensaje pide claramente un comando de terminal (regla fija y prudente)."""
    if not isinstance(mensaje, str) or len(mensaje) > MAX_PREGUNTA or mensaje.strip().startswith("/"):
        return False
    palabras = _palabras(mensaje)
    texto = " ".join(palabras)
    tecnica = any(p.startswith(t) for p in palabras for t in _PALABRAS_TECNICAS)
    pide = any(re.search(rf"(?<![a-z0-9/]){f}", texto) for f in _FORMAS_DE_PEDIR)
    return tecnica and pide


def _puntuacion(seccion, palabras):
    total = 0.0
    for clave in seccion.claves:
        if any(_coincide(p, clave) for p in palabras):
            total += 0.5 if clave in _GENERICAS else 1.0
    return total


def secciones_para(mensaje, secciones):
    """Las secciones con más palabras clave del mensaje (como mucho 2)."""
    palabras = _palabras(mensaje)
    puntos = [(_puntuacion(s, palabras), s) for s in secciones]
    mejor = max((p for p, _s in puntos), default=0)
    if mejor <= 0:
        return []
    return [s for p, s in puntos if p == mejor][:MAX_SECCIONES_RESPUESTA]


def respuesta_pregunta(mensaje, archivo=None):
    """Respuesta fija a «¿cómo abro la terminal de la tableta?» o None si no es esa pregunta."""
    if not es_pregunta_de_comandos(mensaje):
        return None
    guia = leer(archivo)
    if guia is None:
        return None            # sin guía, que conteste el modelo como siempre
    _introduccion, secciones = guia
    elegidas = secciones_para(mensaje, secciones)
    if not elegidas:
        return ("En la guía de comandos tengo estos temas: " + _temas(secciones) + ".\n"
                "Escribe /comandos para verlos todos o /comandos <tema> (por ejemplo /comandos tableta).")
    return ("Esto dice la guía de comandos (docs/COMANDOS.md):\n\n" + formatear(elegidas) +
            "\n\n(Sale tal cual de la guía, no lo escribe el modelo. Para verla entera: /comandos.)")
