"use strict";

const { spawn } = require("child_process");
const path = require("path");

const BROWSER_SCRIPT = `(function () {
  function visible(el) {
    var r = el.getBoundingClientRect();
    var s = getComputedStyle(el);
    if (r.width < 2 || r.height < 2) return false;
    if (s.visibility === "hidden" || s.display === "none" || Number(s.opacity) === 0) return false;
    if (r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) return false;
    return true;
  }
  function cssPath(el) {
    var parts = [];
    var n = el;
    while (n && n.nodeType === 1 && parts.length < 6) {
      if (n.id && String(n.id).indexOf("__daedalus") !== 0) { parts.unshift("#" + CSS.escape(n.id)); break; }
      var sel = n.tagName.toLowerCase();
      var parent = n.parentElement;
      if (parent) {
        var same = Array.prototype.filter.call(parent.children, function (c) { return c.tagName === n.tagName; });
        if (same.length > 1) sel += ":nth-of-type(" + (same.indexOf(n) + 1) + ")";
      }
      parts.unshift(sel);
      n = n.parentElement;
    }
    return parts.join(">");
  }
  var sel = "a,button,input,textarea,select,summary,[role],[contenteditable='true']";
  var nodes = Array.prototype.slice.call(document.querySelectorAll(sel));
  var map = window.__daedalusIds || (window.__daedalusIds = {});
  var used = {};
  Object.keys(map).forEach(function (k) { used[map[k]] = k; });
  var seq = Object.keys(map).length;
  var elements = [];
  nodes.forEach(function (el) {
    if (!visible(el)) return;
    var role = (el.getAttribute("role") || el.tagName || "").toLowerCase();
    if (role === "generic" || role === "presentation" || role === "none") return;
    var name = (el.getAttribute("aria-label") || el.innerText || el.getAttribute("placeholder") || el.getAttribute("title") || el.getAttribute("alt") || "").replace(/\\s+/g, " ").trim().slice(0, 120);
    var value = "";
    if ("value" in el && el.tagName !== "BUTTON") value = String(el.value || "").slice(0, 120);
    var key = cssPath(el);
    var id = used[key];
    if (!id) { seq += 1; id = "b" + seq; map[id] = key; used[key] = id; }
    el.setAttribute("data-daedalus-id", id);
    var r = el.getBoundingClientRect();
    elements.push({
      id: id, key: key, role: role, name: name, value: value,
      bounds: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
      interactive: true, source: "browser"
    });
  });
  var canvas = 0;
  Array.prototype.forEach.call(document.querySelectorAll("canvas,video"), function (el) {
    var r = el.getBoundingClientRect();
    canvas = Math.max(canvas, (r.width * r.height) / Math.max(1, innerWidth * innerHeight));
  });
  return { elements: elements.slice(0, 80), canvasCoverage: canvas, href: location.href };
})()`;

function chooseSnapshot(desktop, browser) {
  const desk = desktop || { elements: [], unhelpful: true, process: "" };
  const page = browser || { elements: [], canvasCoverage: 0 };
  const pageInteractive = (page.elements || []).filter((el) => el.interactive).length;
  let chosen = desk;
  const focusedIsApp = /electron|daedalus/i.test(desk.process || "");
  if (focusedIsApp && page.elements && page.elements.length) chosen = page;
  else if ((!desk.elements || !desk.elements.length) && page.elements && page.elements.length) chosen = page;
  const empty = !chosen.elements || chosen.elements.length === 0;
  const canvasHeavy = chosen === page && (page.canvasCoverage || 0) > 0.55 && pageInteractive < 3;
  return {
    source: chosen === page ? "browser" : "uia",
    process: desk.process || "",
    elements: (chosen.elements || []).slice(0, 80),
    unhelpful: empty || canvasHeavy || !!chosen.unhelpful,
    canvasCoverage: page.canvasCoverage || 0,
  };
}

function stabilizeIds(elements, idByKey) {
  const map = idByKey || new Map();
  for (const el of elements || []) {
    if (!el || el.source === "browser") continue;
    const key = el.key || el.id;
    if (!key) continue;
    if (!map.has(key)) map.set(key, "e" + (map.size + 1));
    el.id = map.get(key);
  }
  return map;
}

function snapshotDesktop(scriptPath) {
  if (process.platform !== "win32") {
    return Promise.resolve({ elements: [], unhelpful: true, process: "", reason: "uia-windows-only" });
  }
  return new Promise((resolve) => {
    const child = spawn("powershell.exe", ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", scriptPath, "-Action", "snapshot"], { windowsHide: true });
    let out = "";
    let err = "";
    const timer = setTimeout(() => { child.kill(); resolve({ elements: [], unhelpful: true, process: "", reason: "uia-timeout" }); }, 8000);
    child.stdout.on("data", (buf) => { out += buf.toString(); });
    child.stderr.on("data", (buf) => { err += buf.toString(); });
    child.on("error", () => { clearTimeout(timer); resolve({ elements: [], unhelpful: true, process: "", reason: "uia-spawn" }); });
    child.on("close", () => {
      clearTimeout(timer);
      try {
        const parsed = JSON.parse(out.trim());
        resolve({ elements: parsed.elements || [], unhelpful: !!parsed.unhelpful, process: parsed.process || "" });
      } catch (e) {
        resolve({ elements: [], unhelpful: true, process: "", reason: err.slice(0, 180) || "uia-parse" });
      }
    });
  });
}

function helperPath() {
  return path.join(__dirname, "..", "helpers", "uia.ps1");
}

module.exports = { BROWSER_SCRIPT, chooseSnapshot, snapshotDesktop, helperPath, stabilizeIds };
