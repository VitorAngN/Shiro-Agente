"use strict";
// Conversa com o motor da SHIRO, sempre neste PC, com a chave que o próprio motor gravou.

const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");

function tokenFile(env = process.env, platform = process.platform) {
  if (env.SHIRO_DATA_DIR) return path.join(env.SHIRO_DATA_DIR, "local-client.token");
  const base =
    platform === "win32"
      ? path.join(env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"), "SHIRO")
      : path.join(env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share"), "shiro");
  return path.join(base, "local-client.token");
}

class Engine {
  constructor(port, file = tokenFile()) {
    this.port = port;
    this.file = file;
  }

  async call(method, route, body, timeoutMs = 5000, signal = undefined) {
    const token = (await fs.readFile(this.file, "utf8")).trim();
    const limit = AbortSignal.timeout(timeoutMs);
    const response = await fetch(`http://127.0.0.1:${this.port()}/v1/editor/${route}`, {
      method,
      headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: signal ? AbortSignal.any([signal, limit]) : limit,
      redirect: "error",
    });
    if (!response.ok) throw new Error(`o motor respondeu ${response.status}`);
    return response.json();
  }

  state(body) {
    return this.call("POST", "state", body);
  }

  leave(client) {
    return this.call("POST", "leave", { client });
  }

  answer(id, result) {
    return this.call("POST", "answer", { id, result });
  }

  async commands(client, signal) {
    const found = await this.call("GET", `commands?client=${client}`, undefined, 25_000, signal);
    return found.commands;
  }
}

module.exports = { Engine, tokenFile };
