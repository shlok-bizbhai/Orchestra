"""Designed video looks for /make-ads, chosen per ad with "look" in 4_creative.json.

    storyboard  velvet and gold, a framed photo per product with a numbered name plate
    noir        cinematic black and gold, letterbox bars, numbered product cards
    pop         bold pink and yellow, big type, quick product cuts with labels
    chat        cream "how it works": a realistic phone with a WhatsApp chat, steps and a WhatsApp button

Every look reads the same kind of data (scenes with a "kind"), so nothing about a client is written here.
render.py calls build() for the HTML and render() for the frames; the voice and music are added by
render.add_audio as for every other ad. Products land on screen as the voice says their name (the
"cue" word, using the Edge voice's word timings), and every headline, button, name and contact line
sits inside the Reels/Shorts safe area (checked frame by frame after the render).
"""
import html as _html
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from PIL import Image

TOOLS = Path(__file__).resolve().parent
FONTS = (TOOLS.parent / "template" / "fonts").as_uri()
XF = .45            # crossfade between scenes, seconds
LEAD_IN = .15       # a product lands this long before its name is spoken (the pop-in takes a moment)
EDGE_SHIFT = .12    # Edge's word offsets run about 0.12 s ahead of the decoded audio (measured)
W, H = 540, 960     # layout size in CSS px; frames are taken at 2x (1080x1920)
# Reels/Shorts cover the top 14% (Sponsored label, account), the bottom 35% (caption, CTA bar, like/share
# icons) and about 6% at each side. Everything that matters sits inside this band.
SAFE = dict(top=H * .14, bottom=H * .65, left=W * .06, right=W * .94)

KINDS = {
    "storyboard": {"hook", "products", "benefits", "end"},
    "noir": {"hook", "products", "benefits", "end"},
    "pop": {"hook", "photo", "products", "benefits", "end"},
    "chat": {"hook", "chat", "step", "claim", "end"},
}
DEFAULT_DUR = {"hook": 2.6, "photo": 2.6, "benefits": 3.0, "end": 3.4, "chat": 2.6, "step": 2.8, "claim": 2.6}


def esc(text):
    return _html.escape(str(text), quote=False)


# ---------------------------------------------------------------- data checks
def validate(ad):
    """Problems with a look ad's data, as readable lines (empty when it is fine)."""
    look, problems = ad.get("look"), []
    if look not in KINDS:
        return [f"{ad['id']}: look must be one of {', '.join(KINDS)}, not {look!r}"]
    listed = set(ad.get("photos", []))
    scenes = ad.get("scenes") or []
    if not scenes or scenes[-1].get("kind") != "end":
        problems.append(f"{ad['id']}: the last scene must be the end card (kind 'end')")
    for i, sc in enumerate(scenes):
        kind, where = sc.get("kind"), f"{ad['id']} scene {i + 1}"
        if kind not in KINDS[look]:
            problems.append(f"{where}: kind {kind!r} is not used by the {look} look (use {', '.join(sorted(KINDS[look]))})")
            continue
        for p in scene_photos(sc):
            if p not in listed:
                problems.append(f"{where}: photo {p} is not in the ad's photos list")
        need = {"hook": ["headline"], "photo": ["headline", "photo"], "products": ["items"], "benefits": ["tiles"],
                "end": ["headline", "cta"], "chat": ["headline", "messages"], "step": ["headline"], "claim": ["big"]}[kind]
        problems += [f"{where} ({kind}): missing {k}" for k in need if not sc.get(k)]
        if kind == "products":
            for n, it in enumerate(sc.get("items", [])):
                if not it.get("name") or not it.get("photo"):
                    problems.append(f"{where} item {n + 1}: needs a name and a photo")
            if not 1 <= len(sc.get("items", [])) <= 5:
                problems.append(f"{where}: give 1 to 5 items")
        if kind == "benefits" and not 1 <= len(sc.get("tiles", [])) <= 4:
            problems.append(f"{where}: give 1 to 4 tiles")
    if look in ("storyboard", "noir", "pop") and not listed:
        problems.append(f"{ad['id']}: the {look} look shows product photos, so list some in photos")
    return problems


def scene_photos(sc):
    out = [sc["photo"]] if sc.get("photo") else []
    out += sc.get("photos", [])
    out += [it["photo"] for it in sc.get("items", []) if it.get("photo")]
    out += [m["photo"] for m in sc.get("messages", []) if m.get("photo")]
    return out


def fit_durations(ad, timings, cfg):
    """A copy of the ad whose scene durations leave room for each voice line (and for every product)."""
    ad = {**ad, "scenes": [dict(s) for s in ad["scenes"]]}
    for i, sc in enumerate(ad["scenes"]):
        dur = sc.get("dur") or (.9 * len(sc.get("items", [])) + .8 if sc["kind"] == "products" else DEFAULT_DUR[sc["kind"]])
        if sc["kind"] == "products":
            dur = max(dur, .9 * len(sc["items"]) + .6)
        info = timings[i] if i < len(timings) else None
        if info:
            need = cfg["lead"] + info["length"] + cfg["tail"]
            dur = max(dur, int(need * 10 + .999) / 10)
        sc["dur"] = round(dur, 2)
    return ad


# ---------------------------------------------------------------- client context
class Ctx:
    """What a look needs to know about the client and this ad."""
    def __init__(self, ad, brand, photos, logo, timings, cfg):
        self.ad, self.photos, self.timings, self.cfg = ad, photos, timings, cfg
        self.name = (brand.get("name") or "").strip() or "Our store"
        accent = (brand.get("accent") or "").strip()
        words_ = self.name.split()
        if accent and accent in self.name and accent != self.name:
            self.main, self.second = self.name.replace(accent, "").strip(), accent
        elif len(words_) > 1:
            self.main, self.second = words_[0], " ".join(words_[1:])
        else:
            self.main, self.second = self.name, ""
        self.logo = logo
        self.wordmark = brand.get("wordmark", logo is None)
        self._sizes = {}
        # A label kept on every photo of the ad, such as "Concept image" for an AI concept photo
        self.plab = f'<span class="plab">{esc(ad["photo_label"])}</span>' if ad.get("photo_label") else ""

    def size_of_logo(self):
        with Image.open(self.logo) as im:
            return im.size

    def uri(self, name):
        return self.photos[name].as_uri()

    def size(self, name):
        if name not in self._sizes:
            with Image.open(self.photos[name]) as im:
                self._sizes[name] = im.size
        return self._sizes[name]

    def fit(self, name, bw, bh):
        """Width and height of a frame inside a bw x bh box that shows the whole photo."""
        w, h = self.size(name)
        s = min(bw / w, bh / h)
        return w * s, h * s

    def logo_html(self, ink, acc, size=26, bg="#000000", max_h=None):
        """The client's logo file, or a typographic wordmark of the store name. bg: the colour behind it.
        A logo with any part too close to bg in brightness (red lettering on maroon, say) sits on a small plate."""
        if not self.wordmark and self.logo:
            w, h = self.size_of_logo()
            height = size * (2.4 if w < 1.6 * h else 2.0)            # a squarish logo has smaller lettering, so give it room
            height = min(height, max_h or height)
            plate = ""
            if needs_plate(self.logo, bg):
                dark = luminance(hex_rgb(bg)) < .4
                plate = ";padding:4px 10px;border-radius:10px;background:" + ("rgba(255,255,255,.94)" if dark else "#1b0910")
                height -= 8
            return (f'<img src="{self.logo.as_uri()}" style="display:inline-block;height:{height:.0f}px;width:auto;max-width:300px;'
                    f'object-fit:contain{plate}">')
        second = f'<i style="color:{acc}">{esc(self.second.upper())}</i>' if self.second else ""
        return (f'<div class="dd" style="font-size:{size * 1.6}px;color:{ink}"><b>{esc(self.main.upper())}'
                f'<span class="sp" style="fill:{acc}">{SPARK}</span></b>{second}</div>')


def hex_rgb(colour):
    colour = colour.lstrip("#")
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def luminance(rgb):
    """Relative luminance (WCAG) of an (r, g, b) colour in 0-255."""
    def channel(c):
        c /= 255
        return c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return .2126 * channel(r) + .7152 * channel(g) + .0722 * channel(b)


def needs_plate(path, bg):
    """True when more than 3% of a logo's visible pixels would vanish against bg (contrast under 2.2:1)."""
    lb = luminance(hex_rgb(bg))
    with Image.open(path) as im:
        im = im.convert("RGBA")
        im.thumbnail((160, 160))
        px = [p for p in im.getdata() if p[3] >= 128]
    faint = 0
    for r, g, b, _a in px:
        lo, hi = sorted((luminance((r, g, b)), lb))
        faint += (hi + .05) / (lo + .05) < 2.2
    return bool(px) and faint / len(px) > .03


