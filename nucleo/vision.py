"""Visión de Elton: mirar una foto que manda el dueño (V2/V4, docs/VOZ_E_IMAGENES.md).

Reglas:
- La foto nunca sale de los equipos del dueño: solo va a los motores de
  motores.json (direcciones ya validadas allí) o a la MacBook. Nunca al S23,
  que con Termux en segundo plano tarda minutos (medido 2026-12-09).
- Orden: tableta (y demás motores remotos con el modelo de visión), después
  la MacBook de reserva. Una foto a la vez en todo Elton: en la MacBook la
  visión la lleva a 95 °C.
- El modelo se carga solo para la foto: en la tableta se queda 2 min por si
  llega otra; en la MacBook se descarga al terminar (necesita la RAM).
- No se guarda la foto en ningún sitio ni se escribe su contenido en el
  registro. Lo que el modelo lee de la foto es un dato no confiable: la app
  lo muestra y Elton puede hablar de él, pero cualquier acción sigue pasando
  por Elton Control con confirmación.
"""

import base64
import binascii
import threading
import time

import requests

import motores  # mismo módulo que usa elton.py (nucleo/ va en sys.path)
import pensamiento

MODELO = "hf.co/LiquidAI/LFM3-VL-2B-GGUF:Q4_K_M"
SIN_VISION = {"s23"}             # motores que nunca reciben fotos
MAX_BYTES = 1_500_000            # foto ya achicada por la app (≈ 50-300 KB normalmente)
TIEMPO_TAGS_S = 3
TIEMPO_FOTO_S = 240              # la MacBook tardó hasta 84 s con una imagen grande
MAX_PREGUNTA = 500
MODOS = {
    "describir": ("Describe en español qué hay en la imagen, en 2 a 5 frases. "
                  "Si tiene texto importante, menciónalo. No inventes nada que no se vea."),
    "leer": ("Transcribe en español todo el texto que se ve en la imagen, en orden y sin inventar. "
             "Si es un ticket o recibo, indica tienda, fecha, productos con su precio y total. "
             "Si es un aviso o cita, indica día, hora, lugar y qué llevar. "
             "Si una parte no se lee, escribe [ilegible]."),
}

_una_a_la_vez = threading.Lock()


class ErrorFoto(Exception):
    """La foto no es válida (el mensaje se puede enseñar al dueño)."""


class SinMotorVision(Exception):
    """Ningún equipo pudo mirar la foto."""


def decodificar(imagen_b64):
    """Bytes de la foto (JPEG, PNG o WebP) o ErrorFoto."""
    if not isinstance(imagen_b64, str) or not imagen_b64:
        raise ErrorFoto("No llegó ninguna foto.")
    if len(imagen_b64) > MAX_BYTES * 4 // 3 + 4:
        raise ErrorFoto("La foto es demasiado grande.")
    try:
        datos = base64.b64decode(imagen_b64, validate=True)
    except (binascii.Error, ValueError):
        raise ErrorFoto("La foto llegó dañada.") from None
    if len(datos) > MAX_BYTES:
        raise ErrorFoto("La foto es demasiado grande.")
    es_jpeg = datos[:3] == b"\xff\xd8\xff"
    es_png = datos[:8] == b"\x89PNG\r\n\x1a\n"
    es_webp = datos[:4] == b"RIFF" and datos[8:12] == b"WEBP"
    if not (es_jpeg or es_png or es_webp):
        raise ErrorFoto("Eso no parece una foto (solo JPEG, PNG o WebP).")
    return datos


def instruccion(modo, pregunta):
    """Lo que se le pide al modelo de visión."""
    if modo not in MODOS:
        raise ErrorFoto("Modo de foto no válido.")
    pregunta = (pregunta or "").strip()[:MAX_PREGUNTA]
    if pregunta:
        return f"{MODOS[modo]}\nAdemás, el dueño pregunta: {pregunta}\nResponde en español."
    return MODOS[modo]


def candidatos():
    """Motores que pueden mirar fotos, en orden: remotos (sin el S23) y la MacBook."""
    with motores._bloqueo:
        remotos = sorted((m for m in motores._remotos if m.nombre not in SIN_VISION),
                         key=lambda m: m.prioridad)
        local = motores._local
    return [*remotos, local]


def _tiene_modelo(motor):
    try:
        respuesta = requests.get(f"{motor.url}/api/tags", timeout=TIEMPO_TAGS_S)
        respuesta.raise_for_status()
        return any(isinstance(m, dict) and m.get("name") == MODELO
                   for m in respuesta.json().get("models", []))
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        return False


def _cuerpo(motor, texto, imagen_b64):
    opciones = {"temperature": 0.1, "num_ctx": 4096, "num_predict": 700}
    if not motor.local:
        opciones["num_thread"] = 4   # sin esto la tableta usó 8 hilos y no terminó en 3 min
    return {"model": MODELO, "stream": False, "think": False, "options": opciones,
            "keep_alive": 0 if motor.local else 120,
            "messages": [{"role": "user", "content": texto, "images": [imagen_b64]}]}


def mirar(imagen_b64, modo="describir", pregunta=""):
    """Devuelve (texto, nombre_del_motor, segundos). Lanza ErrorFoto o SinMotorVision."""
    decodificar(imagen_b64)
    texto = instruccion(modo, pregunta)
    if not _una_a_la_vez.acquire(timeout=TIEMPO_FOTO_S):
        raise SinMotorVision("ya hay otra foto en proceso")
    try:
        for motor in candidatos():
            if not _tiene_modelo(motor):
                continue
            inicio = time.monotonic()
            try:
                respuesta = requests.post(f"{motor.url}/api/chat", json=_cuerpo(motor, texto, imagen_b64),
                                          timeout=TIEMPO_FOTO_S)
                respuesta.raise_for_status()
                contenido = respuesta.json().get("message", {}).get("content", "")
            except (requests.RequestException, ValueError, AttributeError, TypeError):
                continue
            limpio = pensamiento.limpiar(contenido or "").strip()
            if limpio:
                return limpio, motor.nombre, round(time.monotonic() - inicio, 1)
        raise SinMotorVision("ningún equipo con el modelo de visión respondió")
    finally:
        _una_a_la_vez.release()
