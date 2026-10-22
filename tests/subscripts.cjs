/**
 * Parenthetical subscripts with spaces or long labels render as <sub>, not raw v_(...).
 *   node tests/subscripts.cjs
 */
const fs = require("fs");
const path = require("path");

const html = fs.readFileSync(path.join(__dirname, "..", "templates", "index.html"), "utf8");
const start = html.indexOf("function renderParenSubscripts");
const end = html.indexOf("\n    function ", start + 10);
if (start < 0 || end < 0) {
  console.log("FAIL renderParenSubscripts not found");
  process.exit(1);
}
const render = new Function(html.slice(start, end) + "\nreturn renderParenSubscripts;")();

function check(name, ok, detail) {
  if (!ok) {
    console.log("FAIL " + name + (detail ? " — " + detail : ""));
    process.exitCode = 1;
    return;
  }
  console.log("PASS " + name);
}

const both = render("v_(max ,NY-LA) and d_(centre-to-chord)");
check("spaced label", both.includes("<sub>max ,NY-LA</sub>"), both);
check("long label", both.includes("<sub>centre-to-chord</sub>"), both);
check("short label", render("v_max").includes("<sub>max</sub>"), render("v_max"));
if (process.exitCode) process.exit(process.exitCode);
console.log("subscript checks passed");
