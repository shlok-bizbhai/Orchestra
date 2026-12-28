"""Read a client's brand colours from their website and turn them into an ad palette.

Usage: site_colors.py <url> [--out colours.json] [--shot page.png] [--primary #hex] [--secondary #hex]

Reads only the colours the page's own styles use. It copies no photos, logos or text.
A logo is an image, so its colours are not seen here: look at the screenshot from --shot and
pass --secondary (or --primary) when the logo has a brand colour the page styles do not use.
"""
import argparse
import colorsys
import json
import sys
from collections import Counter
from pathlib import Path

from playwright.sync_api import sync_playwright

COLLECT = """() => {
  const out = [];
  const W = innerWidth;
  const parse = c => {
    const m = c.match(/rgba?\\(([^)]+)\\)/);
    if (!m) return null;
    const p = m[1].split(/[ ,\\/]+/).map(Number);
    if (p.length > 3 && p[3] < 0.6) return null;
    return p.slice(0, 3).map(Math.round);
  };
  for (const el of document.querySelectorAll('body, body *')) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const s = getComputedStyle(el);
    if (s.visibility === 'hidden' || s.display === 'none' || +s.opacity < 0.3) continue;
    const area = Math.min(r.width, W) * r.height;
    const tag = el.tagName.toLowerCase();
    const key = /^(button|a|header|nav)$/.test(tag) || /btn|button|header|navbar|menu|primary/i.test(String(el.className));
    const bg = parse(s.backgroundColor);
    if (bg) out.push({rgb: bg, weight: area, key});
    const hasText = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (hasText) out.push({rgb: parse(s.color), weight: r.width * parseFloat(s.fontSize), key});
  }
  const meta = document.querySelector('meta[name="theme-color"]');
  return {title: document.title, theme: meta ? meta.content : null, items: out.filter(i => i.rgb)};
}"""


def to_hex(rgb):
    return "#%02x%02x%02x" % tuple(round(max(0, min(255, c))) for c in rgb)


def from_hex(text):
    text = text.lstrip("#")
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def hls(rgb):
    return colorsys.rgb_to_hls(*(c / 255 for c in rgb))


def make(h, l, s):
    return to_hex([c * 255 for c in colorsys.hls_to_rgb(h % 1, l, s)])


def luminance(rgb):
    def part(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * part(rgb[0]) + 0.7152 * part(rgb[1]) + 0.0722 * part(rgb[2])


def contrast(a, b):
    high, low = sorted((luminance(from_hex(a)), luminance(from_hex(b))), reverse=True)
    return (high + 0.05) / (low + 0.05)


# Colours that come from web frameworks or chat widgets, not from the brand.
NOT_BRAND = {"#007bff", "#0d6efd", "#dc3545", "#28a745", "#198754", "#ffc107", "#17a2b8", "#25d366", "#1877f2", "#0000ee"}


def is_brand(rgb):
    _, l, s = hls(rgb)
    return s >= 0.45 and 0.15 <= l <= 0.8 and to_hex(rgb) not in NOT_BRAND


def rank(items):
    """Brand-like colours, most prominent first. Near-identical shades are merged."""
    scores = Counter()
    for item in items:
        rgb = tuple(item["rgb"])
        if is_brand(rgb):
            scores[rgb] += item["weight"] * (6 if item["key"] else 1)
    merged = []
    for rgb, score in scores.most_common():
        for row in merged:
            if sum(abs(a - b) for a, b in zip(rgb, row["rgb"])) < 45:
                row["score"] += score
                break
        else:
            merged.append({"rgb": rgb, "score": score})
    merged.sort(key=lambda r: -r["score"])
    return merged


def lift(h, s, base, start):
    """Lighten until the colour reads clearly on the dark base."""
    l = start
    while contrast(make(h, l, s), base) < 5 and l < 0.9:
        l += 0.01
    return make(h, l, s)


def build_palette(primary, secondary):
    h1, l1, s1 = hls(from_hex(primary))
    h2, l2, s2 = hls(from_hex(secondary))
    base = make(h1, 0.07, min(s1, 0.5))
    accent = lift(h1, max(s1, 0.55), base, max(l1, 0.45))
    accent2 = lift(h2, max(s2, 0.55), base, max(l2, 0.5))
    ink_options = ["#ffffff", "#14100c"]
    cta_ink = max(ink_options, key=lambda c: min(contrast(c, accent), contrast(c, accent2)))
    return {
        "base": base,
        "glow": make(h1, min(max(l1, 0.34), 0.48), max(s1, 0.55)),
        "glow2": make(h2, min(max(l2, 0.36), 0.5), max(s2, 0.5)),
        "glow3": make(h1, 0.24, min(s1, 0.55)),
        "ink": make(h1, 0.96, 0.25),
        "accent": accent,
        "accent2": accent2,
        "muted": make(h1, 0.66, 0.12),
        "card": make(h1, 0.12, min(s1, 0.4)),
        "cta_ink": cta_ink,
    }


def read_site(url, shot):
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 850})
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        if shot:
            page.screenshot(path=shot)
        data = page.evaluate(COLLECT)
        browser.close()
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--out")
    ap.add_argument("--shot")
    ap.add_argument("--primary")
    ap.add_argument("--secondary")
    args = ap.parse_args()

    data = read_site(args.url, args.shot)
    ranked = rank(data["items"])
    found = [to_hex(r["rgb"]) for r in ranked[:8]]
    primary = args.primary or (found[0] if found else None)
    if not primary:
        sys.exit("No brand colours found on the page. Use the default palette, or pass --primary.")
    others = [c for c in found if abs(hls(from_hex(c))[0] - hls(from_hex(primary))[0]) > 0.04]
    secondary = args.secondary or (others[0] if others else primary)

    result = {"source": args.url, "page_title": data["title"], "theme_color": data["theme"], "found": found,
              "primary": primary, "secondary": secondary, "palette": build_palette(primary, secondary)}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text.encode("ascii", "replace").decode())


if __name__ == "__main__":
    main()
