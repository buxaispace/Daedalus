"""Free 1.0 and Plus 1.1 stay on their own models, and the public copy matches that."""
import inspect
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main
from PIL import Image


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()

    high = main._model_kwargs(main.MODEL_PAID, "high")
    check("requested high effort is sent as high", high["extra_body"]["reasoning_effort"] == "high")
    check("codegen does not rewrite high", main.adjust_effort_for_codegen("high", "build a pendulum website") == "high")
    check("empty-output step down remains", '{"high": "medium", "medium": "low"}' in src or '{"high":"medium","medium":"low"}' in src)

    preview = "```html\n<html><body><canvas></canvas></body></html>\n```"
    check("preview words cost 1", main.request_cost("plus", "build a pendulum preview canvas website") == 1)
    check("a generated preview costs 2 on plus", main.request_cost("plus", "hello", preview) == main.PLUS_HEAVY_COST)
    check("a generated preview stays 1 on free", main.request_cost("free", "preview", preview) == 1)
    check("daily pool default is 25", '_env_int("FREE_DAILY_LIMIT", 25)' in src)
    check("weekly pool default is 400", '_env_int("PLUS_WEEKLY_LIMIT", 400)' in src)

    cascade = inspect.getsource(main._call_llm_cascade)
    check("free text does not list the vision model unconditionally", "[MODEL_FREE, VISION_MODEL] if _messages_include_image(messages)" in cascade)
    check("image turns can use the vision model", main._messages_include_image([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,aa"}}]}]))
    check("plain text is not an image turn", not main._messages_include_image([{"role": "user", "content": "build a preview"}]))
    check("qwen is not labeled as the latest tier", not main._answers_as_latest(main.VISION_MODEL))
    check("vision answers are labeled Vision", main.public_model_label(main.VISION_MODEL) == "Daedalus Vision")
    check("a 1.0 qwen answer is labeled Vision", main.served_brand("1.0", [main.VISION_MODEL]) == "Daedalus Vision")
    check("a 1.1 answer stays 1.1", main.served_brand("1.1", [main.MODEL_PAID]) == "Daedalus 1.1")

    check("1.1 review is not turned off by the legacy flag", "is_legacy_11(user_plan, model) or version in" not in src)
    check("pilot and commander still skip the checklist", 'if version in ("sol", "astra"):\n            review_pol["enabled"] = False' in src)
    chat = inspect.getsource(main.chat)
    check("free repairs use the free model", "repair_model" in chat and "call_llm_with_failover, repair_model," in chat)

    fix = inspect.getsource(main.fix_preview)
    check("preview fix charges usage", "usage_charge" in fix and "usage_refund" in fix)
    check("preview fix can stay on the free model", "MODEL_FREE" in fix and 'tier = MODEL_FREE, ""' in fix or "active_model, tier = MODEL_FREE, \"\"" in fix)
    check("preview fix strict-routes paid tiers", "STRICT_TIER.set" in fix)
    check("preview fix persists repaired html", "save_repaired_assistant_html" in fix)
    check("upload returns message_id", "message_id" in inspect.getsource(main.finish_ingested_upload_turn))
    check("client persists preview repairs", "persistRepairedPreview" in page)

    upload = inspect.getsource(main.finish_ingested_upload_turn)
    ingest = inspect.getsource(main.ingest_uploaded_attachment)
    check("plus uploads take the strict tier route", "STRICT_TIER.set" in upload and "answer_or_busy_retry" in upload)
    check("upload still saves the assistant reply", 'role="assistant"' in upload)
    check("upload stores a thumbnail marker", "image_thumb_marker" in ingest)

    computer = inspect.getsource(main.begin_computer_use_turn)
    check("computer use checks the plan before the desktop link", computer.index("computer_use_allowed") < computer.index("not desktop_flag"))
    check("desktop reply does not link a public download", "desktop app" in main.computer_use_website_reply() and "/desktop/download" not in main.computer_use_website_reply())
    check("upgrade reply does not name higher tiers", "Pilot" not in main.computer_use_upgrade_reply() and "Commander" not in main.computer_use_upgrade_reply())

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (12, 24, 48)).save(buf, format="PNG")
    marker = main.image_thumb_marker(buf.getvalue())
    stored = "[Image] shot.png\n" + marker + "\n<!--DAEDALUS_CTX_START-->secret fingerprints<!--DAEDALUS_CTX_END-->"
    visible = main.strip_hidden_ctx_for_ui(stored)
    check("thumbnail is stored", marker.startswith("<!--DAEDALUS_THUMB:data:image/jpeg;base64,"))
    check("thumbnail stays out of the model text", "DAEDALUS_THUMB" not in main.strip_message_thumb(stored) and "secret fingerprints" in main.strip_message_thumb(stored).replace("<!--DAEDALUS_CTX_START-->", "").replace("<!--DAEDALUS_CTX_END-->", ""))
    check("history text drops the thumbnail and the hidden context", "DAEDALUS_THUMB" not in visible and "secret" not in visible and "[Image] shot.png" in visible)
    check("thumbnail can be read back", main.extract_message_thumb(stored).startswith("data:image/jpeg;base64,"))

    check("plans drop the 100 percent claim", "100% verified" not in page)
    check("plus lists 1.0 and 1.1", "Daedalus 1.0 and Daedalus 1.1 reasoning" in page)
    check("math copy matches the sandbox", "Math checked with code where possible" in page)
    check("live data is on the free plan card", page.index("Live news, stocks, crypto & weather") < page.index("Daedalus 1.0 and Daedalus 1.1 reasoning"))
    check("public faq does not link the desktop download", 'href="/desktop/download"' not in page)
    check("signup age checkbox stays", "I'm 13 or older and agree to the" in page and 'id="auth-agree"' in page)
    check("chat can show an inline thumbnail", "msg-shot" in page and "openImageLightbox" in page)

    terms = main._legal_terms()
    privacy = main._legal_privacy()
    refund = main._legal_refund()
    for label, doc in (("terms", terms), ("privacy", privacy)):
        check(label + " names AstroVectAI", "AstroVectAI" in doc and "OWNER LEGAL NAME" not in doc)
        check(label + " has no placeholders", "[PLACEHOLDER:" not in doc and 'class="ph"' not in doc)
        check(label + " keeps the prompt-log warning", "may log" in doc and "prompts" in doc)
        check(label + " says 13", "13" in doc)
        for vendor in ("Groq", "Render", "Stripe", "Cloudflare", "OpenAI", "Neon", "Anthropic", "graniteai"):
            check(label + " does not name " + vendor, vendor not in doc)
    check("terms still describe Cash App", "Cash App" in terms)
    check("terms state the free and plus pools", "25 messages" in terms and "400 messages" in terms)
    check("terms state the refund rule and 14 day notice", "no refunds" in terms.lower() and "14 days" in terms and "$50" in terms and "Florida" in terms)
    check("terms do not claim the operator is a minor", "is a minor" not in terms and "is a minor" not in privacy)
    check("contact address matches the app", "buxai@astrovect.online" in terms and "buxai@astrovect.online" in privacy and "contact@astrovect.online" not in terms)
    check("a site link does not swallow the comma", 'href="https://astrovect.online"' in terms and "astrovect.online," not in terms.split('href="https://astrovect.online"')[1][:40])
    check("refund page states no refunds", "no refunds" in refund.lower() and "[PLACEHOLDER:" not in refund and "Stripe" not in refund and "7 days" not in refund)
    rendered = main._render_legal("/terms", "Terms of Service", terms).body.decode()
    check("current legal nav quotes aria-current", 'aria-current="page"' in rendered)
    print("free plus tier tests passed")


if __name__ == "__main__":
    main_check()