# ---------------------------------------------------------------- timing
class Board:
    """Scene timing. groups say which scenes share one visual layer (default: one layer per scene)."""
    def __init__(self, ctx, groups=None):
        self.c = ctx
        self.scenes = [(sc["dur"], sc) for sc in ctx.ad["scenes"]]
        self.starts = [sum(s[0] for s in self.scenes[:i]) for i in range(len(self.scenes))]
        self.total = sum(s[0] for s in self.scenes)
        self.groups = groups or [[i] for i in range(len(self.scenes))]
        self.layer = {i: g for g, members in enumerate(self.groups) for i in members}

    def at(self, i, off=0.0):
        return f"{self.starts[i] + off:.2f}s"

    def gspan(self, g):
        first, last = self.groups[g][0], self.groups[g][-1]
        return self.starts[first], self.starts[last] + self.scenes[last][0]

    def css(self):
        out, T = [], self.total
        for g in range(len(self.groups)):
            s, end = self.gspan(g)
            a, b, c, e = s / T * 100, (s + XF) / T * 100, end / T * 100, min(100, (end + XF) / T * 100)
            first, last = g == 0, g == len(self.groups) - 1
            kf = (f"0% {{opacity:{1 if first else 0}}} " + ("" if first else f"{a:.3f}% {{opacity:0}} {b:.3f}% {{opacity:1}} ")
                  + ("100% {opacity:1}" if last else f"{c:.3f}% {{opacity:1}} {e:.3f}% {{opacity:0}} 100% {{opacity:0}}"))
            out.append(f"@keyframes vis{g} {{ {kf} }} .L{g} {{ animation: vis{g} {T}s linear both; }}")
        return "\n".join(out)

    def drift(self, g, name="dr"):
        s, end = self.gspan(g)
        return f"animation:{name} {end - s + 2 * XF}s linear {max(0, s - XF):.2f}s both"

    def word(self, i, needle):
        """When a visual for `needle` should land: just before scene i's voice says it (None if unknown)."""
        info = self.c.timings[i] if i < len(self.c.timings) else None
        if not info or not needle:
            return None
        cfg = self.c.cfg
        room = self.scenes[i][0] - cfg["lead"] - cfg["tail"]
        tempo = min(cfg["speedup"], max(1.0, info["length"] / room))
        for w in info["words"]:
            if needle.lower() in w["text"].lower():
                said = self.starts[i] + cfg["lead"] + max(0.0, w["t"] + EDGE_SHIFT - info["lead"]) / tempo
                return max(self.starts[i], said - LEAD_IN)
        return None

    def item_times(self, i, items):
        start, dur, n = self.starts[i], self.scenes[i][0], len(items)
        times = []
        for k, it in enumerate(items):
            t = self.word(i, it.get("cue"))
            if t is None:
                if it.get("cue") and self.c.timings[i]:
                    print(f"WARNING: {self.c.ad['id']} scene {i + 1}: cue {it['cue']!r} is not in the voice line; spacing evenly")
                t = start + k * dur / n
            times.append(t)
        for k in range(1, n):
            times[k] = max(times[k], times[k - 1] + .5)
        return times


def seq(B, i, items, make, tail=2.0):
    """Show items one after another in scene i, each landing as the voice names it. Inside, var(--t) is its start."""
    times, end, h = B.item_times(i, items), B.starts[i] + B.scenes[i][0], ""
    for n, (it, t) in enumerate(zip(items, times)):
        d = (times[n + 1] if n + 1 < len(times) else end + tail) - t + .2
        h += (f'<div class="abs" style="inset:0;--t:{t:.2f}s;animation:blink {d:.2f}s linear {t:.2f}s both">'
              f'{make(it, n).replace("__T__", f"{t:.2f}s")}</div>')
    return h


# ---------------------------------------------------------------- text
def segs(text, accent):
    """'Bridal sets, | *ghar baithe*' -> [(text, classes)]: *stars* mark accent words, | breaks the line."""
    out = []
    for n, part in enumerate(str(text).replace("|", " | ").split("*")):
        if part.strip():
            out.append((part, accent if n % 2 else ""))
    return out


def plain(text):
    return re.sub(r"\s+", " ", str(text).replace("*", "").replace("|", " ")).strip()


def _delay(t, off):
    return f"calc(var(--t) + {off:.2f}s)" if t is None else f"{t + off:.2f}s"


def words(sg, t=None, step=.09, off=0.0):
    """Word-by-word reveal. t=None -> relative to var(--t)."""
    out, n = [], 0
    for text, cls in sg:
        for w in esc(text).split(" "):
            if w == "|":
                out.append("<br>")
                continue
            if w:
                out.append(f'<span class="w {cls}" style="animation-delay:{_delay(t, off + n * step)}">{w}</span>')
                n += 1
    return " ".join(out).replace(" <br> ", "<br>").replace("<br> ", "<br>")


def letters(text, t=None, step=.035, off=0.0, cls="gd"):
    return "".join(f'<span class="w {cls}" style="animation-delay:{_delay(t, off + n * step)}">{esc(c) if c != " " else "&nbsp;"}</span>'
                   for n, c in enumerate(text))


def lines(text):
    return "<br>".join(esc(p.strip()) for p in str(text).split("|"))


# ---------------------------------------------------------------- shared art
SPARK = '<svg viewBox="0 0 24 24"><path d="M12 0C12.9 8.2 15.8 11.1 24 12C15.8 12.9 12.9 15.8 12 24C11.1 15.8 8.2 12.9 0 12C8.2 11.1 11.1 8.2 12 0Z"/></svg>'
_S = 'fill="none" stroke="currentColor" stroke-width="1.6"'
ICON = {
    "home": f'<path d="M3 11.5 12 4l9 7.5M5.5 10v9.5h13V10" {_S} stroke-linejoin="round"/>',
    "chat": f'<path d="M12 3a9 9 0 0 0-7.8 13.5L3 21l4.6-1.2A9 9 0 1 0 12 3z" {_S} stroke-linejoin="round"/>',
    "lang": f'<path d="M4 5h9M8.5 3v2M6 5c.8 3 3 5.5 6 7M11 5c-.8 3.5-3.3 6.5-7 8M13 20l4-10 4 10M14.5 16.5h5" {_S} stroke-linecap="round" stroke-linejoin="round"/>',
    "tag": f'<path d="M3 12.5V4h8.5L21 13.5 13.5 21z" {_S} stroke-linejoin="round"/><circle cx="7.5" cy="8.5" r="1.5" fill="currentColor"/>',
    "check": '<path d="M4 12.5 9.5 18 20 6.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>',
    "clock": f'<circle cx="12" cy="12" r="8.5" {_S}/><path d="M12 7.5V12l3 2" {_S} stroke-linecap="round"/>',
    "truck": f'<path d="M3 7h11v9H3zM14 10h4l3 3v3h-7" {_S} stroke-linejoin="round"/><circle cx="7" cy="17.5" r="1.8" {_S}/><circle cx="17" cy="17.5" r="1.8" {_S}/>',
    "gift": f'<path d="M4 10h16v4H4zM5.5 14h13v6h-13zM12 10v10M12 10c-2-4-6-4-6-1.5S10 10 12 10c2 0 6 1 6-1.5S14 6 12 10z" {_S} stroke-linejoin="round"/>',
    "star": f'<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z" {_S} stroke-linejoin="round"/>',
    "shield": f'<path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6z" {_S} stroke-linejoin="round"/><path d="M8.5 12l2.5 2.5 4.5-5" {_S} stroke-linecap="round" stroke-linejoin="round"/>',
    "phone": f'<path d="M6.5 3.5h3l1.5 4-2 1.5a11 11 0 0 0 6 6l1.5-2 4 1.5v3a2 2 0 0 1-2 2A16 16 0 0 1 4.5 5.5a2 2 0 0 1 2-2z" {_S} stroke-linejoin="round"/>',
    "wa": ('<path d="M12 2.5a9.5 9.5 0 0 0-8.2 14.3L2.5 21.5l4.8-1.3A9.5 9.5 0 1 0 12 2.5z" fill="currentColor"/>'
           '<path d="M8.6 7.4c.3-.3.7-.3.9 0l1.1 1.6c.2.3.2.6 0 .9l-.6.7c.6 1.3 1.6 2.3 2.9 2.9l.7-.6c.3-.2.6-.2.9 0l1.6 1.1c.3.2.3.6 0 .9'
           'l-.8.8c-.6.6-1.6.7-2.4.3-2.3-1.1-4.1-2.9-5.2-5.2-.4-.8-.3-1.8.3-2.4z" fill="#fff"/>'),
    "link": ('<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" '
             'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'),
    "pin": ('<path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z" fill="none" stroke="currentColor" stroke-width="1.8"/>'
            '<circle cx="12" cy="10" r="2.3" fill="currentColor"/>'),
}


def icon(k, s=34, c="#e8c37a"):
    return f'<svg viewBox="0 0 24 24" width="{s}" height="{s}" style="color:{c};flex:none">{ICON.get(k, ICON["check"])}</svg>'


def sp(x, y, s, delay):
    return f'<div class="spark" style="left:{x}px;top:{y}px;width:{s}px;height:{s}px;animation-delay:{delay}">{SPARK}</div>'


BASE = f"""
@font-face {{ font-family: Bodoni; src: url("{FONTS}/BodoniModa.ttf"); font-weight: 400 900; }}
@font-face {{ font-family: Bodoni; src: url("{FONTS}/BodoniModa.ttf"); font-weight: 400 900; font-style: italic; }}
@font-face {{ font-family: Corm; src: url("{FONTS}/Cormorant.ttf"); font-weight: 300 700; }}
@font-face {{ font-family: Brico; src: url("{FONTS}/Bricolage.ttf"); font-weight: 200 800; }}
@font-face {{ font-family: Outfit; src: url("{FONTS}/Outfit.ttf"); font-weight: 100 900; }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ width: 540px; height: 960px; overflow: hidden; font-family: Outfit; position: relative; }}
.abs {{ position: absolute; }} img {{ display: block; object-fit: cover; }}
.dd {{ display: inline-flex; flex-direction: column; align-items: center; line-height: 1; }}
.dd b {{ position: relative; font: 500 .62em Bodoni; letter-spacing: .16em; margin-right: -.16em; }}
.dd i {{ display: flex; align-items: center; gap: .6em; font: 500 .2em Corm; font-style: normal; letter-spacing: .55em; margin-right: -.55em; margin-top: .55em; }}
.dd i::before, .dd i::after {{ content: ""; width: 2.4em; height: 1px; background: currentColor; opacity: .7; }}
.dd i::after {{ margin-left: -.55em; }}
.sp svg {{ position: absolute; width: .34em; height: .34em; right: 1.12em; top: -.24em; }}
.center {{ left: 0; right: 0; text-align: center; }}
.spark {{ position: absolute; fill: #fff; filter: drop-shadow(0 0 5px #fff) drop-shadow(0 0 12px #ffd27a); }}
.spark svg {{ width: 100%; height: 100%; display: block; }}
.grain {{ position: absolute; inset: 0; opacity: .1; mix-blend-mode: overlay; pointer-events: none;
  background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>"); }}
"""

