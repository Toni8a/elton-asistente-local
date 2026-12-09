"""Comprueba que el registro de Elton Control no se ha alterado.

Uso desde ~/elton:
    python -m control.verificar
"""

import sys

from .registro import DIRECTORIO_REGISTRO, verificar


def main():
    problemas = verificar()
    if problemas:
        print(f"Registro ALTERADO o dañado ({DIRECTORIO_REGISTRO}):")
        for problema in problemas:
            print(f"  - {problema}")
        return 1
    print(f"Registro íntegro ({DIRECTORIO_REGISTRO}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
