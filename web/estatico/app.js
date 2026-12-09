// Elton: la conversación. Todo el texto se pinta con textContent: nunca se interpreta como HTML.
"use strict";

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

const $ = (id) => document.getElementById(id);
const conversacion = $("conversacion");
const formulario = $("formulario");
const texto = $("texto");
const botonEnviar = $("boton-enviar");
const estado = $("estado");
const aviso = $("aviso");
const menu = $("menu");
const botonMenu = $("boton-menu");
const confirmacion = $("confirmacion");
let ocupado = false;
let temporizadorEstado = null;
// Conversación que se ve en pantalla (id del servidor). Cada petición la
// nombra: una respuesta o un «Confirmar» nunca caen en otra conversación.
let conversacionActual = null;
let listaConversaciones = [];
let maximoConversaciones = 3;
let grabandoVoz = false;   // 🎤 grabando (ver «Dictado» al final)

function irAEntrar() {
  window.location.replace("/entrar");
}

// ---- Formato de las respuestas: **negrita** y bloques ``` de datos/fuentes ----
// Todo con nodos de texto: nada se interpreta como HTML (ni del modelo ni de internet).
const TRES = "`".repeat(3);

function enLinea(padre, texto) {
  const trozos = texto.split(/\*\*(.+?)\*\*/s);
  trozos.forEach((t, i) => {
    if (!t) return;
    if (i % 2) {
      const b = document.createElement("strong");
      b.textContent = t;
      padre.appendChild(b);
    } else {
      padre.appendChild(document.createTextNode(t));
    }
  });
}

