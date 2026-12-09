#!/usr/bin/env python3
"""WER aproximada (porcentaje de palabras mal) de transcripciones frente al texto original.

WER = (sustituciones + borrados + inserciones) / palabras del original. 0 % = perfecto.
Normaliza: minúsculas, sin tildes, sin signos de puntuación, cifras sueltas a palabras
básicas (solo 0-30, suficiente para fechas y horas de las pruebas).

Uso: python3 -B calcular_wer.py resultados.tsv
El TSV es la salida de medir_whisper_termux.sh (texto en la última columna, audio en la
segunda). El texto original de cada audio se toma de ORIGINALES según el nombre del
archivo («frase*», «larga*»).
"""
import sys, unicodedata

ORIGINALES = {
    "frase": ("Hola Elton. Recuérdame el martes quince de diciembre a las diez y media "
              "la cita en la clínica San Rafael, y apunta comprar leche, pan y café."),
    "larga": ("Elton, apunta en la lista de la compra: dos kilos de tomates, un litro de "
              "aceite de oliva, seis huevos y queso manchego. Después llama a mi hermana "
              "Lucía el jueves por la tarde y recuérdame pagar la factura de la luz antes "
              "del día veinte."),
}

NUM = ("cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce "
       "quince dieciseis diecisiete dieciocho diecinueve veinte veintiuno veintidos "
       "veintitres veinticuatro veinticinco veintiseis veintisiete veintiocho veintinueve "
       "treinta").split()


def normalizar(texto):
    t = unicodedata.normalize("NFD", texto.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = "".join(c if c.isalnum() else " " for c in t)
    palabras = []
    for p in t.split():
        if p.isdigit() and int(p) < len(NUM):
            palabras.extend(NUM[int(p)].split())
        else:
            palabras.append(p)
    return palabras


def wer(ref, hip):
    r, h = normalizar(ref), normalizar(hip)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
    return d[len(h)] / len(r)


def original(nombre_audio):
    for clave, texto in ORIGINALES.items():
        if nombre_audio.startswith(clave):
            return texto
    raise SystemExit(f"sin texto original para {nombre_audio}")


def main():
    for linea in open(sys.argv[1], encoding="utf-8"):
        c = linea.rstrip("\n").split("\t")
        if len(c) < 3:
            continue
        print(f"{c[0]}\t{c[1]}\tWER {wer(original(c[1]), c[-1]) * 100:.0f} %")


if __name__ == "__main__":
    main()
