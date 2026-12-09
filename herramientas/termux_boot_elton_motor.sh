#!/data/data/com.termux/files/usr/bin/sh
# Elton: al encender la tableta, deja listo el motor (Termux:Boot).
termux-wake-lock
sshd
OLLAMA_NO_CLOUD=1 nohup ollama serve >> "$HOME/ollama.log" 2>&1 &
i=0
while [ $i -lt 60 ] && ! curl -s -m 2 http://127.0.0.1:11434/api/tags >/dev/null; do sleep 2; i=$((i+1)); done
# Precarga: el modelo queda en memoria y no se descarga nunca.
curl -s -m 300 http://127.0.0.1:11434/api/generate -d "{\"model\":\"elton-lfm3\",\"keep_alive\":-1,\"options\":{\"num_ctx\":4096}}" >/dev/null
# Precalentar (solo modelos Qwen; con elton-lfm3 no hace falta y ~/.elton/prefijo.json
# no debe existir: cargaría también Qwen). Sin el archivo, curl falla sin hacer nada.
curl -s -m 300 http://127.0.0.1:11434/api/generate -d @$HOME/.elton/prefijo.json >/dev/null
