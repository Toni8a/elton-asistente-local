"""Dictado privado de Elton (V3, docs/VOZ_E_IMAGENES.md): voz → texto con whisper.cpp en la tableta.

Reglas:
- El audio llega ya convertido por la app (WAV PCM 16 bits, mono, 16 kHz,
  ≤ MAX_SEGUNDOS): el navegador lo decodifica, así no hace falta ffmpeg.
- Viaja a la tableta por el mismo SSH que usa el túnel del motor (alias
  `tableta`, solo con llave, por la wifi de casa) y entra por la entrada
  estándar: la orden remota es fija y nunca lleva texto del dueño. En la
  tableta se escribe en un temporal que se borra al terminar (trap). En la
  MacBook no se escribe nada.
- Un dictado a la vez. Si el modelo de visión está cargado en la tableta, se
  descarga antes: juntos dejaban ~420 MB libres y whisper se volvía muy lento
  (medido 2026-12-09).
- La transcripción es un dato: la app la pone en la caja de texto y el dueño
  la revisa y la envía él. No se guarda ni se registra su contenido.
- Sin reserva en la MacBook por ahora: no tiene cmake para compilar whisper.cpp.
"""

import io
import subprocess
import threading
import time
import wave

import requests

import vision

HOST_SSH = "tableta"
URL_OLLAMA_TABLETA = "http://127.0.0.2:11435"
MAX_SEGUNDOS = 60
MAX_BYTES = 44 + MAX_SEGUNDOS * 16000 * 2   # cabecera + PCM 16 bits mono 16 kHz
MIN_SEGUNDOS = 0.3
TIEMPO_LIMITE_S = 120
PALABRAS_GUIA = "Elton."            # ayuda a escribir bien los nombres («el ton» → «Elton»)
ORDEN_REMOTA = (
    'f=$(mktemp "${TMPDIR:-/data/data/com.termux/files/usr/tmp}/dictado.XXXXXX") || exit 3; '
    'trap \'rm -f "$f"\' EXIT; '
    f'head -c {MAX_BYTES} > "$f"; '
    '"$HOME/whisper/src/build/bin/whisper-cli" -m "$HOME/whisper/modelos/ggml-small-q8_0.bin" '
    f'-f "$f" -l es -t 4 -nt -np --prompt "{PALABRAS_GUIA}" 2>/dev/null'
)

_uno_a_la_vez = threading.Lock()


class ErrorAudio(Exception):
    """El audio no es válido (el mensaje se puede enseñar al dueño)."""


class SinDictado(Exception):
    """La tableta no pudo transcribir."""


def validar_wav(datos):
    """Duración en segundos de un WAV válido para whisper, o ErrorAudio."""
    if not isinstance(datos, (bytes, bytearray)) or len(datos) < 44:
        raise ErrorAudio("No llegó audio.")
    if len(datos) > MAX_BYTES:
        raise ErrorAudio(f"El audio es demasiado largo (máximo {MAX_SEGUNDOS} segundos).")
    if datos[:4] != b"RIFF" or datos[8:12] != b"WAVE":
        raise ErrorAudio("El audio llegó en un formato que no entiendo.")
    try:
        with wave.open(io.BytesIO(datos)) as w:
            canales, ancho, frecuencia, muestras = (w.getnchannels(), w.getsampwidth(),
                                                    w.getframerate(), w.getnframes())
    except (wave.Error, EOFError):
        raise ErrorAudio("El audio llegó dañado.") from None
    if (canales, ancho, frecuencia) != (1, 2, 16000):
        raise ErrorAudio("El audio debe ser mono, 16 bits y 16 kHz.")
    segundos = muestras / frecuencia
    if segundos < MIN_SEGUNDOS:
        raise ErrorAudio("La grabación quedó vacía. Mantén el botón un poco más.")
    if segundos > MAX_SEGUNDOS + 0.5:
        raise ErrorAudio(f"El audio es demasiado largo (máximo {MAX_SEGUNDOS} segundos).")
    return segundos


def _liberar_vision():
    """Descarga el modelo de visión de la tableta si está cargado (nunca falla)."""
    try:
        cargados = requests.get(f"{URL_OLLAMA_TABLETA}/api/ps", timeout=3).json().get("models", [])
        if any(isinstance(m, dict) and m.get("name") == vision.MODELO for m in cargados):
            requests.post(f"{URL_OLLAMA_TABLETA}/api/generate",
                          json={"model": vision.MODELO, "keep_alive": 0}, timeout=15)
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        pass


def limpiar(texto):
    """Una sola línea limpia; whisper marca el silencio como [BLANK_AUDIO] y similares."""
    lineas = [l.strip() for l in texto.splitlines()]
    lineas = [l for l in lineas if l and not (l.startswith("[") and l.endswith("]"))
              and not (l.startswith("(") and l.endswith(")"))]
    return " ".join(lineas).strip()


def transcribir(datos_wav):
    """Devuelve (texto, segundos_de_proceso). Lanza ErrorAudio o SinDictado."""
    validar_wav(datos_wav)
    if not _uno_a_la_vez.acquire(timeout=TIEMPO_LIMITE_S):
        raise SinDictado("ya hay otro dictado en proceso")
    try:
        _liberar_vision()
        inicio = time.monotonic()
        try:
            proceso = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", HOST_SSH, ORDEN_REMOTA],
                input=bytes(datos_wav), capture_output=True, timeout=TIEMPO_LIMITE_S, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SinDictado(type(error).__name__) from None
        if proceso.returncode != 0:
            raise SinDictado(f"código {proceso.returncode}")
        return limpiar(proceso.stdout.decode("utf-8", "replace")), round(time.monotonic() - inicio, 1)
    finally:
        _uno_a_la_vez.release()
