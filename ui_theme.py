"""DRIVEGUARD AI - colours, fonts, gradient background, glass cards and icons."""
import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

# ---------- Colours ----------
NAVY = "#102C50"
OCEAN = "#174775"
STEEL = "#21618A"
CYAN = "#24C6D2"
AQUA = "#45DDE0"
SOFT_BLUE = "#79BDF5"
WHITE = "#FFFFFF"
TEXT_DIM = "#B7CCE0"
TEXT_FAINT = "#8AA7C4"
IDLE_GREY = "#8FA6BF"
PANEL = "#12365E"          # used to blend small pills and chips

# Safety colours (only used for safety information)
GREEN = "#35D07F"
YELLOW = "#F7E066"
AMBER = "#F5B83D"
ORANGE = "#FF9F43"
ORANGE_DEEP = "#FF7A30"
RED = "#FF4D5E"

# ---------- Fonts (all ship with Windows 10/11) ----------
FONT_UI = "Segoe UI"
FONT_UI_BOLD = "Segoe UI Semibold"
FONT_NUM = "Bahnschrift"


def hex_to_rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def mix(color, base, amount):
    """Blend 'color' into 'base'. amount=0.2 means 20% color and 80% base."""
    a, b = hex_to_rgb(color), hex_to_rgb(base)
    return "#%02x%02x%02x" % tuple(int(a[i] * amount + b[i] * (1 - amount)) for i in range(3))


def make_background(w, h):
    """Deep navy -> ocean -> steel blue gradient with a soft cyan glow."""
    c0, c1, c2 = (np.array(hex_to_rgb(c), dtype=np.float32) for c in (NAVY, OCEAN, STEEL))
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    t = (0.35 * x / max(w - 1, 1) + 0.65 * y / max(h - 1, 1))[..., None]
    img = np.where(t < 0.5, c0 + (c1 - c0) * (t / 0.5), c1 + (c2 - c1) * ((t - 0.5) / 0.5))

    gx, gy, sigma = w * 0.82, h * 0.18, max(w, h) * 0.28
    glow = np.exp(-(((x - gx) ** 2 + (y - gy) ** 2) / (2 * sigma ** 2)))[..., None]
    img = img + glow * np.array(hex_to_rgb(CYAN), dtype=np.float32) * 0.16
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def rounded_mask(w, h, r):
    """Smooth (anti-aliased) rounded rectangle mask."""
    s = 3
    mask = Image.new("L", (w * s, h * s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * s - 1, h * s - 1), radius=r * s, fill=255)
    return mask.resize((w, h), Image.Resampling.LANCZOS)


def render_chrome(size, cards, glows=()):
    """
    Draws the whole background picture: gradient, shadows, glows and glass cards.
    cards: list of dicts with box, radius, a_top, a_bot, border, border_alpha (and optional tint)
    glows: list of (box, radius, colour)
    """
    w, h = size
    img = make_background(w, h)

    # Soft shadows under all cards (one blur for all of them)
    shadow = Image.new("L", size, 0)
    for c in cards:
        x0, y0, x1, y1 = c["box"]
        shadow.paste(rounded_mask(x1 - x0, y1 - y0, c["radius"]), (x0, y0 + 8))
    shadow = shadow.filter(ImageFilter.GaussianBlur(12)).point(lambda v: int(v * 0.45))
    img = Image.composite(Image.new("RGB", size, (4, 16, 34)), img, shadow)

    # Coloured glow behind chosen cards (the camera panel)
    for box, radius, colour in glows:
        x0, y0, x1, y1 = box
        glow = Image.new("L", size, 0)
        glow.paste(rounded_mask(x1 - x0, y1 - y0, radius), (x0, y0))
        glow = glow.filter(ImageFilter.GaussianBlur(14)).point(lambda v: int(v * 0.5))
        img = Image.composite(Image.new("RGB", size, hex_to_rgb(colour)), img, glow)

    # Glass cards: translucent fill (lighter at the top) plus a thin bright border
    base = img.convert("RGBA")
    for c in cards:
        x0, y0, x1, y1 = c["box"]
        cw, ch = x1 - x0, y1 - y0
        if cw < 8 or ch < 8:
            continue
        mask = rounded_mask(cw, ch, c["radius"])

        grad = np.linspace(c["a_top"], c["a_bot"], ch, dtype=np.float32)[:, None]
        alpha = (grad * np.asarray(mask, dtype=np.float32)).astype(np.uint8)
        fill = Image.new("RGBA", (cw, ch), c.get("tint", (255, 255, 255)) + (0,))
        fill.putalpha(Image.fromarray(alpha))
        base.alpha_composite(fill, (x0, y0))

        inner = Image.new("L", (cw, ch), 0)
        inner.paste(rounded_mask(cw - 2, ch - 2, max(c["radius"] - 1, 1)), (1, 1))
        ring = ImageChops.subtract(mask, inner).point(lambda v: int(v * c["border_alpha"]))
        border = Image.new("RGBA", (cw, ch), hex_to_rgb(c["border"]) + (0,))
        border.putalpha(ring)
        base.alpha_composite(border, (x0, y0))

    return base.convert("RGB")


