#!/usr/bin/env python3
"""Genera un WAV en español (16 kHz, mono) con la biblioteca libespeak-ng ya
instalada en la MacBook (la usa speech-dispatcher), sin instalar nada.

Uso: python3 -B crear_audio_es.py salida.wav ["texto"]
La voz es robótica: sirve para medir velocidad, no es un caso realista.
"""
import ctypes, sys, wave, array

TEXTO = ("Hola Elton. Recuérdame el martes quince de diciembre a las diez y media "
         "la cita en la clínica San Rafael, y apunta comprar leche, pan y café.")

def main():
    salida = sys.argv[1]
    texto = sys.argv[2] if len(sys.argv) > 2 else TEXTO
    lib = ctypes.CDLL("libespeak-ng.so.1")
    muestras = array.array("h")
    CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)
    def cb(wav, n, ev):
        if wav and n > 0:
            muestras.extend(wav[:n])
        return 0
    cbf = CB(cb)
    AUDIO_OUTPUT_SYNCHRONOUS = 2
    rate = lib.espeak_Initialize(AUDIO_OUTPUT_SYNCHRONOUS, 0, None, 0)
    if rate <= 0:
        sys.exit("no se pudo iniciar espeak-ng")
    lib.espeak_SetSynthCallback(cbf)
    lib.espeak_SetVoiceByName(b"es")
    lib.espeak_SetParameter(1, 150, 0)  # velocidad (palabras/min)
    t = texto.encode("utf-8")
    POS_CHARACTER, CHARS_UTF8 = 1, 1
    lib.espeak_Synth(t, len(t) + 1, 0, POS_CHARACTER, 0, CHARS_UTF8, None, None)
    lib.espeak_Synchronize()
    # remuestrear de `rate` (22050) a 16000 Hz por interpolación lineal
    dst = 16000; n = int(len(muestras) * dst / rate)
    out = array.array("h", (muestras[min(int(i * rate / dst), len(muestras) - 1)] for i in range(n)))
    with wave.open(salida, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(dst); w.writeframes(out.tobytes())
    print(f"{salida}: {n/dst:.1f} s")

if __name__ == "__main__":
    main()
