"use strict";

const path = require("path");
const fs = require("fs");
const { app, BrowserWindow, Menu, globalShortcut, ipcMain, desktopCapturer, screen } = require("electron");
const { scaleMap } = require("./agent/scale");
const { BROWSER_SCRIPT, chooseSnapshot, snapshotDesktop } = require("./agent/perceive");
const { runTask, requestStop, state } = require("./agent/loop");
const { connectAll } = require("./agent/mcp");

const START_URL = process.env.DAEDALUS_URL || "https://astrovect.online";
let mainWindow = null;
let agentWindow = null;
let confirmWait = null;
let mcpSession = null;

function uiaScript() {
  const packaged = path.join(process.resourcesPath || "", "helpers", "uia.ps1");
  if (fs.existsSync(packaged)) return packaged;
  return path.join(__dirname, "helpers", "uia.ps1");
}

function mcpFile() {
  const beside = path.join(path.dirname(process.execPath), "mcp.json");
  if (fs.existsSync(beside) && app.isPackaged) return beside;
  return path.join(__dirname, "mcp.json");
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 840,
    backgroundColor: "#000000",
    title: "Daedalus by AstroVectAI",
    icon: path.join(__dirname, "assets", "icon.png"),
    autoHideMenuBar: false,
    webPreferences: {
      preload: path.join(__dirname, "chat-preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.loadURL(START_URL);
  mainWindow.on("page-title-updated", (event) => {
    event.preventDefault();
    mainWindow.setTitle("Daedalus by AstroVectAI");
  });
  mainWindow.webContents.on("did-finish-load", () => { refreshPlan(); });
}

function createAgentWindow() {
  if (agentWindow && !agentWindow.isDestroyed()) {
    agentWindow.show();
    agentWindow.focus();
    return agentWindow;
  }
  agentWindow = new BrowserWindow({
    width: 460,
    height: 720,
    backgroundColor: "#000000",
    title: "Daedalus by AstroVectAI",
    icon: path.join(__dirname, "assets", "icon.png"),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });
  agentWindow.setTitle("Daedalus by AstroVectAI");
  agentWindow.loadFile(path.join(__dirname, "ui", "shell.html"));
  agentWindow.on("closed", () => { agentWindow = null; });
  return agentWindow;
}

function sendStatus(status) {
  if (agentWindow && !agentWindow.isDestroyed()) agentWindow.webContents.send("agent:status", status);
}

function sendLog(row) {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("desktop:step", row);
  if (agentWindow && !agentWindow.isDestroyed()) agentWindow.webContents.send("agent:log", row);
}

async function readSession() {
  if (!mainWindow || mainWindow.isDestroyed()) return { signedIn: false, enabled: false };
  let token = "";
  let origin = "";
  try {
    origin = new URL(mainWindow.webContents.getURL()).origin;
    token = await mainWindow.webContents.executeJavaScript("localStorage.getItem('nebula_token') || ''", true);
  } catch (err) {
    return { signedIn: false, enabled: false, origin: origin };
  }
  if (!token) return { signedIn: false, enabled: false, origin: origin };
  try {
    const response = await fetch(origin + "/agent/config", { headers: { Authorization: "Bearer " + token } });
    const data = await response.json();
    return {
      signedIn: true,
      enabled: response.ok && !!data.enabled,
      origin: origin,
      token: token,
      plan: data.plan || "",
      label: data.label || data.plan || "",
      model: data.model || "",
      slug: data.slug || "",
      usage: data.usage || null,
    };
  } catch (err) {
    return { signedIn: true, enabled: false, origin: origin, token: token, error: err.message };
  }
}

async function refreshPlan() {
  const session = await readSession();
  sendStatus(session);
  return session;
}

async function captureScreen() {
  const display = screen.getPrimaryDisplay();
  const width = display.size.width;
  const height = display.size.height;
  const factor = display.scaleFactor || 1;
  const sources = await desktopCapturer.getSources({
    types: ["screen"],
    thumbnailSize: {
      width: Math.max(1024, Math.min(1920, Math.floor(width * factor))),
      height: Math.max(640, Math.min(1080, Math.floor(height * factor))),
    },
  });
  if (!sources.length) throw new Error("No screen was available to capture.");
  const resized = sources[0].thumbnail.resize({ width: 1024 });
  const size = resized.getSize();
  return {
    dataUrl: "data:image/jpeg;base64," + resized.toJPEG(60).toString("base64"),
    map: scaleMap({
      imageWidth: size.width,
      imageHeight: size.height,
      screenWidth: width,
      screenHeight: height,
      originX: display.bounds.x,
      originY: display.bounds.y,
    }),
  };
}

async function perceive() {
  const desktop = await snapshotDesktop(uiaScript());
  let browser = { elements: [], canvasCoverage: 0 };
  try {
    if (mainWindow && !mainWindow.isDestroyed()) browser = await mainWindow.webContents.executeJavaScript(BROWSER_SCRIPT, true);
  } catch (err) {
    browser = { elements: [], canvasCoverage: 0 };
  }
  return chooseSnapshot(desktop, browser);
}

async function browserAct(name, args) {
  const wc = mainWindow.webContents;
  const dbg = wc.debugger;
  const wasAttached = dbg.isAttached();
  if (!wasAttached) dbg.attach("1.3");
  try {
    const found = await dbg.sendCommand("Runtime.evaluate", {
      expression: "document.querySelector('[data-daedalus-id=" + JSON.stringify(args.id) + "]')",
      objectGroup: "daedalus",
    });
    if (!found.result || found.result.subtype === "null" || found.result.type === "undefined") {
      return { ok: false, error: "Element " + args.id + " is gone." };
    }
    let declaration = "function(){ this.focus(); if (typeof this.click === 'function') this.click(); return true; }";
    let callArgs = [];
    if (name === "type") {
      declaration = "function(text){ this.focus(); if ('value' in this) { this.value = text; this.dispatchEvent(new Event('input',{bubbles:true})); this.dispatchEvent(new Event('change',{bubbles:true})); return true; } document.execCommand('insertText', false, text); return true; }";
      callArgs = [{ value: String(args.text || "") }];
    } else if (name === "select") {
      declaration = "function(option){ if (this.tagName !== 'SELECT') return false; var hit = Array.prototype.find.call(this.options, function(o){ return o.value === option || o.label === option || o.text === option; }); if (!hit) return false; this.value = hit.value; this.dispatchEvent(new Event('change',{bubbles:true})); return true; }";
      callArgs = [{ value: String(args.option || "") }];
    } else if (name === "double_click") {
      declaration = "function(){ this.focus(); this.dispatchEvent(new MouseEvent('dblclick',{bubbles:true})); if (typeof this.click === 'function') this.click(); return true; }";
    } else if (name === "right_click") {
      declaration = "function(){ this.focus(); this.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,button:2,cancelable:true})); return true; }";
    }
    const called = await dbg.sendCommand("Runtime.callFunctionOn", {
      objectId: found.result.objectId,
      functionDeclaration: declaration,
      arguments: callArgs,
      returnByValue: true,
    });
    await dbg.sendCommand("Runtime.releaseObjectGroup", { objectGroup: "daedalus" });
    if (called.exceptionDetails) return { ok: false, error: "The browser control rejected that action." };
    if (called.result && called.result.value === false) return { ok: false, error: "The control did not accept that action." };
    return { ok: true, via: "cdp" };
  } finally {
    if (!wasAttached) {
      try { dbg.detach(); } catch (err) { /* detach is best-effort */ }
    }
  }
}

async function navigate(url) {
  let parsed;
  try { parsed = new URL(url); } catch (err) { return { ok: false, error: "That URL is not valid." }; }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return { ok: false, error: "Only http and https URLs can be opened." };
  await mainWindow.loadURL(parsed.href);
  return { ok: true };
}

function askConfirm(summary) {
  const target = mainWindow && !mainWindow.isDestroyed() ? mainWindow : null;
  if (!target) return Promise.resolve(false);
  target.show();
  target.webContents.send("desktop:confirm", { summary: summary });
  return new Promise((resolve) => { confirmWait = resolve; });
}

function stopAgent() {
  requestStop();
  if (confirmWait) {
    confirmWait(false);
    confirmWait = null;
  }
  sendLog({ kind: "stopped", ms: 0, text: "Stop requested." });
  sendStatus({ running: false });
}

async function startAgent(payload) {
  if (state.running) return { error: "Computer use is already running." };
  const task = typeof payload === "string" ? payload : String((payload && payload.task) || "");
  const history = payload && typeof payload === "object" ? payload.history : [];
  const model = payload && typeof payload === "object" ? payload.model : "";
  const session = await refreshPlan();
  if (!session.signedIn) return { error: "Sign in on astrovect.online first. The desktop app uses that account." };
  if (!session.enabled) return { error: "Computer use is included with Pilot and Commander." };
  if (mcpSession) mcpSession.close();
  mcpSession = await connectAll(mcpFile(), (line) => sendLog({ kind: "mcp", ms: 0, text: line }));
  try {
    const result = await runTask({
      task: task,
      history: history,
      origin: session.origin,
      token: session.token,
      model: model || session.slug,
      tools: mcpSession.tools,
      uiaScript: uiaScript(),
      perceive: perceive,
      screenshot: captureScreen,
      browserAct: browserAct,
      navigate: navigate,
      confirm: askConfirm,
      mcp: (name, args) => mcpSession.call(name, args),
      log: sendLog,
    });
    await refreshPlan();
    return result || { ok: true, summary: "Finished.", steps: [] };
  } catch (err) {
    return { error: err.message, summary: err.message, steps: [] };
  }
}

function installMenu() {
  const menu = Menu.buildFromTemplate([
    {
      label: "Daedalus",
      submenu: [
        { label: "Stop computer use", accelerator: "Alt+Shift+S", click: () => stopAgent() },
        { type: "separator" },
        { role: "quit" },
      ],
    },
    { role: "editMenu" },
    { role: "viewMenu" },
  ]);
  Menu.setApplicationMenu(menu);
}

app.whenReady().then(() => {
  installMenu();
  createMainWindow();
  const registered = globalShortcut.register("Alt+Shift+S", () => stopAgent());
  if (!registered) sendLog({ kind: "error", ms: 0, text: "The stop hotkey Alt+Shift+S could not be registered. The Stop button still works." });
  app.on("activate", () => { if (BrowserWindow.getAllWindows().length === 0) createMainWindow(); });
});

app.on("will-quit", () => {
  globalShortcut.unregisterAll();
  if (mcpSession) mcpSession.close();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

ipcMain.handle("agent:start", (_event, task) => startAgent(String(task || "")));
ipcMain.handle("desktop:run", (_event, payload) => startAgent(payload || {}));
ipcMain.handle("agent:stop", () => { stopAgent(); return { ok: true }; });
ipcMain.handle("agent:confirm-answer", (_event, ok) => {
  if (confirmWait) {
    const resolve = confirmWait;
    confirmWait = null;
    resolve(!!ok);
  }
  return { ok: true };
});
ipcMain.handle("agent:refresh", () => refreshPlan());
