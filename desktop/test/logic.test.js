"use strict";

const assert = require("assert");
const { scaleMap, imageToScreen } = require("../agent/scale");
const { diffElements, formatElementList } = require("../agent/diff");
const { needsConfirm } = require("../agent/confirm");
const { chooseSnapshot, stabilizeIds } = require("../agent/perceive");
const { priorTurns } = require("../agent/loop");

const map = scaleMap({ imageWidth: 1024, imageHeight: 576, screenWidth: 1920, screenHeight: 1080, originX: 0, originY: 0 });
assert.strictEqual(map.scaleX, 1920 / 1024);
const point = imageToScreen(map, 512, 288);
assert.strictEqual(point.x, Math.round(512 * map.scaleX));
assert.strictEqual(point.y, Math.round(288 * map.scaleY));

const before = [{ id: "e1", key: "k1", role: "edit", name: "To", value: "", bounds: [1, 2, 3, 4] }];
const after = [{ id: "e1", key: "k1", role: "edit", name: "To", value: "ada@example.com", bounds: [1, 2, 3, 4] }];
const diff = diffElements(before, after);
assert.ok(diff.length === 1 && diff[0].indexOf("CHANGED") === 0);
assert.ok(diff[0].indexOf("ada@example.com") !== -1);
assert.ok(formatElementList(after).indexOf("ELEMENT LIST") === 0);
assert.ok(formatElementList([]).indexOf("empty") !== -1);

assert.strictEqual(needsConfirm({ name: "click", args: { id: "e2" } }, { name: "Send", role: "button" }), true);
assert.strictEqual(needsConfirm({ name: "click", args: { id: "e3" } }, { name: "Save draft", role: "button" }), false);
assert.strictEqual(needsConfirm({ name: "key_combo", args: { keys: ["delete"] } }, null), true);
assert.strictEqual(needsConfirm({ name: "browser_navigate", args: { url: "https://checkout.stripe.com/c/pay/abc" } }, null), true);
assert.strictEqual(needsConfirm({ name: "type", args: { id: "e1", text: "hello" } }, { name: "Message" }), false);

const picked = chooseSnapshot(
  { elements: [], unhelpful: true, process: "Daedalus" },
  { elements: [{ id: "b1", role: "button", name: "Send", interactive: true }], canvasCoverage: 0 }
);
assert.strictEqual(picked.source, "browser");
assert.strictEqual(picked.elements.length, 1);

const canvas = chooseSnapshot(
  { elements: [], unhelpful: true, process: "" },
  { elements: [{ id: "b1", role: "button", name: "Play", interactive: true }], canvasCoverage: 0.8 }
);
assert.strictEqual(canvas.unhelpful, true);

const game = chooseSnapshot(
  { elements: [{ id: "e1", key: "a", role: "button", name: "Menu" }, { id: "e2", key: "b", role: "button", name: "Pause" }, { id: "e3", key: "c", role: "button", name: "Score" }], unhelpful: true, process: "Game" },
  { elements: [], canvasCoverage: 0 }
);
assert.strictEqual(game.source, "uia");
assert.strictEqual(game.unhelpful, true);

const idMap = new Map();
const first = [{ id: "e9", key: "runtime-a", source: "uia", role: "edit", name: "To" }, { id: "e3", key: "runtime-b", source: "uia", role: "button", name: "Send" }];
stabilizeIds(first, idMap);
const second = [{ id: "e1", key: "runtime-b", source: "uia", role: "button", name: "Send" }, { id: "e2", key: "runtime-a", source: "uia", role: "edit", name: "To", value: "ada" }];
stabilizeIds(second, idMap);
assert.strictEqual(first[0].id, "e1");
assert.strictEqual(second[1].id, "e1");
assert.strictEqual(second[0].id, "e2");
const browserEl = [{ id: "b4", key: "#send", source: "browser", role: "button", name: "Send" }];
stabilizeIds(browserEl, idMap);
assert.strictEqual(browserEl[0].id, "b4");

const turns = priorTurns([
  { role: "user", content: "open the browser" },
  { role: "assistant", content: "<!--COMPUTER_USE-->\nOpened it." },
  { role: "system", content: "ignore" },
]);
assert.strictEqual(turns.length, 2);
assert.strictEqual(turns[1].content, "Opened it.");

console.log("desktop logic tests passed");
