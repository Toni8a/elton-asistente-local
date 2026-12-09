"""Genera los iconos de la app web (PNG y SVG) sin dependencias externas.

Una «E» blanca sobre fondo azul, dentro de la zona segura central para que
Android pueda recortar el icono en círculo («maskable») sin cortar la letra.
Uso (desde ~/elton):  python3 -m web.iconos
"""

import struct
import zlib
from pathlib import Path

ESTATICO = Path(__file__).resolve().parent / "estatico"
FONDO = (0x1F, 0x3A, 0x5F)
LETRA = (0xFF, 0xFF, 0xFF)
# Rectángulos de la «E» en unidades de una rejilla de 100 × 100.
RECTANGULOS = ((32, 26, 12, 48), (32, 26, 36, 10), (32, 45, 30, 10), (32, 64, 36, 10))


def _dentro(x, y):
    return any(rx <= x < rx + an and ry <= y < ry + al for rx, ry, an, al in RECTANGULOS)


def png(lado):
    """Bytes de un PNG RGB de lado × lado píxeles."""
    filas = bytearray()
    for fila in range(lado):
        filas.append(0)   # filtro «ninguno»
        y = (fila + 0.5) * 100 / lado
        for columna in range(lado):
            filas.extend(LETRA if _dentro((columna + 0.5) * 100 / lado, y) else FONDO)

    def bloque(tipo, datos):
        return (struct.pack(">I", len(datos)) + tipo + datos
                + struct.pack(">I", zlib.crc32(tipo + datos) & 0xFFFFFFFF))

    cabecera = struct.pack(">IIBBBBB", lado, lado, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + bloque(b"IHDR", cabecera)
            + bloque(b"IDAT", zlib.compress(bytes(filas), 9)) + bloque(b"IEND", b""))


def svg():
    color = "#%02x%02x%02x"
    rects = "".join(f'<rect x="{x}" y="{y}" width="{an}" height="{al}"/>' for x, y, an, al in RECTANGULOS)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            f'<rect width="100" height="100" rx="18" fill="{color % FONDO}"/>'
            f'<g fill="{color % LETRA}">{rects}</g></svg>\n')


def main():
    for lado in (192, 512):
        (ESTATICO / f"icono-{lado}.png").write_bytes(png(lado))
    (ESTATICO / "icono.svg").write_text(svg(), encoding="utf-8")
    print(f"Iconos escritos en {ESTATICO}")


if __name__ == "__main__":
    main()
