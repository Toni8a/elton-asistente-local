# Elton

Elton es un **asistente personal local y privado** en español. Corre en un equipo
con Debian y usa modelos de lenguaje pequeños servidos con [Ollama](https://ollama.com),
tanto en el propio equipo como en otros dispositivos de casa (por ejemplo, una
tableta o un teléfono Android con Termux) que actúan como «motores».
Nada sale a la nube: la memoria, las conversaciones y los registros se quedan en
el equipo del dueño.

Ayuda en el día a día (recordatorios, notas, listas, memoria de datos personales
que el dueño aprueba) y en el cuidado de sus equipos (consultas de solo lectura
del estado del sistema, guía de comandos, respaldos de teléfonos).

## Arquitectura

> Aiden solicita. Elton Control decide. El ejecutor realiza. El registro
> documenta. Elton Core coordina; los modelos y herramientas son motores
> intercambiables, nunca autoridades. El dueño decide todo.

| Pieza | Carpeta | Qué hace |
|---|---|---|
| **Elton Core** | `nucleo/` | Conversación, memoria, sesiones, elección de motor, perfil del dueño |
| **Elton Control** | `control/` | Decide si una acción se permite: lista blanca, denegar por defecto, confirmación del dueño, registro. Código fijo, sin modelos ni red |
| **Ejecutor** | `control/ejecutor.py` | Realiza solo lo que Control aprobó, sin shell ni `sudo` |
| **Registro** | `control/registro.py` | Documenta cada decisión, sin secretos |
| **App web (PWA)** | `web/` | Interfaz para el navegador; escucha solo en `127.0.0.1` |
| **Herramientas** | `herramientas/` | Utilidades auxiliares (lector de PDF, agente de estado, respaldos cifrados…) |
| **Pruebas** | `pruebas/` | Pruebas unitarias y funcionales; no usan red ni modelos reales |

Reglas de Elton Control (detalle en `docs/ELTON_CONTROL.md`): denegar por defecto,
ningún texto del modelo aprueba nada, solo el dueño confirma, sin shell, registrar
antes de ejecutar, fallar cerrado, sin red ni modelos al decidir, sin `sudo` y sin
secretos en el registro.

Aiden (un asistente aparte para administrar Debian) no forma parte de este repositorio.

## Requisitos

- Debian 13 (u otra distribución Linux reciente).
- Python 3.13 o compatible.
- Ollama instalado y en ejecución, con al menos un modelo local.
- Opcional: otros equipos con Ollama accesibles por un túnel SSH o una VPN privada.

## Instalación (genérica)

```bash
git clone <url-del-repositorio> ~/elton
cd ~/elton
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

1. Crea un modelo en Ollama (por ejemplo, a partir de un modelo pequeño de tu
   elección) y ajusta el nombre en `nucleo/motores.py` si no usas el de ejemplo.
2. Chat de terminal: `python3 nucleo/elton.py`.
3. App web: crea la contraseña con `python3 -m web.clave` y arranca
   `python3 -m web.servidor`; luego abre `http://127.0.0.1:8765`.
   Hay una plantilla de servicio systemd de usuario en `herramientas/elton-web.service`.
4. Motores remotos (opcional): `datos/motores.json`, fuera de git. El formato está
   documentado al principio de `nucleo/motores.py`. Solo se aceptan direcciones
   dentro de redes privadas que tú declares.

La carpeta `datos/` (memoria, sesiones, configuración local) **nunca** se sube al
repositorio; se crea sola al usar Elton.

## Pruebas

```bash
python3 -B -m unittest discover -s pruebas -q
```

Las pruebas no usan la red, ni Ollama real, ni tu carpeta `datos/`.
El banco de rendimiento (`pruebas/bench_rendimiento.py`) solo se ejecuta con `--run`.

## Documentación

- `docs/MANUAL.md`: manual de uso de la app.
- `docs/ELTON_CONTROL.md`: diseño de Elton Control.
- `docs/APP_WEB.md`, `docs/ASISTENTE.md`, `docs/MEMORIA_AUTOMATICA.md`,
  `docs/SESIONES.md`, `docs/RESPALDOS.md`, `docs/COMANDOS.md`.

Algunos comentarios del código citan documentos internos que no se publican.

## Qué hace

- Chat por voz o texto en una app web (PWA) que solo escucha dentro del servidor.
- Recordatorios, notas, listas y memoria, siempre con confirmación del dueño.
- Fecha y hora, búsqueda en internet (solo cuando el dueño la pide) y lugares de la
  Ciudad de México sin internet (OpenStreetMap, `herramientas/mapas_cdmx.py`).
- Fotos: describir y leer texto. Estado de los equipos (batería, temperatura, memoria, disco).
- Respaldos verificados a una carpeta cifrada (gocryptfs) que se cierra sola.
- Motores intercambiables: Ollama en el servidor, una tableta o un teléfono (Termux).

## Estado del proyecto

Proyecto personal en desarrollo activo, pensado para un solo dueño y su red de casa.
No es un producto terminado ni tiene soporte. Las direcciones IP de la documentación
son de ejemplo (rangos `192.0.2.0/24` y `100.64.0.0/10`).

Se agradecen comentarios, revisiones y propuestas: lee `CONTRIBUTING.md`.
Para fallos de seguridad, sigue `SECURITY.md` (nunca en un issue público).

## Licencia

[GNU AGPL-3.0](LICENSE). Puedes usar, estudiar y modificar Elton; si distribuyes una
versión modificada o la ofreces como servicio en red, debes publicar su código con la
misma licencia.