function bloqueDatos(padre, texto) {
  const detalles = document.createElement("details");
  detalles.className = "datos";
  const resumen = document.createElement("summary");
  resumen.textContent = /https?:\/\//.test(texto) ? "Ver fuentes" : "Ver datos originales";
  const pre = document.createElement("pre");
  for (const parte of texto.split(/(https?:\/\/[^\s<>"']+)/)) {
    if (/^https?:\/\//.test(parte)) {
      const a = document.createElement("a");
      a.href = parte;
      a.textContent = parte;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      pre.appendChild(a);
    } else if (parte) {
      pre.appendChild(document.createTextNode(parte));
    }
  }
  detalles.append(resumen, pre);
  padre.appendChild(detalles);
}

function formatear(div, texto) {
  div.textContent = "";
  const partes = (texto || "").split(TRES);
  partes.forEach((parte, i) => {
    if (i % 2) bloqueDatos(div, parte.replace(/^[^\n]*\n/, "").replace(/\n$/, ""));
    else enLinea(div, i < partes.length - 1 ? parte.replace(/\s+$/, "") : parte);
  });
}

function burbuja(clase, contenido) {
  const vacio = conversacion.querySelector(".vacio");
  if (vacio) vacio.remove();
  const div = document.createElement("div");
  div.className = "burbuja " + clase;
  if (clase === "elton") formatear(div, contenido);
  else div.textContent = contenido || "";
  conversacion.appendChild(div);
  if (clase === "elton" && contenido) ponerLeer(div, contenido);
  bajar();
  return div;
}

// ---- 🔊 Leer en voz alta (V1): la voz del propio teléfono, sin red ----
// speechSynthesis no manda el texto a ningún servidor de Elton. Si el teléfono
// no tiene la voz en español descargada, se explica cómo instalarla.
const voz = { lista: [], boton: null };

function vocesEspanol() {
  if (!("speechSynthesis" in window)) return [];
  const todas = speechSynthesis.getVoices();
  // Android a veces escribe «es_MX» en vez de «es-MX».
  const es = todas.filter((v) => (v.lang || "").replace("_", "-").toLowerCase().startsWith("es"));
  const puntos = (v) => {
    const l = v.lang.replace("_", "-").toLowerCase();
    return (l === "es-mx" ? 0 : l === "es-us" ? 1 : l.startsWith("es-4") ? 2 : l === "es-es" ? 4 : 3) +
      (v.localService ? 0 : 10);   // primero las voces del propio teléfono
  };
  return es.sort((a, b) => puntos(a) - puntos(b));
}
if ("speechSynthesis" in window) {
  voz.lista = vocesEspanol();
  speechSynthesis.addEventListener("voiceschanged", () => { voz.lista = vocesEspanol(); });
}

function textoParaVoz(textoOriginal) {
  return textoOriginal
    .replace(/```[\s\S]*?```/g, " ")   // datos y fuentes: se leen en pantalla, no en voz
    .replace(/^\**(Datos originales|Fuentes)\b.*$/gm, "")
    .replace(/[*_#`>|~]+/g, " ")
    .replace(/https?:\/\/\S+/g, " (enlace) ")
    .replace(/\p{Extended_Pictographic}/gu, " ")
    .replace(/[ \t]+/g, " ")
    .trim();
}

// Trozos cortos: Chrome en Android corta las frases muy largas a la mitad.
function trozosParaVoz(textoLimpio) {
  const frases = textoLimpio.match(/[^.!?¡¿\n]+[.!?]*|\n+/g) || [textoLimpio];
  const trozos = [];
  let actual = "";
  for (const frase of frases) {
    const f = frase.trim();
    if (!f) continue;
    if ((actual + " " + f).length > 180 && actual) { trozos.push(actual); actual = f; }
    else actual = actual ? actual + " " + f : f;
  }
  if (actual) trozos.push(actual);
  return trozos;
}

function pararVoz() {
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  if (voz.boton) { voz.boton.classList.remove("hablando"); voz.boton.textContent = "🔊 Escuchar"; }
  voz.boton = null;
}

function leerEnVoz(textoOriginal, botonLeer) {
  if (voz.boton === botonLeer) { pararVoz(); return; }
  pararVoz();
  if (!("speechSynthesis" in window)) {
    burbuja("nota", "Este navegador no puede leer en voz alta.");
    return;
  }
  if (!voz.lista.length) voz.lista = vocesEspanol();
  if (!voz.lista.length) {
    burbuja("nota", "Tu teléfono no tiene la voz en español. Instálala en Ajustes → Accesibilidad → " +
      "Salida de texto a voz → (engrane del motor) → Instalar datos de voz → Español. Después vuelve a tocar 🔊.");
    return;
  }
  const trozos = trozosParaVoz(textoParaVoz(textoOriginal));
  if (!trozos.length) return;
  voz.boton = botonLeer;
  botonLeer.classList.add("hablando");
  botonLeer.textContent = "⏹ Parar";
  trozos.forEach((trozo, i) => {
    const frase = new SpeechSynthesisUtterance(trozo);
    frase.voice = voz.lista[0];
    frase.lang = voz.lista[0].lang.replace("_", "-");
    frase.rate = 1;
    if (i === trozos.length - 1) {
      frase.onend = () => { if (voz.boton === botonLeer) pararVoz(); };
    }
    frase.onerror = () => { if (voz.boton === botonLeer) pararVoz(); };
    speechSynthesis.speak(frase);
  });
}

function ponerLeer(div, contenido) {
  if (!("speechSynthesis" in window)) return;
  const b = document.createElement("button");
  b.type = "button";
  b.className = "leer";
  b.textContent = "🔊 Escuchar";
  b.setAttribute("aria-label", "Escuchar esta respuesta en voz alta");
  b.addEventListener("click", () => leerEnVoz(contenido, b));
  div.after(b);
}

function bajar() {
  conversacion.scrollTop = conversacion.scrollHeight;
}

// Si el dueño estaba al final de la conversación, sigue al final cuando la
// zona encoge (aparece la barra Confirmar/Cancelar, se abre el teclado o gira
// el teléfono): si no, la última respuesta quedaba tapada.
let pegadoAbajo = true;
let alturaVista = conversacion.clientHeight;
conversacion.addEventListener("scroll", () => {
  // Si la zona acaba de cambiar de tamaño, decide el ResizeObserver (abajo).
  if (conversacion.clientHeight !== alturaVista) return;
  pegadoAbajo = conversacion.scrollHeight - conversacion.scrollTop - conversacion.clientHeight < 40;
});
if ("ResizeObserver" in window) {
  new ResizeObserver(() => {
    alturaVista = conversacion.clientHeight;
    if (pegadoAbajo) bajar();
  }).observe(conversacion);
}

function mostrarVacio() {
  conversacion.textContent = "";
  const p = document.createElement("p");
  p.className = "vacio";
  p.textContent = "Escribe abajo para hablar con Elton. En el menú tienes la ayuda.";
  conversacion.appendChild(p);
}

function ponerOcupado(valor) {
  ocupado = valor;
  botonEnviar.disabled = valor;
  $("boton-foto").disabled = valor;
  if (!grabandoVoz) $("boton-voz").disabled = valor;   // mientras graba, ⏹ sigue activo
  $("boton-guardar").disabled = valor;
  $("boton-no-guardar").disabled = valor;
  for (const b of $("conversaciones").querySelectorAll("button")) b.disabled = valor;
}

function conConversacion(cuerpo) {
  return conversacionActual ? Object.assign({ conversacion: conversacionActual }, cuerpo) : cuerpo;
}

// La barra de confirmación sirve para recuerdos y para el asistente. La
// pregunta exacta la escribe Elton Control en la conversación; aquí solo cambia
// el texto de los botones. La decisión la toma siempre Control en el servidor.
function ponerPendiente(pendiente, tipo) {
  confirmacion.hidden = !pendiente;
  if (!pendiente) return;
  const asistente = tipo === "asistente";
  $("confirmacion-texto").textContent = asistente ? "¿Lo hago?" : "¿Guardo este recuerdo?";
  $("boton-guardar").textContent = asistente ? "Confirmar" : "Guardar";
  $("boton-no-guardar").textContent = asistente ? "Cancelar" : "No guardar";
}

// ---- Recordatorios vencidos (los avisos al teléfono los manda nucleo/avisos.py) ----
function boton(textoBoton, alPulsar, clase) {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = textoBoton;
  if (clase) b.className = clase;
  b.addEventListener("click", alPulsar);
  return b;
}

function pintarVencidos(vencidos) {
  if (!Array.isArray(vencidos)) return;
  const lista = $("vencidos-lista");
  lista.textContent = "";
  for (const v of vencidos) {
    const li = document.createElement("li");
    const span = document.createElement("span");
    span.textContent = v.texto + " — " + v.cuando;
    li.append(span, boton("Hecho", () => accionAsistente({ accion: "hecho", id: v.id })));
    lista.appendChild(li);
  }
  $("vencidos").hidden = vencidos.length === 0;
}

// ---- Preguntas de respaldo (Elton nunca respalda solo: pregunta) ----
function pintarSugerenciasRespaldo(sugerencias) {
  if (!Array.isArray(sugerencias)) return;
  const lista = $("sugerencias-respaldo-lista");
  lista.textContent = "";
  for (const s of sugerencias) {
    const li = document.createElement("li");
    const span = document.createElement("span");
    span.textContent = s.texto;
    li.append(
      span,
      boton("Respaldar", () => {
        if (ocupado) return;
        $("sugerencias-respaldo").hidden = true;
        enviar("/respaldar " + s.equipo + " " + s.carpeta);   // solo propone: luego dices «sí»
      }),
      boton("Ahora no", async () => {
        try {
          const respuesta = await post("/api/respaldos/posponer", { equipo: s.equipo, carpeta: s.carpeta });
          if (respuesta.ok) pintarSugerenciasRespaldo((await respuesta.json()).respaldos);
        } catch (e) { /* sin conexión: se volverá a mostrar */ }
      }),
    );
    lista.appendChild(li);
  }
  $("sugerencias-respaldo").hidden = sugerencias.length === 0;
}

// Botones del asistente: el servidor lo convierte en el comando de siempre,
// que solo PROPONE; luego hay que pulsar Confirmar.
async function accionAsistente(cuerpo) {
  if (ocupado) return;
  if ($("panel").open) $("panel").close();
  ponerOcupado(true);
  try {
    const respuesta = await post("/api/asistente", conConversacion(cuerpo));
    if (!respuesta.ok) {
      const error = await leerError(respuesta);
      if (error) burbuja("elton error", error);
      return;
    }
    const datos = await respuesta.json();
    burbuja("elton", datos.texto);
    ponerPendiente(datos.pendiente, datos.tipo_pendiente);
  } catch (e) {
    burbuja("elton error", "No hay conexión con Elton.");
  } finally {
    ponerOcupado(false);
  }
}

async function leerError(respuesta) {
  if (respuesta.status === 401) { irAEntrar(); return null; }
  try {
    const datos = await respuesta.json();
    // La conversación se cerró (en otra pestaña, por ejemplo): se vuelve a cargar.
    if (datos.recargar) setTimeout(cargarHistorial, 0);
    return datos.error || "Algo salió mal.";
  } catch (e) {
    return "Algo salió mal (" + respuesta.status + ").";
  }
}

async function post(ruta, cuerpo) {
  return fetch(ruta, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo || {}),
    credentials: "same-origin",
  });
}

// ---- Estado de los motores ----
async function actualizarEstado() {
  if (document.visibilityState !== "visible") return;
  try {
    const respuesta = await fetch("/api/estado", { credentials: "same-origin", cache: "no-store" });
    if (respuesta.status === 401) { irAEntrar(); return; }
    if (!respuesta.ok) return;
    const datos = await respuesta.json();
    pintarEstado(datos);
    if (!ocupado) {
      if (conversacionActual && datos.conversacion && datos.conversacion !== conversacionActual) {
        // Otra pestaña cambió de conversación: se muestra la que está activa.
        cargarHistorial();
      } else {
        ponerPendiente(datos.pendiente, datos.tipo_pendiente);
        pintarConversaciones(datos.conversaciones, datos.conversacion, datos.maximo);
      }
    }
    pintarVencidos(datos.vencidos);
    pintarSugerenciasRespaldo(datos.respaldos);
  } catch (e) {
    ponerPastilla("Sin conexión", "apagado");
  }
}

// ---- Pastilla de arriba y pestaña Equipos ----
let ultimoEstado = null;

function ponerPastilla(texto, clase) {
  $("estado-texto").textContent = texto;
  estado.dataset.estado = clase;
}

function pintarEstado(datos) {
  ultimoEstado = datos;
  const motoresLista = datos.motores || [];
  const enUso = motoresLista.find((m) => m.en_uso);
  if (enUso) ponerPastilla(enUso.texto.split(" · ")[0] + " · lista", "listo");
  else if (motoresLista.length) ponerPastilla("Elton listo", "listo");
  else ponerPastilla("Sin datos de motores", "apagado");
  estado.title = motoresLista.map((m) => m.texto).join("\n");
  // El aviso del S23 ya no ocupa la pantalla del chat: va en Equipos.
  aviso.hidden = true;
  if ($("panel-equipos").open) pintarEquipos();
}

let datosEquipos = null;   // /api/equipos: memoria, disco, batería, temperatura

function dato(etiqueta, valor) {
  const caja = document.createElement("div");
  caja.className = "dato";
  const e = document.createElement("span");
  e.className = "suave";
  e.textContent = etiqueta;
  const v = document.createElement("strong");
  v.textContent = valor;
  caja.append(e, v);
  return caja;
}

function pintarEquipos() {
  const contenido = $("equipos-contenido");
  contenido.textContent = "";
  const datos = ultimoEstado || {};
  const motoresPorNombre = {};
  for (const m of datos.motores || []) motoresPorNombre[m.nombre] = m;
  const lista = datosEquipos || (datos.motores || []).map((m) => ({ equipo: m.nombre }));
  const nombres = { macbook: "MacBook", tableta: "Tableta", s23: "Galaxy S23" };
  for (const eq of lista) {
    const m = motoresPorNombre[eq.equipo];
    const tarjeta = document.createElement("div");
    tarjeta.className = "tarjeta equipo";
    const cabeza = document.createElement("div");
    cabeza.className = "fila";
    const punto = document.createElement("span");
    const conectado = eq.conectado !== false && (!m || m.disponible || eq.equipo === "macbook");
    punto.className = "punto " + (conectado ? "listo" : "apagado");
    const nombre = document.createElement("strong");
    nombre.textContent = eq.nombre || nombres[eq.equipo] || eq.equipo;
    cabeza.append(punto, nombre);
    if (m && m.en_uso) {
      const uso = document.createElement("span");
      uso.className = "etiqueta";
      uso.textContent = "en uso";
      cabeza.appendChild(uso);
    }
    tarjeta.appendChild(cabeza);
    if (m) {
      const motor = document.createElement("span");
      motor.className = "suave";
      motor.textContent = "Motor: " + (m.texto.split(" · ").slice(1).filter((t) => t !== "en uso").join(" · ") || "disponible");
      tarjeta.appendChild(motor);
    }
    if (eq.conectado === false) {
      const nota = document.createElement("span");
      nota.className = "suave";
      nota.textContent = "Sin conexión (apagado o fuera de alcance).";
      tarjeta.appendChild(nota);
    } else if (datosEquipos) {
      const rejilla = document.createElement("div");
      rejilla.className = "rejilla-datos";
      if (eq.bateria !== undefined) rejilla.appendChild(dato("Batería", eq.bateria + " %" + (eq.cargando ? " ⚡" : "")));
      if (eq.temperatura !== undefined) rejilla.appendChild(dato("Temp.", Math.round(eq.temperatura) + " °C"));
      if (eq.ram_total_gb !== undefined) rejilla.appendChild(dato("Memoria", eq.ram_usada_gb + " / " + eq.ram_total_gb + " GB"));
      if (eq.disco_libre_gb !== undefined) rejilla.appendChild(dato("Libre", Math.round(eq.disco_libre_gb) + " GB"));
      tarjeta.appendChild(rejilla);
      if (eq.falta) {
        const falta = document.createElement("span");
        falta.className = "suave";
        falta.textContent = "Falta instalar " + eq.falta + ".";
        tarjeta.appendChild(falta);
      }
    }
    contenido.appendChild(tarjeta);
  }
  if (!contenido.childElementCount) contenido.textContent = "Sin datos todavía.";
  const avisoEquipos = $("equipos-aviso");
  avisoEquipos.textContent = datos.aviso || "";
  avisoEquipos.hidden = !datos.aviso;
}

async function cargarEquipos() {
  const nota = $("equipos-cargando");
  nota.hidden = false;
  try {
    const respuesta = await fetch("/api/equipos", { credentials: "same-origin", cache: "no-store" });
    if (respuesta.status === 401) { irAEntrar(); return; }
    if (respuesta.ok) datosEquipos = (await respuesta.json()).equipos;
  } catch (e) { /* sin conexión: se queda lo anterior */ }
  nota.hidden = true;
  if ($("panel-equipos").open) pintarEquipos();
}

function abrirEquipos() {
  cerrarMenu();
  pintarEquipos();
  $("panel-equipos").showModal();
  actualizarEstado();
  cargarEquipos();
}
$("tab-equipos").addEventListener("click", abrirEquipos);
estado.addEventListener("click", abrirEquipos);
$("tab-chat").addEventListener("click", () => { cerrarMenu(); bajar(); $("texto").focus(); });
$("boton-conversaciones").addEventListener("click", () => $("menu-conversaciones").click());
$("boton-nueva").addEventListener("click", () => $("menu-nueva").click());

function empezarSondeo() {
  clearInterval(temporizadorEstado);
  actualizarEstado();
  temporizadorEstado = setInterval(actualizarEstado, 10000);
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") empezarSondeo();
  else clearInterval(temporizadorEstado);
});

// ---- Conversación ----
async function cargarHistorial() {
  try {
    const respuesta = await fetch("/api/historial", { credentials: "same-origin", cache: "no-store" });
    if (respuesta.status === 401) { irAEntrar(); return; }
    const datos = await respuesta.json();
    conversacion.textContent = "";
    pegadoAbajo = true;
    if (!datos.mensajes.length) mostrarVacio();
    for (const m of datos.mensajes) burbuja(m.rol === "tu" ? "tu" : "elton", m.texto);
    ponerPendiente(datos.pendiente, datos.tipo_pendiente);
    pintarVencidos(datos.vencidos);
    pintarConversaciones(datos.conversaciones, datos.conversacion, datos.maximo);
  } catch (e) {
    mostrarVacio();
  }
}

async function enviar(mensaje) {
  if (ocupado || !mensaje.trim()) return;
  ponerOcupado(true);
  ponerPendiente(false);
  burbuja("tu", mensaje);
  const respuestaElton = burbuja("elton escribiendo", "");
  let recibido = "";
  try {
    const respuesta = await post("/api/mensaje", conConversacion({ texto: mensaje }));
    if (!respuesta.ok) {
      const error = await leerError(respuesta);
      respuestaElton.classList.add("error");
      respuestaElton.textContent = error || "";
      return;
    }
    const lector = respuesta.body.getReader();
    const decodificador = new TextDecoder();
    let resto = "";
    for (;;) {
      const { value, done } = await lector.read();
      if (done) break;
      resto += decodificador.decode(value, { stream: true });
      let corte;
      while ((corte = resto.indexOf("\n")) >= 0) {
        const linea = resto.slice(0, corte);
        resto = resto.slice(corte + 1);
        if (!linea.trim()) continue;
        const dato = JSON.parse(linea);
        if (dato.tipo === "fragmento") {
          recibido += dato.texto;
          respuestaElton.textContent = recibido;
          bajar();
        } else if (dato.tipo === "respuesta") {
          // Texto final ya limpio: sustituye a lo mostrado en vivo.
          recibido = dato.texto;
          formatear(respuestaElton, recibido);
          bajar();
        } else if (dato.tipo === "reinicio") {
          // El modelo escribió «</think>»: lo mostrado era borrador.
          recibido = "";
          respuestaElton.textContent = "";
        } else if (dato.tipo === "error") {
          const error = burbuja("elton error", dato.texto);
          if (!recibido) respuestaElton.remove();
          error.scrollIntoView();
        } else if (dato.tipo === "fin") {
          ponerPendiente(dato.pendiente, dato.tipo_pendiente);
          pintarVencidos(dato.vencidos);
        }
      }
    }
    if (!recibido && respuestaElton.isConnected) respuestaElton.remove();
    else if (recibido && !respuestaElton.classList.contains("error")) {
      formatear(respuestaElton, recibido);
      ponerLeer(respuestaElton, recibido);
    }
  } catch (e) {
    respuestaElton.classList.add("error");
    respuestaElton.textContent = (recibido ? recibido + "\n\n" : "") +
      "Se cortó la conexión con Elton. Vuelve a intentarlo.";
  } finally {
    respuestaElton.classList.remove("escribiendo");
    ponerOcupado(false);
    actualizarEstado();
  }
}

formulario.addEventListener("submit", (evento) => {
  evento.preventDefault();
  const mensaje = texto.value;
  if (!mensaje.trim() || ocupado) return;
  texto.value = "";
  ajustarAltura();
  enviar(mensaje);
});

texto.addEventListener("keydown", (evento) => {
  if (evento.key === "Enter" && !evento.shiftKey && !evento.isComposing) {
    evento.preventDefault();
    formulario.requestSubmit();
  }
});

function ajustarAltura() {
  texto.style.height = "auto";
  texto.style.height = texto.scrollHeight + "px";
}
texto.addEventListener("input", ajustarAltura);

// ---- Confirmación de recuerdos ----
async function confirmar(guardar) {
  if (ocupado) return;
  ponerOcupado(true);
  try {
    const respuesta = await post("/api/confirmar", conConversacion({ guardar: guardar }));
    if (!respuesta.ok) {
      const error = await leerError(respuesta);
      if (error) burbuja("elton error", error);
      ponerPendiente(false);
      return;
    }
    const datos = await respuesta.json();
    burbuja("elton", datos.texto);
    ponerPendiente(datos.pendiente, datos.tipo_pendiente);
  } catch (e) {
    burbuja("elton error", "No hay conexión con Elton.");
  } finally {
    ponerOcupado(false);
    actualizarEstado();
  }
}
$("boton-guardar").addEventListener("click", () => confirmar(true));
$("boton-no-guardar").addEventListener("click", () => confirmar(false));

// ---- Menú ----
function cerrarMenu() {
  menu.hidden = true;
  botonMenu.setAttribute("aria-expanded", "false");
}
botonMenu.addEventListener("click", () => {
  menu.hidden = !menu.hidden;
  botonMenu.setAttribute("aria-expanded", String(!menu.hidden));
});

// ---- Conversaciones (hasta 3; cada una con su historial y su confirmación) ----
function horaLegible(segundos) {
  const fecha = new Date(segundos * 1000);
  const hora = fecha.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" });
  if (fecha.toDateString() === new Date().toDateString()) return "hoy " + hora;
  return fecha.toLocaleDateString("es", { day: "numeric", month: "short" }) + " " + hora;
}

function pintarConversaciones(lista, activa, maximo) {
  if (!Array.isArray(lista)) return;
  listaConversaciones = lista;
  if (activa) conversacionActual = activa;
  if (maximo) maximoConversaciones = maximo;
  const fila = $("conversaciones");
  fila.textContent = "";
  for (const c of lista) {
    const b = boton(c.titulo, () => activarConversacion(c.id), c.activa ? "activa" : "");
    if (c.activa) b.setAttribute("aria-current", "true");
    if (c.pendiente) b.classList.add("con-pendiente");
    b.title = c.titulo + " · " + horaLegible(c.actividad) + (c.pendiente ? " · espera tu confirmación" : "");
    b.disabled = ocupado;
    fila.appendChild(b);
  }
  const mas = boton("+", nuevaConversacion, "mas");
  mas.setAttribute("aria-label", "Conversación nueva");
  mas.disabled = ocupado;
  fila.appendChild(mas);
}

async function activarConversacion(id) {
  if (ocupado) return;
  if (id === conversacionActual) { if ($("panel-conversaciones").open) $("panel-conversaciones").close(); return; }
  const respuesta = await post("/api/conversaciones/activar", { id: id });
  if (!respuesta.ok) {
    const error = await leerError(respuesta);
    if (error) burbuja("elton error", error);
    return;
  }
  if ($("panel-conversaciones").open) $("panel-conversaciones").close();
  await cargarHistorial();
  actualizarEstado();
}

// Si ya hay 3 abiertas: el panel pide elegir cuál cerrar (o la más antigua);
// después se hace lo que se quería (empezar otra o continuar una anterior).
// Nunca se cierra una sola.
function pedirCerrarUna(datos, oferta) {
  if ($("panel-anteriores").open) $("panel-anteriores").close();
  pintarConversaciones(datos.conversaciones, datos.conversacion, datos.maximo);
  abrirConversaciones(datos.error, oferta);
}

async function nuevaConversacion() {
  cerrarMenu();
  if (ocupado) return;
  const respuesta = await post("/api/conversaciones");
  if (respuesta.status === 409) {
    const datos = await respuesta.json().catch(() => ({}));
    if (datos.lleno) {
      pedirCerrarUna(datos, { texto: "y empezar otra", accion: nuevaConversacion });
    } else if (datos.tope) {
      if ($("panel-conversaciones").open) $("panel-conversaciones").close();
      abrirAnteriores(datos.error);
    } else {
      burbuja("elton error", datos.error || "Algo salió mal.");
    }
    return;
  }
  if (!respuesta.ok) {
    const error = await leerError(respuesta);
    if (error) burbuja("elton error", error);
    return;
  }
  const datos = await respuesta.json();
  if ($("panel-conversaciones").open) $("panel-conversaciones").close();
  pintarConversaciones(datos.conversaciones, datos.conversacion, datos.maximo);
  mostrarVacio();
  ponerPendiente(false);
  burbuja("nota", "Conversación nueva. Las otras siguen arriba; las cerradas, en Menú → Conversaciones anteriores.");
  actualizarEstado();
}

async function cerrarConversacion(id, despues) {
  if (ocupado) return;
  const respuesta = await post("/api/conversaciones/cerrar", { id: id });
  if (!respuesta.ok) {
    const error = await leerError(respuesta);
    if (error) $("conversaciones-aviso").textContent = error;
    $("conversaciones-aviso").hidden = !error;
    return;
  }
  const datos = await respuesta.json();
  const cambio = datos.conversacion !== conversacionActual;
  pintarConversaciones(datos.conversaciones, datos.conversacion, datos.maximo);
  if (cambio) await cargarHistorial();
  if (despues) { await despues(); return; }
  abrirConversaciones("Conversación cerrada: está en Menú → Conversaciones anteriores.", null);
}

// Fila del panel: primero «Abrir / Cerrar»; «Cerrar» pregunta antes (sin diálogos del navegador).
function filaConversacion(c, oferta) {
  const li = document.createElement("li");
  if (c.activa) li.className = "activa";
  const span = document.createElement("span");
  span.textContent = c.titulo + " — " + horaLegible(c.actividad) +
    (c.activa ? " (en pantalla)" : "") + (c.pendiente ? " · espera tu confirmación" : "");
  li.appendChild(span);
  if (!c.activa && !oferta) li.appendChild(boton("Abrir", () => activarConversacion(c.id)));
  li.appendChild(boton("Cerrar", () => preguntarCierre(li, c, oferta), "peligro"));
  return li;
}

function preguntarCierre(li, c, oferta) {
  li.textContent = "";
  li.className = "pregunta";
  const span = document.createElement("span");
  span.textContent = "¿Cerrar «" + c.titulo + "»" + (oferta ? " " + oferta.texto : "") +
    "? Queda guardada en Conversaciones anteriores" +
    (c.pendiente ? "; lo que esperaba confirmación se descarta" : "") + ".";
  li.append(span,
    boton("Sí, cerrar", () => cerrarConversacion(c.id, oferta ? oferta.accion : null), "peligro"),
    boton("No", () => abrirConversaciones("", oferta)));
}

function abrirConversaciones(textoAviso, oferta) {
  cerrarMenu();
  const avisoPanel = $("conversaciones-aviso");
  avisoPanel.textContent = textoAviso || "";
  avisoPanel.hidden = !textoAviso;
  const lista = $("conversaciones-lista");
  lista.textContent = "";
  for (const c of listaConversaciones) lista.appendChild(filaConversacion(c, oferta));
  const extra = $("conversaciones-extra");
  extra.textContent = "";
  extra.className = "extra";
  if (oferta && listaConversaciones.length) {
    // La que lleva más tiempo sin usarse.
    const antigua = listaConversaciones.reduce((a, b) => (b.actividad < a.actividad ? b : a));
    const ul = document.createElement("ul");
    const li = document.createElement("li");
    li.appendChild(boton("Cerrar la más antigua («" + antigua.titulo + "») " + oferta.texto,
      () => preguntarCierre(li, antigua, oferta)));
    ul.appendChild(li);
    extra.appendChild(ul);
  } else if (listaConversaciones.length < maximoConversaciones) {
    extra.appendChild(boton("Conversación nueva", nuevaConversacion, "principal"));
  }
  if (!$("panel-conversaciones").open) $("panel-conversaciones").showModal();
}

$("menu-nueva").addEventListener("click", nuevaConversacion);
$("menu-conversaciones").addEventListener("click", async () => {
  cerrarMenu();
  try {
    const respuesta = await fetch("/api/conversaciones", { credentials: "same-origin", cache: "no-store" });
    if (respuesta.status === 401) { irAEntrar(); return; }
    if (respuesta.ok) {
      const datos = await respuesta.json();
      pintarConversaciones(datos.conversaciones, datos.conversacion, datos.maximo);
    }
  } catch (e) { /* se muestra lo último conocido */ }
  abrirConversaciones("", null);
});

// ---- Conversaciones anteriores (cerradas y guardadas) ----
function fechaLegible(segundos) {
  return new Date(segundos * 1000).toLocaleDateString("es", { day: "numeric", month: "short", year: "numeric" }) +
    " " + new Date(segundos * 1000).toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" });
}

function avisoAnteriores(textoAviso) {
  const p = $("anteriores-aviso");
  p.textContent = textoAviso || "";
  p.hidden = !textoAviso;
}

async function abrirAnteriores(textoAviso) {
  cerrarMenu();
  avisoAnteriores(textoAviso);
  const contenido = $("anteriores-contenido");
  contenido.textContent = "";
  contenido.appendChild(parrafo("Cargando…"));
  $("titulo-anteriores").textContent = "Conversaciones anteriores";
  if (!$("panel-anteriores").open) $("panel-anteriores").showModal();
  try {
    const respuesta = await fetch("/api/conversaciones/anteriores", { credentials: "same-origin", cache: "no-store" });
    if (!respuesta.ok) {
      const error = await leerError(respuesta);
      contenido.textContent = "";
      if (error) contenido.appendChild(parrafo(error));
      return;
    }
    pintarAnteriores((await respuesta.json()).anteriores || []);
  } catch (e) {
    contenido.textContent = "";
    contenido.appendChild(parrafo("No hay conexión con Elton."));
  }
}

function pintarAnteriores(anteriores) {
  const contenido = $("anteriores-contenido");
  contenido.textContent = "";
  if (!anteriores.length) {
    contenido.appendChild(parrafo("Todavía no hay conversaciones cerradas. Cuando cierres una, aparece aquí."));
    return;
  }
  const ul = document.createElement("ul");
  for (const c of anteriores) {
    const li = filaPanel(c.titulo + " — " + fechaLegible(c.actividad) + " (" + c.mensajes + " mensajes)", []);
    li.append(boton("Leer", () => leerAnterior(c)),
      boton("Borrar", () => preguntarBorrado(li, c), "peligro"));
    ul.appendChild(li);
  }
  contenido.appendChild(ul);
}

function preguntarBorrado(li, c) {
  li.textContent = "";
  li.className = "pregunta";
  const span = document.createElement("span");
  span.textContent = "¿Borrar para siempre «" + c.titulo + "»? No se puede deshacer.";
  li.append(span, boton("Sí, borrar", () => borrarAnterior(c), "peligro"), boton("No", () => abrirAnteriores("")));
}

async function borrarAnterior(c) {
  const respuesta = await post("/api/conversaciones/borrar", { id: c.id, confirmo: true });
  if (!respuesta.ok) { avisoAnteriores(await leerError(respuesta)); return; }
  avisoAnteriores("Conversación «" + c.titulo + "» borrada.");
  pintarAnteriores((await respuesta.json()).anteriores || []);
}

async function leerAnterior(c) {
  avisoAnteriores("");
  const contenido = $("anteriores-contenido");
  contenido.textContent = "";
  contenido.appendChild(parrafo("Cargando…"));
  const respuesta = await fetch("/api/conversaciones/ver?id=" + encodeURIComponent(c.id),
    { credentials: "same-origin", cache: "no-store" });
  if (!respuesta.ok) { avisoAnteriores(await leerError(respuesta)); contenido.textContent = ""; return; }
  const datos = await respuesta.json();
  $("titulo-anteriores").textContent = datos.titulo;
  contenido.textContent = "";
  const acciones = document.createElement("div");
  acciones.className = "acciones";
  acciones.append(boton("Continuar esta conversación", () => continuarAnterior(c), "principal"),
    boton("Volver a la lista", () => abrirAnteriores("")));
  contenido.appendChild(acciones);
  const lectura = document.createElement("div");
  lectura.className = "lectura";
  for (const m of datos.mensajes) {
    const div = document.createElement("div");
    div.className = "burbuja " + (m.rol === "tu" ? "tu" : "elton");
    if (m.rol === "tu") div.textContent = m.texto;
    else formatear(div, m.texto);
    lectura.appendChild(div);
  }
  contenido.appendChild(lectura);
}

async function continuarAnterior(c) {
  if (ocupado) return;
  const respuesta = await post("/api/conversaciones/reabrir", { id: c.id });
  if (respuesta.status === 409) {
    const datos = await respuesta.json().catch(() => ({}));
    if (datos.lleno) {
      pedirCerrarUna(datos, { texto: "y continuar «" + c.titulo + "»", accion: () => continuarAnterior(c) });
    } else {
      avisoAnteriores(datos.error || "Algo salió mal.");
    }
    return;
  }
  if (!respuesta.ok) { avisoAnteriores(await leerError(respuesta)); return; }
  if ($("panel-anteriores").open) $("panel-anteriores").close();
  if ($("panel-conversaciones").open) $("panel-conversaciones").close();
  await cargarHistorial();
  actualizarEstado();
}
$("menu-anteriores").addEventListener("click", () => abrirAnteriores(""));

async function cambiarModo(modo) {
  cerrarMenu();
  if (ocupado) return;
  const respuesta = await post("/api/modo", conConversacion({ modo: modo }));
  if (!respuesta.ok) {
    const error = await leerError(respuesta);
    if (error) burbuja("elton error", error);
    return;
  }
  const datos = await respuesta.json();
  burbuja("nota", datos.texto);
  ponerPendiente(datos.pendiente, datos.tipo_pendiente);
}
$("menu-rapido").addEventListener("click", () => cambiarModo("rapido"));
$("menu-profundo").addEventListener("click", () => cambiarModo("profundo"));
$("menu-auto").addEventListener("click", () => cambiarModo("auto"));

// ---- Carpeta cifrada de respaldos (docs/RESPALDOS.md) ----
// La contraseña va directa al servidor y se borra del campo; nunca pasa por el chat.
async function estadoRespaldos() {
  const estado = $("respaldos-estado");
  const formulario = $("form-respaldos");
  try {
    const respuesta = await fetch("/api/respaldos/estado", { credentials: "same-origin", cache: "no-store" });
    if (!respuesta.ok) {
      estado.textContent = (await leerError(respuesta)) || "No pude comprobarla.";
      return;
    }
    const datos = await respuesta.json();
    estado.textContent = datos.abierta
      ? "✅ Abierta. Ya puedes respaldar (por ejemplo: /respaldar s23 fotos). Se cierra sola tras 30 min sin uso."
      : "🔒 Cerrada (se cierra sola tras 30 min sin uso y al reiniciar la MacBook). Escribe la contraseña de los respaldos para abrirla.";
    formulario.hidden = !!datos.abierta;
  } catch (e) {
    estado.textContent = "Sin conexión con Elton.";
  }
}

async function abrirArchivos() {
  cerrarMenu();
  const texto = $("archivos-respaldos");
  texto.textContent = "Comprobando…";
  $("panel-archivos").showModal();
  try {
    const respuesta = await fetch("/api/respaldos/estado", { credentials: "same-origin", cache: "no-store" });
    const datos = respuesta.ok ? await respuesta.json() : null;
    texto.textContent = !datos ? "No pude comprobarla." : datos.abierta ? "Abierta: lista para respaldar (se cierra sola tras 30 min sin uso)." : "Cerrada: hace falta la contraseña.";
  } catch (e) {
    texto.textContent = "Sin conexión con Elton.";
  }
}
$("tab-archivos").addEventListener("click", abrirArchivos);
$("archivos-abrir").addEventListener("click", () => { $("panel-archivos").close(); $("menu-respaldos").click(); });

$("menu-respaldos").addEventListener("click", () => {
  cerrarMenu();
  $("clave-respaldos").value = "";
  $("respaldos").showModal();
  estadoRespaldos();
});

$("form-respaldos").addEventListener("submit", async (evento) => {
  evento.preventDefault();
  const campo = $("clave-respaldos");
  const boton = $("boton-abrir-respaldos");
  const clave = campo.value;
  campo.value = "";
  boton.disabled = true;
  $("respaldos-estado").textContent = "Abriendo…";
  try {
    const respuesta = await post("/api/respaldos/abrir", { clave });
    if (!respuesta.ok) {
      $("respaldos-estado").textContent = (await leerError(respuesta)) || "No se pudo abrir.";
      return;
    }
    await estadoRespaldos();
  } catch (e) {
    $("respaldos-estado").textContent = "Sin conexión con Elton.";
  } finally {
    boton.disabled = false;
  }
});

$("menu-ayuda").addEventListener("click", () => {
  cerrarMenu();
  $("ayuda").showModal();
});

// ---- Comandos de terminal (docs/COMANDOS.md) ----
// El servidor manda la guía ya troceada; aquí todo se pinta con textContent.
function parrafo(contenido) {
  const p = document.createElement("p");
  p.textContent = contenido;
  return p;
}

async function copiar(comando, boton, pre) {
  let copiado = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(comando);
      copiado = true;
    }
  } catch (e) { /* sin permiso: se selecciona para copiar a mano */ }
  if (!copiado) {
    const rango = document.createRange();
    rango.selectNodeContents(pre);
    const seleccion = window.getSelection();
    seleccion.removeAllRanges();
    seleccion.addRange(rango);
    try { copiado = document.execCommand("copy"); } catch (e) { copiado = false; }
  }
  boton.textContent = copiado ? "Copiado" : "Selecciona y copia";
  setTimeout(() => { boton.textContent = "Copiar"; }, 2000);
}

