#!/usr/bin/env python3
"""Rendered mocks of the in-headset tablet (not live VR captures)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
W, H = 960, 640
BLACK = (14, 14, 14)
GRAY = (72, 72, 72)
PANEL = (24, 24, 24)
WHITE = (245, 245, 245)
MUTE = (210, 210, 210)


def font(size, bold=False):
    for name in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        p = Path(name)
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def round_rect(draw, box, r, fill):
    draw.rounded_rectangle(box, radius=r, fill=fill)


def pill(draw, box, text, f):
    round_rect(draw, box, 14, GRAY)
    x0, y0, x1, y1 = box
    draw.text((x0 + 10, y0 + 6), text, fill=WHITE, font=f)


def tablet(path, page, body_lines, buttons):
    im = Image.new("RGB", (W, H), (8, 8, 10))
    d = ImageDraw.Draw(im)
    # room backdrop
    d.rectangle((0, H - 80, W, H), fill=(28, 28, 32))
    round_rect(d, (80, 70, 880, 560), 36, BLACK)
    round_rect(d, (92, 82, 868, 548), 28, PANEL)
    logo = OUT.parent.parent / "assets" / "logo.png"
    if logo.exists():
        mark = Image.open(logo).convert("RGBA").resize((56, 56))
        im.paste(mark, (120, 100), mark)
    d.text((190, 110), "Daedalus", fill=WHITE, font=font(32, True))
    tabs = ["Chat", "Commands", "Room", "Stats", "Settings"]
    x = 120
    for t in tabs:
        box = (x, 170, x + 120, 206)
        round_rect(d, box, 12, WHITE if t == page else GRAY)
        d.text((x + 14, 176), t, fill=BLACK if t == page else WHITE, font=font(16, True))
        x += 132
    y = 230
    for line in body_lines:
        d.text((130, y), line, fill=MUTE if line.startswith("You:") else WHITE, font=font(18, False))
        y += 28
    bx = 130
    by = 470
    for label in buttons:
        pill(d, (bx, by, bx + 150, by + 40), label, font(15, True))
        bx += 164
    d.text((120, 590), "World-space tablet mock — not a live headset capture", fill=(120, 120, 120), font=font(14))
    im.save(path)


def hud(path):
    im = Image.new("RGB", (W, H), (6, 6, 8))
    d = ImageDraw.Draw(im)
    d.ellipse((80, 70, 150, 140), outline=WHITE, width=6)
    round_rect(d, (620, 60, 920, 150), 20, BLACK)
    d.text((640, 72), "Daedalus", fill=WHITE, font=font(20, True))
    d.text((640, 104), "Listening.", fill=MUTE, font=font(16))
    d.text((280, 500), "Night on this client. Want rain too?", fill=WHITE, font=font(20))
    d.text((80, 590), "World-space ring + notice + caption mock", fill=(120, 120, 120), font=font(14))
    im.save(path)


def main():
    tablet(
        OUT / "vr-tablet-chat.png",
        "Chat",
        [
            "You: Daedalus, save this look in slot 1",
            "Daedalus: Saved outfit 1.",
            "You: make it night",
            "Daedalus: Night on this client. Want rain too?",
        ],
        ["Mic", "Mute", "Stop TTS"],
    )
    tablet(
        OUT / "vr-tablet-room.png",
        "Room",
        [
            "Room ABC12",
            "Map forest",
            "Pat",
            "Alice  likely modded",
            "Bob",
        ],
        ["Report Alice", "Report Bob"],
    )
    hud(OUT / "vr-hud.png")
    print("wrote mocks")


if __name__ == "__main__":
    main()
