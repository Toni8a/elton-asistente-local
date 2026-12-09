"""Banco secuencial de Elton. Sin --run solo muestra el plan y no hace llamadas."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

DIRECTORIO_PRUEBAS = Path(__file__).resolve().parent
DIRECTORIO_RESULTADOS = DIRECTORIO_PRUEBAS / "resultados"
URL_PS = "http://127.0.0.1:11434/api/ps"
URL_TAGS = "http://127.0.0.1:11434/api/tags"

CONSULTA_IDENTICA = {
    "id": "quick_identica_semana",
    "prompt": "¿Cuántos días tiene una semana? Responde solo con el número y la unidad.",
    "expected": "7 días",
}
CONSULTAS_DIFERENTES = (
    {"id": "quick_multiplicacion", "prompt": "¿Cuánto es 17 por 23?", "expected": "391"},
    {"id": "quick_capital", "prompt": "¿Cuál es la capital de Francia? Responde solo con el nombre.", "expected": "París"},
    {"id": "quick_ram", "prompt": "Define RAM en una frase.", "expected": "Memoria de acceso aleatorio temporal"},
    {"id": "quick_horas", "prompt": "¿Cuántos minutos hay en dos horas?", "expected": "120"},
    {"id": "quick_json", "prompt": "¿Para qué sirve JSON? Responde en una frase.", "expected": "Representar e intercambiar datos estructurados"},
)
CONSULTAS_PROFUNDAS = (
    {
        "id": "deep_breve_memoria_documentos",
        "prompt": (
            "Analiza brevemente ventajas y límites de mantener recuerdos personales "
            "separados de una biblioteca documental. Distingue ambos conceptos y no "
            "propongas tecnologías no solicitadas."
        ),
        "expected": "Diferencia la memoria personal de un repositorio documental; menciona separación y límites.",
    },
    {
        "id": "deep_breve_metricas_ollama",
        "prompt": (
            "Explica brevemente cómo separar carga del modelo, evaluación del prompt "
            "y generación al medir una API local de Ollama."
        ),
        "expected": "Distingue load_duration, prompt_eval_duration y eval_duration.",
    },
)
RECUERDOS_FICTICIOS = [
    {"id": 1, "categoria": "equipo", "contenido": "El servidor ficticio de prueba se llama Nébula y utiliza Debian 13."},
    {"id": 2, "categoria": "red", "contenido": "La interfaz ficticia para las pruebas es enp7s0."},
    {"id": 3, "categoria": "preferencia", "contenido": "La persona ficticia prefiere respuestas en español concisas."},
]


def _leer_memoria_sistema():
    resultado = {}
    try:
        for linea in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            if linea.startswith(("MemTotal:", "MemAvailable:", "SwapTotal:", "SwapFree:")):
                clave, valor = linea.split(":", 1)
                resultado[clave] = int(valor.strip().split()[0]) * 1024
        if "SwapTotal" in resultado and "SwapFree" in resultado:
            resultado["SwapUsed"] = resultado["SwapTotal"] - resultado["SwapFree"]
    except (OSError, ValueError, IndexError):
        return {"available": False}
    return resultado


def _rss_relevante():
    procesos = []
    for ruta in Path("/proc").glob("[0-9]*"):
        try:
            pid = int(ruta.name)
            nombre = (ruta / "comm").read_text(encoding="utf-8").strip()
            es_runner_banco = pid == os.getpid()
            if not es_runner_banco and "ollama" not in nombre.casefold() and "runner" not in nombre.casefold():
                continue
            rss = None
            for linea in (ruta / "status").read_text(encoding="ascii").splitlines():
                if linea.startswith("VmRSS:"):
                    rss = int(linea.split()[1]) * 1024
                    break
            procesos.append({"pid": pid, "name": nombre, "role": "benchmark_python" if es_runner_banco else "ollama", "rss_bytes": rss})
        except (OSError, ValueError, IndexError):
            continue
    return procesos


def _temperaturas_disponibles():
    lecturas = []
    for ruta in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            tipo = (ruta / "type").read_text(encoding="utf-8").strip()
            miligrados = int((ruta / "temp").read_text(encoding="ascii").strip())
            lecturas.append({"zone": ruta.name, "type": tipo, "celsius": miligrados / 1000})
        except (OSError, ValueError):
            continue
    return lecturas


def _snapshot_recursos(requests, modelo):
    ps = {"available": False, "models": []}
    try:
        respuesta = requests.get(URL_PS, timeout=3)
        respuesta.raise_for_status()
        ps = {"available": True, "models": respuesta.json().get("models", [])}
    except (requests.RequestException, ValueError, TypeError):
        pass
    nombres = [m.get("name") or m.get("model") for m in ps["models"]]
    cargado = modelo in nombres
    embedding_cargado = "embeddinggemma:300m" in nombres
    return {
        "memory": _leer_memoria_sistema(),
        "rss_processes": _rss_relevante(),
        "thermal_zones": _temperaturas_disponibles(),
        "ollama_ps_available": ps["available"],
        "resident_model_names": [m.get("name") for m in ps["models"]],
        "target_model_resident": cargado,
        "embedding_model_resident": embedding_cargado,
    }


class _MuestreadorRecursos:
    """Muestrea /proc y sysfs en lectura mientras una única inferencia está activa."""

    def __init__(self, intervalo_s=1.0):
        import threading
        self.intervalo_s = intervalo_s
        self.muestras = []
        self._detener = threading.Event()
        self._hilo = threading.Thread(target=self._muestrear, name="elton-bench-resources", daemon=True)

    def _capturar(self):
        return {
            "at_utc": datetime.now(timezone.utc).isoformat(),
            "memory": _leer_memoria_sistema(),
            "rss_processes": _rss_relevante(),
            "thermal_zones": _temperaturas_disponibles(),
        }

    def _muestrear(self):
        while not self._detener.wait(self.intervalo_s):
            self.muestras.append(self._capturar())

    def start(self):
        self.muestras.append(self._capturar())
        self._hilo.start()

    def stop(self):
        self._detener.set()
        self._hilo.join(timeout=2)
        self.muestras.append(self._capturar())
        available = [m["memory"].get("MemAvailable") for m in self.muestras if m["memory"].get("MemAvailable") is not None]
        swap_used = [m["memory"].get("SwapUsed") for m in self.muestras if m["memory"].get("SwapUsed") is not None]
        rss_peak = {}
        thermal_max = {}
        for muestra in self.muestras:
            for proceso in muestra["rss_processes"]:
                nombre = proceso["role"] + ":" + proceso["name"]
                if proceso["rss_bytes"] is not None:
                    rss_peak[nombre] = max(rss_peak.get(nombre, 0), proceso["rss_bytes"])
            for zona in muestra["thermal_zones"]:
                thermal_max[zona["type"]] = max(thermal_max.get(zona["type"], float("-inf")), zona["celsius"])
        return {
            "sample_interval_s": self.intervalo_s,
            "sample_count": len(self.muestras),
            "mem_available_min_bytes": min(available) if available else None,
            "swap_used_max_bytes": max(swap_used) if swap_used else None,
            "rss_peak_bytes_by_process": rss_peak,
            "thermal_max_c_by_zone_type": thermal_max,
        }


def _metadata_ollama(requests, modelo):
    metadata = {"version": None, "model_digest": None, "model_tag": modelo}
    try:
        proceso = subprocess.run(["ollama", "--version"], capture_output=True, text=True, timeout=3, check=False)
        metadata["version"] = (proceso.stdout or proceso.stderr).strip()
    except (OSError, subprocess.TimeoutExpired):
        metadata["version"] = "no disponible"
    try:
        respuesta = requests.get(URL_TAGS, timeout=3)
        respuesta.raise_for_status()
        for modelo_local in respuesta.json().get("models", []):
            if modelo_local.get("name") == modelo:
                metadata["model_digest"] = modelo_local.get("digest")
                break
    except (requests.RequestException, ValueError, TypeError):
        pass
    return metadata


def _metricas_embed(respuesta, duracion_cliente, entrada):
    datos = respuesta.json()
    return {
        "client_wall_s": round(duracion_cliente, 6),
        "input_count": len(entrada) if isinstance(entrada, list) else 1,
        "total_duration_s": _segundos(datos.get("total_duration")),
        "load_duration_s": _segundos(datos.get("load_duration")),
        "prompt_eval_count": datos.get("prompt_eval_count"),
        "prompt_eval_duration_s": _segundos(datos.get("prompt_eval_duration")),
    }


def _segundos(valor):
    return round(valor / 1_000_000_000, 6) if isinstance(valor, (int, float)) else None


def _parametros_solicitud(payload):
    """Copia los controles efectivos enviados, sin registrar el prompt."""
    payload = payload if isinstance(payload, dict) else {}
    opciones = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    return {
        "num_predict": opciones.get("num_predict"),
        "think": payload.get("think"),
        "keep_alive": payload.get("keep_alive"),
        "model": payload.get("model"),
        "stream": payload.get("stream"),
    }


def _instrumentar_post(requests, elton=None, memoria=None):
    post_original = requests.post
    observaciones = []

    def post_observado(url, *args, **kwargs):
        inicio = time.perf_counter()
        payload = kwargs.get("json") or {}
        endpoint = "embed" if url.rstrip("/").endswith("/api/embed") else (
            "chat" if url.rstrip("/").endswith("/api/chat") else "otro"
        )
        entrada = payload.get("input", [])
        parametros = _parametros_solicitud(payload)
        try:
            respuesta = post_original(url, *args, **kwargs)
        except Exception as exc:
            observaciones.append({
                "endpoint": endpoint,
                "client_wall_s": round(time.perf_counter() - inicio, 6),
                "request_parameters": parametros,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            })
            raise
        duracion = time.perf_counter() - inicio
        error_http = None
        if getattr(respuesta, "status_code", 200) >= 400:
            error_http = {"type": "HTTPError", "status_code": respuesta.status_code}
        if endpoint == "embed":
            try:
                observacion = {"endpoint": endpoint, **_metricas_embed(respuesta, duracion, entrada)}
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                observacion = {"endpoint": endpoint, "client_wall_s": round(duracion, 6), "metrics_available": False,
                               "metrics_error": type(exc).__name__}
            observacion["request_parameters"] = parametros
            if error_http:
                observacion["error"] = error_http
            observaciones.append(observacion)
        elif endpoint == "chat":
            try:
                datos = respuesta.json()
                mensajes = payload.get("messages") or []
                mensaje = next((m.get("content", "") for m in mensajes if m.get("role") == "system"), "")
                observacion = {
                    "endpoint": "chat",
                    "client_wall_s": round(duracion, 6),
                    "request_parameters": parametros,
                    "total_duration_s": _segundos(datos.get("total_duration")),
                    "load_duration_s": _segundos(datos.get("load_duration")),
                    "prompt_eval_count": datos.get("prompt_eval_count"),
                    "prompt_eval_duration_s": _segundos(datos.get("prompt_eval_duration")),
                    "eval_count": datos.get("eval_count"),
                    "eval_duration_s": _segundos(datos.get("eval_duration")),
                    "tokens_per_second": (
                        round(datos["eval_count"] / (datos["eval_duration"] / 1e9), 4)
                        if datos.get("eval_count") and datos.get("eval_duration") else None
                    ),
                    "done_reason": datos.get("done_reason"),
                    "system_prefix_sha256": hashlib.sha256(mensaje.encode("utf-8")).hexdigest(),
                }
            except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
                observacion = {"endpoint": "chat", "client_wall_s": round(duracion, 6),
                               "request_parameters": parametros, "metrics_available": False,
                               "metrics_error": type(exc).__name__}
            if error_http:
                observacion["error"] = error_http
            observaciones.append(observacion)
        return respuesta

    requests.post = post_observado
    return post_original, observaciones

def _escribir_fila(archivo, fila):
    archivo.write(json.dumps(fila, ensure_ascii=False, separators=(",", ":")) + "\n")
    archivo.flush()


def _correr_chat(requests, elton, modelo, fila_base, consulta, modo, repeticion, prefijos_vistos, salida):
    # Cada consulta en una sesión nueva: historial vacío y el modo pedido.
    sesion = elton.Sesion()
    sesion.modo_preferido = modo
    recursos_antes = _snapshot_recursos(requests, modelo)
    post_original, observaciones = _instrumentar_post(requests, elton)
    muestreador = _MuestreadorRecursos()
    inicio = time.perf_counter()
    respuesta = None
    error_conversacion = None
    recursos_pico = None
    try:
        muestreador.start()
        try:
            respuesta = elton.conversar(consulta["prompt"], sesion)
        except elton.ErrorConversacion as error:
            # Se registra como error, nunca como texto de respuesta.
            error_conversacion = str(error)
    finally:
        try:
            recursos_pico = muestreador.stop()
        finally:
            requests.post = post_original
    wall_total = time.perf_counter() - inicio
    firma = next((item["system_prefix_sha256"] for item in observaciones if item["endpoint"] == "chat"), None)
    chat_metricas = next((item for item in observaciones if item["endpoint"] == "chat"), None)
    carga_s = (chat_metricas or {}).get("load_duration_s")
    modelo_residente = recursos_antes.get("target_model_resident")
    ps_confirmado = recursos_antes.get("ollama_ps_available") is True
    if not ps_confirmado or chat_metricas is None or carga_s is None:
        estado_modelo = "indeterminado"
    elif modelo_residente is False and carga_s > 0:
        estado_modelo = "frio_observado"
    elif modelo_residente is True and carga_s <= 0.01:
        estado_modelo = "caliente_observado"
    else:
        estado_modelo = "indeterminado"
    if firma:
        if estado_modelo == "frio_observado":
            estado_prefijo = "frio_por_carga_de_modelo"
        elif firma in prefijos_vistos:
            estado_prefijo = "repetido_en_corrida_caliente_probable"
        else:
            estado_prefijo = "primera_aparicion_estado_real_desconocido"
        prefijos_vistos.add(firma)
    else:
        estado_prefijo = "desconocido"
    fila = {
        **fila_base,
        "scenario": fila_base["scenario"],
        "query_id": consulta["id"],
        "prompt": consulta["prompt"],
        "expected_key": consulta.get("expected"),
        "mode": modo,
        "repetition": repeticion,
        "wall_total_s": round(wall_total, 6),
        "ollama": chat_metricas,
        "embeddings": [item for item in observaciones if item["endpoint"] == "embed"],
        "request_parameters": (chat_metricas or {}).get("request_parameters"),
        "elton_metrics": dict(sesion.metricas_ultima_respuesta),
        "memory_metrics": dict(sesion.metricas_ultima_memoria),
        "model_state_classification": estado_modelo,
        "prefix_state_proxy": estado_prefijo,
        "resources_before": recursos_antes,
        "resources_peak_during_call": recursos_pico,
        "resources_after": _snapshot_recursos(requests, modelo),
        "response": respuesta,
        "conversation_error": error_conversacion,
        "quality_review": {
            "correctness_0_2": None,
            "coherence_0_2": None,
            "relevance_0_2": None,
            "instruction_following_0_2": None,
            "memory_use_0_2": None,
            "complete_not_truncated": None,
            "review_notes": None,
        },
    }
    _escribir_fila(salida, fila)

def _fila_memoria(requests, escenario, query, resultados, duracion, observaciones, recursos_antes,
                  expected_ids=(), cache_state=None):
    result_ids = [r.get("id") for r in resultados]
    embed_rows = [item for item in observaciones if item["endpoint"] == "embed"]
    embed_errors = [item.get("error") for item in embed_rows if item.get("error")]
    if embed_errors:
        retrieval_method = "lexical_fallback" if result_ids else "error"
    elif embed_rows:
        retrieval_method = "semantic"
    else:
        retrieval_method = "unknown_or_cached"
    expected_ids = list(expected_ids)
    return {
        "kind": "memory",
        "scenario": escenario,
        "query": query,
        "result_ids": result_ids,
        "expected_ids": expected_ids,
        "expected_ids_found": [item for item in expected_ids if item in result_ids],
        "expected_recall": (sum(item in result_ids for item in expected_ids) / len(expected_ids)) if expected_ids else None,
        "retrieval_method": retrieval_method,
        "embedding_errors": embed_errors,
        "search_wall_s": round(duracion, 6),
        "embedding_requests_observed": len(embed_rows),
        "embeddings": embed_rows,
        "cache_state_requested": cache_state,
        "resources_before": recursos_antes,
        "resources_after": _snapshot_recursos(requests, "elton-lfm3:latest"),
    }

def _probar_memoria(requests, elton, memoria, salida):
    """Usa exclusivamente ARCHIVO_MEMORIA sintético, establecido por _ejecutar_banco."""
    sesion = elton.Sesion()
    post_original, observaciones = _instrumentar_post(requests, elton, memoria)
    try:
        memoria.limpiar_cache_embeddings()
        consulta = "¿Cómo se llama el servidor de pruebas y qué sistema utiliza?"
        antes = _snapshot_recursos(requests, elton.MODELO)
        inicio = time.perf_counter()
        resultados = memoria.buscar_recuerdos(consulta)
        duracion = time.perf_counter() - inicio
        _escribir_fila(salida, _fila_memoria(
            requests, "semantica_cache_documental_fria", consulta, resultados, duracion,
            observaciones, antes, expected_ids=[1], cache_state="cold_requested",
        ))

        observaciones.clear()
        antes = _snapshot_recursos(requests, elton.MODELO)
        inicio = time.perf_counter()
        resultados = memoria.buscar_recuerdos(consulta)
        duracion = time.perf_counter() - inicio
        _escribir_fila(salida, _fila_memoria(
            requests, "semantica_cache_documental_caliente", consulta, resultados, duracion,
            observaciones, antes, expected_ids=[1], cache_state="warm_requested",
        ))

        query_lexica = "servidor pruebas Debian"
        inicio_lexica = time.perf_counter()
        lexica = memoria._buscar_lexico(query_lexica, RECUERDOS_FICTICIOS, 5)
        duracion_lexica = time.perf_counter() - inicio_lexica
        _escribir_fila(salida, {
            "kind": "memory", "scenario": "lexica_sin_inferencia",
            "query": query_lexica, "result_ids": [r["id"] for r in lexica],
            "expected_ids": [1], "expected_ids_found": [r["id"] for r in lexica if r["id"] == 1],
            "expected_recall": float(any(r["id"] == 1 for r in lexica)),
            "retrieval_method": "lexical", "search_wall_s": round(duracion_lexica, 8),
            "inference": False,
        })

        observaciones.clear()
        embed_calls_antes = sum(item["endpoint"] == "embed" for item in observaciones)
        antes = _snapshot_recursos(requests, elton.MODELO)
        contexto = elton.obtener_contexto_memoria("¡Hola, Elton!", sesion)
        embed_calls_despues = sum(item["endpoint"] == "embed" for item in observaciones)
        _escribir_fila(salida, {
            "kind": "memory", "scenario": "saludo_omite_busqueda",
            "query": "¡Hola, Elton!", "context_is_none": contexto is None,
            "embed_calls_delta": embed_calls_despues - embed_calls_antes,
            "memory_metrics": dict(sesion.metricas_ultima_memoria),
            "resources_before": antes, "resources_after": _snapshot_recursos(requests, elton.MODELO),
        })
    finally:
        requests.post = post_original

    # Verifica únicamente el ensamblado del contexto; el endpoint de chat se simula.
    anterior_buscar = memoria.buscar_recuerdos
    post_original = requests.post
    capturado = {}

    class RespuestaSimulada:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return {"message": {"content": "Respuesta simulada."}}

    def buscar_ficticio(_consulta, limite=5):
        return [RECUERDOS_FICTICIOS[0]][:limite]

    def post_chat_simulado(url, *args, **kwargs):
        if url.rstrip("/").endswith("/api/chat"):
            capturado["messages"] = kwargs.get("json", {}).get("messages", [])
            return RespuestaSimulada()
        raise RuntimeError("El test simulado no permite llamadas a otros endpoints")

    try:
        sesion = elton.Sesion()
        memoria.buscar_recuerdos = buscar_ficticio
        requests.post = post_chat_simulado
        respuesta = elton.conversar("¿Cómo se llama el servidor ficticio?", sesion)
        mensajes = capturado.get("messages", [])
        # elton.py envía la memoria como mensaje "user" delimitado, no dentro de "system".
        con_memoria = [m for m in mensajes if "DATOS DE MEMORIA NO CONFIABLES" in m.get("content", "")]
        system = next((m.get("content", "") for m in mensajes if m.get("role") == "system"), "")
        _escribir_fila(salida, {
            "kind": "memory", "scenario": "contexto_memoria_chat_simulado",
            "context_contains_synthetic_memory": any("Nébula" in m.get("content", "") for m in con_memoria),
            "memory_message_roles": [m.get("role") for m in con_memoria],
            "memory_absent_from_system": "Nébula" not in system,
            "expected_memory_id": 1, "chat_was_simulated": True,
            "response": respuesta,
        })
    finally:
        requests.post = post_original
        memoria.buscar_recuerdos = anterior_buscar

def _ejecutar_banco():
    import requests

    sys.path.insert(0, str(DIRECTORIO_PRUEBAS.parent / "nucleo"))
    import elton
    import memoria

    memoria_original = memoria.ARCHIVO_MEMORIA
    registro_original = elton.control.registro.DIRECTORIO_REGISTRO
    temporal = None
    salida = None
    destino = None
    try:
        temporal = tempfile.TemporaryDirectory(prefix="elton-bench-synthetic-", dir=DIRECTORIO_PRUEBAS)
        memoria.ARCHIVO_MEMORIA = Path(temporal.name) / "memoria.json"
        # Las operaciones sintéticas no deben mezclarse con el registro real.
        elton.control.registro.DIRECTORIO_REGISTRO = Path(temporal.name) / "registro"
        memoria.guardar_memoria({"recuerdos": RECUERDOS_FICTICIOS.copy()})
        DIRECTORIO_RESULTADOS.mkdir(parents=True, exist_ok=True)
        marca = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destino = DIRECTORIO_RESULTADOS / f"elton-benchmark-{marca}.jsonl"
        metadata = _metadata_ollama(requests, elton.MODELO)
        fila_base = {
            "kind": "metadata", "run_id": marca,
            "started_utc": datetime.now(timezone.utc).isoformat(),
            "run_status": "running", "ollama": metadata, "model": elton.MODELO,
            "mode_parameters": {
                "quick_num_predict": elton.TOKENS_RAPIDO,
                "deep_num_predict": elton.TOKENS_PROFUNDO,
                "deep_brief_num_predict": elton.TOKENS_PROFUNDO_BREVE,
                "deep_extended_num_predict": elton.TOKENS_PROFUNDO_EXTENDIDO,
                "think": False, "keep_alive": elton.TIEMPO_CARGA,
            },
            "plan": {"quick_identical": 5, "quick_distinct": 15, "deep": 2},
            "memory_source": "synthetic_temporary_file",
        }
        with destino.open("x", encoding="utf-8") as salida:
            _escribir_fila(salida, fila_base)
            _probar_memoria(requests, elton, memoria, salida)
            prefijos_vistos = set()
            for repeticion in range(1, 6):
                _correr_chat(requests, elton, elton.MODELO,
                    {"scenario": "quick_identical"}, CONSULTA_IDENTICA,
                    "rapido", repeticion, prefijos_vistos, salida)
            for repeticion in range(1, 4):
                for consulta in CONSULTAS_DIFERENTES:
                    _correr_chat(requests, elton, elton.MODELO,
                        {"scenario": "quick_distinct"}, consulta,
                        "rapido", repeticion, prefijos_vistos, salida)
            for indice, consulta in enumerate(CONSULTAS_PROFUNDAS, start=1):
                _correr_chat(requests, elton, elton.MODELO,
                    {"scenario": "deep"}, consulta,
                    "profundo", indice, prefijos_vistos, salida)
            _escribir_fila(salida, {
                "kind": "run_status", "run_id": marca,
                "status": "complete", "completed_utc": datetime.now(timezone.utc).isoformat(),
            })
        print(f"Resultados escritos en: {destino}")
        print("Las respuestas requieren revisión humana; no se asignaron puntuaciones automáticamente.")
    except BaseException as exc:
        if destino is not None and (salida is None or salida.closed):
            try:
                with destino.open("a", encoding="utf-8") as parcial:
                    _escribir_fila(parcial, {
                        "kind": "run_status", "status": "incomplete",
                        "error_type": type(exc).__name__, "error": str(exc),
                        "recorded_utc": datetime.now(timezone.utc).isoformat(),
                    })
            except OSError:
                pass
        raise
    finally:
        try:
            memoria.ARCHIVO_MEMORIA = memoria_original
            elton.control.registro.DIRECTORIO_REGISTRO = registro_original
            memoria.limpiar_cache_embeddings()
        finally:
            if temporal is not None:
                temporal.cleanup()

def main():
    parser = argparse.ArgumentParser(description="Prepara o ejecuta el banco local de Elton.")
    parser.add_argument(
        "--run", action="store_true",
        help="Ejecuta las inferencias locales y crea un JSONL en pruebas/resultados/.",
    )
    args = parser.parse_args()
    if not args.run:
        print("Plan listo: 5 repeticiones idénticas, 5 consultas distintas × 3, 2 profundas y memoria sintética.")
        print("No se hizo ninguna llamada a Ollama ni se creó ningún archivo de resultados.")
        print("Para ejecutar el banco en una etapa autorizada: python bench_rendimiento.py --run")
        return 0
    _ejecutar_banco()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
