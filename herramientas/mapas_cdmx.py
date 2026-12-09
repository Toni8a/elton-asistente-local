#!/usr/bin/env python3
"""Descarga (una vez) los lugares de la CDMX de OpenStreetMap y crea la base local
~/elton/datos/mapas/cdmx.sqlite que usa nucleo/mapas.py.

Uso:  python3 herramientas/mapas_cdmx.py            (descarga y crea)
      python3 herramientas/mapas_cdmx.py --json X   (crea desde un JSON ya descargado)

La descarga va a overpass-api.de (servicio público de OpenStreetMap) con una
consulta fija por zona (herramientas/mapas/cdmx.overpass): no lleva ningún dato
del dueño. Después, todas las búsquedas son locales. Datos © OpenStreetMap (ODbL).
"""

import argparse
import json
import os
import sqlite3
import sys
import urllib.parse
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "nucleo"))
import mapas  # noqa: E402

CONSULTA = RAIZ / "herramientas" / "mapas" / "cdmx.overpass"
URL = "https://overpass-api.de/api/interpreter"
CLAVES = ("amenity", "shop", "tourism", "leisure", "railway", "public_transport", "station", "healthcare",
          "network", "brand", "cuisine", "highway", "place", "office")
TEXTO_LUGAR = {"suburb": "colonia", "neighbourhood": "colonia/barrio", "quarter": "barrio", "borough": "alcaldía",
               "admin9": "alcaldía", "city_block": "manzana", "metro": "estación de metro",
               "station": "estación"}
ETIQUETA_ES = {}
for _nombre, _pares in mapas.CATEGORIAS.items():
    for _clave, _valor in _pares:
        ETIQUETA_ES.setdefault((_clave, _valor), _nombre)


def _limpio(texto, maximo=120):
    texto = "".join(c for c in str(texto or "") if c.isprintable()).strip()
    return texto[:maximo] or None


def tipo_de(etiquetas):
    if etiquetas.get("boundary") == "administrative" and etiquetas.get("admin_level") == "9":
        return "admin9"
    if etiquetas.get("station") == "subway" or (etiquetas.get("railway") == "station" and "metro" in
                                                  (etiquetas.get("network", "") + etiquetas.get("operator", "")).lower()):
        return "metro"
    if etiquetas.get("place"):
        return etiquetas["place"]
    for clave in ("amenity", "shop", "healthcare", "tourism", "leisure", "railway", "public_transport", "office", "highway"):
        if etiquetas.get(clave):
            return etiquetas[clave]
    return "lugar"


def texto_tipo(tipo, etiquetas):
    if tipo in TEXTO_LUGAR:
        return TEXTO_LUGAR[tipo]
    if "metrob" in etiquetas.get("network", "").lower():
        return "Metrobús"
    for clave in ("amenity", "shop", "healthcare", "tourism", "leisure"):
        if (clave, etiquetas.get(clave)) in ETIQUETA_ES:
            return ETIQUETA_ES[(clave, etiquetas[clave])]
    return tipo.replace("_", " ")


def crear_base(elementos, destino):
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".tmp")
    temporal.unlink(missing_ok=True)
    con = sqlite3.connect(temporal)
    con.executescript("""
        CREATE TABLE lugares (id INTEGER PRIMARY KEY, osm TEXT, nombre TEXT NOT NULL, tipo TEXT, tipo_texto TEXT,
                              lat REAL NOT NULL, lon REAL NOT NULL, direccion TEXT, horario TEXT);
        CREATE TABLE etiquetas (lugar INTEGER, clave TEXT, valor TEXT);
        CREATE VIRTUAL TABLE buscar USING fts5(nombre, extra, tokenize='unicode61 remove_diacritics 2');
    """)
    n = 0
    for e in elementos:
        etiquetas = e.get("tags") or {}
        nombre = _limpio(etiquetas.get("name"))
        lat = e.get("lat", (e.get("center") or {}).get("lat"))
        lon = e.get("lon", (e.get("center") or {}).get("lon"))
        if not nombre or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue
        if not (18.9 < lat < 19.8 and -99.5 < lon < -98.8):
            continue
        tipo = tipo_de(etiquetas)
        calle = " ".join(x for x in (_limpio(etiquetas.get("addr:street"), 80), _limpio(etiquetas.get("addr:housenumber"), 12)) if x)
        n += 1
        con.execute("INSERT INTO lugares VALUES (?,?,?,?,?,?,?,?,?)",
                    (n, f"{e.get('type')}/{e.get('id')}", nombre, tipo, texto_tipo(tipo, etiquetas), lat, lon,
                     calle or None, _limpio(etiquetas.get("opening_hours"), 80)))
        con.executemany("INSERT INTO etiquetas VALUES (?,?,?)",
                        [(n, c, str(etiquetas[c])[:60]) for c in CLAVES if c in etiquetas])
        extra = " ".join(x for x in (texto_tipo(tipo, etiquetas), etiquetas.get("brand", ""), calle) if x)
        con.execute("INSERT INTO buscar(rowid, nombre, extra) VALUES (?,?,?)", (n, nombre, extra))
    con.executescript("CREATE INDEX i_coord ON lugares(lat, lon); CREATE INDEX i_etq ON etiquetas(clave, valor);")
    con.commit()
    con.close()
    os.chmod(temporal, 0o600)
    os.replace(temporal, destino)
    return n


def descargar():
    datos = urllib.parse.urlencode({"data": CONSULTA.read_text()}).encode()
    peticion = urllib.request.Request(URL, data=datos, headers={"User-Agent": "elton-asistente-local (uso personal)"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(peticion, timeout=400) as r:
        return json.loads(r.read(200_000_000))


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--json", help="JSON de Overpass ya descargado")
    args = p.parse_args()
    datos = json.loads(Path(args.json).read_text()) if args.json else descargar()
    n = crear_base(datos.get("elements", []), mapas.archivo_base())
    print(f"Listo: {n} lugares en {mapas.archivo_base()}")


if __name__ == "__main__":
    main()
