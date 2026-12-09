"""Fechas y horas en español para los recordatorios. Código fijo, sin modelos.

Entiende expresiones como «mañana 9:00», «pasado mañana a las 9 pm»,
«en 20 minutos», «el viernes a las 18:30», «15/12 10:00» o «24 de diciembre
a las 8 am», siempre en la zona horaria del dueño (America/Mexico_City).

Regla de oro: si hay dudas, NO se adivina. «mañana» sin hora, «a las 9» sin
decir si es de la mañana o de la noche, o una hora que ya pasó hoy devuelven
estado «ambiguo» con una pregunta para el dueño.

Convenciones (documentadas en docs/ASISTENTE.md):
- «9:00», «09:00», «21:30» (con dos puntos) son horas de reloj de 24 h.
- «a las 9» sin más es ambiguo: hay que decir «9 am», «9 pm», «9 de la noche»
  o usar «21:00».
- «15/12» es día/mes (como en México), nunca mes/día.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ZONA = ZoneInfo("America/Mexico_City")
MAX_ANTELACION = timedelta(days=5 * 366)   # más de 5 años: casi seguro un error
MAX_TEXTO = 200

OK = "ok"
AMBIGUO = "ambiguo"
NO_ENTENDIDO = "no_entendido"
PASADO = "pasado"

DIAS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")
NUMEROS = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
           "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "quince": 15,
           "veinte": 20, "treinta": 30, "cuarenta": 40, "cuarenta y cinco": 45, "noventa": 90}
AYUDA = ("Escríbelo así, por ejemplo: «mañana 9:00», «hoy a las 9 pm», «en 30 minutos», "
         "«el viernes 18:30» o «15/12 10:00».")


@dataclass
class Interpretacion:
    estado: str                 # ok | ambiguo | no_entendido | pasado
    momento: datetime = None    # con zona horaria, solo si estado == ok
    resto: str = ""             # el texto que sigue a la expresión de tiempo
    mensaje: str = ""           # pregunta o explicación para el dueño

    @property
    def ok(self):
        return self.estado == OK


def _normalizar_con_mapa(texto):
    """Minúsculas sin tildes y, para cada carácter, su posición en el original."""
    salida, mapa = [], []
    for posicion, caracter in enumerate(texto):
        convertido = unicodedata.normalize("NFKD", caracter.casefold())
        for c in convertido:
            if not unicodedata.combining(c):
                salida.append(c)
                mapa.append(posicion)
    mapa.append(len(texto))
    return "".join(salida), mapa


_NUM = r"(\d{1,3}|" + "|".join(sorted(map(re.escape, NUMEROS), key=len, reverse=True)) + r")"
_SUFIJO = r"(?:\s*(am|pm|a\.\s?m\.?|p\.\s?m\.?)(?![a-z])|\s+de\s+la\s+(manana|tarde|noche|madrugada)\b)"
_RE = {
    "relativo": re.compile(r"(?:en|dentro\s+de)\s+(media\s+hora|" + _NUM +
                           r"\s*(minutos?|mins?|horas?|hrs?|h|dias?)\b(\s+y\s+media)?)"),
    "pasado_manana": re.compile(r"pasado\s+manana\b"),
    "manana": re.compile(r"manana\b(?!\s+de\s+la)"),
    "hoy": re.compile(r"hoy\b"),
    "dia_semana": re.compile(r"(?:el\s+)?(?:(proximo|este)\s+)?(" + "|".join(DIAS) +
                             r")\b(\s+que\s+viene|\s+proximo)?"),
    "iso": re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:t|\b)"),
    "numerica": re.compile(r"(?:el\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/])"),
    "con_mes": re.compile(r"(?:el\s+)?(\d{1,2})\s+de\s+(" + "|".join(MESES) + r")(?:\s+(?:de|del)\s+(\d{4}))?\b"),
    "mediodia": re.compile(r"(?:a\s+|al\s+)?medio\s?dia\b"),
    "medianoche": re.compile(r"(?:a\s+(?:la\s+)?)?media\s?noche\b"),
    "reloj": re.compile(r"(?:a\s+las?\s+)?(\d{1,2}):(\d{2})(?::00)?(?:\s*(?:hrs?|h)\b)?" + _SUFIJO + r"?"),
    "a_las": re.compile(r"a\s+las?\s+(\d{1,2})(?![\d:])(?:\s*(?:hrs?|h)\b)?" + _SUFIJO + r"?"),
    "suelta": re.compile(r"(\d{1,2})" + _SUFIJO),
    "franja": re.compile(r"(?:en|por)\s+la\s+(manana|tarde|noche)\b"),
}
_SEPARADOR = re.compile(r"[\s,]*")


class _Duda(Exception):
    def __init__(self, estado, mensaje):
        super().__init__(mensaje)
        self.estado, self.mensaje = estado, mensaje


def _numero(texto):
    texto = texto.strip()
    return int(texto) if texto.isdigit() else NUMEROS.get(texto)


def _hora_con_sufijo(hora, minuto, am_pm, franja, original):
    """Convierte la hora de 12 h a 24 h según «am/pm» o «de la mañana/tarde/noche»."""
    sufijo = (am_pm or "").replace(".", "").replace(" ", "")
    if sufijo:
        if not 1 <= hora <= 12:
            raise _Duda(NO_ENTENDIDO, f"«{original}» no es una hora válida con am/pm.")
        if sufijo == "am":
            return (0 if hora == 12 else hora), minuto
        return (12 if hora == 12 else hora + 12), minuto
    if franja == "manana":
        if not 1 <= hora <= 11:
            raise _Duda(AMBIGUO, f"«{original}» no es clara. Usa, por ejemplo, «9 am» o «09:00».")
        return hora, minuto
    if franja == "madrugada":
        if not 0 <= hora <= 6:
            raise _Duda(AMBIGUO, f"«{original}» no es clara. Usa, por ejemplo, «3 am» o «03:00».")
        return hora, minuto
    if franja == "tarde":
        if hora == 12:
            return 12, minuto
        if not 1 <= hora <= 9:
            raise _Duda(AMBIGUO, f"«{original}» no es clara. Usa, por ejemplo, «5 pm» o «17:00».")
        return hora + 12, minuto
    if franja == "noche":
        if not 6 <= hora <= 11:
            raise _Duda(AMBIGUO, f"«{original}» no es clara. Usa, por ejemplo, «9 pm» o «21:00».")
        return hora + 12, minuto
    return hora, minuto


def _leer_hora(texto, pos):
    """Hora al principio de texto[pos:] → ((hora, minuto), fin) o None."""
    for nombre in ("mediodia", "medianoche", "reloj", "a_las", "suelta", "franja"):
        m = _RE[nombre].match(texto, pos)
        if not m:
            continue
        original = m.group(0).strip()
        if nombre == "mediodia":
            return (12, 0), m.end()
        if nombre == "medianoche":
            raise _Duda(AMBIGUO, "«medianoche» es ambigua (¿al empezar o al terminar el día?). "
                                 "Usa, por ejemplo, «23:59» o «mañana 00:00».")
        if nombre == "franja":
            raise _Duda(AMBIGUO, f"«{original}» no dice la hora exacta. ¿A qué hora? {AYUDA}")
        hora = int(m.group(1))
        minuto = int(m.group(2)) if nombre == "reloj" else 0
        am_pm, franja = (m.group(3), m.group(4)) if nombre == "reloj" else (m.group(2), m.group(3))
        if minuto > 59 or hora > 23:
            raise _Duda(NO_ENTENDIDO, f"«{original}» no es una hora válida.")
        if am_pm or franja:
            return _hora_con_sufijo(hora, minuto, am_pm, franja, original), m.end()
        if nombre == "a_las" and 1 <= hora <= 12:
            raise _Duda(AMBIGUO, f"«{original}»: ¿de la mañana o de la noche? Escribe, por ejemplo, "
                                 f"«{hora} am», «{hora} pm» o «{hora + 12 if hora < 12 else 12:02d}:00».")
        return (hora, minuto), m.end()
    return None


def _siguiente_dia_semana(hoy, indice, modificador, original):
    diferencia = (indice - hoy.weekday()) % 7
    if diferencia == 0:
        if modificador == "este":
            return hoy
        if modificador == "proximo":
            return hoy + timedelta(days=7)
        raise _Duda(AMBIGUO, f"Hoy ya es {DIAS[indice].replace('miercoles', 'miércoles').replace('sabado', 'sábado')}. "
                             f"¿Lo quieres para hoy («hoy …») o para la semana que viene («el próximo {original}»)?")
    return hoy + timedelta(days=diferencia)


def _fecha_valida(anio, mes, dia, original):
    try:
        return date(anio, mes, dia)
    except ValueError:
        raise _Duda(NO_ENTENDIDO, f"«{original}» no es una fecha válida.") from None


HORA_MADRUGADA = 5   # antes de las 5:00, «mañana» puede querer decir «hoy más tarde»


def _leer_fecha(texto, pos, ahora):
    """Fecha al principio de texto[pos:] → (date, fin) o None."""
    hoy = ahora.date()
    for nombre in ("pasado_manana", "manana", "hoy", "dia_semana", "iso", "numerica", "con_mes"):
        m = _RE[nombre].match(texto, pos)
        if not m:
            continue
        original = m.group(0).strip()
        if nombre == "pasado_manana":
            return hoy + timedelta(days=2), m.end()
        if nombre == "manana":
            if ahora.hour < HORA_MADRUGADA:
                raise _Duda(AMBIGUO, (
                    f"Son las {ahora:%H:%M}: ¿«mañana» es hoy {hoy.day}/{hoy.month} o el "
                    f"{(hoy + timedelta(days=1)).day}/{(hoy + timedelta(days=1)).month}? "
                    "Escribe «hoy …» o la fecha, por ejemplo «"
                    f"{(hoy + timedelta(days=1)).day}/{(hoy + timedelta(days=1)).month} 9:00»."))
            return hoy + timedelta(days=1), m.end()
        if nombre == "hoy":
            return hoy, m.end()
        if nombre == "dia_semana":
            modificador = m.group(1) or ("proximo" if m.group(3) else None)
            return _siguiente_dia_semana(hoy, DIAS.index(m.group(2)), modificador, m.group(2)), m.end()
        if nombre == "iso":
            return _fecha_valida(int(m.group(1)), int(m.group(2)), int(m.group(3)), original), m.end()
        dia = int(m.group(1))
        mes = int(m.group(2)) if nombre == "numerica" else MESES.index(m.group(2)) + 1
        if m.group(3) is not None:
            anio = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
            return _fecha_valida(anio, mes, dia, original), m.end()
        # Sin año: la próxima vez que llegue esa fecha (hoy incluido).
        for anio in range(hoy.year, hoy.year + 9):
            try:
                fecha = date(anio, mes, dia)
            except ValueError:
                continue
            if fecha >= hoy:
                return fecha, m.end()
        raise _Duda(NO_ENTENDIDO, f"«{original}» no es una fecha válida.")
    return None


def _leer_relativo(texto, pos):
    """«en 20 minutos», «dentro de 2 horas», «en media hora» → (timedelta, es_dias, fin) o None."""
    m = _RE["relativo"].match(texto, pos)
    if not m:
        return None
    if m.group(1).startswith("media"):
        return timedelta(minutes=30), False, m.end()
    cantidad = _numero(m.group(2))
    if cantidad is None or cantidad <= 0:
        raise _Duda(NO_ENTENDIDO, f"«{m.group(0).strip()}» no es una cantidad válida.")
    unidad = m.group(3)
    media = bool(m.group(4))
    if unidad.startswith("d"):
        if media:
            raise _Duda(AMBIGUO, "«y media» con días no es claro. ¿Qué día y a qué hora?")
        return timedelta(days=cantidad), True, m.end()
    if unidad.startswith("h"):
        return timedelta(hours=cantidad, minutes=30 if media else 0), False, m.end()
    if media:
        raise _Duda(NO_ENTENDIDO, f"«{m.group(0).strip()}» no es claro.")
    return timedelta(minutes=cantidad), False, m.end()


def _saltar(texto, pos):
    return _SEPARADOR.match(texto, pos).end()


def interpretar(texto, ahora=None, exigir_todo=False):
    """Interpreta la expresión de tiempo AL PRINCIPIO de texto.

    Devuelve una Interpretacion. Con exigir_todo, el texto debe ser solo la
    expresión (lo que manda el modelo en «cuando»); si sobra algo, no se adivina.
    """
    if not isinstance(texto, str) or not texto.strip() or len(texto) > MAX_TEXTO:
        return Interpretacion(NO_ENTENDIDO, mensaje=f"No entendí cuándo. {AYUDA}")
    ahora = (ahora or datetime.now(ZONA)).astimezone(ZONA)
    hoy = ahora.date()
    normal, mapa = _normalizar_con_mapa(texto)
    try:
        pos = _saltar(normal, 0)
        fecha = hora = relativo = None
        dias_relativos = False
        for _ in range(2):
            if fecha is None and relativo is None:
                leido = _leer_relativo(normal, pos)
                if leido:
                    relativo, dias_relativos, pos = leido
                    if not dias_relativos:
                        break       # «en 20 minutos» ya es un momento exacto
                    pos = _saltar(normal, pos)
                    continue
                leido = _leer_fecha(normal, pos, ahora)
                if leido:
                    fecha, pos = leido
                    pos = _saltar(normal, pos)
                    continue
            if hora is None:
                leido = _leer_hora(normal, pos)
                if leido:
                    hora, pos = leido
                    pos = _saltar(normal, pos)
                    continue
            break
    except _Duda as duda:
        return Interpretacion(duda.estado, mensaje=duda.mensaje)

    resto = texto[mapa[min(pos, len(normal))]:].strip()
    if exigir_todo and resto:
        return Interpretacion(NO_ENTENDIDO, mensaje=f"No entendí «{texto.strip()[:60]}» como fecha. {AYUDA}")
    if relativo is not None and dias_relativos:
        fecha = hoy + relativo
        relativo = None
    if relativo is not None:
        momento = (ahora + relativo).replace(second=0, microsecond=0)
    elif fecha is None and hora is None:
        return Interpretacion(NO_ENTENDIDO, resto=resto, mensaje=f"No entendí cuándo. {AYUDA}")
    elif hora is None:
        return Interpretacion(AMBIGUO, resto=resto, mensaje=f"¿A qué hora? {AYUDA}")
    elif fecha is None:
        momento = datetime.combine(hoy, time(*hora), tzinfo=ZONA)
        if momento <= ahora:
            return Interpretacion(AMBIGUO, resto=resto, mensaje=(
                f"Hoy a las {hora[0]:02d}:{hora[1]:02d} ya pasó. ¿Lo quieres para mañana? "
                f"Escribe «mañana {hora[0]:02d}:{hora[1]:02d}»."))
    else:
        momento = datetime.combine(fecha, time(*hora), tzinfo=ZONA)
    if momento <= ahora:
        return Interpretacion(PASADO, resto=resto, mensaje="Ese momento ya pasó. Dime una fecha y hora futuras.")
    if momento - ahora > MAX_ANTELACION:
        return Interpretacion(NO_ENTENDIDO, resto=resto, mensaje="Esa fecha está demasiado lejos (más de 5 años).")
    return Interpretacion(OK, momento=momento, resto=resto)


def desde_iso(texto):
    """ISO 8601 con zona → datetime en la zona del dueño, o None si no es válido."""
    if not isinstance(texto, str) or len(texto) > 40:
        return None
    try:
        momento = datetime.fromisoformat(texto)
    except ValueError:
        return None
    if momento.tzinfo is None:
        return None
    return momento.astimezone(ZONA)


_DIAS_BONITOS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def ahora_legible(ahora=None):
    """«martes 9 de diciembre de 2026, 3:42 p. m.» en la zona del dueño."""
    ahora = (ahora or datetime.now(ZONA)).astimezone(ZONA)
    hora12 = ahora.hour % 12 or 12
    franja = "a. m." if ahora.hour < 12 else "p. m."
    return (f"{_DIAS_BONITOS[ahora.weekday()]} {ahora.day} de {MESES[ahora.month - 1]} de {ahora.year}, "
            f"{hora12}:{ahora.minute:02d} {franja}")
