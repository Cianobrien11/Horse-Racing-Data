const C="ftg-v2";
const STATIC=["/static/icon-192.png","/static/icon-512.png","/static/icon-180.png","/manifest.webmanifest"];
self.addEventListener("install",e=>{e.waitUntil(caches.open(C).then(c=>c.addAll(STATIC)).catch(()=>{}));self.skipWaiting();});
self.addEventListener("activate",e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener("fetch",e=>{const r=e.request;if(r.method!=="GET")return;
 const u=new URL(r.url);
 if(u.pathname.startsWith("/static/")){e.respondWith(caches.match(r).then(m=>m||fetch(r).then(res=>{const c=res.clone();caches.open(C).then(x=>x.put(r,c));return res})));return;}
 e.respondWith(fetch(r).then(res=>{const c=res.clone();caches.open(C).then(x=>x.put(r,c));return res}).catch(()=>caches.match(r).then(m=>m||new Response("<html><body style=\"background:#0f1720;color:#e6edf3;font-family:sans-serif;padding:40px;text-align:center\"><h2>No connection</h2><p>Find The Gap will load again when you're back online. Pages you opened earlier are still available.</p></body></html>",{headers:{"Content-Type":"text/html"}}))));
});