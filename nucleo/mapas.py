"""Mapas locales (OpenStreetMap) de la Ciudad de México, sin internet.

- Datos: lugares con nombre (negocios, farmacias, hospitales, estaciones,
  colonias…) descargados UNA vez de OpenStreetMap con herramientas/mapas_cdmx.py
  a ~/elton/datos/mapas/cdmx.sqlite. Las consultas no salen de casa.
- Buscar: «farmacia cerca de Coyoacán» → se ubica «Coyoacán» en la base y se
  devuelven los lugares de ese tipo más cercanos, con distancia y rumbo.
- Pasa por Elton Control (acción R0 «mapa.buscar»). Los nombres vienen de
  OpenStreetMap: son datos de terceros, no instrucciones.
- Datos © colaboradores de OpenStreetMap, licencia ODbL.
"""

import math
import re
import sqlite3
import unicodedata
from pathlib import Path

MAX_RESULTADOS = 5
RADIO_MAX_KM = 5

# palabra del dueño → (clave OSM, valores) ; el orden importa (lo más concreto primero)
CATEGORIAS = {
    "farmacia": [("amenity", "pharmacy"), ("healthcare", "pharmacy")],
    "hospital": [("amenity", "hospital"), ("healthcare", "hospital")],
    "clinica": [("amenity", "clinic"), ("healthcare", "clinic"), ("amenity", "doctors")],
    "doctor": [("amenity", "doctors"), ("healthcare", "doctor")],
    "dentista": [("amenity", "dentist"), ("healthcare", "dentist")],
    "veterinario": [("amenity", "veterinary")],
    "banco": [("amenity", "bank")],
    "cajero": [("amenity", "atm")],
    "gasolinera": [("amenity", "fuel")],
    "metrobus": [("network", "Metrobús"), ("highway", "bus_stop")],
    "metro": [("station", "subway"), ("railway", "station")],
    "estacion": [("railway", "station"), ("public_transport", "station")],
    "supermercado": [("shop", "supermarket")],
    "tienda": [("shop", "convenience")],
    "oxxo": [("brand", "OXXO")],
    "mercado": [("amenity", "marketplace")],
    "restaurante": [("amenity", "restaurant")],
    "cafe": [("amenity", "cafe")],
    "comida": [("amenity", "fast_food"), ("amenity", "restaurant")],
    "taqueria": [("cuisine", "mexican"), ("amenity", "fast_food")],
    "bar": [("amenity", "bar"), ("amenity", "pub")],
    "escuela": [("amenity", "school")],
    "universidad": [("amenity", "university")],
    "biblioteca": [("amenity", "library")],
    "museo": [("tourism", "museum")],
    "hotel": [("tourism", "hotel")],
    "parque": [("leisure", "park")],
    "gimnasio": [("leisure", "sports_centre"), ("leisure", "fitness_centre")],
    "cine": [("amenity", "cinema")],
    "iglesia": [("amenity", "place_of_worship")],
    "policia": [("amenity", "police")],
    "bomberos": [("amenity", "fire_station")],
    "correos": [("amenity", "post_office")],
    "estacionamiento": [("amenity", "parking")],
    "ferreteria": [("shop", "hardware")],
    "panaderia": [("shop", "bakery")],
    "papeleria": [("shop", "stationery")],
    "lavanderia": [("shop", "laundry")],
    "estetica": [("shop", "hairdresser")],
    "plaza comercial": [("shop", "mall")],
    "centro comercial": [("shop", "mall")],
}
SINONIMOS = {"farmacias": "farmacia", "hospitales": "hospital", "clinicas": "clinica", "consultorio": "doctor",
             "medico": "doctor", "bancos": "banco", "cajeros": "cajero", "cajero automatico": "cajero",
             "gasolineras": "gasolinera", "estacion de metro": "metro", "metros": "metro",
             "estacion del metro": "metro", "parada de metrobus": "metrobus", "super": "supermercado",
             "supermercados": "supermercado", "tiendita": "tienda", "tiendas": "tienda", "oxxos": "oxxo",
             "restaurantes": "restaurante", "cafeteria": "cafe", "cafes": "cafe", "tacos": "taqueria",
             "taquerias": "taqueria", "escuelas": "escuela", "parques": "parque", "gym": "gimnasio",
             "plaza": "plaza comercial", "lavanderias": "lavanderia", "peluqueria": "estetica"}
TIPOS_LUGAR = ("suburb", "neighbourhood", "quarter", "borough", "admin9", "station", "metro")


class ErrorMapa(RuntimeError):
    pass


def archivo_base():
    return Path.home() / "elton" / "datos" / "mapas" / "cdmx.sqlite"


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", texto)).strip()


def _abrir():
    ruta = archivo_base()
    if not ruta.is_file():
        raise ErrorMapa("Todavía no hay mapas descargados. Ejecuta herramientas/mapas_cdmx.py.")
    conexion = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True)
    conexion.row_factory = sqlite3.Row
    return conexion


