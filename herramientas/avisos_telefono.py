"""Configura y prueba los avisos de recordatorios en el teléfono (ntfy).
Ver docs/AVISOS_TELEFONO.md. No necesita sudo ni red externa.

    python3 -B herramientas/avisos_telefono.py crear    # crea ~/.config/elton/avisos.json (600) con un tema secreto
    python3 -B herramientas/avisos_telefono.py tema     # vuelve a mostrar el tema (para escribirlo en la app ntfy)
    python3 -B herramientas/avisos_telefono.py probar   # manda una notificación de prueba
    python3 -B herramientas/avisos_telefono.py estado   # dice si está configurado (sin mostrar el tema)

El tema funciona como una contraseña: se muestra solo en TU terminal. No lo
pegues en chats (tampoco en el de Claude) ni en el repositorio.
"""

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "nucleo"))

import avisos  # noqa: E402

URL_POR_DEFECTO = "http://127.0.0.1:2586"


def crear(archivo, url):
    if archivo.exists() or archivo.is_symlink():
        print(f"Ya existe {archivo}. No lo toco. Para empezar de cero: rm {archivo}")
        return 1
    tema = "elton-" + secrets.token_urlsafe(24)   # 32 caracteres al azar tras «elton-»
    datos = {"url": url, "tema": tema}
    avisos.validar_config(datos)                   # falla aquí si la url no es privada
    archivo.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(archivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as salida:
        json.dump(datos, salida, ensure_ascii=False, indent=2)
        salida.write("\n")
    print(f"Creado {archivo} (permisos 600).")
    _mostrar_tema(tema)
    return 0


def _mostrar_tema(tema):
    print("\nTema secreto (escríbelo o pégalo en la app ntfy del S23; no lo compartas):\n")
    print(f"    {tema}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Avisos de Elton en el teléfono (ntfy).")
    parser.add_argument("orden", choices=["crear", "tema", "probar", "estado"])
    parser.add_argument("--url", default=URL_POR_DEFECTO,
                        help=f"servidor ntfy (por defecto {URL_POR_DEFECTO}; solo 127.0.0.1 o 100.x de Tailscale)")
    args = parser.parse_args(argv)
    archivo = avisos.CONFIG
    if args.orden == "crear":
        try:
            return crear(archivo, args.url)
        except avisos.ErrorConfig as error:
            print(f"No creo nada: {error}.")
            return 1
    try:
        config = avisos.leer_config(archivo)
    except avisos.ErrorConfig as error:
        print(f"La configuración no vale: {error}.")
        return 1
    if config is None:
        print(f"No hay configuración ({archivo}). Los avisos están apagados. Usa: crear")
        return 1
    if args.orden == "estado":
        print("Avisos configurados. Elton web los revisa cada "
              f"{avisos.INTERVALO_S} s (hace falta haber reiniciado elton-web con esta versión).")
        return 0
    if args.orden == "tema":
        _mostrar_tema(config["url_tema"].rsplit("/", 1)[1])
        return 0
    if avisos.publicar(config, "Elton: prueba", "Si ves esto, los avisos de Elton funcionan."):
        print("Enviado. Debería llegar al S23 en unos segundos.")
        return 0
    print("No se pudo enviar. ¿Está encendido ntfy? Prueba: systemctl status ntfy")
    return 1


if __name__ == "__main__":
    sys.exit(main())
