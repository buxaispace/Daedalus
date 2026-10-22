"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("daedalusDesktop", {
  available: true,
  run: (payload) => ipcRenderer.invoke("desktop:run", payload || {}),
  stop: () => ipcRenderer.invoke("agent:stop"),
  onStep: (cb) => ipcRenderer.on("desktop:step", function (_event, row) { cb(row); }),
  onConfirm: (cb) => ipcRenderer.on("desktop:confirm", function (_event, row) { cb(row); }),
  answerConfirm: (ok) => ipcRenderer.invoke("agent:confirm-answer", !!ok),
});
