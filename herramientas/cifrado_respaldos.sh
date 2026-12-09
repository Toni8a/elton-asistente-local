#!/usr/bin/env bash
# Prepara y abre la carpeta cifrada de respaldos de Elton (gocryptfs).
#
# Úsalo así (lo ejecuta el DUEÑO en su terminal, nunca Claude ni Elton):
#   bash ~/elton/herramientas/cifrado_respaldos.sh
#
# - La primera vez: instala gocryptfs (pide tu contraseña de sudo), crea la
#   carpeta cifrada (pide una contraseña NUEVA para los respaldos) y la abre.
# - Después de cada reinicio: solo la abre (pide la contraseña de los respaldos).
# - Si ya está abierta, no hace nada.
#
# Las contraseñas las escribes tú; este programa no las guarda ni las muestra.
# Ver docs/RESPALDOS.md.
set -euo pipefail

CIFRADO="$HOME/elton/respaldos-cifrado"   # lo que hay en el disco: ilegible
ABIERTO="$HOME/elton/respaldos"           # donde Elton ve los archivos cuando está abierto

echo "== Carpeta cifrada de respaldos de Elton =="

if ! command -v gocryptfs >/dev/null 2>&1; then
    echo
    echo "Paso 1: instalar gocryptfs (del repositorio de Debian)."
    echo "Te pedirá TU contraseña de la MacBook (la de sudo)."
    sudo apt-get install -y gocryptfs
fi

mkdir -p "$CIFRADO" "$ABIERTO"
chmod 700 "$CIFRADO" "$ABIERTO"

if [ ! -f "$CIFRADO/gocryptfs.conf" ]; then
    if [ -n "$(ls -A "$ABIERTO")" ]; then
        echo "ALTO: $ABIERTO ya tiene archivos sin cifrar. No sigo para no mezclarlos."
        echo "Avísale a Claude antes de continuar."
        exit 1
    fi
    echo
    echo "Paso 2: crear la carpeta cifrada."
    echo "Inventa una contraseña NUEVA y larga solo para los respaldos."
    echo "APÚNTALA EN PAPEL. Sin ella no se pueden recuperar los respaldos."
    echo "Al terminar aparecerá una 'master key' larga: APÚNTALA TAMBIÉN en el mismo papel."
    echo "No se la pases a nadie (tampoco a Claude ni a ChatGPT)."
    echo
    gocryptfs -init "$CIFRADO"
    echo
    read -r -p "¿Ya apuntaste la contraseña y la master key en papel? Escribe si para seguir: " listo
    if [ "$listo" != "si" ] && [ "$listo" != "sí" ]; then
        echo "De acuerdo. Cuando lo tengas apuntado, vuelve a ejecutar este mismo comando."
        exit 0
    fi
fi

if mountpoint -q "$ABIERTO"; then
    echo "La carpeta de respaldos ya está abierta. Nada que hacer."
else
    echo
    echo "Abrir la carpeta: escribe la contraseña de los RESPALDOS (no la de sudo)."
    gocryptfs "$CIFRADO" "$ABIERTO"
fi

if mountpoint -q "$ABIERTO"; then
    echo
    echo "LISTO: carpeta de respaldos abierta y cifrada."
    echo "En el disco solo se guardan datos ilegibles en: $CIFRADO"
else
    echo "No se pudo abrir la carpeta. Avísale a Claude con el mensaje de arriba."
    exit 1
fi
