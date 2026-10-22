"use strict";

const SENSITIVE = /\b(purchase|buy|place order|checkout|pay now|add to cart|send|delete|remove|trash|erase|unsubscribe|discard|empty trash)\b/i;
const PAY_URL = /(checkout|paypal\.com|stripe\.com\/c\/pay|pay\.google|buy\.stripe)/i;

function needsConfirm(call, element) {
  const name = (call && call.name) || "";
  const args = (call && call.args) || {};
  if (name === "done" || name === "screenshot" || name === "move_mouse") return false;
  if (name === "browser_navigate" && PAY_URL.test(String(args.url || ""))) return true;
  if (name === "key_combo") {
    const keys = Array.isArray(args.keys) ? args.keys.join(" ") : String(args.keys || "");
    return /\b(delete|backspace)\b/i.test(keys);
  }
  if (name === "type" || name === "type_text" || name === "open_app" || name === "scroll" || name === "drag") return false;
  const label = [element && element.name, element && element.role, args.option].filter(Boolean).join(" ");
  return SENSITIVE.test(label);
}

function describeAction(call, element) {
  const name = (call && call.name) || "action";
  const label = (element && element.name) || (call.args && (call.args.option || call.args.url || call.args.name)) || (call.args && call.args.id) || "";
  return name + (label ? " \"" + String(label).slice(0, 80) + "\"" : "") + ". This can purchase, send, or delete. Continue?";
}

module.exports = { needsConfirm, describeAction };
