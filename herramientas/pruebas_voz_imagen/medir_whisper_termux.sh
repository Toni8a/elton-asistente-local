#!/data/data/com.termux/files/usr/bin/sh
# Mide whisper-cli en Termux (sin Python): por cada modelo y cada WAV imprime una línea
# separada por tabuladores:
#   modelo  audio  seg_audio  seg_proceso  RTF  mem_proceso_MB  min_libre_MB  frecuencias  texto
# - mem_proceso_MB: pico de memoria del proceso (VmHWM de /proc).
# - min_libre_MB: memoria disponible mínima del equipo mientras corría (MemAvailable).
# - frecuencias: MHz máximos vistos en cpu0 / cpu4 / cpu7 (si Android deja leerlos);
#   una caída entre pruebas indica que el equipo se está calentando y frena.
# Uso: sh medir_whisper_termux.sh <whisper-cli> <carpeta_modelos> <hilos> <audio.wav>...
# Espera PAUSA segundos (por defecto 20) entre pruebas para que se enfríe.
set -u
CLI=$1; MODELOS=$2; HILOS=$3; shift 3
PAUSA=${PAUSA:-20}

frec() { cat /sys/devices/system/cpu/cpu$1/cpufreq/scaling_cur_freq 2>/dev/null || echo 0; }
libre() { awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo; }

for m in $(ls -S -r "$MODELOS"/ggml-*.bin); do
  for wav in "$@"; do
    dur=$(awk -v b="$(wc -c < "$wav")" 'BEGIN {printf "%.2f", (b-44)/32000}')
    salida=$(mktemp)
    t0=$(date +%s.%N)
    "$CLI" -m "$m" -f "$wav" -l es -t "$HILOS" -nt -np > "$salida" 2>/dev/null &
    pid=$!
    hwm=0; minlib=$(libre); f0=0; f4=0; f7=0
    while kill -0 $pid 2>/dev/null; do
      h=$(awk '/VmHWM/ {print int($2/1024)}' /proc/$pid/status 2>/dev/null)
      [ -n "$h" ] && [ "$h" -gt "$hwm" ] && hwm=$h
      l=$(libre); [ "$l" -lt "$minlib" ] && minlib=$l
      a=$(frec 0); [ "$a" -gt "$f0" ] && f0=$a
      a=$(frec 4); [ "$a" -gt "$f4" ] && f4=$a
      a=$(frec 7); [ "$a" -gt "$f7" ] && f7=$a
      sleep 0.2
    done
    wait $pid; rc=$?
    t1=$(date +%s.%N)
    seg=$(awk -v a="$t0" -v b="$t1" 'BEGIN {printf "%.1f", b-a}')
    rtf=$(awk -v s="$seg" -v d="$dur" 'BEGIN {printf "%.2f", s/d}')
    texto=$(tr '\n' ' ' < "$salida" | sed 's/^ *//; s/ *$//')
    rm -f "$salida"
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s/%s/%s\t%s%s\n' "$(basename "$m")" "$(basename "$wav")" \
      "$dur" "$seg" "$rtf" "$hwm" "$minlib" $((f0/1000)) $((f4/1000)) $((f7/1000)) "$texto" \
      "$([ $rc -ne 0 ] && echo "  [ERROR rc=$rc]")"
    sleep "$PAUSA"
  done
done