function bloqueComando(comando) {
  const fila = document.createElement("div");
  fila.className = "comando";
  const pre = document.createElement("pre");
  pre.textContent = comando;
  const boton = document.createElement("button");
  boton.type = "button";
  boton.textContent = "Copiar";
  boton.setAttribute("aria-label", "Copiar el comando");
  boton.addEventListener("click", () => copiar(comando, boton, pre));
  fila.append(pre, boton);
  return fila;
}

function pintarComandos(datos) {
  const contenido = $("comandos-contenido");
  contenido.textContent = "";
  for (const linea of datos.introduccion || []) contenido.appendChild(parrafo(linea));
  for (const seccion of datos.secciones || []) {
    const titulo = document.createElement("h3");
    titulo.textContent = seccion.titulo;
    contenido.appendChild(titulo);
    for (const bloque of seccion.bloques || []) {
      contenido.appendChild(bloque.tipo === "codigo" ? bloqueComando(bloque.texto) : parrafo(bloque.texto));
    }
  }
}

$("menu-comandos").addEventListener("click", async () => {
  cerrarMenu();
  const contenido = $("comandos-contenido");
  contenido.textContent = "";
  contenido.appendChild(parrafo("Cargando…"));
  $("comandos").showModal();
  try {
    const respuesta = await fetch("/api/comandos", { credentials: "same-origin", cache: "no-store" });
    if (!respuesta.ok) {
      const error = await leerError(respuesta);
      contenido.textContent = "";
      if (error) contenido.appendChild(parrafo(error));
      return;
    }
    pintarComandos(await respuesta.json());
  } catch (e) {
    contenido.textContent = "";
    contenido.appendChild(parrafo("No hay conexión con Elton."));
  }
});

