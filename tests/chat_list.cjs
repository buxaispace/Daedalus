#!/usr/bin/env node
"use strict";
const assert = require("assert");
const api = require("../static/chat-list.js");

function isoLocal(y, m, d, h) {
  return new Date(y, m - 1, d, h, 0, 0).toISOString();
}

const now = new Date(2026, 10, 9, 15, 0, 0);
assert.strictEqual(api.conversationGroupLabel(isoLocal(2026, 11, 9, 1), now), "Today");
assert.strictEqual(api.conversationGroupLabel(isoLocal(2026, 11, 8, 23), now), "Yesterday");
assert.strictEqual(api.conversationGroupLabel(isoLocal(2026, 11, 6, 12), now), "Previous 7 days");
assert.strictEqual(api.conversationGroupLabel(isoLocal(2026, 11, 2, 12), now), "Previous 7 days");
assert.strictEqual(api.conversationGroupLabel(isoLocal(2026, 10, 20, 12), now), "Older");
assert.strictEqual(api.conversationGroupLabel(isoLocal(2026, 9, 30, 12), now), "Older");
assert.strictEqual(api.conversationGroupLabel(isoLocal(2025, 10, 5, 12), now), "Older");
assert.strictEqual(api.conversationGroupLabel("", now), "Earlier");
assert.strictEqual(api.conversationGroupLabel(null, now), "Earlier");

assert.strictEqual(api.parseServerTime("2026-11-09T00:30:00"), Date.parse("2026-11-09T00:30:00Z"));
assert.strictEqual(api.parseServerTime("2026-11-09T00:30:00+00:00"), Date.parse("2026-11-09T00:30:00+00:00"));

const a = { id: 2, title: "Keep me", updated_at: isoLocal(2026, 11, 9, 9), temporary: false };
const b = { id: 3, title: "Temp", updated_at: isoLocal(2026, 11, 8, 9), temporary: true };
const c = { id: 1, title: "Also today", updated_at: isoLocal(2026, 11, 9, 2), temporary: false };
const groups = api.groupConversations([a, c, b], now);
assert.deepStrictEqual(groups.map((g) => g.label), ["Today", "Yesterday"]);
assert.deepStrictEqual(groups[0].items.map((item) => item.id), [2, 1]);
assert.strictEqual(groups[0].items[0], a);
assert.strictEqual(groups[1].items[0].temporary, true);
const older = { id: 9, title: "Archive", updated_at: isoLocal(2026, 9, 1, 12) };
const mixed = api.groupConversations([a, older], now);
assert.deepStrictEqual(mixed.map((g) => g.label), ["Today", "Older"]);
assert.strictEqual(api.groupConversations([], now).length, 0);

console.log("PASS chat list grouping");
