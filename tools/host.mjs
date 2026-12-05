/* Serveur local de l'interface + passerelle WebSocket vers le moteur.

   Le navigateur se connecte à /ws sans jeton ; la passerelle ajoute l'en-tête
   X-PCC-Token attendu par le moteur. Utilisé par le serveur de développement
   et par l'application Electron. */

import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
import net from "node:net";

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
  ".txt": "text/plain; charset=utf-8",
};

export function createHost({
  rendererDir,
  getEngine,
  injectDevConfig = false,
  host = "127.0.0.1",
  port = 0,
}) {
  const root = path.resolve(rendererDir);

  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url || "/", "http://localhost");
      if (url.pathname === "/dev-config.js") {
        const origin = req.headers.host || `${host}:${port}`;
        res.writeHead(200, {
          "content-type": "text/javascript; charset=utf-8",
          "cache-control": "no-store",
        });
        res.end(
          `window.PCC_DEV = { get ws() { return (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws"; } };\n`
        );
        return;
      }
      if (url.pathname === "/healthz") {
        res.writeHead(getEngine() ? 200 : 503, { "content-type": "text/plain" });
        res.end(getEngine() ? "ready" : "starting");
        return;
      }

      let rel = decodeURIComponent(url.pathname);
      if (rel === "/" || rel === "") rel = "/index.html";
      const filePath = path.normalize(path.join(root, rel));
      if (filePath !== root && !filePath.startsWith(root + path.sep)) {
        res.writeHead(403, { "content-type": "text/plain" });
        res.end("Forbidden");
        return;
      }

      let data = await fs.readFile(filePath);
      const ext = path.extname(filePath).toLowerCase();
      if (ext === ".html" && injectDevConfig) {
        data = Buffer.from(
          data.toString("utf8").replace(
            "</body>",
            `  <script src="/dev-config.js"></script>\n</body>`
          ),
          "utf8"
        );
      }
      res.writeHead(200, {
        "content-type": MIME[ext] || "application/octet-stream",
        "cache-control": "no-store",
      });
      res.end(data);
    } catch (err) {
      if (err && err.code === "ENOENT") {
        res.writeHead(404, { "content-type": "text/plain; charset=utf-8" });
        res.end("Ressource introuvable");
      } else {
        console.error("[hôte] erreur", err);
        res.writeHead(500, { "content-type": "text/plain; charset=utf-8" });
        res.end("Erreur interne du serveur local");
      }
    }
  });

  server.on("upgrade", (req, socket, head) => {
    const engine = getEngine();
    if (!engine || !String(req.url || "").startsWith("/ws")) {
      socket.destroy();
      return;
    }
    const upstream = net.connect(engine.port, "127.0.0.1", () => {
      const lines = [`GET ${req.url} HTTP/1.1`];
      for (let i = 0; i < req.rawHeaders.length; i += 2) {
        const name = req.rawHeaders[i];
        if (name.toLowerCase() === "x-pcc-token") continue;
        lines.push(`${name}: ${req.rawHeaders[i + 1]}`);
      }
      if (engine.token) lines.push(`X-PCC-Token: ${engine.token}`);
      upstream.write(lines.join("\r\n") + "\r\n\r\n");
      if (head && head.length) upstream.write(head);
      upstream.pipe(socket);
      socket.pipe(upstream);
    });
    upstream.on("error", () => socket.destroy());
    socket.on("error", () => upstream.destroy());
    upstream.setNoDelay(true);
    socket.setNoDelay?.(true);
  });

  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => {
      const address = server.address();
      resolve({
        port: address.port,
        url: `http://${host}:${address.port}/`,
        wsUrl: `ws://${host}:${address.port}/ws`,
        close: () => new Promise((done) => server.close(done)),
      });
    });
  });
}
