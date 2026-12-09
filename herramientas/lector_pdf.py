from pathlib import Path
from pypdf import PdfReader


def leer_pdf(ruta):
    archivo = Path(ruta).expanduser()

    if not archivo.is_file():
        raise FileNotFoundError(f"No existe el archivo: {archivo}")

    if archivo.suffix.lower() != ".pdf":
        raise ValueError("El archivo indicado no es un PDF.")

    lector = PdfReader(str(archivo))

    if lector.is_encrypted:
        raise ValueError("El PDF está protegido con contraseña.")

    paginas = []

    for numero, pagina in enumerate(lector.pages, start=1):
        texto = pagina.extract_text() or ""
        paginas.append({
            "pagina": numero,
            "texto": texto.strip()
        })

    return {
        "archivo": archivo.name,
        "total_paginas": len(paginas),
        "tiene_texto": any(p["texto"] for p in paginas),
        "paginas": paginas
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Uso: python lector_pdf.py archivo.pdf")
        raise SystemExit(1)

    try:
        resultado = leer_pdf(sys.argv[1])

        print(f"Archivo: {resultado['archivo']}")
        print(f"Páginas: {resultado['total_paginas']}")

        if not resultado["tiene_texto"]:
            print("No se encontró texto extraíble. Puede ser un PDF escaneado.")
        else:
            for pagina in resultado["paginas"]:
                print(f"\n--- Página {pagina['pagina']} ---")
                print(pagina["texto"] or "[Sin texto en esta página]")

    except Exception as error:
        print(f"Error: {error}")
        raise SystemExit(1)
