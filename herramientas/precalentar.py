"""Genera el precalentado de un motor de Elton (por ejemplo, la tableta).

Qué es: Qwen 3.5 solo reutiliza lo que ya leyó si la petición nueva CONTINÚA
exactamente a la anterior. Por eso se le da a leer, tal cual, el principio de
toda conversación de Elton: su instrucción de sistema. Así el primer mensaje
tras encender el motor no espera ~7 s a que la lea (medido: 7,3 s → 1,1 s).

SOLO PARA MODELOS QWEN. El prefijo se escribe a mano con la plantilla chatml
de Qwen; con otra plantilla no coincidiría con lo que Ollama genera y no
serviría (o cargaría un modelo que ya no se usa). Con el modelo actual,
elton-lfm3 (LFM3-1.7B, desde el 2026-12-08), no hace falta: lee ~750 tok/s en
la tableta, así que la instrucción de sistema (~1k tokens) tarda ~1,5 s. Con
un modelo que no es Qwen, la herramienta lo explica y no hace nada.

Si cambia SYSTEM_ELTON, NUM_CTX o el modelo (y es Qwen), hay que regenerarlo:

    python3 herramientas/precalentar.py                  # muestra el JSON
    python3 herramientas/precalentar.py --enviar tableta  # lo copia a la tableta y lo aplica

`tableta` es un alias de ~/.ssh/config. En el dispositivo queda en
~/.elton/prefijo.json, que usa el script de arranque de Termux:Boot.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ), str(RAIZ / "nucleo")]

_ALIAS_VALIDO = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


NO_HACE_FALTA = (
    "El precalentado solo es para modelos Qwen (plantilla chatml escrita a mano). "
    "El modelo actual ({modelo}) lee la instrucción de sistema en ~1,5 s y no lo necesita. "
    "Si un dispositivo aún tiene ~/.elton/prefijo.json de Qwen, bórralo: "
    "su arranque cargaría también el modelo Qwen en memoria."
)


def es_qwen(modelo):
    """¿El modelo usa la plantilla chatml de Qwen? Por nombre: qwen…"""
    return modelo.split("/")[-1].casefold().startswith("qwen")


def construir(system, num_ctx, modelo):
    """Cuerpo de /api/generate con el prefijo exacto de la plantilla chatml de Qwen."""
    if not es_qwen(modelo):
        raise ValueError(f"precalentado solo para modelos Qwen, no {modelo}")
    return {
        "model": modelo,
        "raw": True,
        "stream": False,
        "keep_alive": -1,
        "options": {"num_predict": 1, "num_ctx": num_ctx},
        "prompt": f"<|im_start|>system\n{system}<|im_end|>\n",
    }


def desde_elton():
    """Cuerpo del precalentado del modelo de Elton, o None si no es Qwen."""
    import elton  # noqa: PLC0415  (solo para leer SYSTEM_ELTON, NUM_CTX y MODELO)
    modelo = elton.MODELO.split(":")[0]
    if not es_qwen(modelo):
        return None
    return construir(elton.SYSTEM_ELTON, elton.NUM_CTX, modelo)


def enviar(cuerpo, alias):
    if not _ALIAS_VALIDO.match(alias):
        raise ValueError("alias de ssh no válido")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as archivo:
        json.dump(cuerpo, archivo, ensure_ascii=False)
        local = archivo.name
    try:
        subprocess.run(["ssh", alias, "mkdir -p ~/.elton"], check=True, timeout=30)
        subprocess.run(["scp", "-q", local, f"{alias}:.elton/prefijo.json"], check=True, timeout=60)
        subprocess.run(["ssh", alias, "curl -s -m 300 http://127.0.0.1:11434/api/generate "
                        "-d @$HOME/.elton/prefijo.json >/dev/null"], check=True, timeout=320)
    finally:
        Path(local).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--enviar", metavar="ALIAS", help="alias de ssh del dispositivo (p. ej. tableta)")
    args = parser.parse_args(argv)
    cuerpo = desde_elton()
    if cuerpo is None:
        import elton  # noqa: PLC0415
        print(NO_HACE_FALTA.format(modelo=elton.MODELO))
        return 0
    if args.enviar:
        enviar(cuerpo, args.enviar)
        print(f"Precalentado enviado y aplicado en {args.enviar}.")
    else:
        print(json.dumps(cuerpo, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
