/**
 * Website copy and the desktop chat computer-use transcript.
 *   NODE_PATH=/path/to/node_modules node tests/computer_surface.cjs http://127.0.0.1:8000
 */
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8000";
const failures = [];

function check(name, ok, detail) {
  if (!ok) failures.push(name + (detail ? ": " + detail : ""));
  console.log((ok ? "PASS" : "FAIL") + " " + name + (detail ? " — " + detail : ""));
}

function showChat(page) {
  return page.evaluate(() => {
    document.getElementById("landing").classList.remove("open");
    document.getElementById("auth-screen").style.display = "none";
    document.getElementById("chat-screen").style.display = "flex";
  });
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const web = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await web.goto(base + "/", { waitUntil: "domcontentloaded" });
    await web.waitForSelector("#landing.open");
    const faq = await web.locator("#ld-faq").evaluate((el) => el.textContent || "");
    const pricing = await web.locator("#ld-pricing").innerText();
    const links = await web.locator('a[href="/desktop/download"]').count();
    check("website says the desktop app is not publicly released", /desktop app is not publicly released/i.test(faq) && /Computer use is not included/i.test(faq));
    check("public pricing does not sell Pilot or Commander", !/Pilot/.test(pricing) && !/Commander/.test(pricing) && !/\$29/.test(pricing) && !/\$99/.test(pricing));
    check("public page does not link the desktop download", links === 0);

    const download = await web.request.get(base + "/desktop/download");
    const bytes = await download.body();
    const isZip = bytes.length >= 2 && bytes[0] === 0x50 && bytes[1] === 0x4b;
    check("desktop download does not serve a zip", download.status() === 404 && !isZip, String(download.status()));

    await showChat(web);
    await web.evaluate(() => window.__daedalusRunComputer({ task: "open the calculator", conversation_id: 1 }));
    const webReply = await web.locator(".msg.ai .body").last().innerText();
    check("website chat points at the desktop app", /desktop app/i.test(webReply) && !/\/desktop\/download/.test(webReply));

    const desk = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await desk.addInitScript(() => {
      window.daedalusDesktop = {
        available: true,
        onStep(cb) { this._step = cb; },
        onConfirm(cb) { this._confirm = cb; },
        run(payload) {
          window.__cu = payload;
          const self = this;
          return new Promise((resolve) => {
            self._finish = resolve;
            if (self._step) self._step({ kind: "perceive", ms: 6, text: "Read 4 elements." });
            if (self._confirm) self._confirm({ summary: "Open the calculator?" });
          });
        },
        stop() { return Promise.resolve({ ok: true }); },
        answerConfirm(ok) {
          if (this._finish) {
            this._finish({
              summary: ok ? "Opened the calculator." : "Denied.",
              steps: [{ kind: "perceive", ms: 6, text: "Read 4 elements." }],
              stopped: !ok,
            });
          }
          return Promise.resolve({ ok: true });
        },
      };
    });
    await desk.goto(base + "/", { waitUntil: "domcontentloaded" });
    await showChat(desk);
    const running = desk.evaluate(() => window.__daedalusRunComputer({
      task: "open the calculator on this computer",
      model: "daedalus-sol",
      conversation_id: 7,
      history: [{ role: "user", content: "open the browser" }, { role: "assistant", content: "Opened the browser." }],
    }));
    await desk.waitForSelector(".cu-step");
    check("stop control is visible during the turn", (await desk.locator("#send-btn").innerText()).indexOf("Stop") !== -1);
    await desk.screenshot({ path: "/opt/cursor/artifacts/computer-chat.png" });
    const payload = await desk.evaluate(() => window.__cu);
    check("chat passes the task and earlier turns", payload && payload.task.indexOf("calculator") !== -1 && payload.history.length === 2 && payload.model === "daedalus-sol");
    await desk.locator(".cu-confirm button", { hasText: "Allow" }).click();
    await running;
    const answer = await desk.locator(".msg.ai .body").last().innerText();
    const step = await desk.locator(".cu-step").innerText();
    check("final answer lands in the same message", /Opened the calculator/.test(answer));
    check("steps stay inline", /perceive/.test(step) && /6ms/.test(step));
    check("stop control clears after the turn", (await desk.locator("#send-btn").innerText()).indexOf("Send") !== -1);
  } finally {
    await browser.close();
  }
  if (failures.length) {
    console.log("computer surface tests failed: " + failures.join("; "));
    process.exit(1);
  }
  console.log("computer surface tests passed");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
