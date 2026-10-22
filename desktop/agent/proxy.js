"use strict";

async function streamTurn(options) {
  const started = Date.now();
  const origin = String(options.origin || "").replace(/\/$/, "");
  const response = await fetch(origin + "/agent/turn", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + options.token,
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({
      messages: options.messages || [],
      tools: options.tools || [],
      model: options.model || undefined,
      stream: true,
    }),
  });
  if (!response.ok) {
    const detail = await response.text();
    const err = new Error(detail.slice(0, 500) || ("HTTP " + response.status));
    err.status = response.status;
    throw err;
  }
  if (!response.body || !response.body.getReader) {
    throw new Error("The model proxy did not return a stream.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let firstTokenAt = null;
  const calls = new Map();
  let content = "";
  let usage = null;
  while (true) {
    if (options.shouldStop && options.shouldStop()) {
      try { await reader.cancel(); } catch (e) { /* already closed */ }
      break;
    }
    const chunk = await reader.read();
    if (chunk.done) break;
    buf += decoder.decode(chunk.value, { stream: true });
    let splitAt = buf.indexOf("\n\n");
    while (splitAt !== -1) {
      const block = buf.slice(0, splitAt);
      buf = buf.slice(splitAt + 2);
      for (const line of block.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        const data = line.slice(6).trim();
        if (!data || data === "[DONE]") continue;
        let json;
        try { json = JSON.parse(data); } catch (e) { continue; }
        if (json.error) throw new Error(json.error);
        if (json.daedalus_usage) { usage = json.daedalus_usage; continue; }
        const delta = json.choices && json.choices[0] && json.choices[0].delta;
        if (!delta) continue;
        if (firstTokenAt == null && (delta.content || (delta.tool_calls && delta.tool_calls.length))) firstTokenAt = Date.now();
        if (typeof delta.content === "string") content += delta.content;
        for (const toolCall of delta.tool_calls || []) {
          const index = toolCall.index || 0;
          if (!calls.has(index)) calls.set(index, { id: "", name: "", arguments: "" });
          const current = calls.get(index);
          if (toolCall.id) current.id = toolCall.id;
          if (toolCall.function && toolCall.function.name) current.name += toolCall.function.name;
          if (toolCall.function && toolCall.function.arguments) current.arguments += toolCall.function.arguments;
        }
      }
      splitAt = buf.indexOf("\n\n");
    }
  }
  const toolCalls = Array.from(calls.entries()).sort((a, b) => a[0] - b[0]).map((entry, index) => {
    const current = entry[1];
    let args = {};
    try { args = current.arguments ? JSON.parse(current.arguments) : {}; }
    catch (e) { args = {}; }
    return { id: current.id || ("call_" + index), name: current.name, args: args };
  });
  return {
    content: content,
    toolCalls: toolCalls,
    usage: usage,
    latencyMs: Date.now() - started,
    firstTokenMs: firstTokenAt ? firstTokenAt - started : Date.now() - started,
  };
}

module.exports = { streamTurn };
