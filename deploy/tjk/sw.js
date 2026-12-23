/* sw.js: lets the maps open without internet after "Save for offline use" on the help page.
   Author: Oliver Fletcher-Burgess
   The network always comes first, so an online user never sees an old map. The saved copy is used only when the
   request fails. Nothing is saved until the user asks for it. */
"use strict";
var CACHE = "tjk-offline-v1";

self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (ks) {
    return Promise.all(ks.filter(function (k) { return k.indexOf("tjk-offline-") === 0 && k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

/* Cloudflare serves /help.html as /help and /index.html as /. One key covers all spellings. */
function key(url) {
  var u = new URL(url);
  return u.origin + u.pathname.replace(/index(\.html)?$/, "").replace(/\.html$/, "");
}

self.addEventListener("message", function (e) {
  if (!e.data || e.data.type !== "save") { return; }
  var port = e.ports[0], files = e.data.files, done = 0;
  e.waitUntil(caches.open(CACHE).then(function (c) {
    return files.reduce(function (chain, f) {
      return chain.then(function () {
        var url = new URL(f, self.registration.scope).href;
        return fetch(url, { cache: "no-cache" }).then(function (r) {
          if (!r.ok) { throw new Error(f + " HTTP " + r.status); }
          return r.blob().then(function (b) {                            // a new Response drops the redirect flag, which pages may not carry
            return c.put(key(url), new Response(b, { headers: { "Content-Type": r.headers.get("Content-Type") || "application/octet-stream" } }));
          });
        }).then(function () { done += 1; port.postMessage({ done: done, total: files.length }); });
      });
    }, Promise.resolve());
  }).then(function () { port.postMessage({ ok: true }); }, function (err) { port.postMessage({ error: String(err.message || err) }); }));
});

self.addEventListener("fetch", function (e) {
  if (e.request.method !== "GET" || new URL(e.request.url).origin !== self.location.origin) { return; }
  e.respondWith(fetch(e.request).catch(function (err) {
    return caches.open(CACHE).then(function (c) { return c.match(key(e.request.url)); }).then(function (r) {
      if (r) { return r; }
      throw err;
    });
  }));
});