// ---- Paneles del asistente (todo con textContent) ----
const TITULOS_PANEL = { recordatorios: "Recordatorios", notas: "Notas", listas: "Listas" };
const VACIO_PANEL = {
  recordatorios: "No tienes recordatorios pendientes. Escribe, por ejemplo: /recordatorio mañana 9:00 llamar al dentista.",
  notas: "No tienes notas. Escribe, por ejemplo: /nota la talla de zapato de Ana es 24.",
  listas: "No tienes listas. Escribe, por ejemplo: /lista compras + leche, huevos.",
};

function filaPanel(textoFila, botones, clase) {
  const li = document.createElement("li");
  if (clase) li.className = clase;
  const span = document.createElement("span");
  span.textContent = textoFila;
  li.appendChild(span);
  for (const b of botones) li.appendChild(b);
  return li;
}

function pintarPanel(tipo, elementos) {
  const contenido = $("panel-contenido");
  contenido.textContent = "";
  if (!elementos.length) { contenido.appendChild(parrafo(VACIO_PANEL[tipo])); return; }
  const aviso = parrafo("Los botones solo proponen el cambio: después pulsa Confirmar.");
  aviso.className = "suave";
  contenido.appendChild(aviso);
  if (tipo === "listas") {
    for (const l of elementos) {
      const titulo = document.createElement("h3");
      const nombre = document.createElement("span");
      nombre.textContent = l.nombre;
      titulo.append(nombre, boton("Borrar lista", () => accionAsistente({ accion: "borrar_lista", lista: l.nombre }), "peligro"));
      contenido.appendChild(titulo);
      const ul = document.createElement("ul");
      if (!l.elementos.length) ul.appendChild(filaPanel("(vacía)", []));
      for (const e of l.elementos) {
        ul.appendChild(filaPanel(e.id + ". " + e.texto,
          [boton("Quitar", () => accionAsistente({ accion: "tachar", lista: l.nombre, id: e.id }))]));
      }
      contenido.appendChild(ul);
    }
    return;
  }
  const ul = document.createElement("ul");
  for (const e of elementos) {
    if (tipo === "recordatorios") {
      ul.appendChild(filaPanel(e.id + ". " + e.texto + " — " + e.cuando + (e.vencido ? " (¡ya es hora!)" : ""), [
        boton("Hecho", () => accionAsistente({ accion: "hecho", id: e.id })),
        boton("Borrar", () => accionAsistente({ accion: "borrar_recordatorio", id: e.id }), "peligro"),
      ], e.vencido ? "vencido" : ""));
    } else {
      ul.appendChild(filaPanel(e.id + ". " + e.texto,
        [boton("Borrar", () => accionAsistente({ accion: "borrar_nota", id: e.id }), "peligro")]));
    }
  }
  contenido.appendChild(ul);
}

