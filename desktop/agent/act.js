"use strict";

const { spawn } = require("child_process");
const { imageToScreen } = require("./scale");

const KEY_NAMES = {
  ctrl: "LeftControl", control: "LeftControl", alt: "LeftAlt", shift: "LeftShift",
  win: "LeftWin", meta: "LeftWin", enter: "Enter", return: "Enter", tab: "Tab",
  esc: "Escape", escape: "Escape", delete: "Delete", del: "Delete", backspace: "Backspace",
  space: "Space", up: "Up", down: "Down", left: "Left", right: "Right",
  home: "Home", end: "End", pageup: "PageUp", pagedown: "PageDown",
};

let nut = null;

function loadNut() {
  if (nut) return nut;
  try {
    nut = require("@nut-tree-fork/nut-js");
  } catch (err) {
    const wrapped = new Error("Desktop control requires @nut-tree-fork/nut-js and it failed to load (" + err.message + "). On Windows, double-click START.bat so npm install can build it.");
    wrapped.cause = err;
    throw wrapped;
  }
  if (nut.mouse && nut.mouse.config) nut.mouse.config.mouseSpeed = 1800;
  if (nut.keyboard && nut.keyboard.config) nut.keyboard.config.autoDelayMs = 12;
  return nut;
}

function pointFrom(map, x, y) {
  if (!map) throw new Error("Coordinate actions need a screenshot so they can be mapped onto the screen.");
  const lib = loadNut();
  const screenPt = imageToScreen(map, x, y);
  return { lib: lib, point: new lib.Point(screenPt.x, screenPt.y), screen: screenPt };
}

async function mouseClick(map, x, y, which) {
  const located = pointFrom(map, x, y);
  await located.lib.mouse.setPosition(located.point);
  if (which === "double") await located.lib.mouse.doubleClick(located.lib.Button.LEFT);
  else if (which === "right") await located.lib.mouse.click(located.lib.Button.RIGHT);
  else await located.lib.mouse.click(located.lib.Button.LEFT);
  return { ok: true, via: "nut", screen: located.screen };
}

async function clickScreen(x, y, which) {
  const lib = loadNut();
  const point = new lib.Point(Math.round(x), Math.round(y));
  await lib.mouse.setPosition(point);
  if (which === "double") await lib.mouse.doubleClick(lib.Button.LEFT);
  else if (which === "right") await lib.mouse.click(lib.Button.RIGHT);
  else await lib.mouse.click(lib.Button.LEFT);
  return { ok: true, via: "nut", screen: { x: Math.round(x), y: Math.round(y) } };
}

function centerOf(bounds) {
  if (!bounds || bounds.length < 4) return null;
  const width = Number(bounds[2]);
  const height = Number(bounds[3]);
  if (!(width > 0) || !(height > 0)) return null;
  return { x: Number(bounds[0]) + width / 2, y: Number(bounds[1]) + height / 2 };
}