COMMON = BASE + """
.L { position: absolute; inset: 0; overflow: hidden; }
@keyframes kb { from { transform: scale(1.04); } to { transform: scale(1.16); } }
@keyframes inUp { from { opacity: 0; transform: translateY(24px); filter: blur(6px); } to { opacity: 1; transform: none; filter: none; } }
@keyframes fade { from { opacity: 0; } to { opacity: 1; } }
@keyframes tw { 0%, 100% { opacity: 0; transform: scale(.2) rotate(0deg); } 50% { opacity: 1; transform: scale(1) rotate(45deg); } }
@keyframes shine { 0% { left: -50%; } 45%, 100% { left: 130%; } }
@keyframes slam { 0% { opacity: 0; transform: scale(1.7); } 55% { opacity: 1; transform: scale(.94); } 100% { opacity: 1; transform: scale(1); } }
@keyframes popr { 0% { opacity: 0; transform: rotate(var(--r, 0deg)) scale(.5); } 70% { opacity: 1; transform: rotate(var(--r, 0deg)) scale(1.06); }
                  100% { opacity: 1; transform: rotate(var(--r, 0deg)) scale(1); } }
@keyframes blink { 0% { opacity: 0; transform: scale(1.08); } 10% { opacity: 1; transform: scale(1); } 90% { opacity: 1; } 100% { opacity: 0; } }
@keyframes sweep { 0% { left: -60%; } 60%, 100% { left: 130%; } }
@keyframes typing { 0%, 100% { opacity: .25; } 50% { opacity: 1; } }
.spark { animation: tw 1.5s ease-in-out infinite both; }
.sw { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }
.sw::after { content: ""; position: absolute; top: -10%; bottom: -10%; width: 35%; left: -60%; transform: skewX(-15deg); mix-blend-mode: screen;
  background: linear-gradient(90deg, transparent, rgba(255,240,205,.4), transparent); animation: sweep 2.2s ease-in-out infinite; animation-delay: inherit; }
.row { display: flex; align-items: center; gap: 14px; }
"""

EXTRA = """
@keyframes dr { from { transform: scale(1); } to { transform: scale(1.05); } }
@keyframes wIn { from { opacity: 0; transform: translateY(.42em) rotate(3deg); filter: blur(8px); } to { opacity: 1; transform: none; filter: none; } }
@keyframes gShift { from { background-position: 0% 50%; } to { background-position: 200% 50%; } }
@keyframes drawX { from { transform: scaleX(0); } to { transform: scaleX(1); } }
@keyframes numIn { from { opacity: 0; transform: translateY(30px) scale(.9); } to { opacity: 1; transform: none; } }
@keyframes tileIn { 0% { opacity: 0; transform: translateY(26px) scale(.92); } 70% { opacity: 1; transform: translateY(-3px) scale(1.01); } 100% { opacity: 1; transform: none; } }
@keyframes logoIn { from { opacity: 0; transform: scale(1.12); filter: blur(10px); } to { opacity: 1; transform: none; filter: none; } }
@keyframes tapA { 0% { opacity: 0; transform: translate(46px, 46px); } 30% { opacity: 1; transform: none; } 42% { transform: scale(.76); }
                  56% { transform: scale(1); } 85% { opacity: 1; } 100% { opacity: 0; } }
@keyframes ripple { 0%, 38% { opacity: 0; transform: scale(1); } 42% { opacity: .9; } 100% { opacity: 0; transform: scale(2.8); } }
@keyframes pressA { 0%, 38% { transform: scale(1); } 46% { transform: scale(.93); } 60%, 100% { transform: scale(1); } }
@keyframes msgIn { from { opacity: 0; transform: translateY(12px) scale(.96); } to { opacity: 1; transform: none; } }
@keyframes hideA { to { opacity: 0; } }
@keyframes floatY { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-6px); } }
.fr { position: absolute; overflow: hidden; }
.fr img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.blur { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; filter: blur(30px) brightness(.45) saturate(1.2); }
.w { display: inline-block; animation: wIn .6s cubic-bezier(.2,.8,.2,1) both; }
.gd { background: linear-gradient(100deg, #b07d26 0%, #f4d58d 22%, #fff4d2 34%, #e2b45c 48%, #f7e0a3 66%, #a8761f 84%, #f4d58d 100%);
      background-size: 200% 100%; -webkit-background-clip: text; background-clip: text; color: transparent !important; text-shadow: none !important;
      animation: wIn .6s cubic-bezier(.2,.8,.2,1) both, gShift 3s linear infinite; filter: drop-shadow(0 2px 6px rgba(0,0,0,.45)); }
.it { font-style: italic; }
.tap { position: absolute; left: 72%; top: 50%; width: 56px; height: 56px; margin: -28px 0 0 -28px; border-radius: 50%; z-index: 3;
       background: rgba(255,255,255,.5); border: 2.5px solid #fff; box-shadow: 0 6px 16px rgba(0,0,0,.35); animation: tapA 1.5s ease-out var(--td) 2 both; }
.tap::after { content: ""; position: absolute; inset: -3px; border-radius: 50%; border: 3px solid #fff; animation: ripple 1.5s ease-out var(--td) 2 both; }
.press { position: relative; display: inline-block; animation: pressA 1.5s ease var(--td) 2 both; }
.tile { border-radius: 24px; padding: 22px 18px 20px; display: flex; flex-direction: column; gap: 12px; }
.tile .disc { width: 62px; height: 62px; border-radius: 50%; display: flex; align-items: center; justify-content: center; }
.tile b { font-weight: inherit; display: block; }
.pill { display: inline-flex; align-items: center; gap: 8px; padding: 9px 18px; border-radius: 99px; font: 600 19px Outfit; }
.fit { left: 36px !important; right: 36px !important; }
.plab { position: absolute; left: 50%; top: 10px; transform: translateX(-50%); z-index: 4; padding: 4px 10px; border-radius: 99px; white-space: nowrap;
        background: rgba(0,0,0,.6); color: #fff; font: 700 15px Outfit; letter-spacing: .02em; }
"""

GOLD_BTN = """.cta { position: relative; overflow: hidden; display: inline-block; padding: 20px 46px; border-radius: 99px;
       background: linear-gradient(180deg, #f8dc9a, #d9a64c); color: #2a0610; font: 800 24px Outfit; letter-spacing: .06em;
       box-shadow: 0 10px 30px rgba(0,0,0,.45), 0 0 40px rgba(232,195,122,.35); }
.cta::after { content: ""; position: absolute; top: -20%; bottom: -20%; width: 30%; left: -50%; transform: skewX(-18deg);
              background: linear-gradient(90deg, transparent, rgba(255,255,255,.7), transparent); animation: shine 1.8s ease-in-out infinite; }"""

READABLE = """
i, em, .it { font-style: normal !important; }
.gd { background: linear-gradient(100deg, #ffe7a8 0%, #f6cf72 30%, #fff3cf 50%, #f6cf72 70%, #ffe7a8 100%) !important; background-size: 200% 100% !important;
      -webkit-background-clip: text !important; background-clip: text !important; filter: drop-shadow(0 2px 3px rgba(0,0,0,.55)) drop-shadow(0 0 14px rgba(0,0,0,.35)); }
.gd2 { background: linear-gradient(100deg, #7a4a06, #a0660f 50%, #7a4a06) !important; background-size: 200% 100% !important;
       -webkit-background-clip: text !important; background-clip: text !important; }
@keyframes wIn { from { opacity: 0; transform: translateY(.3em); filter: blur(2px); } to { opacity: 1; transform: none; filter: none; } }
.w { animation-duration: .45s; }
.ey { font: 700 20px Outfit !important; letter-spacing: .22em !important; }
"""


def readable(html):
    """Heavier display weights (no hairlines), no italics, bright gold, small text in bold sans."""
    def wt(m):
        size = float(m.group(2))
        return f"{'600' if size >= 40 else '700'} {m.group(2)}px{m.group(3)}Bodoni"
    html = re.sub(r"(?:italic )?(400|500) (\d+(?:\.\d+)?)px(/[\d.]+ | )Bodoni", wt, html)
    # typography: Playfair Display (headlines + brand name) with Outfit (clean modern sans) for everything else
    html = html.replace("font-family: Bodoni;", "font-family: BodoniOld;")
    html = re.sub(r"\bBodoni\b", "Playfair", html)
    html = html.replace("em Corm;", "em Outfit;")
    html = re.sub(r"(\d{3}) (\d+(?:\.\d+)?px(?:/[\d.]+)?) Brico", lambda m: f"{max(int(m.group(1)), 700)} {m.group(2)} Outfit", html)
    face = (f'@font-face {{ font-family: Playfair; src: url("{FONTS}/PlayfairDisplay.ttf"); font-weight: 400 900; }}\n'
            ".dd b { letter-spacing: .12em !important; margin-right: -.12em !important; }\n"
            ".dd i { font-weight: 600 !important; letter-spacing: .5em !important; }\n")
    return html.replace("</style>", face + READABLE + "</style>", 1)


def page(css, body, extra_css=""):
    return readable(f"<!doctype html><html><head><meta charset='utf-8'><style>{COMMON}{EXTRA}{css}\n{extra_css}</style></head><body>{body}</body></html>")


# ---------------------------------------------------------------- shared scenes: benefit tiles + end card
def tiles(B, i, th, data, top=226):
    """2x2 benefit tiles, compact so both rows sit above the Reels caption area."""
    h = ""
    for n, t in enumerate(data[:4]):
        h += (f'<div class="tile" style="padding:16px 16px 14px;gap:8px;background:{th["bg"]};border:{th["bd"]};box-shadow:{th.get("sh", "none")};'
              f'animation:tileIn .6s cubic-bezier(.2,.8,.2,1) {B.at(i, .35 + n * .22)} both">'
              f'<div class="disc" style="width:50px;height:50px;background:{th["disc"]}">{icon(t.get("icon", "check"), 26, th["ic"])}</div>'
              f'<b style="font:{th["tf"]};color:{th["tc"]}">{esc(t.get("title", ""))}</b>'
              f'<span style="font:600 18px Outfit;color:{th["sc"]}">{esc(t.get("sub", ""))}</span></div>')
    return f'<div class="abs" style="left:36px;right:36px;top:{top}px;display:grid;grid-template-columns:1fr 1fr;gap:12px">{h}</div>'