async function abrirPanel(tipo) {
  cerrarMenu();
  $("titulo-panel").textContent = TITULOS_PANEL[tipo];
  const contenido = $("panel-contenido");
  contenido.textContent = "";
  contenido.appendChild(parrafo("Cargando…"));
  $("panel").showModal();
  try {
    const respuesta = await fetch("/api/" + tipo, { credentials: "same-origin", cache: "no-store" });
    if (!respuesta.ok) {
      const error = await leerError(respuesta);
      contenido.textContent = "";
      if (error) contenido.appendChild(parrafo(error));
      return;
    }
    const datos = await respuesta.json();
    pintarPanel(tipo, datos.elementos || []);
  } catch (e) {
    contenido.textContent = "";
    contenido.appendChild(parrafo("No hay conexión con Elton."));
  }
}
$("menu-recordatorios").addEventListener("click", () => abrirPanel("recordatorios"));
$("menu-notas").addEventListener("click", () => abrirPanel("notas"));
$("menu-listas").addEventListener("click", () => abrirPanel("listas"));

// Dos toques: el primero pide confirmación en el propio botón (5 s), el segundo cierra.
let confirmarOtras = null;
$("menu-otras").addEventListener("click", async () => {
  const boton = $("menu-otras");
  if (!confirmarOtras) {
    boton.textContent = "¿Seguro? Toca otra vez para cerrar las demás";
    confirmarOtras = setTimeout(() => { confirmarOtras = null; boton.textContent = "Cerrar sesión en los demás equipos"; }, 5000);
    return;
  }
  clearTimeout(confirmarOtras);
  confirmarOtras = null;
  boton.textContent = "Cerrar sesión en los demás equipos";
  cerrarMenu();
  try {
    const respuesta = await post("/api/sesiones/cerrar-otras");
    if (!respuesta.ok) { burbuja("elton error", (await leerError(respuesta)) || "No pude cerrarlas."); return; }
    const datos = await respuesta.json();
    burbuja("nota", datos.cerradas === 0 ? "No había otras sesiones abiertas."
      : datos.cerradas === 1 ? "Listo: cerré 1 sesión en otro equipo."
      : `Listo: cerré ${datos.cerradas} sesiones en otros equipos.`);
  } catch (e) {
    burbuja("elton error", "No hay conexión con Elton.");
  }
});

