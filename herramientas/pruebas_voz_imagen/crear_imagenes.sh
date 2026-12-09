#!/bin/sh
# Crea 3 imágenes de prueba sintéticas (sin datos reales) con Ghostscript.
# Uso: sh crear_imagenes.sh <carpeta_salida>
set -e
OUT="${1:-.}"
# Segundo argumento opcional: "chica" = mitad de resolución (menos tokens de imagen)
R=144; GT=800x1120; GE=960x720; GA=960x600
if [ "$2" = "chica" ]; then R=72; GT=400x560; GE=480x360; GA=480x300; fi
mkdir -p "$OUT"
LATIN='/ReEnc { findfont dup length dict begin {1 index /FID ne {def} {pop pop} ifelse} forall /Encoding ISOLatin1Encoding def currentdict end definefont pop } def'

# 1) Ticket de compra (texto en español con acentos y precios)
cat > "$OUT/ticket.ps" <<PS
%!PS
$LATIN
/CourierL /Courier ReEnc /CourierBL /Courier-Bold ReEnc
1 1 1 setrgbcolor 0 0 400 560 rectfill 0 setgray
/CourierBL findfont 20 scalefont setfont 40 520 moveto (SUPERMERCADO LA PALOMA) show
/CourierL findfont 14 scalefont setfont
90 498 moveto (Av. Juárez 123, Oporto) show
70 478 moveto (Fecha: 07/12/2026 18:42) show
30 460 moveto (------------------------------------) show
30 435 moveto (2 x Leche entera 1L      \\$ 52.00) show
30 412 moveto (1 x Pan de caja          \\$ 45.50) show
30 389 moveto (3 x Plátano kg           \\$ 36.90) show
30 366 moveto (1 x Café molido 400g     \\$ 98.00) show
30 343 moveto (1 x Jabón para trastes   \\$ 27.30) show
30 320 moveto (------------------------------------) show
/CourierBL findfont 18 scalefont setfont
30 292 moveto (TOTAL           \\$ 259.70) show
/CourierL findfont 14 scalefont setfont
30 262 moveto (Pago: tarjeta ****4321) show
30 240 moveto (Gracias por su compra) show
showpage
PS

# 2) Escena simple: cielo, sol, casa roja, árbol, pasto
cat > "$OUT/escena.ps" <<'PS'
%!PS
0.55 0.8 1 setrgbcolor 0 0 480 360 rectfill
0.3 0.75 0.3 setrgbcolor 0 0 480 110 rectfill
1 0.85 0.1 setrgbcolor 400 300 35 0 360 arc fill
0.8 0.1 0.1 setrgbcolor 120 110 140 110 rectfill
0.45 0.2 0.1 setrgbcolor newpath 105 220 moveto 190 290 lineto 275 220 lineto closepath fill
0.4 0.25 0.1 setrgbcolor 170 110 40 60 rectfill
0.7 0.9 1 setrgbcolor 135 170 30 30 rectfill 215 170 30 30 rectfill
0.45 0.3 0.15 setrgbcolor 350 110 20 80 rectfill
0.1 0.5 0.15 setrgbcolor 360 215 45 0 360 arc fill
0.2 0.2 0.2 setrgbcolor 40 110 moveto 40 150 lineto 2 setlinewidth stroke 40 162 12 0 360 arc fill
showpage
PS

# 3) Aviso / documento con una cita
cat > "$OUT/aviso.ps" <<PS
%!PS
$LATIN
/HelvL /Helvetica ReEnc /HelvBL /Helvetica-Bold ReEnc
1 1 0.92 setrgbcolor 0 0 480 300 rectfill 0 setgray
/HelvBL findfont 22 scalefont setfont 30 255 moveto (Recordatorio de cita médica) show
/HelvL findfont 16 scalefont setfont
30 215 moveto (Paciente: Juan García) show
30 190 moveto (Día: martes 15 de diciembre de 2026) show
30 165 moveto (Hora: 10:30 de la mañana) show
30 140 moveto (Lugar: Clínica San Rafael, consultorio 4) show
30 115 moveto (Traer: credencial y análisis de sangre) show
/HelvBL findfont 14 scalefont setfont
30 75 moveto (Llegar 15 minutos antes.) show
showpage
PS

for f in "$OUT"/*.ps; do iconv -f UTF-8 -t ISO-8859-1 "$f" > "$f.l1" && mv "$f.l1" "$f"; done
gs -q -dSAFER -dBATCH -dNOPAUSE -sDEVICE=png16m -r$R -g$GT -dTextAlphaBits=4 -dGraphicsAlphaBits=4 -sOutputFile="$OUT/ticket.png" "$OUT/ticket.ps"
gs -q -dSAFER -dBATCH -dNOPAUSE -sDEVICE=png16m -r$R -g$GE -dGraphicsAlphaBits=4 -sOutputFile="$OUT/escena.png" "$OUT/escena.ps"
gs -q -dSAFER -dBATCH -dNOPAUSE -sDEVICE=png16m -r$R -g$GA -dTextAlphaBits=4 -dGraphicsAlphaBits=4 -sOutputFile="$OUT/aviso.png" "$OUT/aviso.ps"
rm -f "$OUT"/*.ps
ls -l "$OUT"/*.png