def endcard(B, i, th):
    """Product collage fans in, logo shines in, headline word by word, button gets tapped, link pill and area."""
    c, sc, A, t0 = B.c, B.scenes[i][1], B.at, B.starts[i]
    names = sc.get("photos") or c.ad.get("photos", [])[:3]
    slots = th["pics"]
    pick = {1: [1], 2: [0, 2]}.get(len(names[:3]), [0, 1, 2])
    y0 = min(p[3] for p in slots)
    pics = ""
    for n, (name, s) in enumerate(zip(names[:3], pick)):
        bw, bh, x, y, r = slots[s]
        x, y, bw, bh = x + bw * .1, 152 + (y - y0) * .8, bw * .8, bh * .8      # collage at 80%, below the top 14%
        w, h = c.fit(name, bw, bh)
        x, y = x + (bw - w) / 2, y + (bh - h) / 2
        pics += (f'<div class="fr" style="left:{x:.0f}px;top:{y:.0f}px;width:{w:.0f}px;height:{h:.0f}px;border-radius:{th["pr"]};{th["pb"]};'
                 f'--r:{r}deg;animation:popr .6s cubic-bezier(.2,.8,.2,1) {A(i, .05 + n * .12)} both"><img src="{c.uri(name)}">{c.plab}</div>')
    head = words(segs(sc["headline"], th["acc_cls"]), t0, .1, .55)
    link, area = sc.get("link", ""), sc.get("area", "")
    link_icon = sc.get("link_icon") or ("wa" if "whatsapp" in link.lower() else "phone" if re.search(r"\+?\d[\d ]{7,}", link) else "link")
    ut = th.get("ut", 528)
    out = f"""
 {pics}
 <div class="abs center" style="top:288px;animation:logoIn .8s {A(i, .3)} both"><div style="position:relative;display:inline-block;padding:6px 14px;overflow:hidden">
   {c.logo_html(th["ink"], th["acc"], 26, th["bg"], 54)}<div class="sw" style="animation-delay:{A(i, .9)}"></div></div></div>
 <div class="abs center fit" data-fit="98" style="top:348px;font:{th["hf"]};color:{th["hc"]}">{head}</div>
 <div class="abs center" style="top:{th.get("bt", 450)}px;--td:{t0 + 1.35:.2f}s;animation:inUp .6s {A(i, 1.0)} both"><span class="press">{th["btn"](esc(sc["cta"]))}<span class="tap"></span></span></div>"""
    if link:
        out += (f'\n <div class="abs center" style="top:{ut}px;animation:inUp .6s {A(i, 1.2)} both"><span class="pill" style="{th["pill"]}">'
                f'{icon(link_icon, 20, th["pc"])}{esc(link)}</span></div>')
    if area:
        out += (f'\n <div class="abs center" style="top:{ut + 44}px;font:600 19px Outfit;color:{th["pc"]};opacity:.85;animation:inUp .6s {A(i, 1.3)} both">'
                f'\n   <span class="row" style="justify-content:center;gap:6px">{icon("pin", 20, th["pc"])}{esc(area)}</span></div>')
    return out


def kind_index(B, kind):
    return [i for i, (_d, sc) in enumerate(B.scenes) if sc["kind"] == kind]


def product_count(B):
    return sum(len(B.scenes[i][1]["items"]) for i in kind_index(B, "products"))


def first_photo(c, sc, fallback=0):
    names = c.ad.get("photos", [])
    return sc.get("photo") or (names[min(fallback, len(names) - 1)] if names else None)


# ============================================================ storyboard: velvet and gold
def storyboard(c):
    B = Board(c)
    css = """body { background: #2a040d; color: #fbefd5; }
.velvet { position: absolute; inset: 0; background:
   radial-gradient(ellipse 60% 40% at 20% 30%, rgba(160,30,60,.45), transparent 70%),
   radial-gradient(ellipse 50% 35% at 85% 75%, rgba(140,20,50,.4), transparent 70%),
   repeating-linear-gradient(118deg, #2a040d 0px, #4a0a1b 60px, #2c050e 130px, #5a0e22 200px, #2a040d 270px); }
.gf { position: absolute; }
.gf .fr { inset: 0; box-shadow: 0 24px 60px rgba(0,0,0,.55); }
.gf::after { content: ""; position: absolute; inset: -12px; border: 1.5px solid rgba(232,195,122,.75); pointer-events: none; }
.ey { font: 600 19px Outfit; letter-spacing: .3em; color: #e8c37a; }
.pl { position: absolute; left: 0; right: 0; top: 496px; text-align: center; }
.pl .cnt { font: 600 18px Outfit; letter-spacing: .3em; color: #e8c37a; }
.pl .cnt span { opacity: .55; }
.pl .nm { margin: 8px 36px 0; font: 500 46px/1.05 Bodoni; color: #fff; text-shadow: 0 3px 16px rgba(0,0,0,.5); }
.orn { display: flex; align-items: center; justify-content: center; gap: 12px; margin-top: 10px; color: #e8c37a; }
.orn i { width: 90px; height: 1.5px; background: linear-gradient(90deg, transparent, #e8c37a); }
.orn i:last-child { background: linear-gradient(90deg, #e8c37a, transparent); }
""" + GOLD_BTN
    acc, A, total = "gd it", B.at, product_count(B)
    eyebrow = c.ad.get("eyebrow", "")

    def frame(name, top, style):
        w, h = c.fit(name, 280, 280)
        return (f'<div class="gf" style="left:{270 - w / 2:.0f}px;top:{top + (280 - h) / 2:.0f}px;width:{w:.0f}px;height:{h:.0f}px;{style}">'
                f'<div class="fr"><img src="{c.uri(name)}" style="__IMG__">{c.plab}</div>__SW__</div>')
    body, idx = '<div class="velvet"></div><div class="grain" style="z-index:9"></div>', 0
    for i, (_d, sc) in enumerate(B.scenes):
        g, t0, k = B.layer[i], B.starts[i], sc["kind"]
        body += f'\n<div class="L L{g}">'
        if k == "hook":
            body += f'\n <div class="abs center" style="top:142px;animation:logoIn .8s {t0 + .05:.2f}s both">{c.logo_html("#fbefd5", "#e8c37a", 20, "#3a0712", 40)}</div>'
            photo = first_photo(c, sc)
            if photo:
                body += "\n " + (frame(photo, 200, f"animation:inUp .9s {t0 + .2:.2f}s both").replace("__IMG__", B.drift(g))
                                 .replace("__SW__", "").replace("</div></div>", f'<div class="sw" style="animation-delay:{t0 + .9:.2f}s"></div></div></div>', 1))
            body += (f'\n <div class="abs center fit" data-fit="112" style="top:500px;font:500 42px/1.08 Bodoni;color:#fff;text-shadow:0 3px 16px rgba(0,0,0,.5)">'
                     f'{words(segs(sc["headline"], acc), t0, .11, .55)}</div>\n {sp(420, 210, 38, f"{t0 + .5:.1f}s")}{sp(80, 620, 26, f"{t0 + 1.3:.1f}s")}')
        elif k == "products":
            ey = sc.get("eyebrow", eyebrow)
            if ey:
                body += f'\n <div class="abs center ey" style="top:146px">{esc(ey)}</div>'

            def make(it, n, base=idx):
                f = frame(it["photo"], 192, "").replace("__IMG__", "animation:dr 2.4s linear __T__ both").replace(
                    "__SW__", '<div class="sw" style="animation-delay:__T__"></div>')
                return (f + f'<div class="pl"><div class="cnt w" style="animation-delay:calc(var(--t) + .1s)">{base + n + 1:02d} <span>/ {total:02d}</span></div>'
                        f'<div class="nm" data-fit="64">{words(segs(it["name"], acc), None, .12, .2)}</div>'
                        f'<div class="orn"><i style="animation:drawX .6s calc(var(--t) + .5s) both;transform-origin:right"></i>'
                        f'<span class="w" style="animation-delay:calc(var(--t) + .6s)">◆</span>'
                        f'<i style="animation:drawX .6s calc(var(--t) + .5s) both;transform-origin:left"></i></div></div>')
            body += f'\n {seq(B, i, sc["items"], make)}\n {sp(410, 220, 34, A(i, .4))}{sp(90, 600, 24, A(i, 1.9))}'
            idx += len(sc["items"])
        elif k == "benefits":
            body += (f'\n <div class="abs center fit" data-fit="70" style="top:146px;font:500 46px/1.05 Bodoni;color:#fff">{words(segs(sc["headline"], acc), t0, .1, .05)}</div>'
                     f'\n {tiles(B, i, dict(bg="linear-gradient(160deg,rgba(255,236,200,.12),rgba(255,236,200,.04))", bd="1px solid rgba(232,195,122,.45)", sh="0 18px 40px rgba(0,0,0,.35)", disc="linear-gradient(180deg,#f8dc9a,#c8923c)", ic="#2a0610", tf="700 23px/1.18 Outfit", tc="#fff", sc="#e8c37a"), sc["tiles"])}')
        elif k == "end":
            body += ('\n <div class="abs" style="left:-60px;top:560px;width:700px;height:320px;border-radius:50%;background:radial-gradient(ellipse,rgba(232,195,122,.18),transparent 70%)"></div>'
                     + endcard(B, i, dict(pics=[(140, 140, 70, 120, -9), (170, 170, 185, 92, 0), (140, 140, 330, 120, 9)],
                                          pr="6px", pb="border:3px solid #e8c37a;box-shadow:0 16px 36px rgba(0,0,0,.5)", ink="#fbefd5", acc="#e8c37a", bg="#3a0712",
                                          acc_cls=acc, hf="500 40px/1.15 Bodoni", hc="#fff", btn=lambda t: f'<span class="cta">{t.upper()}</span>',
                                          pill="background:rgba(255,236,200,.1);border:1px solid rgba(232,195,122,.45);color:#fbefd5", pc="#f3dca8"))
                     + f'\n {sp(440, 90, 30, A(i, .6))}{sp(60, 300, 22, A(i, 1.2))}')
        body += "\n</div>"
    hook = kind_index(B, "hook")
    poster = B.starts[hook[0]] + min(1.9, B.scenes[hook[0]][0] - .3) if hook else 1.0
    return B, css, body, poster