$("menu-salir").addEventListener("click", async () => {
  cerrarMenu();
  try { await post("/api/salir"); } catch (e) { /* se sale igual */ }
  irAEntrar();
});

cargarHistorial();
empezarSondeo();
texto.focus();

// ---- 📷 Foto (V2/V4): la achica el teléfono y la mira la tableta ----
// Nunca se guarda: va una vez al servidor de Elton (en la MacBook) y de ahí
// a la tableta o a la MacBook. Lo que se lee de la foto es un dato, no una orden.
const LADO_DESCRIBIR = 512;   // medido: 5-10 veces más rápido y se entiende igual
const LADO_LEER = 1024;       // para letra pequeña (tickets): más lento
let fotoElegida = null;       // ImageBitmap de la foto elegida

function lienzo(imagen, ladoMaximo) {
  const escala = Math.min(1, ladoMaximo / Math.max(imagen.width, imagen.height));
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(imagen.width * escala));
  c.height = Math.max(1, Math.round(imagen.height * escala));
  c.getContext("2d").drawImage(imagen, 0, 0, c.width, c.height);
  return c;
}

function jpegBase64(c) {
  return new Promise((resolver, rechazar) => {
    c.toBlob((blob) => {
      if (!blob) { rechazar(new Error("sin imagen")); return; }
      const lector = new FileReader();
      lector.onload = () => resolver(String(lector.result).split(",", 2)[1] || "");
      lector.onerror = () => rechazar(lector.error);
      lector.readAsDataURL(blob);
    }, "image/jpeg", 0.85);
  });
}

