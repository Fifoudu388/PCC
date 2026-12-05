/* Pont sécurisé entre l'interface et le moteur via la passerelle WebSocket locale. */

const { contextBridge } = require("electron");

const argument = process.argv.find((value) => value.startsWith("--pcc-ws="));
const wsUrl = argument ? argument.slice("--pcc-ws=".length) : null;

const messageListeners = new Set();
const statusListeners = new Set();
const buffered = [];
const MAX_BUFFERED = 24;

let socket = null;
let retryTimer = null;
let closed = false;
let status = { state: "connecting", message: "Initialisation de la liaison…" };

function emitStatus(state, message) {
  status = { state, message };
  for (const listener of statusListeners) {
    try { listener(status); } catch { /* ignore */ }
  }
}

function dispatch(message) {
  if (messageListeners.size === 0) {
    buffered.push(message);
    if (buffered.length > MAX_BUFFERED) buffered.shift();
    return;
  }
  for (const listener of messageListeners) {
    try { listener(message); } catch { /* ignore */ }
  }
}

function scheduleReconnect() {
  if (closed || retryTimer) return;
  retryTimer = setTimeout(() => {
    retryTimer = null;
    connect();
  }, 1200);
}

function connect() {
  if (closed) return;
  if (!wsUrl) {
    emitStatus("error", "Liaison WebSocket non configurée.");
    return;
  }
  emitStatus("connecting", "Connexion au moteur de simulation…");
  try {
    socket = new WebSocket(wsUrl);
  } catch {
    emitStatus("error", "Impossible d'ouvrir la liaison avec le moteur.");
    scheduleReconnect();
    return;
  }
  socket.onopen = () => emitStatus("connected", "Moteur connecté");
  socket.onmessage = (event) => {
    let message;
    try { message = JSON.parse(event.data); } catch { return; }
    dispatch(message);
  };
  socket.onclose = () => {
    if (closed) return;
    emitStatus("error", "Liaison interrompue avec le moteur");
    scheduleReconnect();
  };
  socket.onerror = () => { /* onclose enchaîne */ };
}

connect();

contextBridge.exposeInMainWorld("pcc", {
  send(message) {
    if (socket && socket.readyState === 1) {
      socket.send(JSON.stringify(message));
      return true;
    }
    return false;
  },
  onMessage(listener) {
    if (typeof listener !== "function") return;
    messageListeners.add(listener);
    if (buffered.length) {
      const queued = buffered.splice(0, buffered.length);
      for (const message of queued) {
        try { listener(message); } catch { /* ignore */ }
      }
    }
  },
  onStatus(listener) {
    if (typeof listener !== "function") return;
    statusListeners.add(listener);
    try { listener(status); } catch { /* ignore */ }
  },
  getStatus() {
    return status;
  },
});

window.addEventListener("beforeunload", () => {
  closed = true;
  try { socket?.close(); } catch { /* ignore */ }
});