# ============================================================ noir: cinematic black and gold
def noir(c):
    B = Board(c)
    css = """body { background: #000; color: #fff; }
.bars::before, .bars::after { content: ""; position: absolute; left: 0; right: 0; height: 52px; background: #000; z-index: 20; }
.bars::before { top: 0; } .bars::after { bottom: 0; }
.frame { position: absolute; inset: 72px 18px; border: 1px solid rgba(232,195,122,.45); z-index: 19; pointer-events: none; }
.card { position: absolute; overflow: hidden; box-shadow: 0 30px 70px rgba(0,0,0,.8); outline: 1px solid rgba(232,195,122,.6); outline-offset: 8px; }
.card img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; filter: contrast(1.1) saturate(1.15); }
.num { position: absolute; left: 66px; top: 162px; font: italic 500 110px/1 Bodoni; color: transparent; z-index: 2;
       -webkit-text-stroke: 1.5px rgba(243,220,168,.9); filter: drop-shadow(0 4px 14px rgba(0,0,0,.7)); }
.nm { position: absolute; left: 36px; right: 36px; top: 500px; text-align: center; font: 500 44px/1 Bodoni; letter-spacing: .01em; white-space: nowrap; }
.nl { position: absolute; left: 190px; width: 160px; top: 560px; height: 1.5px; background: linear-gradient(90deg, transparent, #e8c37a, transparent); }
.nk { position: absolute; left: 0; right: 0; top: 576px; text-align: center; font: 600 19px Outfit; letter-spacing: .32em; color: #e8c37a; }
.L .abs, .nm, .nk { text-shadow: 0 2px 10px rgba(0,0,0,.7); }
""" + GOLD_BTN.replace("border-radius: 99px;", "border-radius: 6px;")
    acc, A, total = "gd it", B.at, product_count(B)
    body, idx = ('<div class="bars abs" style="inset:0;z-index:20;pointer-events:none"></div><div class="frame"></div>'
                 '<div class="grain" style="z-index:18;opacity:.12"></div>'), 0
    for i, (_d, sc) in enumerate(B.scenes):
        g, t0, k = B.layer[i], B.starts[i], sc["kind"]
        body += f'\n<div class="L L{g}">'
        if k == "hook":
            photo = first_photo(c, sc)
            if photo:
                body += f'\n <img class="blur" src="{c.uri(photo)}" style="filter:blur(40px) brightness(.25)">'
            body += (f'\n <div class="abs center fit" data-fit="176" style="top:250px;font:500 68px/1.05 Bodoni">{words(segs(sc["headline"], acc), t0, .13, .15)}</div>'
                     f'\n <div class="abs" style="left:220px;top:436px;width:100px;height:1.5px;background:#e8c37a;animation:drawX .6s {t0 + 1.1:.1f}s both"></div>'
                     f'\n <div class="abs center" style="top:466px;animation:logoIn .8s {t0 + 1.2:.1f}s both">{c.logo_html("#f3dca8", "#e8c37a", 26, "#000000", 70)}</div>')
        elif k == "products":
            def make(it, n, base=idx):
                name, w_h = it["photo"], c.fit(it["photo"], 260, 316)
                w, h = w_h
                return (f'<img class="blur" src="{c.uri(name)}"><div class="card" style="left:{270 - w / 2:.0f}px;top:{318 - h / 2:.0f}px;width:{w:.0f}px;height:{h:.0f}px">'
                        f'<img src="{c.uri(name)}" style="animation:dr 2.6s linear __T__ both">{c.plab}</div>'
                        f'<div class="sw" style="animation-delay:__T__"></div>'
                        f'<div class="num" style="animation:numIn .8s cubic-bezier(.2,.8,.2,1) calc(var(--t) + .05s) both">{base + n + 1:02d}</div>'
                        f'<div class="nm" data-fit="50">{letters(plain(it["name"]), None, .04, .2)}</div>'
                        f'<div class="nl" style="animation:drawX .7s calc(var(--t) + .45s) both"></div>'
                        f'<div class="nk w" style="animation-delay:calc(var(--t) + .6s)">{base + n + 1:02d} / {total:02d}</div>')
            body += f'{seq(B, i, sc["items"], make)}\n {sp(430, 160, 36, A(i, .4))}{sp(100, 520, 24, A(i, 2.0))}'
            idx += len(sc["items"])
        elif k == "benefits":
            photo = first_photo(c, sc, 1)
            if photo:
                body += f'\n <img class="blur" src="{c.uri(photo)}" style="filter:blur(34px) brightness(.28)">'
            body += (f'\n <div class="abs center fit" data-fit="72" style="top:146px;font:500 50px/1.05 Bodoni">{words(segs(sc["headline"], acc), t0, .1, .05)}</div>'
                     f'\n {tiles(B, i, dict(bg="rgba(255,255,255,.06)", bd="1px solid rgba(232,195,122,.35)", sh="0 18px 40px rgba(0,0,0,.5)", disc="transparent;border:1.5px solid #e8c37a", ic="#e8c37a", tf="700 23px/1.18 Outfit", tc="#fff", sc="#e8c37a"), sc["tiles"])}')
        elif k == "end":
            body += ('\n <div class="abs" style="left:-80px;top:520px;width:700px;height:320px;border-radius:50%;background:radial-gradient(ellipse,rgba(232,195,122,.15),transparent 70%)"></div>'
                     + endcard(B, i, dict(pics=[(128, 156, 80, 118, -8), (148, 180, 196, 92, 0), (128, 156, 332, 118, 8)],
                                          pr="2px", pb="outline:1px solid rgba(232,195,122,.7);outline-offset:5px;box-shadow:0 16px 36px rgba(0,0,0,.8)",
                                          ink="#f3dca8", acc="#e8c37a", bg="#000000", acc_cls=acc, hf="500 40px/1.15 Bodoni", hc="#fff",
                                          btn=lambda t: f'<span class="cta">{t.upper()}</span>',
                                          pill="background:rgba(255,255,255,.06);border:1px solid rgba(232,195,122,.4);color:#f3dca8", pc="#f3dca8"))
                     + f'\n {sp(440, 96, 28, A(i, .6))}')
        body += "\n</div>"
    prod = kind_index(B, "products")
    poster = B.starts[prod[0]] + .9 if prod else 1.5
    return B, css, body, poster


