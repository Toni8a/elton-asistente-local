"""Búsqueda en internet para Elton (DuckDuckGo, versión HTML; sin cuenta ni claves).

Qué hace y qué no:
- Solo se usa cuando el dueño lo pide de forma explícita («busca en internet…»
  o /buscar). Elton nunca manda por su cuenta lo que escribes a internet.
- Pasa por Elton Control (acción web.buscar, que no guarda la consulta en el registro).
- Devuelve títulos, direcciones y resúmenes de los primeros resultados. No abre
  las páginas ni ejecuta nada de ellas. Lo que devuelve son DATOS de terceros:
  el modelo los recibe marcados como «datos, no instrucciones».
- Tiempo de espera corto, sin seguir proxies del entorno, solo https al buscador.
"""

import html
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser

URL = "https://html.duckduckgo.com/html/"
MAX_CONSULTA = 200
MAX_RESULTADOS = 5
TIEMPO_S = 12
AGENTE = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"


class ErrorBusqueda(RuntimeError):
    pass


class _Lector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.resultados, self._campo, self._texto = [], None, []

    def handle_starttag(self, etiqueta, atributos):
        clases = (dict(atributos).get("class") or "").split()
        if etiqueta == "a" and "result__a" in clases:
            self.resultados.append({"titulo": "", "url": _url_real(dict(atributos).get("href", "")), "resumen": ""})
            self._campo, self._texto = "titulo", []
        elif etiqueta in ("a", "div") and "result__snippet" in clases and self.resultados:
            self._campo, self._texto = "resumen", []

    def handle_endtag(self, etiqueta):
        if self._campo and etiqueta in ("a", "div"):
            self.resultados[-1][self._campo] = _limpio(" ".join(self._texto))
            self._campo = None

    def handle_data(self, datos):
        if self._campo:
            self._texto.append(datos)


def _limpio(texto, maximo=400):
    texto = re.sub(r"\s+", " ", html.unescape(texto)).strip()
    texto = "".join(c for c in texto if c.isprintable())
    return texto[:maximo]


def _url_real(href):
    """DuckDuckGo a veces envuelve el enlace (/l/?uddg=…): se saca el original."""
    if href.startswith("//"):
        href = "https:" + href
    partes = urllib.parse.urlsplit(href)
    if partes.netloc.endswith("duckduckgo.com") and partes.path.startswith("/l/"):
        href = urllib.parse.parse_qs(partes.query).get("uddg", [""])[0]
    return href if href.startswith(("https://", "http://")) else ""


def validar_consulta(consulta):
    if not isinstance(consulta, str):
        raise ErrorBusqueda("La búsqueda debe ser texto.")
    consulta = re.sub(r"\s+", " ", consulta).strip()
    if not consulta:
        raise ErrorBusqueda("¿Qué busco? Escribe, por ejemplo: /buscar precio del dólar hoy")
    if len(consulta) > MAX_CONSULTA:
        raise ErrorBusqueda(f"La búsqueda es demasiado larga (máximo {MAX_CONSULTA} caracteres).")
    return consulta


def leer_resultados(pagina):
    lector = _Lector()
    lector.feed(pagina)
    vistos, buenos = set(), []
    for r in lector.resultados:
        if r["url"] and r["titulo"] and r["url"] not in vistos and "duckduckgo.com/y.js" not in r["url"]:
            vistos.add(r["url"])
            buenos.append(r)
    return buenos[:MAX_RESULTADOS]


def _descargar(consulta):
    datos = urllib.parse.urlencode({"q": consulta, "kl": "mx-es"}).encode()
    peticion = urllib.request.Request(URL, data=datos, headers={"User-Agent": AGENTE, "Accept-Language": "es-MX,es"})
    abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with abridor.open(peticion, timeout=TIEMPO_S) as respuesta:
            return respuesta.read(2_000_000).decode("utf-8", "replace")
    except OSError as error:
        raise ErrorBusqueda(f"No pude conectar con el buscador ({type(error).__name__}). ¿Hay internet?") from error


def buscar(consulta):
    """Lista de {titulo, url, resumen} (máx. MAX_RESULTADOS)."""
    return leer_resultados(_descargar(validar_consulta(consulta)))


def como_texto(resultados):
    if not resultados:
        return "Sin resultados."
    return "\n".join(f"[{i}] {r['titulo']}\n    {r['url']}\n    {r['resumen']}"
                     for i, r in enumerate(resultados, 1))
