"""Respaldos de los teléfonos a la MacBook. Fase 1: INVENTARIO (solo lectura).

Aiden solicita. Elton Control decide. El ejecutor realiza. El registro documenta.
- Solo se miran las carpetas de esta lista fija (decisión del dueño, 2026-12-09).
  El equipo y la carpeta llegan como nombres de una lista cerrada: nunca una ruta
  escrita por el dueño ni por el modelo.
- En los teléfonos se ejecuta por SSH una orden fija de solo lectura (`find`).
  No se copia ni se borra nada; los originales no se tocan.
- La fase 2 (copia verificada con SHA-256, manifiesto, reanudación) irá aparte y
  como R2, con confirmación del dueño. Borrar del teléfono es R3: prohibido.

Ver docs/RESPALDOS.md.
"""

import os
import shlex
import subprocess
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import fechas

HOSTS_SSH = {"s23": "s23", "tableta": "tableta"}
EQUIPOS = ("s23", "tableta", "macbook")
NOMBRE_EQUIPO = {"s23": "S23", "tableta": "Tableta", "macbook": "MacBook"}
RAIZ_ANDROID = "/storage/emulated/0"
# carpeta → ruta en Android (relativa a RAIZ_ANDROID) y en la MacBook (relativa a ~)
CARPETAS = {
    "fotos": ("DCIM", None),
    "imagenes": ("Pictures", "Imágenes"),
    "videos": ("Movies", "Vídeos"),
    "descargas": ("Download", "Descargas"),
    "documentos": ("Documents", "Documentos"),
    "whatsapp": ("Android/media/com.whatsapp/WhatsApp/Media", None),
}
MAX_ARCHIVOS = 100_000
TIEMPO_LIMITE_S = 90
_CANDADO = threading.Lock()


class ErrorRespaldo(Exception):
    """Fallo previsto (equipo apagado, sin permiso…): se muestra al dueño."""


def _orden_remota(carpeta_android):
    """Orden fija de solo lectura. La ruta sale de CARPETAS, nunca de un texto."""
    ruta = shlex.quote(f"{RAIZ_ANDROID}/{carpeta_android}")
    return (f"if [ ! -r {ruta} ]; then echo SIN_ACCESO; exit 0; fi; "
            f"find {ruta} -type f -not -path '*/.*' -printf '%s\\t%T@\\t%P\\n' 2>/dev/null "
            f"| head -n {MAX_ARCHIVOS}")


def _listar_android(equipo, carpeta_android):
    try:
        resultado = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", HOSTS_SSH[equipo],
             _orden_remota(carpeta_android)],
            capture_output=True, text=True, timeout=TIEMPO_LIMITE_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        raise ErrorRespaldo(f"no pude conectar con {NOMBRE_EQUIPO[equipo]} ({type(error).__name__})") from error
    if resultado.returncode != 0:
        raise ErrorRespaldo(f"{NOMBRE_EQUIPO[equipo]} no responde (¿apagado o fuera de la red?)")
    if resultado.stdout.strip() == "SIN_ACCESO":
        raise ErrorRespaldo(
            f"Termux no tiene permiso para ver esa carpeta en {NOMBRE_EQUIPO[equipo]} "
            "(o no existe). En el equipo: abre Termux y escribe termux-setup-storage.")
    return _leer_lineas(resultado.stdout)


def _leer_lineas(texto):
    archivos = []
    for linea in texto.splitlines():
        partes = linea.split("\t", 2)
        if len(partes) != 3:
            continue
        try:
            archivos.append((int(partes[0]), float(partes[1]), partes[2]))
        except ValueError:
            continue
    return archivos


def _listar_macbook(carpeta_mac):
    raiz = Path.home() / carpeta_mac
    if not raiz.is_dir():
        raise ErrorRespaldo(f"no existe la carpeta ~/{carpeta_mac} en la MacBook")
    archivos = []
    for actual, dirs, nombres in os.walk(raiz, followlinks=False):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for nombre in nombres:
            if nombre.startswith("."):
                continue
            ruta = Path(actual) / nombre
            try:
                info = ruta.lstat()
            except OSError:
                continue
            if ruta.is_symlink() or not ruta.is_file():
                continue
            archivos.append((info.st_size, info.st_mtime, str(ruta.relative_to(raiz))))
            if len(archivos) >= MAX_ARCHIVOS:
                return archivos
    return archivos