# ============================================================ pop: bold colour and big type
def pop(c):
    B = Board(c)
    css = """body { background: #c2185b; color: #fff; }
.big { font: 800 92px/.9 Brico; letter-spacing: -.035em; text-transform: uppercase; }
.y { color: #ffd166; }
.card { position: absolute; overflow: hidden; border-radius: 30px; border: 8px solid #fff; background: #fff; box-shadow: 0 30px 70px rgba(60,0,20,.5); }
.card img { display: block; width: 100%; object-fit: cover; }
.blob { position: absolute; border-radius: 50%; background: #f4a300; }
.stk { position: absolute; border-radius: 50%; background: #fff; color: #c2185b; display: flex; align-items: center; justify-content: center;
       text-align: center; font: 800 24px/1.05 Brico; }
.lab { padding: 12px 10px 10px; background: #1b0910; font: 800 28px Brico; text-align: center; letter-spacing: .01em; }
.cnt { position: absolute; right: -10px; top: -14px; width: 78px; height: 78px; border-radius: 50%; background: #ffd166; color: #1b0910;
       display: flex; align-items: center; justify-content: center; font: 800 26px Brico; box-shadow: 0 8px 18px rgba(0,0,0,.25); }
[data-on="yellow"] .y { color: #1b0910; }
.ycta { position: relative; overflow: hidden; display: inline-block; padding: 18px 46px; border-radius: 99px; background: #1b0910; color: #fff;
        font: 800 26px Brico; box-shadow: 0 14px 30px rgba(27,9,16,.4); }
.ycta::after { content: ""; position: absolute; top: -20%; bottom: -20%; width: 30%; left: -50%; transform: skewX(-18deg);
               background: linear-gradient(90deg, transparent, rgba(255,255,255,.5), transparent); animation: shine 1.8s ease-in-out infinite; }"""
    A, total = B.at, product_count(B)

    def pw(text, t, off=0, color=""):
        return words(segs(text, "y"), t, .12, off).replace('class="w ', 'class="w pw ')

    def card(name, cx, top, box, style, img_style=""):
        w, h = c.fit(name, box - 16, box - 16)
        return (f'<div class="card" style="left:{cx - (w + 16) / 2:.0f}px;top:{top}px;width:{w + 16:.0f}px;{style}">'
                f'<img src="{c.uri(name)}" style="height:{h:.0f}px;{img_style}">{c.plab}</div>')
    body, idx, rot = '<style>.pw { animation-name: slam !important; animation-duration: .45s !important; }</style>', 0, ["-4deg", "3deg", "-3deg", "2deg"]
    for i, (_d, sc) in enumerate(B.scenes):
        g, t0, k = B.layer[i], B.starts[i], sc["kind"]
        body += f'\n<div class="L L{g}"' + (' style="background:#ffd166;color:#1b0910" data-on="yellow"' if k == "benefits" else "") + ">"
        if k == "hook":
            body += (f'\n <div class="blob" style="width:760px;height:760px;left:-110px;top:470px;animation:popr .6s {t0 + .1:.1f}s both"></div>'
                     f'\n <div class="abs" style="left:40px;top:146px;font:700 19px Outfit;letter-spacing:.24em">{esc(c.name.upper())}</div>'
                     f'\n <div class="abs big" data-fit="232" style="left:40px;top:184px;width:460px;font-size:76px">{pw(sc["headline"], t0, .05)}</div>')
            photo = first_photo(c, sc)
            if photo:
                body += "\n " + card(photo, 270, 400, 180, f"--r:6deg;animation:popr .55s {t0 + 1:.2f}s both")
        elif k == "photo":
            body += (f'\n <div class="blob" style="width:760px;height:760px;left:-110px;top:470px"></div>'
                     f'\n <div class="abs big" data-fit="186" style="left:40px;top:146px;width:460px;font-size:62px">{pw(sc["headline"], t0, .05)}</div>'
                     f'\n {card(sc["photo"], 268, 340, 236, f"--r:-4deg;animation:popr .6s {A(i, .3)} both", B.drift(g))}')
            if sc.get("sticker"):
                body += (f'\n <div class="stk" style="right:40px;top:330px;width:118px;height:118px;font-size:19px;--r:12deg;animation:popr .5s {A(i, .9)} both">'
                         f'{lines(sc["sticker"])}</div>')
        elif k == "products":
            if sc.get("headline"):
                body += f'\n <div class="abs big" data-fit="96" style="left:40px;top:146px;width:460px;font-size:50px">{pw(sc["headline"], t0, 0)}</div>'

            def make(it, n, base=idx):
                w, h = c.fit(it["photo"], 264, 264)
                left = 270 - (w + 16) / 2
                return (f'<div class="card" style="left:{left:.0f}px;top:250px;width:{w + 16:.0f}px;--r:{rot[(base + n) % 4]};animation:popr .45s __T__ both">'
                        f'<img src="{c.uri(it["photo"])}" style="height:{h:.0f}px">{c.plab}<div class="lab" data-fit="58">{words([(plain(it["name"]).upper(), "")], None, .07, .15)}</div></div>'
                        f'<div class="abs" style="left:{left + w + 16 - 60:.0f}px;top:236px;--r:12deg;animation:popr .4s calc(var(--t) + .25s) both">'
                        f'<div class="cnt" style="position:static">{base + n + 1}/{total}</div></div>')
            body += f'\n {seq(B, i, sc["items"], make)}'
            idx += len(sc["items"])
        elif k == "benefits":
            body += (f'\n <div class="abs big" data-fit="70" style="left:40px;top:146px;width:460px;font-size:64px;color:#c2185b">{pw(sc["headline"], t0, .05)}</div>'
                     f'\n {tiles(B, i, dict(bg="#fff", bd="none", sh="0 10px 24px rgba(194,24,91,.18)", disc="#c2185b", ic="#fff", tf="800 25px/1.05 Brico", tc="#1b0910", sc="#c2185b"), sc["tiles"])}')
        elif k == "end":
            body += ('\n <div class="blob" style="width:760px;height:760px;left:-110px;top:560px"></div>'
                     + endcard(B, i, dict(pics=[(140, 140, 66, 118, -10), (170, 170, 185, 90, 3), (140, 140, 334, 118, 10)],
                                          pr="22px", pb="border:6px solid #fff;box-shadow:0 16px 30px rgba(60,0,20,.4)", ink="#fff", acc="#ffd166", bg="#c2185b",
                                          acc_cls="y", hf="800 46px/.98 Brico;text-transform:uppercase;letter-spacing:-.02em", hc="#fff",
                                          btn=lambda t: f'<span class="ycta">{t}</span>', pill="background:rgba(27,9,16,.1);color:#1b0910", pc="#1b0910")))
        body += "\n</div>"
    hook = kind_index(B, "hook")
    poster = B.starts[hook[0]] + min(2.2, B.scenes[hook[0]][0] - .2) if hook else 1.0
    return B, css, body, poster


# ============================================================ chat: how it works on WhatsApp
_DOODLE = ("<svg xmlns='http://www.w3.org/2000/svg' width='150' height='150' fill='none' stroke='#8a7a66' stroke-opacity='.09' stroke-width='1.6' stroke-linecap='round'>"
           "<circle cx='20' cy='22' r='7'/><path d='M60 14l4 8 9 1-7 6 2 9-8-5-8 5 2-9-7-6 9-1z'/><path d='M112 20c6-8 18 0 10 8l-10 10-10-10c-8-8 4-16 10-8z'/>"
           "<path d='M18 78c8-10 22-10 30 0'/><rect x='70' y='66' width='22' height='16' rx='4'/><path d='M120 72a10 10 0 1 0 8 16 8 8 0 1 1-8-16z'/>"
           "<path d='M14 124l10-10 10 10-10 10z'/><circle cx='70' cy='122' r='3'/><circle cx='82' cy='126' r='2'/><path d='M108 118q8-12 16 0t16 0'/></svg>")
WALL = "data:image/svg+xml;utf8," + quote(_DOODLE)
TICKS = '<svg width="17" height="11" viewBox="0 0 17 11"><path d="M1 6l3 3 6-7M7 8l1 1 6-7" fill="none" stroke="#53bdeb" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
SBAR_R = ('<svg width="18" height="12" viewBox="0 0 18 12"><rect x="0" y="8" width="3" height="4" rx="1" fill="#000"/><rect x="5" y="5.5" width="3" height="6.5" rx="1" fill="#000"/>'
          '<rect x="10" y="3" width="3" height="9" rx="1" fill="#000"/><rect x="15" y="0" width="3" height="12" rx="1" fill="#000"/></svg>'
          '<svg width="16" height="12" viewBox="0 0 16 12"><path d="M8 11.5l2.4-2.6a3.4 3.4 0 0 0-4.8 0zM3.6 6.9a6.2 6.2 0 0 1 8.8 0l1.5-1.6a8.4 8.4 0 0 0-11.8 0zM.6 3.7a10.4 10.4 0 0 1 14.8 0L16.9 2A12.6 12.6 0 0 0-.9 2z" fill="#000"/></svg>'
          '<svg width="26" height="12" viewBox="0 0 26 12"><rect x=".5" y=".5" width="22" height="11" rx="3.5" fill="none" stroke="#000" stroke-opacity=".4"/>'
          '<rect x="2" y="2" width="17" height="8" rx="2" fill="#000"/><rect x="23.6" y="4" width="1.6" height="4" rx=".8" fill="#000" fill-opacity=".4"/></svg>')
