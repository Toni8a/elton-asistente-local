#!/usr/bin/env python3
"""Simula la grabación del navegador (Opus) sin instalar nada: WAV -> Ogg/Opus -> WAV 16 kHz.

El navegador del teléfono graba en WebM/Opus. WebM y Ogg son solo «cajas»; lo que
estropea (o no) el sonido es el códec Opus, que es el mismo. Usa la biblioteca
libsndfile que ya trae Debian (ctypes), así que no hace falta ffmpeg.

Uso: python3 -B simular_opus.py entrada.wav salida.opus salida.wav [nivel]
nivel = compresión de libsndfile entre 0.0 (más calidad) y 1.0 (menos bits).
Medido con voz mono a 16 kHz: 0.7 ≈ 80 kbit/s, 0.9 ≈ 30 kbit/s, 0.95 ≈ 19 kbit/s.
Por defecto 0.9 (cercano a una grabación de voz del navegador).
"""
import ctypes, os, sys

SFM_READ, SFM_WRITE = 0x10, 0x20
SF_FORMAT_WAV, SF_FORMAT_PCM_16 = 0x010000, 0x0002
SF_FORMAT_OGG, SF_FORMAT_OPUS = 0x200000, 0x0064
SFC_SET_COMPRESSION_LEVEL = 0x1301


class SF_INFO(ctypes.Structure):
    _fields_ = [("frames", ctypes.c_int64), ("samplerate", ctypes.c_int),
                ("channels", ctypes.c_int), ("format", ctypes.c_int),
                ("sections", ctypes.c_int), ("seekable", ctypes.c_int)]


lib = ctypes.CDLL("libsndfile.so.1")
lib.sf_open.restype = ctypes.c_void_p
lib.sf_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(SF_INFO)]
lib.sf_read_short.restype = ctypes.c_int64
lib.sf_read_short.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int64]
lib.sf_write_short.restype = ctypes.c_int64
lib.sf_write_short.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int64]
lib.sf_command.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
lib.sf_close.argtypes = [ctypes.c_void_p]
lib.sf_strerror.restype = ctypes.c_char_p
lib.sf_strerror.argtypes = [ctypes.c_void_p]


def leer(ruta):
    info = SF_INFO()
    h = lib.sf_open(ruta.encode(), SFM_READ, ctypes.byref(info))
    if not h:
        sys.exit(f"no se pudo abrir {ruta}: {lib.sf_strerror(None).decode()}")
    buf = (ctypes.c_short * (info.frames * info.channels))()
    n = lib.sf_read_short(h, buf, len(buf))
    lib.sf_close(h)
    return buf, n, info


def escribir(ruta, buf, n, rate, formato, nivel=None):
    info = SF_INFO(samplerate=rate, channels=1, format=formato)
    h = lib.sf_open(ruta.encode(), SFM_WRITE, ctypes.byref(info))
    if not h:
        sys.exit(f"no se pudo crear {ruta}: {lib.sf_strerror(None).decode()}")
    if nivel is not None:
        d = ctypes.c_double(nivel)
        lib.sf_command(h, SFC_SET_COMPRESSION_LEVEL, ctypes.byref(d), ctypes.sizeof(d))
    lib.sf_write_short(h, buf, n)
    lib.sf_close(h)


def main():
    entrada, opus, salida = sys.argv[1:4]
    nivel = float(sys.argv[4]) if len(sys.argv) > 4 else 0.9
    buf, n, info = leer(entrada)
    if info.channels != 1 or info.samplerate != 16000:
        sys.exit("se espera WAV mono 16 kHz (el de crear_audio_es.py)")
    escribir(opus, buf, n, 16000, SF_FORMAT_OGG | SF_FORMAT_OPUS, nivel)
    buf2, n2, info2 = leer(opus)  # libsndfile decodifica Opus a la tasa pedida al crear
    escribir(salida, buf2, n2, info2.samplerate, SF_FORMAT_WAV | SF_FORMAT_PCM_16)
    dur = n / 16000
    kbps = os.path.getsize(opus) * 8 / dur / 1000
    print(f"{opus}: {os.path.getsize(opus)} bytes, {kbps:.1f} kbit/s; {salida}: {n2/info2.samplerate:.1f} s")


if __name__ == "__main__":
    main()
