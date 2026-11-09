#!/usr/bin/env node
"use strict";
const assert = require("assert");
const present = require("../static/present.js");

const table = [
  "| File | Project | Owner | Version |",
  "| --- | --- | --- | --- |",
  "| north.md | Northglass | Tess | 2.8.1 |",
  "| south.md | Southglass | Uma | 1.4.0 |",
  "| notes | <script>alert(1)</script> | a · b | 1 |"
].join("\n");
const html = present.renderMarkdownTables(present.escapeHtml(table));
assert.ok(html.includes("<table>"), html);
assert.ok(html.includes("<th>File</th>") && html.includes("<th>Owner</th>"), html);
assert.ok(html.includes("<td>Northglass</td>") && html.includes("<td>Uma</td>"), html);
assert.ok(html.includes("&lt;script&gt;alert(1)&lt;/script&gt;"), html);
assert.ok(!html.includes("<script>"), html);
assert.ok(!html.includes("•"), html);

const headerless = "| Northglass | Tess |\n| Southglass | Uma |";
const plain = present.renderMarkdownTables(headerless);
assert.ok(plain.includes("<td>Northglass</td>") && plain.includes("<td>Uma</td>"), plain);
assert.ok(!plain.includes("<th>"), plain);

const ran = present.presentRanBlock(
  "<!--RAN_STATUS:ok-->\nRan **python** (ok).\n\n```python\nprint(1)\n```\n<!--RAN_OUTPUT-->\nGrand total: $68.85\n<!--/RAN_OUTPUT-->\n",
  function (code) { return "CODE:" + code; }
);
assert.ok(ran.indexOf("Grand total: $68.85") < ran.indexOf("<details"), ran);
assert.ok(ran.includes('class="ran-result"'), ran);
assert.ok(ran.includes("<summary>Code</summary>"), ran);
assert.ok(!ran.includes("<summary>Ran code</summary>"), ran);
assert.ok(!ran.includes(">text<"), ran);
assert.ok(ran.includes("```python"), ran);

const failed = present.presentRanBlock("<!--RAN_STATUS:error-->\nRan **python** (error).\n\n```python\nraise SystemExit(1)\n```\n<!--RAN_OUTPUT-->\nbad\n<!--/RAN_OUTPUT-->", function () { return ""; });
assert.ok(failed.includes("<summary>Code (error)</summary>"), failed);
assert.ok(failed.includes("bad"), failed);

const generated = present.presentRanBlock("```python\nprint(1)\n```", function (code) { return code; });
assert.ok(generated.startsWith("<details"), generated);
assert.ok(generated.includes("<summary>Code</summary>"), generated);
assert.ok(!generated.includes("ran-result"), generated);

console.log("PASS presentation");