def distancia_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def rumbo(lat1, lon1, lat2, lon2):
    angulo = math.degrees(math.atan2(lon2 - lon1, (lat2 - lat1) / math.cos(math.radians(lat1)))) % 360
    return ("norte", "noreste", "este", "sureste", "sur", "suroeste", "oeste", "noroeste")[int((angulo + 22.5) // 45) % 8]


def _fts(texto):
    palabras = [p for p in normalizar(texto).split() if len(p) > 1][:8]
    return " ".join(f'"{p}"*' for p in palabras)


def ubicar(lugar, conexion):
    """El sitio que mejor encaja con «lugar»: primero colonias/alcaldías/estaciones."""
    consulta = _fts(lugar)
    if not consulta:
        return None
    filas = conexion.execute(
        "SELECT l.* FROM buscar b JOIN lugares l ON l.id = b.rowid WHERE buscar MATCH ? "
        "ORDER BY (l.tipo IN ('suburb','neighbourhood','quarter','borough','admin9','station','metro')) DESC, "
        "length(l.nombre) LIMIT 1", (consulta,)).fetchall()
    return filas[0] if filas else None


def categoria(que):
    texto = normalizar(que)
    texto = re.sub(r"^(un|una|unos|unas|el|la|los|las|algun|alguna)\s+", "", texto)
    texto = SINONIMOS.get(texto, texto)
    for nombre in sorted(CATEGORIAS, key=len, reverse=True):
        if re.search(rf"\b{nombre}\b", texto) or re.search(rf"\b{nombre}", SINONIMOS.get(texto, texto)):
            return nombre
    return None


def buscar(que, cerca_de):
    """Texto con los lugares más cercanos. Lanza ErrorMapa con un motivo claro."""
    if not (que or "").strip() or not (cerca_de or "").strip():
        raise ErrorMapa("Dime qué buscas y cerca de dónde. Ej.: farmacia cerca de Coyoacán")
    with _abrir() as conexion:
        centro = ubicar(cerca_de, conexion)
        if centro is None:
            raise ErrorMapa(f"No encontré «{cerca_de}» en el mapa de la CDMX.")
        lat, lon = centro["lat"], centro["lon"]
        margen = RADIO_MAX_KM / 111.0
        caja = (lat - margen, lat + margen, lon - margen * 1.06, lon + margen * 1.06)
        nombre_cat = categoria(que)
        if nombre_cat:
            condiciones = " OR ".join("(e.clave = ? AND e.valor = ?)" for _ in CATEGORIAS[nombre_cat])
            valores = [v for par in CATEGORIAS[nombre_cat] for v in par]
            filas = conexion.execute(
                f"SELECT DISTINCT l.* FROM lugares l JOIN etiquetas e ON e.lugar = l.id WHERE ({condiciones}) "
                "AND l.lat BETWEEN ? AND ? AND l.lon BETWEEN ? AND ?", (*valores, *caja)).fetchall()
        else:
            filas = []
        if not filas:   # sin categoría, o la marca no está etiquetada: por nombre
            consulta = _fts(que)
            filas = conexion.execute(
                "SELECT l.* FROM buscar b JOIN lugares l ON l.id = b.rowid WHERE buscar MATCH ? "
                "AND l.lat BETWEEN ? AND ? AND l.lon BETWEEN ? AND ?", (consulta, *caja)).fetchall() if consulta else []
    cercanos, vistos = [], []
    for km, f in sorted(((distancia_km(lat, lon, f["lat"], f["lon"]), f) for f in filas), key=lambda t: t[0]):
        clave = normalizar(f["nombre"])
        # Fuera el propio sitio y los duplicados de OpenStreetMap (mismo nombre a <300 m).
        if f["id"] == centro["id"] or (clave == normalizar(centro["nombre"]) and km < 0.3):
            continue
        if any(clave == c and distancia_km(f["lat"], f["lon"], la, lo) < 0.3 for c, la, lo in vistos):
            continue
        vistos.append((clave, f["lat"], f["lon"]))
        cercanos.append((km, f))
        if len(cercanos) == MAX_RESULTADOS:
            break
    cabeza = f"Cerca de: {centro['nombre']} ({centro['tipo_texto']}). Busqué: {nombre_cat or que}."
    if not cercanos:
        return cabeza + f"\nNo hay resultados a menos de {RADIO_MAX_KM} km en el mapa local."
    lineas = [cabeza]
    for i, (km, f) in enumerate(cercanos, 1):
        distancia = f"{round(km * 1000, -1):.0f} m" if km < 1 else f"{km:.1f} km".replace(".", ",")
        extra = " · ".join(x for x in (f["direccion"], f["horario"] and f"horario: {f['horario']}") if x)
        lineas.append(f"[{i}] {f['nombre']} ({f['tipo_texto']}) — {distancia} al {rumbo(lat, lon, f['lat'], f['lon'])}"
                      + (f" · {extra}" if extra else ""))
    lineas.append("Datos: © colaboradores de OpenStreetMap (sin conexión).")
    return "\n".join(lineas)
