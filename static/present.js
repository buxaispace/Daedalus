/* Reply presentation: markdown tables and sandbox results. Cells and output are escaped by the caller or here. */
(function (root) {
  function escapeHtml(value) {
    return String(value || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function splitCells(line) {
    var s = String(line || "").trim();
    if (s.charAt(0) !== "|" || s.charAt(s.length - 1) !== "|") return null;
    var cells = s.slice(1, -1).split("|").map(function (cell) { return cell.trim(); });
    if (cells.length < 2) return null;
    return cells;
  }

  function isSeparator(cells) {
    return !!cells && cells.every(function (cell) { return /^:?-{3,}:?$/.test(cell); });
  }

  function inlineCell(escaped) {
    return String(escaped || "")
      .replace(/`([^`\n]+)`/g, '<code class="inline-code">$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  }

  function tableHtml(header, rows) {
    var width = Math.max(header ? header.length : 0, rows.reduce(function (n, row) { return Math.max(n, row.length); }, 0));
    function cells(row, tag) {
      var html = "";
      var i;
      for (i = 0; i < width; i++) html += "<" + tag + ">" + inlineCell(row[i] || "") + "</" + tag + ">";
      return html;
    }
    var head = header ? "<thead><tr>" + cells(header, "th") + "</tr></thead>" : "";
    var body = "<tbody>" + rows.map(function (row) { return "<tr>" + cells(row, "td") + "</tr>"; }).join("") + "</tbody>";
    return '<div class="md-table-wrap"><table>' + head + body + "</table></div>";
  }

  function renderMarkdownTables(escaped) {
    var lines = String(escaped || "").split("\n");
    var out = [];
    var i = 0;
    while (i < lines.length) {
      var first = splitCells(lines[i]);
      var second = i + 1 < lines.length ? splitCells(lines[i + 1]) : null;
      if (first && second && isSeparator(second)) {
        var rows = [];
        var j = i + 2;
        while (j < lines.length) {
          var row = splitCells(lines[j]);
          if (!row || isSeparator(row)) break;
          rows.push(row);
          j++;
        }
        out.push(tableHtml(first, rows));
        i = j;
        continue;
      }
      if (first && second && !isSeparator(first) && !isSeparator(second)) {
        var body = [first];
        var k = i + 1;
        while (k < lines.length) {
          var next = splitCells(lines[k]);
          if (!next || isSeparator(next)) break;
          body.push(next);
          k++;
        }
        if (body.length >= 2) {
          out.push(tableHtml(null, body));
          i = k;
          continue;
        }
      }
      out.push(lines[i]);
      i++;
    }
    return out.join("\n");
  }

  function presentRanBlock(inner, renderInner) {
    var text = String(inner || "");
    var statusMatch = text.match(/<!--RAN_STATUS:([a-z ]+)-->/);
    var status = statusMatch ? statusMatch[1] : "";
    var outputMatch = text.match(/<!--RAN_OUTPUT-->([\s\S]*?)<!--\/RAN_OUTPUT-->/);
    var output = outputMatch ? outputMatch[1].replace(/^\n/, "").replace(/\n$/, "") : "";
    var code = text
      .replace(/<!--RAN_STATUS:[^>]*-->\n?/g, "")
      .replace(/<!--RAN_OUTPUT-->[\s\S]*?<!--\/RAN_OUTPUT-->\n?/g, "");
    var summary = status ? (status === "ok" ? "Code" : "Code (" + status + ")") : "Code";
    var result = output
      ? '<div class="ran-result"><div class="ran-result-label">' + (status === "ok" ? "Result" : "Output") + '</div><pre class="ran-result-body">' + escapeHtml(output) + "</pre></div>"
      : "";
    var details = '<details class="ran-code"><summary>' + summary + '</summary><div class="ran-body">' + renderInner(code) + "</div></details>";
    return result + details;
  }

  var api = {
    escapeHtml: escapeHtml,
    renderMarkdownTables: renderMarkdownTables,
    presentRanBlock: presentRanBlock
  };
  root.DaedalusPresent = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