def tamano_legible(n):
    for unidad in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidad == "GB":
            return f"{n:.0f} {unidad}" if unidad == "B" else f"{n:.1f} {unidad}".replace(".", ",")
        n /= 1024
    return f"{n:.1f} TB"


def _tipo(ruta):
    extension = Path(ruta).suffix.lower().lstrip(".")
    return extension or "sin extensión"


def resumir(equipo, carpeta, archivos, estado_respaldo=None):
    """Texto determinista (sin modelo). La primera línea es el resumen exacto."""
    nombre = f"{NOMBRE_EQUIPO[equipo]} · {carpeta}"
    if not archivos:
        return f"{nombre}: 0 archivos."
    total = sum(a[0] for a in archivos)
    reciente = max(a[1] for a in archivos)
    antiguo = min(a[1] for a in archivos)
    dia = lambda t: datetime.fromtimestamp(t, fechas.ZONA).strftime("%Y-%m-%d")  # noqa: E731
    lineas = [f"{nombre}: {len(archivos)} archivos, {tamano_legible(total)}; "
              f"del {dia(antiguo)} al {dia(reciente)}."]
    if len(archivos) >= MAX_ARCHIVOS:
        lineas.append(f"(Se contaron solo los primeros {MAX_ARCHIVOS}.)")
    tipos = Counter(_tipo(a[2]) for a in archivos).most_common(6)
    lineas.append("Tipos: " + ", ".join(f"{t} {n}" for t, n in tipos) + ".")
    subcarpetas = Counter(a[2].split("/", 1)[0] if "/" in a[2] else "(raíz)" for a in archivos)
    lineas.append("Subcarpetas: " + ", ".join(f"{s} {n}" for s, n in subcarpetas.most_common(5)) + ".")
    lineas.append(estado_respaldo or "Solo se miró: no se copió ni se borró nada.")
    return "\n".join(lineas)


def inventario(equipo, carpeta):
    """Cuenta lo que hay en una carpeta autorizada. Solo lectura."""
    if equipo not in EQUIPOS or carpeta not in CARPETAS:
        raise ErrorRespaldo("equipo o carpeta no autorizados")
    ruta_android, ruta_mac = CARPETAS[carpeta]
    with _CANDADO:
        if equipo == "macbook":
            if ruta_mac is None:
                raise ErrorRespaldo(f"«{carpeta}» no es una carpeta de la MacBook")
            archivos = _listar_macbook(ruta_mac)
        else:
            archivos = _listar_android(equipo, ruta_android)
    return resumir(equipo, carpeta, archivos, _estado_respaldo(equipo, carpeta, archivos))


def _estado_respaldo(equipo, carpeta, archivos):
    """Cuántos archivos faltan por respaldar (solo lectura del manifiesto)."""
    if equipo not in EQUIPOS_COPIA:
        return None
    if not carpeta_abierta():
        return "La carpeta cifrada de respaldos está cerrada: no puedo comparar con lo ya copiado."
    try:
        manifiesto = leer_manifiesto(equipo, carpeta)
    except ErrorRespaldo as error:
        return f"No pude leer el historial de respaldos: {error}"
    faltan = pendientes(archivos, manifiesto)
    if not manifiesto:
        return f"Todavía no hay respaldo de esta carpeta: {len(faltan)} archivos por copiar."
    if not faltan:
        return "Todo está respaldado en la MacBook."
    return (f"Por respaldar (nuevos o cambiados): {len(faltan)} archivos, "
            f"{tamano_legible(sum(a[0] for a in faltan))}.")


# ------------------------------------------------------------------ fase 2: copia verificada
# R2 (Control pregunta antes). Copia a ~/elton/respaldos (carpeta cifrada con
# gocryptfs, ver herramientas/cifrado_respaldos.sh). Los originales NO se tocan.
# Cada archivo se escribe como .part, se comprueba su SHA-256 contra el que
# calculó el teléfono y solo entonces se renombra. Lo copiado queda en un
# manifiesto: repetir el respaldo solo copia lo nuevo o cambiado (reanudable).

