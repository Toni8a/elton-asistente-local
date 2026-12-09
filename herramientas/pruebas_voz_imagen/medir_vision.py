#!/usr/bin/env python3
"""Mide un modelo de visión de Ollama con las imágenes de prueba.

Uso:
  python3 -B medir_vision.py --url http://127.0.0.1:11434 --modelo NOMBRE \
      --imagenes CARPETA [--mem "free -m"] [--mem-ssh tableta] [--temp]

Mide: carga, tiempo hasta el primer token (TTFT), tok/s, memoria disponible
mínima del equipo durante la prueba y temperatura máxima (solo MacBook).
Al terminar descarga el modelo (keep_alive 0). Solo usa imágenes sintéticas.
"""
import argparse, base64, json, subprocess, threading, time, urllib.request, pathlib

PREGUNTAS = {
    "ticket.png": "Lee este ticket. Responde en español: nombre de la tienda, fecha, cada producto con su precio y el total.",
    "aviso.png": "Lee el texto de esta imagen y dime en español qué día, a qué hora y dónde es la cita, y qué hay que llevar.",
    "escena.png": "Describe esta imagen en español en 2 o 3 frases.",
}

def disponible_mb(cmd):
    try:
        out = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15).stdout
        for l in out.splitlines():
            if l.startswith(("Mem:", "Mem.")):
                return int(l.split()[-1])
    except Exception:
        return None

def temp_mac():
    best = None
    for z in pathlib.Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            if (z / "type").read_text().strip() == "x86_pkg_temp":
                best = int((z / "temp").read_text()) / 1000
        except Exception:
            pass
    return best

class Vigia(threading.Thread):
    def __init__(self, memcmd, temp):
        super().__init__(daemon=True)
        self.memcmd, self.temp = memcmd, temp
        self.min_mem, self.max_t, self.alto = None, None, False
    def run(self):
        while not self.alto:
            m = disponible_mb(self.memcmd) if self.memcmd else None
            if m is not None:
                self.min_mem = m if self.min_mem is None else min(self.min_mem, m)
            if self.temp:
                t = temp_mac()
                if t is not None:
                    self.max_t = t if self.max_t is None else max(self.max_t, t)
            time.sleep(2)

def post(url, datos, timeout=900):
    req = urllib.request.Request(url, json.dumps(datos).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout)

def una(url, modelo, img, pregunta, num_predict, hilos=0):
    datos = {"model": modelo, "stream": True, "think": False,
             "options": {"temperature": 0.1, "num_predict": num_predict, "num_ctx": 4096,
                         **({"num_thread": hilos} if hilos else {})},
             "messages": [{"role": "user", "content": pregunta,
                           "images": [base64.b64encode(img.read_bytes()).decode()]}]}
    t0 = time.time(); ttft = None; texto = []; fin = {}
    with post(url + "/api/chat", datos) as r:
        for linea in r:
            d = json.loads(linea)
            if d.get("error"):
                raise RuntimeError(d["error"])
            c = d.get("message", {}).get("content", "")
            if c and ttft is None:
                ttft = time.time() - t0
            texto.append(c)
            if d.get("done"):
                fin = d
    ev = fin.get("eval_count", 0); ed = fin.get("eval_duration", 1) / 1e9
    return {"imagen": img.name, "total_s": round(time.time() - t0, 1),
            "carga_s": round(fin.get("load_duration", 0) / 1e9, 1),
            "ttft_s": round(ttft or 0, 1),
            "prompt_tokens": fin.get("prompt_eval_count"),
            "prompt_s": round(fin.get("prompt_eval_duration", 0) / 1e9, 1),
            "tok_s": round(ev / ed, 1) if ed else 0, "tokens": ev,
            "respuesta": "".join(texto).strip()}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--modelo", required=True)
    ap.add_argument("--imagenes", required=True)
    ap.add_argument("--solo", default="", help="lista de imágenes separadas por coma")
    ap.add_argument("--mem", default="", help="comando que imprime 'free -m'")
    ap.add_argument("--temp", action="store_true")
    ap.add_argument("--num-predict", type=int, default=300)
    ap.add_argument("--hilos", type=int, default=0, help="num_thread (0 = lo que elija Ollama)")
    a = ap.parse_args()
    v = Vigia(a.mem, a.temp)
    v.min_mem = disponible_mb(a.mem) if a.mem else None
    antes = v.min_mem
    v.start()
    nombres = a.solo.split(",") if a.solo else list(PREGUNTAS)
    res = []
    try:
        for n in nombres:
            r = una(a.url, a.modelo, pathlib.Path(a.imagenes) / n, PREGUNTAS[n], a.num_predict, a.hilos)
            res.append(r)
            print(json.dumps(r, ensure_ascii=False), flush=True)
    finally:
        v.alto = True
        try:
            post(a.url + "/api/generate", {"model": a.modelo, "keep_alive": 0}, 60).read()
        except Exception as e:
            print("aviso: no se pudo descargar:", e)
    print(json.dumps({"modelo": a.modelo, "mem_disponible_antes_mb": antes,
                      "mem_disponible_min_mb": v.min_mem, "temp_max_c": v.max_t}, ensure_ascii=False))

if __name__ == "__main__":
    main()
