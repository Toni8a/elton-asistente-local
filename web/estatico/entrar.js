// Elton: página de entrada. Sin dependencias externas.
"use strict";

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

const formulario = document.getElementById("formulario");
const clave = document.getElementById("clave");
const boton = document.getElementById("boton-entrar");
const mensaje = document.getElementById("mensaje");

function mostrar(texto) {
  mensaje.textContent = texto;
  mensaje.hidden = !texto;
}

formulario.addEventListener("submit", async (evento) => {
  evento.preventDefault();
  mostrar("");
  boton.disabled = true;
  try {
    const respuesta = await fetch("/api/entrar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clave: clave.value }),
      credentials: "same-origin",
    });
    if (respuesta.ok) {
      clave.value = "";
      window.location.replace("/");
      return;
    }
    let datos = {};
    try { datos = await respuesta.json(); } catch (e) { /* sin cuerpo */ }
    mostrar(datos.error || "No pude entrar. Vuelve a intentarlo.");
    clave.select();
  } catch (e) {
    mostrar("No hay conexión con Elton. ¿Está encendido el servidor (y el túnel, si estás en el teléfono)?");
  } finally {
    boton.disabled = false;
  }
});