import hashlib  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import tarfile  # noqa: E402

MAX_LOTE_BYTES = 500 * 1024 * 1024
MAX_LOTE_ARCHIVOS = 2000
ESPACIO_MINIMO = 2 * 1024**3
TIEMPO_COPIA_S = 900
EQUIPOS_COPIA = ("s23", "tableta")
AVISO_CERRADA = ("La carpeta cifrada de respaldos está cerrada. Ábrela en Menú → «Abrir respaldos» "
                 "(o en la terminal de la MacBook: bash ~/elton/herramientas/cifrado_respaldos.sh).")
TIEMPO_ABRIR_S = 60
GOCRYPTFS_CONTRASENA_MALA = 12    # código de salida de gocryptfs con contraseña incorrecta


def directorio_respaldos():
    return Path.home() / "elton" / "respaldos"


def directorio_cifrado():
    return Path.home() / "elton" / "respaldos-cifrado"


def abrir_carpeta(clave):
    """Monta la carpeta cifrada con la contraseña que escribe el dueño en la app.

    La contraseña va por la entrada estándar de gocryptfs: nunca en la línea de
    órdenes, en un archivo ni en el registro. gocryptfs corre en su propia unidad
    de systemd (scope), así que reiniciar elton-web no cierra la carpeta.
    Devuelve True si ya estaba abierta, False si la acaba de abrir.
    """
    if carpeta_abierta():
        marcar_uso()
        return True
    if (not isinstance(clave, str) or not clave or len(clave) > 1024
            or any(c in clave for c in "\r\n\0")):
        raise ErrorRespaldo("Escribe la contraseña de los respaldos.")
    if not (directorio_cifrado() / "gocryptfs.conf").is_file():
        raise ErrorRespaldo("La carpeta cifrada no está creada. En la terminal de la MacBook ejecuta: "
                            "bash ~/elton/herramientas/cifrado_respaldos.sh")
    directorio_respaldos().mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        resultado = subprocess.run(
            ["systemd-run", "--user", "--scope", "--quiet", "--collect",
             f"--unit=elton-respaldos-{int(time.time())}",
             "gocryptfs", "-q", str(directorio_cifrado()), str(directorio_respaldos())],
            input=clave + "\n", text=True, capture_output=True, timeout=TIEMPO_ABRIR_S)
    except (OSError, subprocess.SubprocessError) as error:
        raise ErrorRespaldo(f"no pude abrir la carpeta ({type(error).__name__})") from error
    if carpeta_abierta():
        marcar_uso()
        return False
    if resultado.returncode == GOCRYPTFS_CONTRASENA_MALA:
        raise ErrorRespaldo("Contraseña de los respaldos incorrecta.")
    raise ErrorRespaldo(f"no pude abrir la carpeta (código {resultado.returncode}).")


CERRAR_TRAS_S = 30 * 60          # la carpeta cifrada se cierra sola tras 30 min sin uso
_ULTIMO_USO = [None]              # momento (monotónico) del último abrir/copiar


def marcar_uso(ahora=None):
    _ULTIMO_USO[0] = time.monotonic() if ahora is None else ahora


