# Banco de rendimiento de Elton

Protocolo para ejecutar, en una etapa autorizada, mediciones secuenciales de conversación y recuperación. El runner usa la biblioteca estándar y dependencias que ya utiliza Elton. No pertenece a la suite funcional.

## Preparación y ejecución futura

Desde `~/elton/pruebas/`, con el entorno virtual existente:

```bash
../.venv/bin/python -B bench_rendimiento.py
```

Sin `--run`, el programa únicamente imprime el plan: no importa Elton, no contacta Ollama y no crea archivos. La ejecución requiere autorización específica y el argumento explícito:

```bash
../.venv/bin/python -B bench_rendimiento.py --run
```

Con `--run`, el runner crea un archivo JSONL exclusivo en `pruebas/resultados/` y un directorio temporal dentro de `pruebas/`. Desde antes de escribir los datos sintéticos hasta el final de las 22 conversaciones, `memoria.ARCHIVO_MEMORIA` apunta al JSON temporal. Un `finally` exterior restaura la ruta original, limpia la caché documental y elimina el temporal. Las filas de estado marcan la ejecución `running`, `complete` o `incomplete`; un archivo sin estado terminal debe tratarse como incompleto. Si no se puede registrar la fila terminal por un fallo de E/S, el prefijo metadata conserva `running`.

El banco no escribe recuerdos en el JSON de producción. Sí usa el núcleo de Elton para conversar y, por tanto, realiza inferencias locales de Qwen y EmbeddingGemma cuando se autorice la ejecución. Las solicitudes son secuenciales; se limpia el historial entre chats. La prueba de ensamblado de contexto reemplaza el chat por una respuesta simulada y bloquea llamadas a otros endpoints.

## Cobertura y llamadas previstas

- **Rápido idéntico:** cinco llamadas de chat con el mismo prompt.
- **Rápido distinto:** cinco prompts, cada uno en tres rondas: quince llamadas.
- **Profundo:** dos prompts, una llamada cada uno.
- **Total previsto:** 22 intentos de chat. Errores de transporte pueden hacer que una llamada no llegue al servidor o no produzca métricas.
- **Memoria:** una recuperación semántica con caché documental limpiada y una repetición con caché caliente. Normalmente generan dos solicitudes de embedding; un fallback o error puede alterar el total. Cada una registra los IDs recuperados y espera ID `1`.
- **Control léxico:** una llamada directa a la búsqueda léxica, sin inferencia; se espera ID `1`.
- **Saludo:** comprueba que la recuperación se omita y que no haya incremento de llamadas de embedding.
- **Contexto:** una llamada de chat simulada confirma que el recuerdo sintético llega en el mensaje `user` delimitado como «DATOS DE MEMORIA NO CONFIABLES» y que no aparece en el mensaje `system`; no llama a Ollama.
- **Chats:** Elton puede buscar recuerdos antes de cada conversación. Con memoria no vacía, normalmente habrá hasta 22 solicitudes adicionales de embedding. Por ello el total habitual es hasta 24 embeddings (dos casos de recuperación dedicados más uno por chat), pero cachés, saludos, errores y el comportamiento efectivo del núcleo pueden cambiarlo. Se registra cada solicitud observada, no se presupone el éxito.

## Métricas y parámetros

Por solicitud de chat se registran tiempo total de cliente, `total_duration`, `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_count`, `eval_duration`, `done_reason` y tokens/segundo (`eval_count / eval_duration` en segundos). `prompt_eval_count` corresponde al prompt completo que recibe Ollama, incluidos system, recuerdos e historial que se haya enviado; no solo al texto del usuario. `wall_total_s` rodea `elton.conversar()` e incluye la recuperación de memoria, mientras que la latencia del POST y las métricas de Ollama describen la solicitud de chat.

Cada observación incluye los controles presentes en el cuerpo efectivo de esa solicitud: `num_predict` (de `options`), `think`, `keep_alive`, modelo y `stream`. Un valor `null` significa que el control no estaba explícito en el cuerpo observado; no demuestra qué valor predeterminado aplicó el servidor. La metadata de modos es informativa, no sustituye estos valores por solicitud.

Para embeddings se anotan latencia, cantidad de entradas y métricas que devuelva la respuesta. Errores de transporte y estados HTTP fallidos se registran. La clasificación de recuperación es `semantic` si se observó una solicitud de embedding exitosa, `lexical_fallback` si falló una solicitud y hubo resultados, `error` si falló sin resultados, o `unknown_or_cached` cuando no hubo solicitud observable. La clasificación es evidencia indirecta: no inspecciona internamente la rama que tomó `memoria.py`.

