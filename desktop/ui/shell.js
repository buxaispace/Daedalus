(function () {
  var api = window.daedalus || null;
  var statusEl = document.getElementById("status");
  var logEl = document.getElementById("log");
  var startBtn = document.getElementById("start");
  var stopBtn = document.getElementById("stop");
  var taskEl = document.getElementById("task");
  var confirmEl = document.getElementById("confirm");
  var confirmText = document.getElementById("confirm-text");
  var running = false;

  function setRunning(on) {
    running = on;
    startBtn.disabled = on;
    stopBtn.disabled = !on;
    taskEl.disabled = on;
  }

  function addRow(row) {
    var line = document.createElement("div");
    line.className = "log-row " + (row.kind || "");
    var when = document.createElement("b");
    when.textContent = row.kind || "step";
    var ms = document.createElement("span");
    ms.className = "ms";
    ms.textContent = (row.ms || 0) + "ms";
    var text = document.createElement("span");
    text.textContent = row.text || "";
    line.appendChild(when);
    line.appendChild(ms);
    line.appendChild(text);
    logEl.appendChild(line);
    logEl.scrollTop = logEl.scrollHeight;
  }

  function applyStatus(status) {
    if (!status) return;
    if (!status.signedIn) {
      statusEl.textContent = "Sign in at astrovect.online with the same account.";
      startBtn.disabled = true;
      return;
    }
    if (!status.enabled) {
      statusEl.textContent = "Computer use is included with Pilot and Commander.";
      startBtn.disabled = true;
      return;
    }
    var usage = status.usage && status.usage.label ? " · " + status.usage.label : "";
    statusEl.textContent = status.label + " · " + status.model + usage;
    if (!running) startBtn.disabled = false;
  }

  document.getElementById("task-form").addEventListener("submit", function (event) {
    event.preventDefault();
    if (!api) return;
    var task = taskEl.value.trim();
    if (!task) return;
    setRunning(true);
    api.start(task).then(function (result) {
      setRunning(false);
      if (result && result.error) addRow({ kind: "error", ms: 0, text: result.error });
    }).catch(function (err) {
      setRunning(false);
      addRow({ kind: "error", ms: 0, text: err.message || String(err) });
    });
  });

  stopBtn.addEventListener("click", function () {
    if (api) api.stop();
    addRow({ kind: "stopped", ms: 0, text: "Stop requested." });
  });

  document.getElementById("confirm-allow").addEventListener("click", function () {
    confirmEl.classList.remove("open");
    if (api) api.answerConfirm(true);
  });
  document.getElementById("confirm-deny").addEventListener("click", function () {
    confirmEl.classList.remove("open");
    if (api) api.answerConfirm(false);
  });

  if (!api) {
    statusEl.textContent = "Open this window from the Daedalus app.";
    startBtn.disabled = true;
    return;
  }
  api.onLog(addRow);
  api.onStatus(function (status) {
    applyStatus(status);
    if (status.running === false) setRunning(false);
  });
  api.onConfirm(function (row) {
    confirmText.textContent = row.summary || "Allow this action?";
    confirmEl.classList.add("open");
  });
  api.refresh().then(applyStatus).catch(function () {
    statusEl.textContent = "Could not read the signed-in plan.";
  });
})();