def cerrar_carpeta():
    """Desmonta la carpeta cifrada. True si quedó cerrada. Nunca durante una copia."""
    if not carpeta_abierta():
        return True
    if not _CANDADO.acquire(blocking=False):
        return False                       # hay una copia en curso: se intentará después
    try:
        for orden in ("fusermount3", "fusermount"):
            try:
                subprocess.run([orden, "-u", str(directorio_respaldos())], capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                continue
            if not carpeta_abierta():
                _ULTIMO_USO[0] = None
                return True
        return False                       # ocupada (p. ej. abierta en una terminal): se reintenta
    finally:
        _CANDADO.release()


def cerrar_si_inactiva(ahora=None):
    """Cierra la carpeta si lleva CERRAR_TRAS_S sin usarse (también si la abrió la terminal)."""
    ahora = time.monotonic() if ahora is None else ahora
    if not carpeta_abierta():
        _ULTIMO_USO[0] = None
        return False
    if _ULTIMO_USO[0] is None:            # abierta fuera de Elton: cuenta desde que la vemos
        _ULTIMO_USO[0] = ahora
        return False
    if ahora - _ULTIMO_USO[0] < CERRAR_TRAS_S:
        return False
    return cerrar_carpeta()


def carpeta_abierta():
    """¿Está montada la carpeta cifrada? Sin ella no se copia nada (fallar cerrado)."""
    return os.path.ismount(directorio_respaldos())


def _ruta_manifiesto(equipo, carpeta):
    return directorio_respaldos() / "_manifiestos" / f"{equipo}-{carpeta}.json"


def leer_manifiesto(equipo, carpeta):
    try:
        datos = json.loads(_ruta_manifiesto(equipo, carpeta).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ErrorRespaldo(f"el manifiesto de {equipo}/{carpeta} no se puede leer ({type(error).__name__})") from error
    return datos.get("archivos", {}) if isinstance(datos, dict) else {}


def _escribir_atomico(ruta, texto):
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(texto, encoding="utf-8")
    os.chmod(temporal, 0o600)
    os.replace(temporal, ruta)


def _guardar_manifiesto(equipo, carpeta, archivos):
    _escribir_atomico(_ruta_manifiesto(equipo, carpeta), json.dumps(
        {"equipo": equipo, "carpeta": carpeta, "archivos": archivos}, ensure_ascii=False, indent=1, sort_keys=True))


def pendientes(archivos, manifiesto):
    """Archivos nuevos o cambiados (tamaño o fecha) respecto al manifiesto."""
    resultado = []
    for tamano, fecha, ruta in archivos:
        anterior = manifiesto.get(ruta)
        if not anterior or anterior.get("tamano") != tamano or abs(anterior.get("fecha", 0) - fecha) > 2:
            resultado.append((tamano, fecha, ruta))
    return resultado


def nombre_seguro(ruta):
    """Rutas relativas sin trucos: nada de «..», rutas absolutas ni caracteres de control."""
    if not ruta or len(ruta) > 1000 or ruta.startswith("/") or "\\" in ruta:
        return False
    if any(ord(c) < 32 for c in ruta):
        return False
    return all(parte not in ("", ".", "..") for parte in ruta.split("/"))


def _ssh(equipo, orden, entrada=None, timeout=TIEMPO_LIMITE_S):
    try:
        return subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", HOSTS_SSH[equipo], orden],
            input=entrada, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        raise ErrorRespaldo(f"no pude conectar con {NOMBRE_EQUIPO[equipo]} ({type(error).__name__})") from error


def _hashes_remotos(equipo, ruta_android, rutas):
    """SHA-256 calculado EN EL TELÉFONO. La lista de nombres viaja por stdin (sin comillas)."""
    raiz = shlex.quote(f"{RAIZ_ANDROID}/{ruta_android}")
    resultado = _ssh(equipo, f"cd {raiz} && xargs -0 sha256sum --",
                     entrada="\0".join(rutas).encode("utf-8"), timeout=TIEMPO_COPIA_S)
    hashes = {}
    for linea in resultado.stdout.decode("utf-8", "replace").splitlines():
        valor, separador, ruta = linea.partition("  ")
        if separador and len(valor) == 64:
            hashes[ruta] = valor
    return hashes


def _transferir(equipo, ruta_android, lote, hashes, destino):
    """Recibe un tar del teléfono y guarda cada archivo verificado. Devuelve (copiados, errores)."""
    raiz = shlex.quote(f"{RAIZ_ANDROID}/{ruta_android}")
    esperados = {ruta: (tamano, fecha) for tamano, fecha, ruta in lote}
    proceso = subprocess.Popen(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", HOSTS_SSH[equipo],
         f"cd {raiz} && tar -cf - --null -T -"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    vigilante = threading.Timer(TIEMPO_COPIA_S, proceso.kill)
    vigilante.start()

    def _mandar_lista():
        try:
            proceso.stdin.write("\0".join(esperados).encode("utf-8") + b"\0")
            proceso.stdin.close()
        except OSError:
            pass
    escritor = threading.Thread(target=_mandar_lista, daemon=True)
    escritor.start()
    copiados, errores = {}, []
    destino_real = destino.resolve()
    try:
        with tarfile.open(fileobj=proceso.stdout, mode="r|") as paquete:
            for miembro in paquete:
                nombre = miembro.name
                if not miembro.isfile() or nombre not in esperados or nombre in copiados:
                    continue
                final = destino / nombre
                if destino_real not in final.resolve().parents:
                    errores.append(f"{nombre}: ruta no permitida")
                    continue
                final.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                parcial = final.with_name(final.name + ".part")
                suma = hashlib.sha256()
                origen = paquete.extractfile(miembro)
                with open(parcial, "wb") as salida:
                    for trozo in iter(lambda: origen.read(1024 * 1024), b""):
                        suma.update(trozo)
                        salida.write(trozo)
                if hashes.get(nombre) != suma.hexdigest():
                    parcial.unlink(missing_ok=True)
                    errores.append(f"{nombre}: la huella no coincide (se reintentará)")
                    continue
                if final.exists():   # versión anterior distinta: se conserva, nunca se pisa
                    final.rename(final.with_name(f"{final.name}.anterior-{int(time.time())}"))
                os.replace(parcial, final)
                os.utime(final, (esperados[nombre][1], esperados[nombre][1]))
                copiados[nombre] = {"tamano": esperados[nombre][0], "fecha": esperados[nombre][1],
                                    "sha256": suma.hexdigest(),
                                    "copiado": datetime.now(fechas.ZONA).isoformat(timespec="seconds")}
    except (tarfile.TarError, OSError) as error:
        errores.append(f"la transferencia se cortó ({type(error).__name__}); lo copiado ya quedó guardado")
    finally:
        vigilante.cancel()
        proceso.kill()
        proceso.wait()
    faltan = [r for r in esperados if r not in copiados and not any(e.startswith(r + ":") for e in errores)]
    errores.extend(f"{r}: no llegó" for r in faltan)
    return copiados, errores


def copiar(equipo, carpeta):
    """Copia verificada de lo nuevo de una carpeta autorizada. Devuelve un texto para el dueño."""
    if equipo not in EQUIPOS_COPIA or carpeta not in CARPETAS:
        raise ErrorRespaldo("equipo o carpeta no autorizados para copiar")
    if not carpeta_abierta():
        raise ErrorRespaldo(AVISO_CERRADA)
    ruta_android = CARPETAS[carpeta][0]
    with _CANDADO:
        inicio = time.time()
        manifiesto = leer_manifiesto(equipo, carpeta)
        candidatos = pendientes(_listar_android(equipo, ruta_android), manifiesto)
        raros = [c for c in candidatos if not nombre_seguro(c[2])]
        candidatos = [c for c in candidatos if nombre_seguro(c[2])]
        lote, bytes_lote = [], 0
        for archivo in candidatos:
            if lote and (bytes_lote + archivo[0] > MAX_LOTE_BYTES or len(lote) >= MAX_LOTE_ARCHIVOS):
                break
            lote.append(archivo)
            bytes_lote += archivo[0]
        nombre = f"{NOMBRE_EQUIPO[equipo]} · {carpeta}"
        if not lote:
            return f"{nombre}: no hay nada nuevo que copiar. Todo está respaldado." + _aviso_raros(raros)
        libre = shutil.disk_usage(directorio_respaldos()).free
        if libre < bytes_lote + ESPACIO_MINIMO:
            raise ErrorRespaldo(f"no hay espacio suficiente en la MacBook ({tamano_legible(libre)} libres)")
        hashes = _hashes_remotos(equipo, ruta_android, [r for _, _, r in lote])
        copiados, errores = _transferir(equipo, ruta_android, lote, hashes,
                                        directorio_respaldos() / equipo / carpeta)
        if copiados:
            manifiesto.update(copiados)
            _guardar_manifiesto(equipo, carpeta, manifiesto)
        quedan = len(candidatos) - len(copiados)
        total = sum(c["tamano"] for c in copiados.values())
        if copiados:
            anotar_respaldo(equipo, carpeta, quedan)
        _anotar_historial({"fecha": datetime.now(fechas.ZONA).isoformat(timespec="seconds"),
                           "equipo": equipo, "carpeta": carpeta, "copiados": len(copiados), "bytes": total,
                           "errores": len(errores), "quedan": quedan,
                           "segundos": round(time.time() - inicio, 1)})
    marcar_uso()
    lineas = [f"{nombre}: copiados y verificados {len(copiados)} archivos ({tamano_legible(total)}) "
              f"en {time.time() - inicio:.0f} s. Errores: {len(errores)}. Quedan {quedan} por copiar."]
    lineas += [f"  - {e}" for e in errores[:5]]
    if quedan:
        lineas.append("Pídemelo otra vez para seguir: solo copio lo que falta.")
    lineas.append("Los originales del teléfono no se tocaron. Los respaldos están en la carpeta cifrada.")
    return "\n".join(lineas) + _aviso_raros(raros)


def _aviso_raros(raros):
    return (f"\n({len(raros)} archivos con nombres raros no se copian por seguridad.)" if raros else "")


def _anotar_historial(entrada):
    ruta = directorio_respaldos() / "_historial.jsonl"
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(ruta, "a", encoding="utf-8") as archivo:
        archivo.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    os.chmod(ruta, 0o600)


def historial(limite=10):
    ruta = directorio_respaldos() / "_historial.jsonl"
    try:
        lineas = ruta.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [json.loads(l) for l in lineas[-limite:] if l.strip()]


# ------------------------------------------------------------------ sugerencias (preguntar, no respaldar)
# Decisión del dueño (2026-12-09): NADA de respaldos automáticos. Elton revisa
# de vez en cuando (solo lectura) y PREGUNTA en la app cuando se acumula bastante
# o pasa mucho tiempo. El dueño decide con «Respaldar» (propuesta R2, con su «sí»)
# o «Ahora no» (deja de preguntar unas semanas).
# El estado guarda solo cifras y fechas (nunca nombres de archivo), fuera de la
# carpeta cifrada para poder avisar aunque esté cerrada.

UMBRAL_BYTES = 3 * 1024**3     # decisión del dueño: +3 GB sin respaldar
DIAS_SIN_RESPALDO = 90          # o cada 3 meses
DIAS_POSPONER = 21
INTERVALO_REVISION_S = 12 * 3600
PRIMERA_REVISION_S = 120
_CANDADO_ESTADO = threading.Lock()


def _archivo_estado():
    return Path.home() / "elton" / "datos" / "respaldos_avisos.json"


def leer_estado():
    try:
        datos = json.loads(_archivo_estado().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _guardar_estado(estado):
    _escribir_atomico(_archivo_estado(), json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True))


def _actualizar(clave, **cambios):
    with _CANDADO_ESTADO:
        estado = leer_estado()
        estado.setdefault(clave, {}).update(cambios)
        _guardar_estado(estado)


def anotar_respaldo(equipo, carpeta, quedan_archivos, ahora=None):
    ahora = ahora or time.time()
    _actualizar(f"{equipo}/{carpeta}", ultimo_respaldo=ahora, pendientes=quedan_archivos,
                bytes_pendientes=0 if not quedan_archivos else None, revisado=ahora)


def revisar(ahora=None):
    """Cuenta lo pendiente de cada carpeta (solo lectura). Fallos: se ignoran."""
    ahora = ahora or time.time()
    abierta = carpeta_abierta()
    for equipo in EQUIPOS_COPIA:
        for carpeta, (ruta_android, _mac) in CARPETAS.items():
            try:
                archivos = _listar_android(equipo, ruta_android)
            except ErrorRespaldo:
                continue        # apagado, sin permiso o carpeta inexistente
            cambios = {"revisado": ahora, "total": len(archivos)}
            if abierta:
                try:
                    falta = pendientes(archivos, leer_manifiesto(equipo, carpeta))
                except ErrorRespaldo:
                    continue
                cambios.update(pendientes=len(falta), bytes_pendientes=sum(a[0] for a in falta))
            estado = leer_estado().get(f"{equipo}/{carpeta}", {})
            if "visto_desde" not in estado and archivos:
                cambios["visto_desde"] = ahora
            _actualizar(f"{equipo}/{carpeta}", **cambios)


def sugerencias(ahora=None):
    """Carpetas por las que conviene preguntar al dueño. Solo lee el estado."""
    ahora = ahora or time.time()
    resultado = []
    for clave, datos in sorted(leer_estado().items()):
        equipo, _, carpeta = clave.partition("/")
        if equipo not in EQUIPOS_COPIA or carpeta not in CARPETAS or not isinstance(datos, dict):
            continue
        if datos.get("pospuesto_hasta", 0) > ahora:
            continue
        archivos = datos.get("pendientes")
        bytes_ = datos.get("bytes_pendientes") or 0
        desde = datos.get("ultimo_respaldo") or datos.get("visto_desde")
        dias = (ahora - desde) / 86400 if desde else 0
        if archivos is None:      # carpeta cifrada cerrada en la última revisión: solo el tiempo
            if dias >= DIAS_SIN_RESPALDO and datos.get("total"):
                motivo = f"hace {int(dias)} días que no se respalda"
                resultado.append({"equipo": equipo, "carpeta": carpeta, "archivos": None,
                                  "tamano": None, "motivo": motivo})
            continue
        if not archivos:
            continue
        if bytes_ >= UMBRAL_BYTES or dias >= DIAS_SIN_RESPALDO:
            resultado.append({"equipo": equipo, "carpeta": carpeta, "archivos": archivos,
                              "tamano": tamano_legible(bytes_), "motivo": None})
    return resultado


def texto_sugerencia(s):
    donde = f"{carpeta_legible(s['carpeta'])} {'del S23' if s['equipo'] == 's23' else 'de la tableta'}"
    if s["archivos"] is None:
        return f"📦 {donde}: {s['motivo']}. ¿Lo respaldamos?"
    return f"📦 {donde}: {s['archivos']} archivos nuevos ({s['tamano']}) sin respaldar. ¿Los respaldamos?"


def carpeta_legible(carpeta):
    return {"fotos": "Fotos", "imagenes": "Imágenes", "videos": "Vídeos", "descargas": "Descargas",
            "documentos": "Documentos", "whatsapp": "WhatsApp"}.get(carpeta, carpeta)


def posponer(equipo, carpeta, ahora=None):
    if equipo not in EQUIPOS_COPIA or carpeta not in CARPETAS:
        raise ErrorRespaldo("equipo o carpeta no válidos")
    _actualizar(f"{equipo}/{carpeta}", pospuesto_hasta=(ahora or time.time()) + DIAS_POSPONER * 86400)


class VigilanteRespaldos:
    """Revisa en un hilo aparte cada INTERVALO_REVISION_S (nunca copia nada) y,
    cada minuto, cierra la carpeta cifrada si lleva CERRAR_TRAS_S sin usarse."""

    PASO_CIERRE_S = 60

    def __init__(self, intervalo=INTERVALO_REVISION_S, primera=PRIMERA_REVISION_S):
        self.intervalo, self.primera = intervalo, primera
        self._parar = threading.Event()

    def _bucle(self):
        espera = self.primera
        while not self._parar.wait(espera):
            try:
                revisar()
            except Exception:  # noqa: BLE001 - una revisión fallida nunca tumba Elton
                pass
            espera = self.intervalo

    def _bucle_cierre(self):
        while not self._parar.wait(self.PASO_CIERRE_S):
            try:
                cerrar_si_inactiva()
            except Exception:  # noqa: BLE001
                pass

    def iniciar(self):
        threading.Thread(target=self._bucle, name="respaldos-vigilante", daemon=True).start()
        threading.Thread(target=self._bucle_cierre, name="respaldos-cierre", daemon=True).start()
        return self

    def parar(self):
        self._parar.set()
