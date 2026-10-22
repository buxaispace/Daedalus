"use strict";

function boundsText(bounds) {
  return (bounds || []).map((n) => Math.round(Number(n) || 0)).join(",");
}

function changed(prev, next) {
  return prev.name !== next.name || prev.value !== next.value || boundsText(prev.bounds) !== boundsText(next.bounds) || prev.role !== next.role;
}

function lineFor(el) {
  return el.id + " " + (el.role || "element") + " " + JSON.stringify(el.name || "") + " value=" + JSON.stringify(el.value || "") + " bounds=" + boundsText(el.bounds);
}

function diffElements(prevList, nextList) {
  const prev = new Map((prevList || []).map((el) => [el.key || el.id, el]));
  const next = new Map((nextList || []).map((el) => [el.key || el.id, el]));
  const lines = [];
  for (const [key, el] of next) {
    const old = prev.get(key);
    if (!old) lines.push("ADDED " + lineFor(el));
    else if (changed(old, el)) lines.push("CHANGED " + el.id + " value " + JSON.stringify(old.value || "") + " -> " + JSON.stringify(el.value || "") + " bounds " + boundsText(old.bounds) + " -> " + boundsText(el.bounds));
  }
  for (const [key, el] of prev) {
    if (!next.has(key)) lines.push("REMOVED " + (el.role || "element") + " " + JSON.stringify(el.name || ""));
  }
  return lines.slice(0, 80);
}

function publicElements(elements) {
  return (elements || []).map((el) => ({
    id: el.id,
    role: el.role || "",
    name: el.name || "",
    value: el.value || "",
    bounds: el.bounds || [0, 0, 0, 0],
  }));
}

function formatElementList(elements) {
  const rows = publicElements(elements);
  if (!rows.length) return "ELEMENT LIST: empty";
  return "ELEMENT LIST:\n" + rows.map((el) => lineFor(el)).join("\n");
}

module.exports = { diffElements, publicElements, formatElementList };