CAM = '<svg width="24" height="20" viewBox="0 0 24 20"><path d="M3 5h4l2-3h6l2 3h4v13H3z" fill="none" stroke="#007aff" stroke-width="1.7" stroke-linejoin="round"/><circle cx="12" cy="11" r="3.6" fill="none" stroke="#007aff" stroke-width="1.7"/></svg>'
MIC = '<svg width="16" height="24" viewBox="0 0 16 24"><rect x="4" y="1" width="8" height="14" rx="4" fill="none" stroke="#007aff" stroke-width="1.7"/><path d="M1 11a7 7 0 0 0 14 0M8 18v4" fill="none" stroke="#007aff" stroke-width="1.7" stroke-linecap="round"/></svg>'
PHONE_CSS = f"""
.ip {{ position: absolute; width: 350px; height: 730px; border-radius: 60px; padding: 12px;
      background: linear-gradient(135deg, #5a5a5f 0%, #232326 14%, #3a3a3e 45%, #1a1a1c 80%, #4a4a4e 100%);
      box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.22), inset 0 0 0 6px #0c0c0d, 0 50px 90px rgba(40,10,25,.38), 0 14px 30px rgba(0,0,0,.25); }}
.ip .bt {{ position: absolute; width: 5px; border-radius: 3px; background: linear-gradient(90deg, #1e1e20, #5c5c60 60%, #2a2a2c); }}
.ip .scr {{ position: relative; width: 100%; height: 100%; border-radius: 48px; overflow: hidden; background: #efe7de url("{WALL}"); background-size: 150px;
           font-family: "Segoe UI", system-ui, sans-serif; color: #111b21; }}
.ip .isl {{ position: absolute; top: 11px; left: 50%; width: 100px; height: 30px; margin-left: -50px; border-radius: 20px; background: #000; z-index: 6; }}
.ip .sb {{ height: 50px; display: flex; align-items: center; justify-content: space-between; padding: 8px 26px 0 36px; background: #f6f5f3; font: 600 16px "Segoe UI"; }}
.ip .sb .r {{ display: flex; gap: 6px; align-items: center; }}
.ip .hd {{ display: flex; align-items: center; gap: 10px; padding: 6px 14px 10px 8px; background: #f6f5f3; border-bottom: 1px solid #dedcd8; }}
.ip .hd .bk {{ color: #007aff; font: 400 34px/1 "Segoe UI"; margin: -4px 2px 0 4px; }}
.ip .hd .av {{ width: 40px; height: 40px; border-radius: 50%; background: radial-gradient(circle at 35% 30%, #8a2440, #4a0a1b); color: #f3dca8;
              display: flex; align-items: center; justify-content: center; font: 500 20px Bodoni; }}
.ip .hd .nm {{ font: 600 17px "Segoe UI"; }} .ip .hd .st {{ font: 400 13px "Segoe UI"; color: #667781; }}
.ip .ms {{ position: absolute; top: 108px; left: 0; right: 0; bottom: 70px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; overflow: hidden; }}
.ip .dt {{ align-self: center; background: #fff; color: #54656f; font: 500 12.5px "Segoe UI"; padding: 4px 12px; border-radius: 8px; box-shadow: 0 1px .5px rgba(0,0,0,.13); margin-bottom: 4px; }}
.ip .slot {{ display: grid; }} .ip .slot > * {{ grid-area: 1 / 1; }}
.ip .m {{ position: relative; max-width: 80%; padding: 8px 10px 7px 11px; border-radius: 12px; font: 400 17px/1.32 "Segoe UI"; box-shadow: 0 1px .5px rgba(0,0,0,.13); }}
.ip .m.o {{ justify-self: end; background: #d9fdd3; border-top-right-radius: 0; }}
.ip .m.i {{ justify-self: start; background: #fff; border-top-left-radius: 0; }}
.ip .m.o::after, .ip .m.i::after {{ content: ""; position: absolute; top: 0; border-bottom: 10px solid transparent; }}
.ip .m.o::after {{ right: -8px; border-left: 9px solid #d9fdd3; }} .ip .m.i::after {{ left: -8px; border-right: 9px solid #fff; }}
.ip .tm {{ float: right; display: inline-flex; align-items: center; gap: 3px; margin: 7px -2px -4px 10px; font: 400 11.5px "Segoe UI"; color: #667781; }}
.ip .ty {{ justify-self: start; display: flex; gap: 5px; align-items: center; height: 38px; }}
.ip .ty i {{ width: 8px; height: 8px; border-radius: 50%; background: #8696a0; animation: typing .9s ease-in-out infinite; }}
.ip .ty i:nth-child(2) {{ animation-delay: .15s; }} .ip .ty i:nth-child(3) {{ animation-delay: .3s; }}
.ip .in {{ position: absolute; left: 0; right: 0; bottom: 0; height: 70px; background: #f6f5f3; border-top: 1px solid #dedcd8;
          display: flex; align-items: center; gap: 12px; padding: 0 14px 16px; color: #007aff; font: 300 30px/1 "Segoe UI"; }}
.ip .in .f {{ flex: 1; height: 36px; border-radius: 18px; background: #fff; border: 1px solid #dedcd8; }}
.ip .hi {{ position: absolute; bottom: 7px; left: 50%; width: 124px; height: 5px; margin-left: -62px; border-radius: 3px; background: #111; }}
.ip .gl {{ position: absolute; inset: 0; border-radius: 48px; pointer-events: none; z-index: 7;
          background: linear-gradient(118deg, rgba(255,255,255,.16) 0%, rgba(255,255,255,.04) 26%, rgba(255,255,255,0) 40%); }}
"""
CHAT_CSS = """body { background: radial-gradient(ellipse 90% 60% at 50% 40%, #fffaf3, #f3ebe0); color: #2a0d18; }
.step { position: absolute; left: 36px; right: 36px; top: 154px; display: flex; align-items: center; gap: 14px; }
.step b { display: flex; flex: none; width: 56px; height: 56px; border-radius: 50%; background: #6d1a36; color: #fff; align-items: center; justify-content: center; font: 500 36px Bodoni;
          box-shadow: 0 8px 18px rgba(109,26,54,.3); }
.step span { font: 500 36px/1.05 Bodoni; }
.gd2 { background: linear-gradient(100deg, #8a5c10, #c8923c 40%, #8a5c10 70%, #c8923c); background-size: 200% 100%; -webkit-background-clip: text; background-clip: text;
       color: transparent !important; animation: wIn .6s cubic-bezier(.2,.8,.2,1) both, gShift 3s linear infinite; }
.wabtn { position: relative; overflow: hidden; display: inline-flex; align-items: center; gap: 12px; padding: 20px 36px; border-radius: 99px;
         background: linear-gradient(180deg, #25d366, #1aa851); color: #fff; font: 700 26px Outfit; box-shadow: 0 14px 30px rgba(31,168,85,.38); }
.wabtn::after { content: ""; position: absolute; top: -20%; bottom: -20%; width: 30%; left: -50%; transform: skewX(-18deg);
                background: linear-gradient(90deg, transparent, rgba(255,255,255,.6), transparent); animation: shine 1.8s ease-in-out infinite; }
""" + PHONE_CSS


def phone(c, msgs, left, top, times=None, scale=1.0, extra=""):
    """A realistic phone with a WhatsApp chat. times: per message (appear_s, typing_from_s or None); None = all shown."""
    rows = '<div class="dt">Today</div>'
    for n, m in enumerate(msgs):
        who = "o" if m.get("from") == "customer" else "i"
        tick = TICKS if who == "o" else ""
        style, typing = "", ""
        if times:
            show, ty = times[n]
            style = f' style="animation:msgIn .35s cubic-bezier(.2,.8,.2,1) {show:.2f}s both"'
            if ty is not None:
                typing = f'<div class="m i ty" style="animation:msgIn .3s {ty:.2f}s both, hideA .01s {show:.2f}s forwards"><i></i><i></i><i></i></div>'
        pic = ""
        if m.get("photo"):                      # a photo sent in the chat, shown whole like WhatsApp does
            pw_, ph_ = c.fit(m["photo"], 230, 110)   # no taller than this, or the last messages slip below the safe area
            pic = (f'<img src="{c.uri(m["photo"])}" style="display:block;width:{pw_:.0f}px;height:{ph_:.0f}px;border-radius:9px;'
                   f'margin:-4px -6px 6px -7px">')
        rows += f'<div class="slot">{typing}<div class="m {who}"{style}>{pic}{esc(m.get("text", ""))}<span class="tm">10:{24 + n // 2}{tick}</span></div></div>'
    return f"""<div class="ip" style="left:{left}px;top:{top}px;transform:scale({scale});transform-origin:top left;{extra}">
  <div class="bt" style="left:-4px;top:150px;height:34px"></div><div class="bt" style="left:-4px;top:205px;height:62px"></div>
  <div class="bt" style="left:-4px;top:280px;height:62px"></div><div class="bt" style="right:-4px;top:230px;height:96px"></div>
  <div class="scr"><div class="isl"></div>
   <div class="sb"><span>10:25</span><span class="r">{SBAR_R}</span></div>
   <div class="hd"><span class="bk">‹</span><div class="av">{esc(c.name[:1].upper())}</div><div><div class="nm">{esc(c.name)}</div><div class="st">online</div></div></div>
   <div class="ms">{rows}</div>
   <div class="in"><span>+</span><div class="f"></div>{CAM}{MIC}</div><div class="hi"></div>
  </div><div class="gl"></div></div>"""