function cerrarBarraFoto() {
  $("barra-foto").hidden = true;
  $("foto-vista").textContent = "";
  if (fotoElegida && fotoElegida.close) fotoElegida.close();
  fotoElegida = null;
  $("archivo-foto").value = "";
}

$("boton-foto").addEventListener("click", () => {
  if (ocupado) return;
  $("archivo-foto").click();
});

$("archivo-foto").addEventListener("change", async () => {
  const archivo = $("archivo-foto").files[0];
  if (!archivo) return;
  if (!archivo.type.startsWith("image/") || archivo.size > 30 * 1024 * 1024) {
    burbuja("elton error", "Eso no parece una foto, o es demasiado grande.");
    cerrarBarraFoto();
    return;
  }
  try {
    fotoElegida = await createImageBitmap(archivo, { imageOrientation: "from-image" });
  } catch (e) {
    burbuja("elton error", "No pude abrir esa foto. Prueba con otra (JPEG o PNG).");
    cerrarBarraFoto();
    return;
  }
  $("foto-vista").textContent = "";
  $("foto-vista").appendChild(lienzo(fotoElegida, 320));
  $("foto-texto").textContent = texto.value.trim()
    ? "Elton mirará la foto y contestará lo que escribiste."
    : "¿Qué hago con la foto? (Puedes escribir una pregunta antes de elegir.)";
  $("barra-foto").hidden = false;
});

