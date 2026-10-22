"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("daedalus", {
  onLog: (cb) => ipcRenderer.on("agent:log", function (_event, row) { cb(row); }),
  onStatus: (cb) => ipcRenderer.on("agent:status", function (_event, row) { cb(row); }),
  onConfirm: (cb) => ipcRenderer.on("agent:confirm", function (_event, row) { cb(row); }),
  start: (task) => ipcRenderer.invoke("agent:start", task),
  stop: () => ipcRenderer.invoke("agent:stop"),
  answerConfirm: (ok) => ipcRenderer.invoke("agent:confirm-answer", !!ok),
  refresh: () => ipcRenderer.invoke("agent:refresh"),
});