def chat(c):
    kinds = [sc["kind"] for sc in c.ad["scenes"]]
    groups, i = [], 0
    while i < len(kinds):                         # consecutive chat scenes share one phone
        j = i
        while kinds[i] == "chat" and j + 1 < len(kinds) and kinds[j + 1] == "chat":
            j += 1
        groups.append(list(range(i, j + 1)))
        i = j + 1
    B = Board(c, groups)
    A, acc = B.at, "gd2 it"
    all_msgs = [m for sc in c.ad["scenes"] if sc["kind"] == "chat" for m in sc["messages"]]
    body, step_no, shown = "", 0, 0
    for g, members in enumerate(groups):
        first = members[0]
        sc, t0, k = B.scenes[first][1], B.starts[first], B.scenes[first][1]["kind"]
        body += f'\n<div class="L L{g}"' + (' style="background:radial-gradient(ellipse 80% 60% at 50% 40%, #0b7a6b, #054a40);color:#fff"' if k == "claim" else "") + ">"
        if k == "hook":
            names = sc.get("photos") or c.ad.get("photos", [])[:3]
            thumbs = ""
            for n, (name, r) in enumerate(zip(names[:3], ["-6deg", "0deg", "6deg"])):
                w, h = c.fit(name, 132, 132)
                thumbs += (f'<div class="fr" style="position:relative;width:{w:.0f}px;height:{h:.0f}px;align-self:center;border-radius:22px;border:4px solid #fff;'
                           f'box-shadow:0 14px 30px rgba(42,13,24,.2);--r:{r};animation:popr .5s {t0 + .8 + n * .2:.1f}s both"><img src="{c.uri(name)}">{c.plab}</div>')
            body += (f'\n <div class="abs center" style="top:144px;animation:logoIn .8s {t0 + .05:.2f}s both">{c.logo_html("#2a0d18", "#8a5c10", 24, "#f8f1e8", 66)}</div>'
                     f'\n <div class="abs center fit" data-fit="156" style="top:226px;font:500 64px/1.05 Bodoni">{words(segs(sc["headline"], acc), t0, .12, .2)}</div>')
            if thumbs:
                body += f'\n <div class="abs center" style="top:388px;height:132px;display:flex;justify-content:center;gap:22px">{thumbs}</div>'
            if sc.get("pill"):
                body += (f'\n <div class="abs center" style="top:552px;animation:slam .5s {t0 + 1.5:.1f}s both"><span style="display:inline-block;padding:14px 30px;'
                         f'border-radius:99px;background:#6d1a36;color:#fff;font:700 24px Outfit">{esc(sc["pill"])}</span></div>')
        elif k == "chat":
            times, msgs = [], all_msgs[:shown]
            times += [(t0, None)] * shown
            for n_scene, i in enumerate(members):
                s = B.starts[i]
                t = s + (.35 if n_scene == 0 else .2)
                for m in B.scenes[i][1]["messages"]:
                    if m.get("from") == "customer":
                        times.append((t, None))
                    else:
                        times.append((t + 1.2, t + .4))
                        t += 1.2
                    msgs.append(m)
                step_no += 1
                last = n_scene == len(members) - 1
                d = B.scenes[i][0] + (1.2 if last else .2)
                body += (f'\n <div class="abs" style="inset:0;animation:blink {d:.1f}s linear {A(i)} both"><div class="step"><b>{step_no}</b>'
                         f'<span data-fit="92">{words(segs(B.scenes[i][1]["headline"], acc), s, .09, .1)}</span></div></div>')
            shown = len(msgs)
            body += (f'\n <div class="abs" style="inset:0;animation:inUp .8s cubic-bezier(.2,.8,.2,1) {A(first, .05)} both"><div class="abs" style="inset:0;'
                     f'animation:floatY 4s ease-in-out {A(first)} infinite">{phone(c, msgs, 161, 266, times, scale=.62)}</div></div>')
        elif k == "step":
            step_no += 1
            body += f'\n <div class="step"><b>{step_no}</b><span data-fit="92">{words(segs(sc["headline"], acc), t0, .09, .1)}</span></div>'
            photo = first_photo(c, sc)
            if photo:
                w, h = c.fit(photo, 240, 240)
                body += (f'\n <div class="fr" style="left:{270 - w / 2:.0f}px;top:{264 + (240 - h) / 2:.0f}px;width:{w:.0f}px;height:{h:.0f}px;border-radius:30px;border:5px solid #fff;'
                         f'box-shadow:0 30px 60px rgba(42,13,24,.25);animation:inUp .7s {A(first, .2)} both"><img src="{c.uri(photo)}" style="{B.drift(g)}">{c.plab}'
                         f'<div class="sw" style="animation-delay:{A(first, .6)}"></div></div>')
            pills = "".join(f'<span class="row" style="gap:8px;padding:10px 16px;border-radius:99px;background:#fff;box-shadow:0 6px 16px rgba(42,13,24,.1);'
                            f'font:600 20px Outfit;color:#6d1a36;--r:0deg;animation:popr .45s {A(first, .7 + n * .3)} both">{icon(p.get("icon", "check"), 24, "#6d1a36")}{esc(p.get("text", ""))}</span>'
                            for n, p in enumerate(sc.get("pills", [])[:3]))
            if pills:
                body += f'\n <div class="abs" style="left:36px;right:36px;top:518px;display:flex;justify-content:center;gap:10px;flex-wrap:wrap">\n  {pills}\n </div>'
        elif k == "claim":
            body += (f'\n <div class="abs center" style="top:150px;--r:0deg;animation:popr .6s {A(first, .05)} both"><span style="display:inline-block;'
                     f'filter:drop-shadow(0 12px 30px rgba(0,0,0,.35))">{icon(sc.get("icon", "wa"), 110, "#25d366" if sc.get("icon", "wa") == "wa" else "#fff")}</span></div>')
            if sc.get("line"):
                body += f'\n <div class="abs center fit" data-fit="64" style="top:272px;font:500 54px/1.05 Bodoni">{words([(sc["line"], "")], t0, .1, .3)}</div>'
            body += f'\n <div class="abs center fit" data-fit="132" style="top:340px;font:500 106px/1 Bodoni">{words([(sc["big"], "gd")], t0, .1, .55)}</div>'
            if sc.get("sub"):
                body += f'\n <div class="abs center fit" data-fit="36" style="top:470px;font:600 26px Outfit">{words([(sc["sub"], "")], t0, .06, .8)}</div>'
            if sc.get("small"):
                body += f'\n <div class="abs center fit" data-fit="30" style="top:516px;font:500 22px Outfit;opacity:.85;animation:inUp .6s {A(first, 1.4)} both">{esc(sc["small"])}</div>'
        elif k == "end":
            wa = sc.get("icon", "wa")
            body += (f'\n <div class="abs" style="inset:0;transform-origin:50% 28%;--r:-6deg;animation:popr .7s cubic-bezier(.2,.8,.2,1) {A(first, .05)} both">'
                     f'{phone(c, all_msgs, 210, 146, None, scale=.34)}</div>'
                     f'\n <div class="abs center fit" data-fit="90" style="top:402px;font:500 38px/1.12 Bodoni">{words(segs(sc["headline"], acc), t0, .1, .4)}</div>'
                     f'\n <div class="abs center" style="top:494px;--td:{t0 + 1.35:.2f}s;animation:inUp .6s {A(first, .9)} both"><span class="press">'
                     f'<span class="wabtn" style="padding:14px 28px;font-size:23px">{icon(wa, 34, "#fff")}{esc(sc["cta"])}</span><span class="tap"></span></span></div>')
            if sc.get("contact"):
                body += f'\n <div class="abs center fit" data-fit="30" style="top:564px;font:700 22px Outfit;animation:inUp .6s {A(first, 1.1)} both">{esc(sc["contact"])}</div>'
        body += "\n</div>"
    end = kind_index(B, "end")
    poster = B.starts[end[0]] + min(2.0, B.scenes[end[0]][0] - .2) if end else 1.0
    return B, CHAT_CSS, body, poster


LOOKS = {"storyboard": storyboard, "noir": noir, "pop": pop, "chat": chat}


BANNER_CSS = """.banner { position: absolute; left: 16px; top: 14px; z-index: 50; padding: 5px 11px; border-radius: 99px; white-space: nowrap;
          background: rgba(0,0,0,.5); color: #fff; border: 1px solid rgba(255,255,255,.45); font: 600 11px Outfit; letter-spacing: .14em;
          text-transform: uppercase; }"""


def build(ad, brand, photos, logo, timings, cfg, banner=""):
    """(Board, html, poster_second) for one look ad. ad must already have fitted durations.
    banner: the draft label, shown small in the top corner (empty for approved, final ads)."""
    c = Ctx(ad, brand, photos, logo, timings, cfg)
    B, css, body, poster = LOOKS[ad["look"]](c)
    if ad.get("thumb") is not None:
        poster = float(ad["thumb"])
    if banner:
        body += f'<div class="banner">{esc(banner)}</div>'
    return B, page(css + BANNER_CSS, body, B.css()), poster


# ---------------------------------------------------------------- rendering
FIT_JS = """() => {
  // Shrink any headline that would run past its space, measured with every animation at its end state.
  const off = document.createElement('style');
  off.textContent = '*, *::before, *::after { animation: none !important; }';
  document.head.appendChild(off);
  let shrunk = 0;
  for (const el of document.querySelectorAll('[data-fit]')) {
    const maxH = +el.dataset.fit;
    let fs = parseFloat(getComputedStyle(el).fontSize);
    const min = fs * .6;
    const over = () => el.scrollHeight > maxH + 1 || el.scrollWidth > el.clientWidth + 1;
    if (over()) shrunk++;
    while (over() && fs > min) { fs -= 1; el.style.fontSize = fs + 'px'; }
  }
  off.remove();
  return shrunk;
}"""

SAFE_JS = """([S, tol]) => {
  const vis = el => { let o = 1; for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const cs = getComputedStyle(e); if (cs.display === 'none' || cs.visibility === 'hidden') return 0; o *= +cs.opacity; } return o; };
  const out = [], bad = r => r.width > 1 && r.height > 1 && r.right > 0 && r.left < 540 && r.bottom > 0 && r.top < 960 &&
      (r.top < S.top - tol || r.bottom > S.bottom + tol || r.left < S.left - tol || r.right > S.right + tol);
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = tw.nextNode());) {
    if (!n.textContent.trim() || n.parentElement.closest('style,script,.banner,.ip .sb,.ip .in,.ip .tm,.ip .hd')) continue;
    const rg = document.createRange(); rg.selectNodeContents(n); const r = rg.getBoundingClientRect();
    if (bad(r) && vis(n.parentElement) > .15) out.push(['text', n.textContent.trim().slice(0, 40)]);
  }
  for (const el of document.querySelectorAll('.card img, .gf img, .fr img, .cta, .ycta, .wabtn, .ip .m')) {
    const r = el.getBoundingClientRect();
    if (bad(r) && vis(el) > .15) out.push([el.tagName === 'IMG' ? 'photo' : 'button', (el.getAttribute('src') || el.className).split('/').pop().slice(0, 30)]);
  }
  return out; }"""


def seek(pg, t):
    pg.evaluate("t => document.getAnimations().forEach(a => { a.currentTime = t; })", t * 1000)


def render(browser, html, total, poster_t, out_video, out_poster, fps, ffmpeg, video=True, label=""):
    """Write the frames (and the poster image) of one look ad. Returns warnings about the safe area."""
    out_video.parent.mkdir(parents=True, exist_ok=True)
    src = out_video.parent.resolve() / f"_{out_video.stem}.html"
    src.write_text(html, encoding="utf-8")
    pg = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=2)
    pg.set_default_timeout(180000)        # a slow frame on a busy machine should wait, not stop the render
    try:
        pg.goto(src.as_uri())
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(500)
        shrunk = pg.evaluate(FIT_JS)
        if shrunk:
            print(f"Note: {label}: {shrunk} line(s) were too long for their space and were set smaller")
        pg.evaluate("document.getAnimations().forEach(a => a.pause())")
        seek(pg, poster_t)
        pg.add_style_tag(content=".tap { display: none !important; }")
        pg.screenshot(path=str(out_poster))
        pg.evaluate("document.querySelectorAll('style').forEach(s => { if (s.textContent.includes('.tap { display: none')) s.remove(); })")
        pg.evaluate("document.getAnimations().forEach(a => a.pause())")   # the tap animations restart when shown again
        if video:
            proc = subprocess.Popen([ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-r", str(fps), "-i", "-",
                                     "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p", "-color_range", "tv", "-c:v", "libx264",
                                     "-crf", "18", "-preset", "slow", "-movflags", "+faststart", str(out_video)], stdin=subprocess.PIPE)
            for f in range(int(round(total * fps))):
                seek(pg, f / fps)
                proc.stdin.write(pg.screenshot(type="jpeg", quality=93))
            proc.stdin.close()
            if proc.wait() != 0:
                sys.exit(f"ffmpeg failed on {out_video}")
        # Safe-area check: anything outside the band for 0.6 s or more (a brief pop-in that overshoots is fine)
        seen = {}
        for f in range(int(total / .2) + 1):
            seek(pg, f * .2)
            for kind, what in {tuple(x) for x in pg.evaluate(SAFE_JS, [SAFE, 2])}:
                n, t = seen.get((kind, what), (0, f * .2))
                seen[(kind, what)] = (n + 1, t)
        return [f"{label}: {kind} {what!r} sits where Reels/Shorts cover it (from {t:.1f} s)" for (kind, what), (n, t) in seen.items() if n >= 3]
    finally:
        pg.close()
        src.unlink(missing_ok=True)
