"use strict";

const { spawn } = require("child_process");
const fs = require("fs");

class StdioMcp {
  constructor(spec) {
    this.spec = spec;
    this.buf = Buffer.alloc(0);
    this.pending = new Map();
    this.next = 1;
    this.tools = [];
    this.proc = spawn(spec.command, spec.args || [], { stdio: ["pipe", "pipe", "pipe"], windowsHide: true, env: process.env });
    this.proc.stdout.on("data", (chunk) => this._data(chunk));
    this.proc.on("error", (err) => this._failAll(err));
  }

  _failAll(err) {
    for (const pending of this.pending.values()) pending.reject(err);
    this.pending.clear();
  }

  _dispatch(text) {
    let msg;
    try { msg = JSON.parse(text); } catch (e) { return; }
    if (!msg || !msg.id || !this.pending.has(msg.id)) return;
    const pending = this.pending.get(msg.id);
    this.pending.delete(msg.id);
    if (msg.error) pending.reject(new Error(msg.error.message || "MCP error"));
    else pending.resolve(msg.result);
  }

  _data(chunk) {
    this.buf = Buffer.concat([this.buf, chunk]);
    while (this.buf.length) {
      const headerEnd = this.buf.indexOf("\r\n\r\n");
      const lineEnd = this.buf.indexOf("\n");
      if (headerEnd === -1 && lineEnd !== -1 && this.buf.slice(0, lineEnd).toString().trim().startsWith("{")) {
        this._dispatch(this.buf.slice(0, lineEnd).toString());
        this.buf = this.buf.slice(lineEnd + 1);
        continue;
      }
      if (headerEnd === -1) return;
      const header = this.buf.slice(0, headerEnd).toString();
      const match = /Content-Length:\s*(\d+)/i.exec(header);
      if (!match) { this.buf = this.buf.slice(headerEnd + 4); continue; }
      const length = parseInt(match[1], 10);
      const start = headerEnd + 4;
      if (this.buf.length < start + length) return;
      this._dispatch(this.buf.slice(start, start + length).toString());
      this.buf = this.buf.slice(start + length);
    }
  }

  request(method, params, notify) {
    const id = notify ? null : this.next++;
    const payload = notify ? { jsonrpc: "2.0", method: method, params: params || {} } : { jsonrpc: "2.0", id: id, method: method, params: params || {} };
    const json = JSON.stringify(payload);
    this.proc.stdin.write("Content-Length: " + Buffer.byteLength(json) + "\r\n\r\n" + json);
    if (notify) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pending.has(id)) { this.pending.delete(id); reject(new Error(method + " timed out")); }
      }, 20000);
      this.pending.set(id, {
        resolve: (value) => { clearTimeout(timer); resolve(value); },
        reject: (err) => { clearTimeout(timer); reject(err); },
      });
    });
  }

  async start() {
    await this.request("initialize", {
      protocolVersion: "2024-11-05",
      capabilities: {},
      clientInfo: { name: "daedalus-desktop", version: "1.0.0" },
    });
    await this.request("notifications/initialized", {}, true);
    const listed = await this.request("tools/list", {});
    this.tools = (listed && listed.tools) || [];
    return this.tools;
  }

  call(name, args) {
    return this.request("tools/call", { name: name, arguments: args || {} });
  }

  close() {
    try { this.proc.kill(); } catch (e) { /* process already gone */ }
  }
}

function loadSpecs(file) {
  try {
    const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
    return Array.isArray(parsed.servers) ? parsed.servers : [];
  } catch (e) {
    return [];
  }
}

function toolName(server, tool) {
  const raw = "mcp_" + String(server || "local") + "_" + String(tool || "tool");
  return raw.replace(/[^A-Za-z0-9_]/g, "_").slice(0, 80);
}

async function connectAll(file, log) {
  const clients = [];
  const tools = [];
  for (const spec of loadSpecs(file)) {
    if (!spec || !spec.command) continue;
    const client = new StdioMcp(spec);
    try {
      const listed = await client.start();
      clients.push(client);
      for (const tool of listed) {
        const name = toolName(spec.name || spec.command, tool.name);
        tools.push({
          type: "function",
          function: {
            name: name,
            description: String(tool.description || "").slice(0, 400),
            parameters: tool.inputSchema || { type: "object", properties: {} },
          },
        });
        client._names = client._names || {};
        client._names[name] = tool.name;
      }
      if (log) log("MCP connected: " + (spec.name || spec.command));
    } catch (err) {
      client.close();
      if (log) log("MCP failed: " + (spec.name || spec.command) + " (" + err.message + ")");
    }
  }
  return {
    tools: tools,
    async call(name, args) {
      for (const client of clients) {
        if (client._names && client._names[name]) {
          const result = await client.call(client._names[name], args);
          const text = result && Array.isArray(result.content) ? result.content.map((part) => part.text || "").join("\n") : JSON.stringify(result || {});
          return { ok: !result.isError, text: text.slice(0, 4000) };
        }
      }
      return { ok: false, text: "Unknown MCP tool." };
    },
    close() { clients.forEach((client) => client.close()); },
  };
}

module.exports = { connectAll, loadSpecs, toolName, StdioMcp };
