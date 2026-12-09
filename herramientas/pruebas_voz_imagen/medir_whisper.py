#!/usr/bin/env python3
"""Mide whisper.cpp (whisper-cli) con un WAV en español y cada modelo de una carpeta.

Uso: python3 -B medir_whisper.py <whisper-cli> <carpeta_modelos> <audio.wav> [hilos]
Imprime por modelo: segundos reales, factor de tiempo real (RTF: segundos de
proceso / segundos de audio; <1 = más rápido que hablar), memoria máxima y texto.
"""
import pathlib, resource, subprocess, sys, time, wave

def main():
    cli, carpeta, wav = sys.argv[1:4]
    hilos = sys.argv[4] if len(sys.argv) > 4 else "4"
    with wave.open(wav) as w:
        dur = w.getnframes() / w.getframerate()
    for m in sorted(pathlib.Path(carpeta).glob("ggml-*.bin"), key=lambda p: p.stat().st_size):
        t0 = time.time()
        p = subprocess.run([cli, "-m", str(m), "-f", wav, "-l", "es", "-t", hilos, "-nt", "-np"],
                           capture_output=True, text=True)
        s = time.time() - t0
        rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024  # máximo acumulado
        print(f"{m.name}\t{s:.1f} s\tRTF {s/dur:.2f}\tmem_max_acum {rss} MB\t{p.stdout.strip()!r}"
              + (f"\tERROR {p.stderr[-300:]!r}" if p.returncode else ""), flush=True)

if __name__ == "__main__":
    main()