async function runUia(scriptPath, args) {
  if (process.platform !== "win32") return { ok: false, error: "UI Automation actions run on Windows." };
  return new Promise((resolve) => {
    const child = spawn("powershell.exe", ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", scriptPath].concat(args), { windowsHide: true });
    let out = "";
    const timer = setTimeout(() => { child.kill(); resolve({ ok: false, error: "UI Automation timed out." }); }, 8000);
    child.stdout.on("data", (buf) => { out += buf.toString(); });
    child.on("error", () => { clearTimeout(timer); resolve({ ok: false, error: "Could not start PowerShell." }); });
    child.on("close", () => {
      clearTimeout(timer);
      try { resolve(JSON.parse(out.trim())); }
      catch (e) { resolve({ ok: false, error: "UI Automation returned an unreadable result." }); }
    });
  });
}

async function perform(call, ctx) {
  const name = call.name;
  const args = call.args || {};
  const element = (ctx.elements || []).find((el) => el.id === args.id);
  if (["click", "double_click", "right_click", "invoke", "type", "select"].includes(name) && args.id && !element) {
    return { ok: false, error: "Element " + args.id + " is not in the current list." };
  }
  if (element && element.source === "browser" && ctx.browserAct && ["click", "double_click", "right_click", "invoke", "type", "select"].includes(name) && args.id) {
    return ctx.browserAct(name, args, element);
  }
  if (element && element.source === "uia" && element.key && ["click", "invoke", "double_click", "right_click", "type", "select"].includes(name) && args.id) {
    if (name === "type") return runUia(ctx.uiaScript, ["-Action", "setvalue", "-RuntimeId", element.key, "-Text", String(args.text || "")]);
    if (name === "select") return runUia(ctx.uiaScript, ["-Action", "select", "-RuntimeId", element.key, "-Option", String(args.option || "")]);
    if (name === "right_click" || name === "double_click") {
      const center = centerOf(element.bounds);
      if (center) return clickScreen(center.x, center.y, name === "double_click" ? "double" : "right");
    }
    return runUia(ctx.uiaScript, ["-Action", "invoke", "-RuntimeId", element.key]);
  }
  if ((name === "click" || name === "double_click" || name === "right_click") && args.x != null && args.y != null) {
    const which = name === "double_click" ? "double" : name === "right_click" ? "right" : "left";
    return mouseClick(ctx.map, args.x, args.y, which);
  }
  if (name === "move_mouse") {
    const { lib, point } = pointFrom(ctx.map, args.x, args.y);
    await lib.mouse.setPosition(point);
    return { ok: true, via: "nut" };
  }
  if (name === "drag") {
    const start = pointFrom(ctx.map, args.x1, args.y1);
    const end = pointFrom(ctx.map, args.x2, args.y2);
    await start.lib.mouse.setPosition(start.point);
    await start.lib.mouse.drag(start.lib.straightTo(end.point));
    return { ok: true, via: "nut" };
  }
  if (name === "scroll") {
    const lib = loadNut();
    if (args.x != null && args.y != null && ctx.map) {
      const { point } = pointFrom(ctx.map, args.x, args.y);
      await lib.mouse.setPosition(point);
    }
    const dy = Number(args.dy || 0);
    const steps = Math.max(1, Math.min(20, Math.round(Math.abs(dy) / 40) || 1));
    if (dy >= 0) await lib.mouse.scrollDown(steps);
    else await lib.mouse.scrollUp(steps);
    return { ok: true, via: "nut" };
  }
  if (name === "type_text") {
    const lib = loadNut();
    await lib.keyboard.type(String(args.text || ""));
    return { ok: true, via: "nut" };
  }
  if (name === "key_combo") {
    const lib = loadNut();
    const keys = (Array.isArray(args.keys) ? args.keys : String(args.keys || "").split("+")).map((k) => String(k).trim().toLowerCase()).filter(Boolean);
    const mapped = keys.map((k) => {
      const resolved = KEY_NAMES[k] || (k.length === 1 ? k.toUpperCase() : k);
      const found = lib.Key[resolved];
      if (!found) throw new Error("Unknown key " + k);
      return found;
    });
    await lib.keyboard.pressKey(...mapped);
    await lib.keyboard.releaseKey(...mapped);
    return { ok: true, via: "nut" };
  }
  if (name === "open_app") {
    const app = String(args.name || "").replace(/["\r\n]/g, "").slice(0, 120);
    if (!app) return { ok: false, error: "Missing application name." };
    if (process.platform === "win32") {
      spawn("cmd.exe", ["/c", "start", "", app], { detached: true, stdio: "ignore", windowsHide: true }).unref();
    } else {
      spawn(app, [], { detached: true, stdio: "ignore" }).unref();
    }
    return { ok: true, via: "shell" };
  }
  if (name === "browser_navigate") {
    return ctx.navigate(String(args.url || ""));
  }
  return { ok: false, error: "Unsupported action " + name };
}

module.exports = { perform, loadNut };