async function mandarFoto(modo) {
  if (ocupado || !fotoElegida) return;
  const pregunta = texto.value.trim().slice(0, 500);
  const grande = lienzo(fotoElegida, modo === "leer" ? LADO_LEER : LADO_DESCRIBIR);
  const miniatura = lienzo(fotoElegida, 320);
  cerrarBarraFoto();
  texto.value = "";
  ajustarAltura();
  ponerOcupado(true);
  ponerPendiente(false);
  const mia = burbuja("tu", "");
  mia.appendChild(miniatura);
  mia.appendChild(document.createTextNode(
    "📷 Foto" + (modo === "leer" ? " (leer el texto)" : "") + (pregunta ? ": " + pregunta : "")));
  const espera = burbuja("elton escribiendo",
    "Mirando la foto en la tableta… suele tardar de 10 a 30 segundos" +
    (modo === "leer" ? " (leer texto tarda más)." : "."));
  try {
    const imagen = await jpegBase64(grande);
    const respuesta = await post("/api/foto", conConversacion({ imagen, modo, pregunta }));
    if (!respuesta.ok) {
      espera.classList.add("error");
      espera.textContent = (await leerError(respuesta)) || "No pude mirar la foto.";
      return;
    }
    const datos = await respuesta.json();
    espera.textContent = datos.texto;
    ponerLeer(espera, datos.texto);
    bajar();
  } catch (e) {
    espera.classList.add("error");
    espera.textContent = "Se cortó la conexión con Elton. Vuelve a intentarlo.";
  } finally {
    espera.classList.remove("escribiendo");
    ponerOcupado(false);
    actualizarEstado();
  }
}

$("foto-describir").addEventListener("click", () => mandarFoto("describir"));
$("foto-leer").addEventListener("click", () => mandarFoto("leer"));
$("foto-cancelar").addEventListener("click", cerrarBarraFoto);

// ---- 🎤 Dictado (V3): graba el teléfono, transcribe la tableta ----
// El navegador graba (webm/opus) y lo decodifica él mismo a WAV 16 kHz mono:
// así ni la MacBook ni la tableta necesitan ffmpeg. El texto queda en la caja
// para que el dueño lo revise; nunca se envía solo.
const SEGUNDOS_MAXIMOS = 60;
const grabacion = { activa: false, grabador: null, trozos: [], flujo: null, inicio: 0, reloj: null };
const textoOriginal = texto.placeholder;

function ponerEstadoVoz(mensaje) {
  texto.placeholder = mensaje || textoOriginal;
}

function wavDesde(muestras, frecuencia) {
  const datos = new DataView(new ArrayBuffer(44 + muestras.length * 2));
  const escribir = (pos, cadena) => { for (let i = 0; i < cadena.length; i++) datos.setUint8(pos + i, cadena.charCodeAt(i)); };
  escribir(0, "RIFF"); datos.setUint32(4, 36 + muestras.length * 2, true); escribir(8, "WAVE");
  escribir(12, "fmt "); datos.setUint32(16, 16, true); datos.setUint16(20, 1, true); datos.setUint16(22, 1, true);
  datos.setUint32(24, frecuencia, true); datos.setUint32(28, frecuencia * 2, true);
  datos.setUint16(32, 2, true); datos.setUint16(34, 16, true);
  escribir(36, "data"); datos.setUint32(40, muestras.length * 2, true);
  for (let i = 0; i < muestras.length; i++) {
    const m = Math.max(-1, Math.min(1, muestras[i]));
    datos.setInt16(44 + i * 2, m < 0 ? m * 0x8000 : m * 0x7fff, true);
  }
  return new Uint8Array(datos.buffer);
}

async function wav16k(blob) {
  const contexto = new AudioContext();
  try {
    const audio = await contexto.decodeAudioData(await blob.arrayBuffer());
    const duracion = Math.min(audio.duration, SEGUNDOS_MAXIMOS);
    const fuera = new OfflineAudioContext(1, Math.max(1, Math.ceil(duracion * 16000)), 16000);
    const fuente = fuera.createBufferSource();
    fuente.buffer = audio;
    fuente.connect(fuera.destination);
    fuente.start();
    const mezclado = await fuera.startRendering();
    return wavDesde(mezclado.getChannelData(0), 16000);
  } finally {
    contexto.close();
  }
}

function base64Desde(bytes) {
  let binario = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binario += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(binario);
}

function terminarGrabacion() {
  clearInterval(grabacion.reloj);
  if (grabacion.flujo) for (const pista of grabacion.flujo.getTracks()) pista.stop();
  grabacion.activa = false;
  grabandoVoz = false;
  grabacion.flujo = null;
  const b = $("boton-voz");
  b.classList.remove("grabando");
  b.setAttribute("aria-label", "Dictar un mensaje con tu voz");
}

async function empezarGrabacion() {
  if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
    burbuja("nota", "Aquí el navegador no deja usar el micrófono. Abre Elton desde el ícono " +
      "(dirección 127.0.0.1), o usa el micrófono del teclado.");
    return;
  }
  try {
    grabacion.flujo = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  } catch (e) {
    burbuja("nota", "No tengo permiso para el micrófono. Toca el candado junto a la dirección → " +
      "Permisos → Micrófono → Permitir, y vuelve a tocar 🎤.");
    return;
  }
  grabacion.trozos = [];
  grabacion.grabador = new MediaRecorder(grabacion.flujo);
  grabacion.grabador.addEventListener("dataavailable", (e) => { if (e.data.size) grabacion.trozos.push(e.data); });
  grabacion.grabador.addEventListener("stop", () => transcribirGrabacion());
  grabacion.grabador.start();
  grabacion.activa = true;
  grabandoVoz = true;
  ponerOcupado(true);   // nada se envía mientras graba; solo ⏹ queda activo
  grabacion.inicio = Date.now();
  const b = $("boton-voz");
  b.classList.add("grabando");
  b.setAttribute("aria-label", "Terminar de grabar");
  const marcar = () => {
    const s = Math.floor((Date.now() - grabacion.inicio) / 1000);
    ponerEstadoVoz("Grabando… " + s + " s de " + SEGUNDOS_MAXIMOS + ". Toca ⏹ para terminar.");
    if (s >= SEGUNDOS_MAXIMOS) pararGrabacion();
  };
  marcar();
  grabacion.reloj = setInterval(marcar, 500);
}

function pararGrabacion() {
  if (grabacion.grabador && grabacion.grabador.state !== "inactive") grabacion.grabador.stop();
  terminarGrabacion();
}

async function transcribirGrabacion() {
  const blob = new Blob(grabacion.trozos, { type: grabacion.grabador.mimeType || "audio/webm" });
  grabacion.trozos = [];
  ponerOcupado(true);
  $("boton-voz").disabled = true;
  ponerEstadoVoz("Pasando tu voz a texto en la tableta…");
  try {
    let wav;
    try {
      wav = await wav16k(blob);
    } catch (e) {
      burbuja("elton error", "No pude leer la grabación. Vuelve a intentarlo.");
      return;
    }
    const respuesta = await post("/api/voz", { audio: base64Desde(wav) });
    if (!respuesta.ok) {
      const error = await leerError(respuesta);
      if (error) burbuja("elton error", error);
      return;
    }
    const datos = await respuesta.json();
    texto.value = (texto.value.trim() ? texto.value.trimEnd() + " " : "") + datos.texto;
    ajustarAltura();
    texto.focus();
  } catch (e) {
    burbuja("elton error", "Se cortó la conexión con Elton. Vuelve a intentarlo.");
  } finally {
    ponerEstadoVoz("");
    ponerOcupado(false);
  }
}

$("boton-voz").addEventListener("click", () => {
  if (grabacion.activa) { pararGrabacion(); return; }
  if (ocupado) return;
  empezarGrabacion();
});
