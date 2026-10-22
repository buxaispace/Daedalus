"use strict";

const { diffElements, formatElementList } = require("./diff");
const { stabilizeIds } = require("./perceive");
const { needsConfirm, describeAction } = require("./confirm");
const { perform, loadNut } = require("./act");
const { streamTurn } = require("./proxy");

const state = { stop: false, running: false, userStop: false };

function requestStop() {
  state.stop = true;
  state.userStop = true;
}

function isStopped() {
  return state.stop;
}

function assistantToolCalls(toolCalls) {
  return toolCalls.map((call) => ({
    id: call.id,
    type: "function",
    function: { name: call.name, arguments: JSON.stringify(call.args || {}) },
  }));
}

function priorTurns(history) {
  if (!Array.isArray(history)) return [];
  const turns = [];
  for (let i = 0; i < history.length && turns.length < 8; i += 1) {
    const row = history[i];
    if (!row || (row.role !== "user" && row.role !== "assistant")) continue;
    const content = String(row.content || "").replace(/^<!--COMPUTER_USE-->\s*/, "").slice(0, 4000);
    if (content) turns.push({ role: row.role, content: content });
  }
  return turns;
}

async function runTask(options) {
  loadNut();
  state.stop = false;
  state.userStop = false;
  state.running = true;
  const steps = [];
  let summary = "";
  const log = function (row) {
    steps.push(row);
    if (row && row.kind === "done" && row.text) summary = String(row.text);
    if (options.log) options.log(row);
  };
  const messages = priorTurns(options.history);
  let lastElements = [];
  const idByKey = new Map();
  let map = null;
  let seeded = false;
  let wantShot = false;
  let step = 0;
  try {
    while (!state.stop && step < 40) {
      step += 1;
      const stepStarted = Date.now();
      if (!seeded || wantShot) {
        const perceivedAt = Date.now();
        const snap = await options.perceive();
        stabilizeIds(snap.elements, idByKey);
        const perceiveMs = Date.now() - perceivedAt;
        const needShot = wantShot || snap.unhelpful || !snap.elements.length;
        let content = formatElementList(snap.elements);
        if (!seeded) content = "Task: " + options.task + "\n\n" + content;
        if (needShot) {
          const shotAt = Date.now();
          const shot = await options.screenshot();
          map = shot.map;
          const note = "Screenshot fallback " + shot.map.imageWidth + "x" + shot.map.imageHeight
            + ". Screenshot pixels map to the screen with scaleX " + shot.map.scaleX.toFixed(3)
            + " scaleY " + shot.map.scaleY.toFixed(3)
            + " origin " + shot.map.originX + "," + shot.map.originY + ".";
          content = content + "\n" + note;
          messages.push({
            role: "user",
            content: [
              { type: "text", text: content },
              { type: "image_url", image_url: { url: shot.dataUrl } },
            ],
          });
          log({ step: step, kind: "screenshot", ms: Date.now() - shotAt, text: note + " Perceive " + perceiveMs + "ms." });
        } else if (!seeded) {
          messages.push({ role: "user", content: content });
          log({ step: step, kind: "perceive", ms: perceiveMs, text: "Read " + snap.elements.length + " elements (" + snap.source + ") in " + perceiveMs + "ms." });
        }
        lastElements = snap.elements;
        seeded = true;
        wantShot = false;
      }
      if (state.stop) break;
      const turn = await streamTurn({
        origin: options.origin,
        token: options.token,
        model: options.model,
        messages: messages,
        tools: options.tools || [],
        shouldStop: isStopped,
      });
      log({
        step: step,
        kind: "model",
        ms: turn.latencyMs,
        text: "Model " + turn.latencyMs + "ms, first token " + turn.firstTokenMs + "ms, " + turn.toolCalls.length + " action" + (turn.toolCalls.length === 1 ? "" : "s") + ".",
      });
      if (!turn.toolCalls.length) {
        log({ step: step, kind: "done", ms: Date.now() - stepStarted, text: (turn.content || "No further actions.").slice(0, 400) });
        break;
      }
      messages.push({ role: "assistant", content: turn.content || null, tool_calls: assistantToolCalls(turn.toolCalls) });
      for (const call of turn.toolCalls) {
        if (state.stop) {
          messages.push({ role: "tool", tool_call_id: call.id, content: "Stopped by the user." });
          break;
        }
        if (call.name === "done") {
          log({ step: step, kind: "done", ms: Date.now() - stepStarted, text: String((call.args && call.args.summary) || "Done.").slice(0, 400) });
          messages.push({ role: "tool", tool_call_id: call.id, content: "Finished." });
          state.stop = true;
          break;
        }
        if (call.name === "screenshot") {
          wantShot = true;
          messages.push({ role: "tool", tool_call_id: call.id, content: "Screenshot will be attached before the next decision." });
          log({ step: step, kind: "screenshot", ms: 0, text: "Model asked for a screenshot." });
          continue;
        }
        const element = lastElements.find((el) => el.id === (call.args && call.args.id));
        if (needsConfirm(call, element)) {
          const allowed = await options.confirm(describeAction(call, element));
          if (!allowed || state.stop) {
            messages.push({ role: "tool", tool_call_id: call.id, content: "User denied this action." });
            log({ step: step, kind: "denied", ms: 0, text: "Confirmation denied for " + call.name + "." });
            continue;
          }
        }
        const actedAt = Date.now();
        let result;
        try {
          if (call.name.indexOf("mcp_") === 0 && options.mcp) result = await options.mcp(call.name, call.args);
          else result = await perform(call, {
            elements: lastElements,
            map: map,
            uiaScript: options.uiaScript,
            browserAct: options.browserAct,
            navigate: options.navigate,
          });
        } catch (err) {
          result = { ok: false, error: err.message };
        }
        const checkedAt = Date.now();
        const after = await options.perceive();
        stabilizeIds(after.elements, idByKey);
        const diff = diffElements(lastElements, after.elements);
        lastElements = after.elements;
        const payload = {
          result: result,
          changed: diff.length ? diff : ["No element changes."],
        };
        messages.push({ role: "tool", tool_call_id: call.id, content: JSON.stringify(payload).slice(0, 8000) });
        log({
          step: step,
          kind: result && result.ok === false ? "error" : "action",
          ms: Date.now() - actedAt,
          text: call.name + " " + JSON.stringify(call.args || {}).slice(0, 160)
            + " · act " + (checkedAt - actedAt) + "ms · check " + (Date.now() - checkedAt) + "ms · "
            + (diff[0] || "no element change")
            + (result && result.error ? " · " + result.error : ""),
        });
        if (after.unhelpful && !after.elements.length) wantShot = true;
      }
    }
    if (state.userStop) log({ step: step, kind: "stopped", ms: 0, text: "Stopped." });
    else if (step >= 40) log({ step: step, kind: "stopped", ms: 0, text: "Stopped after 40 steps." });
    const outcome = {
      summary: summary || (state.userStop ? "Stopped." : (step >= 40 ? "Stopped after 40 steps." : "Finished.")),
      steps: steps,
      stopped: !!state.userStop,
    };
    return outcome;
  } finally {
    state.running = false;
    state.stop = false;
    state.userStop = false;
  }
}

module.exports = { runTask, requestStop, isStopped, state, priorTurns };
