// Service worker de Elton: guarda SOLO los archivos estáticos (nunca la API ni las páginas).
"use strict";
const CACHE = "elton-estatico-v1";
const ARCHIVOS = [
  "/estatico/estilo.css",
  "/estatico/app.js",
  "/estatico/entrar.js",
  "/estatico/icono.svg",
  "/estatico/icono-192.png",
  "/estatico/icono-512.png",
  "/manifest.webmanifest",
];

self.addEventListener("install", (evento) => {
  evento.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(ARCHIVOS)));
  self.skipWaiting();
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches.keys().then((nombres) =>
      Promise.all(nombres.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (evento) => {
  const url = new URL(evento.request.url);
  if (evento.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (!ARCHIVOS.includes(url.pathname)) return;   // API y páginas: siempre a la red
  // Primero la red (para recibir cambios); si no hay, la copia guardada.
  evento.respondWith(
    fetch(evento.request)
      .then((respuesta) => {
        if (respuesta.ok) {
          const copia = respuesta.clone();
          caches.open(CACHE).then((cache) => cache.put(evento.request, copia));
        }
        return respuesta;
      })
      .catch(() => caches.match(evento.request)));
});