def make_icon(name, size, color):
    """Draws a simple, clean icon (drawn big, then shrunk for smooth edges)."""
    S = size * 4
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    lw = max(3, S // 11)

    def q(*v):
        return tuple(int(x * S) for x in v)

    if name == "wheel":
        d.ellipse(q(0.1, 0.1, 0.9, 0.9), outline=color, width=lw)
        d.ellipse(q(0.38, 0.38, 0.62, 0.62), fill=color)
        d.line(q(0.1, 0.5, 0.38, 0.5), fill=color, width=lw)
        d.line(q(0.62, 0.5, 0.9, 0.5), fill=color, width=lw)
        d.line(q(0.5, 0.62, 0.5, 0.9), fill=color, width=lw)
    elif name == "eye":
        d.ellipse(q(0.08, 0.28, 0.92, 0.72), outline=color, width=lw)
        d.ellipse(q(0.38, 0.38, 0.62, 0.62), fill=color)
    elif name == "head":
        d.ellipse(q(0.32, 0.1, 0.68, 0.46), outline=color, width=lw)
        d.arc(q(0.15, 0.55, 0.85, 1.25), 180, 360, fill=color, width=lw)
    elif name == "gaze":
        d.ellipse(q(0.2, 0.2, 0.8, 0.8), outline=color, width=lw)
        d.ellipse(q(0.42, 0.42, 0.58, 0.58), fill=color)
        for a, b, c, e in ((0.5, 0.02, 0.5, 0.2), (0.5, 0.8, 0.5, 0.98),
                           (0.02, 0.5, 0.2, 0.5), (0.8, 0.5, 0.98, 0.5)):
            d.line(q(a, b, c, e), fill=color, width=lw)
    elif name == "phone":
        d.rounded_rectangle(q(0.26, 0.06, 0.74, 0.94), radius=int(S * 0.1), outline=color, width=lw)
        d.line(q(0.42, 0.8, 0.58, 0.8), fill=color, width=lw)
    elif name == "mouth":
        d.ellipse(q(0.25, 0.12, 0.75, 0.88), outline=color, width=lw)
        d.ellipse(q(0.38, 0.34, 0.62, 0.66), fill=color)
    elif name == "dashboard":
        for a, b in ((0.12, 0.12), (0.54, 0.12), (0.12, 0.54), (0.54, 0.54)):
            d.rounded_rectangle(q(a, b, a + 0.34, b + 0.34), radius=int(S * 0.06), fill=color)
    elif name == "chart":
        for i, top in enumerate((0.55, 0.3, 0.15)):
            x = 0.16 + i * 0.26
            d.rounded_rectangle(q(x, top, x + 0.18, 0.9), radius=int(S * 0.04), fill=color)
    elif name == "bell":
        d.arc(q(0.22, 0.12, 0.78, 0.72), 180, 360, fill=color, width=lw)
        d.line(q(0.22, 0.42, 0.14, 0.78), fill=color, width=lw)
        d.line(q(0.78, 0.42, 0.86, 0.78), fill=color, width=lw)
        d.line(q(0.14, 0.78, 0.86, 0.78), fill=color, width=lw)
        d.ellipse(q(0.42, 0.84, 0.58, 0.98), fill=color)
    elif name == "gear":
        d.ellipse(q(0.28, 0.28, 0.72, 0.72), outline=color, width=lw)
        for k in range(8):
            ang = math.radians(k * 45)
            cs, sn = math.cos(ang), math.sin(ang)
            d.line(q(0.5 + 0.3 * cs, 0.5 + 0.3 * sn, 0.5 + 0.44 * cs, 0.5 + 0.44 * sn),
                   fill=color, width=lw)
    elif name == "info":
        d.ellipse(q(0.1, 0.1, 0.9, 0.9), outline=color, width=lw)
        d.line(q(0.5, 0.44, 0.5, 0.72), fill=color, width=lw)
        d.ellipse(q(0.46, 0.26, 0.54, 0.34), fill=color)
    elif name == "shield":
        pts = [(0.5, 0.08), (0.86, 0.22), (0.82, 0.6), (0.5, 0.94), (0.18, 0.6), (0.14, 0.22), (0.5, 0.08)]
        d.line([(x * S, y * S) for x, y in pts], fill=color, width=lw, joint="curve")
        d.line(q(0.34, 0.5, 0.46, 0.62), fill=color, width=lw)
        d.line(q(0.46, 0.62, 0.68, 0.36), fill=color, width=lw)
    elif name == "camera":
        d.rounded_rectangle(q(0.08, 0.24, 0.92, 0.82), radius=int(S * 0.1), outline=color, width=lw)
        d.ellipse(q(0.34, 0.37, 0.66, 0.69), outline=color, width=lw)
        d.rectangle(q(0.3, 0.14, 0.5, 0.24), fill=color)

    elif name == "cup":
        pts = [(0.2, 0.2), (0.7, 0.2), (0.64, 0.88), (0.26, 0.88), (0.2, 0.2)]
        d.line([(x * S, y * S) for x, y in pts], fill=color, width=lw, joint="curve")
        d.arc(q(0.6, 0.3, 0.92, 0.7), 270, 90, fill=color, width=lw)
    elif name == "cigarette":
        d.rounded_rectangle(q(0.08, 0.58, 0.72, 0.74), radius=int(S * 0.04), outline=color, width=lw)
        d.rectangle(q(0.72, 0.58, 0.9, 0.74), fill=color)
        d.line(q(0.5, 0.45, 0.58, 0.32), fill=color, width=lw)
        d.line(q(0.62, 0.38, 0.7, 0.22), fill=color, width=lw)
    elif name == "belt":
        d.line(q(0.22, 0.1, 0.78, 0.9), fill=color, width=int(lw * 1.8))
        d.rounded_rectangle(q(0.55, 0.62, 0.85, 0.86), radius=int(S * 0.05), outline=color, width=lw)

    return img.resize((size, size), Image.Resampling.LANCZOS)