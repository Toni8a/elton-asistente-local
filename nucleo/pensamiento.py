"""Limpieza del «pensamiento» que a veces se cuela en la respuesta del modelo.

Elton pide siempre "think": false, pero LFM3 a veces (1 de cada 18 respuestas
en las pruebas A/B) escribe igualmente algo como:

    La capital es Canberra.</think>Canberra es la capital de Australia.

Lo anterior a «</think>» es borrador: no vale. Reglas:

- Texto final (limpiar): si aparece «</think>», se queda solo lo que va detrás
  del ÚLTIMO, sin espacios a los lados. Si detrás no queda nada, se queda el
  texto entero sin las etiquetas. Las etiquetas sueltas siempre se quitan.
- En vivo (FiltroEnVivo): nunca se muestran las etiquetas, aunque lleguen
  partidas entre trozos («</thi» + «nk>»). Cuando aparece «</think>», lo
  mostrado hasta entonces deja de valer: se avisa de un REINICIO (la pantalla
  debe borrar o marcar lo mostrado) justo antes del primer texto no vacío que
  venga detrás. Así lo que queda en pantalla coincide con limpiar().
"""

APERTURA = "<think>"
CIERRE = "</think>"
_ETIQUETAS = (APERTURA, CIERRE)


def _sin_etiquetas(texto):
    return texto.replace(CIERRE, "").replace(APERTURA, "")


def limpiar(texto):
    """Texto final sin pensamiento ni etiquetas (ver reglas del módulo)."""
    if APERTURA not in texto and CIERRE not in texto:
        return texto
    if CIERRE in texto:
        despues = _sin_etiquetas(texto.rsplit(CIERRE, 1)[1]).strip()
        if despues:
            return despues
    return _sin_etiquetas(texto).strip()


def _cola_dudosa(texto):
    """Longitud del final de texto que podría ser el principio de una etiqueta."""
    for largo in range(min(len(texto), len(CIERRE) - 1), 0, -1):
        cola = texto[-largo:]
        if any(etiqueta.startswith(cola) for etiqueta in _ETIQUETAS):
            return largo
    return 0


class Reinicio:
    """Evento de FiltroEnVivo: lo mostrado hasta ahora ya no vale."""

    def __repr__(self):
        return "Reinicio()"


REINICIO = Reinicio()


class FiltroEnVivo:
    """Filtra los trozos en vivo. agregar() y terminar() devuelven una lista de
    eventos: textos (str) para mostrar o REINICIO para borrar lo mostrado."""

    def __init__(self):
        self._retenido = ""           # final que podría ser parte de una etiqueta
        self._reinicio_pendiente = False  # hubo «</think>»; falta texto detrás

    def _emitir(self, texto, eventos):
        if not texto:
            return
        if self._reinicio_pendiente:
            texto = texto.lstrip()
            if not texto:
                return  # solo espacios tras «</think>»: aún no se sabe si hay algo
            self._reinicio_pendiente = False
            eventos.append(REINICIO)
        eventos.append(texto)

    def agregar(self, trozo):
        eventos = []
        texto = self._retenido + trozo
        self._retenido = ""
        while True:
            posicion = texto.find(CIERRE)
            if posicion < 0:
                break
            # Lo que había antes del cierre era borrador: se muestra igual que
            # en limpiar() (si detrás no viene nada, el texto sin etiquetas vale).
            self._emitir(texto[:posicion].replace(APERTURA, ""), eventos)
            self._reinicio_pendiente = True
            texto = texto[posicion + len(CIERRE):]
        texto = texto.replace(APERTURA, "")
        largo = _cola_dudosa(texto)
        if largo:
            texto, self._retenido = texto[:-largo], texto[-largo:]
        self._emitir(texto, eventos)
        return eventos

    def terminar(self):
        """Entrega lo retenido al acabar la respuesta (no era una etiqueta)."""
        eventos = []
        retenido, self._retenido = self._retenido, ""
        self._emitir(retenido, eventos)
        return eventos
