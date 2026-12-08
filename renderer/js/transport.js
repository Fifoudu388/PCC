/* Transport : IPC Electron ou WebSocket direct en développement. */

export class Transport {
  constructor() {
    this.ws = null;
    this.mode = null;
    this.seq = 0;
    this.pending = new Map();
    this.handlers = new Map();
    this.status = { state: "connecting", message: "Initialisation…" };
    this._retry = null;
    this._url = null;
    this._closed = false;
    this.role = "PCC";
    this.clients = [];
  }

  on(event, fn) {
    if (!this.handlers.has(event)) this.handlers.set(event, new Set());
    this.handlers.get(event).add(fn);
    return () => this.handlers.get(event)?.delete(fn);
  }

  emit(event, data) {
    const set = this.handlers.get(event);
    if (set) for (const fn of set) {
      try { fn(data); } catch (err) { console.error("[pcc] handler", event, err); }
    }
  }

  _setStatus(state, message) {
    this.status = { state, message };
    this.emit("status", this.status);
  }

  async connect() {
    if (window.pcc && typeof window.pcc.onMessage === "function") {
      this.mode = "electron";
      window.pcc.onMessage((message) => this._receive(message));
      if (window.pcc.onStatus) {
        window.pcc.onStatus((status) => this._setStatus(status.state, status.message));
      }
      this._setStatus("connecting", "Connexion au moteur de simulation…");
      return;
    }
    const dev = window.PCC_DEV;
    if (dev && dev.ws) {
      this.mode = "dev";
      this._url = dev.ws;
      this._connectWs();
      return;
    }
    this._setStatus("error", "Aucun moteur accessible (mode de lancement inconnu).");
    this.emit("fatal", { message: "Interface ouverte hors de l'application PCC." });
  }

  _connectWs() {
    if (this._closed) return;
    this._setStatus("connecting", "Connexion au moteur de simulation…");
    let ws;
    try {
      ws = new WebSocket(this._url);
    } catch (err) {
      this._scheduleReconnect();
      return;
    }
    this.ws = ws;
    ws.onopen = () => {
      this._setStatus("connected", "Moteur connecté");
      this.sendRaw({ type: "sync" });
    };
    ws.onmessage = (event) => {
      let message;
      try { message = JSON.parse(event.data); } catch { return; }
      this._receive(message);
    };
    ws.onclose = () => {
      if (this._closed) return;
      this._setStatus("error", "Liaison interrompue avec le moteur");
      this.emit("disconnected");
      this._scheduleReconnect();
    };
    ws.onerror = () => { /* onclose enchaîne */ };
  }

  _scheduleReconnect() {
    if (this._closed || this._retry) return;
    this._retry = setTimeout(() => {
      this._retry = null;
      this._connectWs();
    }, 1500);
  }

  _receive(message) {
    if (!message || !message.type) return;
    switch (message.type) {
      case "hello":
        this._setStatus("connected", "Moteur connecté");
        this.emit("hello", message);
        break;
      case "snapshot":
        this.emit("snapshot", message);
        break;
      case "client_state":
        this.role = message.role || "PCC";
        this.clients = message.clients || [];
        this.emit("client_state", message);
        break;
      case "command_result": {
        const pending = this.pending.get(message.id);
        if (pending) {
          this.pending.delete(message.id);
          clearTimeout(pending.timer);
          pending.resolve(message);
        }
        this.emit("command-result", message);
        break;
      }
      case "pong":
        break;
      default:
        this.emit("message", message);
    }
  }

  sendRaw(message) {
    if (this.mode === "electron") {
      window.pcc.send(message);
      return true;
    }
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(message));
      return true;
    }
    return false;
  }

  setRole(role) {
    this.role = role || "PCC";
    return this.sendRaw({ type: "set_role", role: this.role });
  }

  command(cmd, args = {}) {
    return new Promise((resolve) => {
      const id = ++this.seq;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        resolve({ ok: false, error: "Délai dépassé : le moteur ne répond pas." });
      }, 20000);
      this.pending.set(id, { resolve, timer });
      const sent = this.sendRaw({ type: "command", id, cmd, args });
      if (!sent) {
        clearTimeout(timer);
        this.pending.delete(id);
        resolve({ ok: false, error: "Moteur non connecté." });
      }
    });
  }
}

export const transport = new Transport();