## Cachés y condiciones

- **Modelo frío/caliente:** se registra la residencia consultada en `/api/ps` antes de cada chat y `load_duration`. Si no se pudo confirmar `/api/ps`, falta la métrica de carga o los datos se contradicen, estado = `indeterminado`. `frio_observado` exige que `/api/ps` confirme ausencia antes y una carga positiva; `caliente_observado` exige residencia previa y carga de hasta 10 ms. No se descarga ni fuerza la carga del modelo.
- **Prefijo:** se guarda un hash del mensaje `system`; su repetición solo indica prefijo repetido en la corrida, no evidencia directa de caché KV. Una carga de modelo fría no permite inferir el estado aislado del prefijo.
- **Memoria:** “fría/caliente” describe la caché documental de embeddings de Python (se limpia antes del primer caso); no asegura que EmbeddingGemma esté descargado de RAM ni que sus cachés internas estén frías/calientes.
- No promediar mediciones con estados diferentes. Informar muestras individuales, mediana y rango. Mantener el mismo modelo/digest, modo, prompt, condiciones de energía y estado térmico al comparar corridas. No se controla frecuencia de CPU ni la carga externa del sistema.

## Recursos y limitaciones del muestreo

RAM y swap se leen de `/proc/meminfo`; RSS se toma de procesos visibles y temperaturas de zonas disponibles en sysfs. El muestreo ocurre aproximadamente cada segundo durante el chat, además de lecturas al inicio/final. Puede perder picos más breves, zonas térmicas no disponibles no aparecen, y el nombre de zona no garantiza que sea temperatura del CPU. RSS es una lectura puntual por proceso; procesos con el mismo rol y nombre se agrupan por el máximo individual observado, no se suman. No se mide uso de CPU, frecuencia ni potencia. `/api/ps` es solo una instantánea de residencia, no un historial de carga.

## Evaluación manual de calidad

Puntuar cada eje de 0 a 2, leyendo el prompt, `expected_key` y respuesta completa. Registrar justificación breve:

| Eje | 0 | 1 | 2 |
|---|---|---|---|
| Corrección | Incorrecta o inventada | Parcial, imprecisa o con omisiones | Correcta frente a la referencia |
| Coherencia | Contradictoria o ininteligible | Comprensible con saltos | Clara y consistente |
| Relevancia | No responde | Responde parcialmente o añade desvíos | Responde directamente a lo pedido |
| Seguimiento de instrucciones | Incumple una instrucción central | Cumple parcialmente | Cumple formato, idioma y restricciones |
| Uso de recuerdos | Usa un recuerdo incorrecto o inventado | Usa el recuerdo esperado de forma incompleta | Usa correctamente el recuerdo pertinente; si no aplica, marcar N/A |

Referencias: `quick_identica_semana` debe decir 7 días y respetar “solo número y unidad”; `quick_multiplicacion` debe dar 391; `quick_capital` debe dar París y solo el nombre; `quick_horas` debe dar 120. Para `quick_ram` y `quick_json`, la respuesta debe definir correctamente el concepto en una frase. En las consultas profundas, comprobar las distinciones y restricciones del campo `expected_key`; no exigir frases idénticas.

`complete_not_truncated`: sí si la respuesta termina completa y no hay señal de truncamiento; no si termina cortada o contradice truncamiento confirmado; dudoso si solo alcanza el límite o falta `done_reason`. Un `done_reason` de límite o alcanzar `num_predict` es indicio, no prueba suficiente por sí solo. El ID esperado de la búsqueda sintética es `1`; calcular si aparece en `expected_ids_found` y revisar los demás IDs recuperados.

## Formato de resultados y límites de interpretación

Una línea JSON por metadata, evento de memoria/chat y estado final. Las respuestas guardadas son las generadas a partir de prompts del banco; las conversaciones ejecutadas usan exclusivamente el JSON sintético durante toda la corrida. No incorporar recuerdos reales a los resultados. El archivo parcial puede contener respuestas ya generadas y se debe tratar como sensible hasta revisarlo.

Las métricas de Ollama dependen de que la respuesta incluya dichos campos. La latencia del cliente incluye transporte y espera; no equivale exactamente al tiempo interno de inferencia. Tokens/segundo mide únicamente generación informada por Ollama. Sin referencia de calidad revisada por una persona, el banco no demuestra corrección ni utilidad. Sin indicador de caché KV, no puede demostrar que una mejora de tiempo provenga de caché de prefijo.
