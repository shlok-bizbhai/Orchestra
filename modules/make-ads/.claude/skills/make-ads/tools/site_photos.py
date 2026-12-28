"""Collect product photo candidates from a client's website, and prepare the ones chosen for ads.

  site_photos.py collect <url> --out <new empty folder> [--also <url> ...]
      Downloads the page's images, best first, and writes manifest.json and sheet.png (a labelled contact sheet).
      "Best" means the site's own bestseller, trending or top-rated marks and star ratings, including pages
      such as "Bestsellers" linked from the main page. If the site shows none, the photos keep the site's
      own order, so the pieces it puts first come first.
  site_photos.py prepare <photo> <client images folder> --name <new-file-name.jpg>
      Trims plain white edges and saves the photo at its original size. Small photos are not enlarged
      here: render.py AI-upscales them from this original, which is much sharper.
  site_photos.py logo <url> --out <new empty folder>
      Saves the site's logo candidates (header images and marks named "logo") as PNGs, best guess first.
      Only for the client's own website.

Run with `python -I`, so that nothing in the download folder can be imported.
"""
import argparse
import io
import json
import math
import re
import sys
from datetime import date
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

from PIL import Image, ImageChops, ImageDraw, ImageFilter, UnidentifiedImageError
from playwright.sync_api import sync_playwright

MIN_SIDE = 300
MAX_PHOTOS = 80
TARGET_WIDTH = 1000
MAX_SCALE = 3
MAX_EXTRA_PAGES = 3
# Each image comes with the text and class names of the product card around it, where badges and ratings sit.
LIST_IMAGES = """() => [...document.images].map(i => {
  let card = i, text = '';
  for (let k = 0; k < 6 && card.parentElement; k++) {
    card = card.parentElement;
    text = (card.innerText || '').trim();
    if (text.length > 15) break;
  }
  const classes = [...card.querySelectorAll('*')].slice(0, 60).map(n => String(n.className || '')).join(' ');
  const sets = [i.getAttribute('srcset') || '', i.getAttribute('data-srcset') || '',
                ...[...(i.closest('picture')?.querySelectorAll('source') || [])].map(s => s.getAttribute('srcset') || '')];
  const extra = ['data-src', 'data-zoom-image', 'data-large_image', 'data-large', 'data-full', 'data-original', 'data-hires', 'data-zoom']
    .map(a => i.getAttribute(a)).filter(Boolean);
  const all = sets.join(',').split(',').map(s => s.trim().split(/\s+/)[0]).filter(Boolean).concat(extra, [i.getAttribute('src') || ''])
    .map(u => { try { return new URL(u, location.href).href; } catch { return ''; } }).filter(Boolean);
  return {url: i.currentSrc || i.src, larger: [...new Set(all)], width: i.naturalWidth, height: i.naturalHeight, alt: i.alt,
          card_text: text.replace(/\\s+/g, ' ').slice(0, 240), classes: classes.slice(0, 400)};
})"""
LIST_LINKS = "() => [...document.querySelectorAll('a[href]')].map(a => ({url: a.href, text: (a.innerText || '').trim().slice(0, 60)}))"
BADGE = re.compile(r"(?:best\s*-?\s*sell|top\s*-?\s*sell|most\s+(?:loved|popular|wanted)|trending|top\s*-?\s*rated|customer\s+favou?rite|popular)\w*", re.I)
RATING = re.compile(r"\b([1-5](?:\.\d)?)\s*(?:★|stars?\b|/\s*5\b|out\s+of\s+5)", re.I)
REVIEWS = re.compile(r"(\d[\d,]*)\s*(?:reviews?|ratings?)\b", re.I)


def signals(item):
    """The site's own marks of a popular piece, and a score to sort by."""
    found, score = [], 0.0
    badge = BADGE.search(item["card_text"]) or BADGE.search(item["classes"].replace("-", " ").replace("_", " "))
    if badge:
        found.append(f'marked "{badge.group(0).strip()}"')
        score += 3
    rating = RATING.search(item["card_text"])
    if rating:
        stars = float(rating.group(1))
        reviews = REVIEWS.search(item["card_text"])
        count = int(reviews.group(1).replace(",", "")) if reviews else 0
        found.append(f"rated {stars:g}/5" + (f" from {count:,} reviews" if count else ""))
        if stars >= 4:
            score += stars - 3 + math.log10(count + 1)
    if item.get("page_label"):
        found.append(f'on the site\'s "{item["page_label"]}" page')
        score += 2
    return found, score


def read_page(page, url):
    page.goto(url, wait_until="commit", timeout=90000)
    page.wait_for_timeout(12000)
    for _ in range(14):
        page.mouse.wheel(0, 1400)
        page.wait_for_timeout(500)
    return page.evaluate(LIST_IMAGES), page.evaluate(LIST_LINKS)


def list_images(url, extra):
    """Images from the main page, any bestseller-type pages it links to, and any --also pages, best first."""
    found = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900})
        images, links = read_page(page, url)
        pages = [(u, "") for u in extra]
        site = urlparse(url).netloc
        for link in links:
            if len(pages) - len(extra) >= MAX_EXTRA_PAGES:
                break
            same_site = urlparse(link["url"]).netloc == site
            if same_site and link["url"] != url and BADGE.search(link["text"] + " " + link["url"]):
                if link["url"] not in [u for u, _ in pages]:
                    pages.append((link["url"], link["text"] or "bestsellers"))
        for order, item in enumerate(images):
            found.setdefault(item["url"], {**item, "order": order, "page": url})
        for number, (extra_url, label) in enumerate(pages, 1):
            try:
                more, _ = read_page(page, extra_url)
            except Exception as error:
                print("could not read", extra_url, type(error).__name__)
                continue
            for order, item in enumerate(more):
                row = found.setdefault(item["url"], {**item, "order": number * 10000 + order, "page": extra_url})
                if label:
                    row["page_label"] = label
        browser.close()
    rows = []
    for item in found.values():
        if not item["url"] or min(item["width"], item["height"]) < 250 or max(item["width"], item["height"]) < MIN_SIDE:
            continue
        item["signals"], item["score"] = signals(item)
        rows.append(item)
    rows.sort(key=lambda r: (-r["score"], r["order"]))
    return rows


GOOD_SIDE = 1080   # shorter side a photo needs to stay sharp in a 1080-wide ad
LOW_SIDE = 700     # below this a photo looks soft even in the circle and card shots


def unshrunk(url):
    """The same image without the resize settings sites add to their image addresses, so the
    original, largest file is fetched instead of the small copy the page shows."""
    found = []
    parts = urlparse(url)
    query = urllib.parse.parse_qs(parts.query)
    if parts.path.endswith("/_next/image") and "url" in query:            # Next.js image optimiser
        found.append(urllib.parse.urljoin(url, query["url"][0]))
    path = re.sub(r"_(\d+x\d*|\d*x\d+)(@\dx)?(?=\.(jpe?g|png|webp)$)", "", parts.path, flags=re.I)   # Shopify
    path = re.sub(r"-\d{2,4}x\d{2,4}(?=\.(jpe?g|png|webp)$)", "", path, flags=re.I)                    # WordPress
    path = re.sub(r"/upload/[^/]*[wh]_\d+[^/]*/", "/upload/", path)                                   # Cloudinary
    keep = {k: v for k, v in query.items() if k.lower() not in {"w", "h", "width", "height", "q", "quality", "fit", "resize", "size", "dpr", "auto"}}
    plain = parts._replace(path=path, query=urllib.parse.urlencode(keep, doseq=True)).geturl()
    if plain != url:
        found.append(plain)
    return found


def download(item, out, number):
    """Save the largest version of the image that the site offers."""
    candidates = [item["url"]] + [u for u in item.get("larger", []) if u != item["url"]]
    for u in list(candidates):
        candidates += unshrunk(u)
    best = None
    for url in dict.fromkeys(candidates):
        if Path(urlparse(url).path).suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp") and "/_next/image" not in url:
            continue
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            data = urllib.request.urlopen(request, timeout=40).read()
            with Image.open(io.BytesIO(data)) as image:
                size = image.size
                kind = (image.format or "jpeg").lower().replace("jpeg", "jpg")
        except Exception:
            continue
        if not best or size[0] * size[1] > best[1][0] * best[1][1]:
            best = (data, size, url, kind)
    if not best:
        return None
    data, size, url, kind = best
    stem = Path(unquote(urlparse(item["url"]).path)).stem[:40] or "photo"
    path = out / f"{number:03d}-{stem}.{kind}"
    path.write_bytes(data)
    item["url"], item["width"], item["height"] = url, size[0], size[1]
    short = min(size)
    item["resolution"] = "good" if short >= GOOD_SIDE else "low" if short < LOW_SIDE else "fair"
    return path


def contact_sheet(rows, path, cell=250, columns=8):
    lines = (len(rows) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell, lines * (cell + 24)), "white")
    draw = ImageDraw.Draw(sheet)
    for n, row in enumerate(rows):
        image = Image.open(row["path"]).convert("RGB")
        image.thumbnail((cell - 8, cell - 8))
        x, y = (n % columns) * cell, (n // columns) * (cell + 24)
        sheet.paste(image, (x + 4, y + 4))
        mark = ("  * popular" if row["signals"] else "") + ("  LOW-RES" if row.get("resolution") == "low" else "")
        draw.text((x + 4, y + cell + 4), f"{row['file'][:3]}  {row['width']}x{row['height']}{mark}", fill="black")
    sheet.save(path)


def collect(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        sys.exit(f"{out} is not empty. Give a new, empty folder.")
    rows = []
    for number, item in enumerate(list_images(args.url, args.also)[:MAX_PHOTOS], 1):
        try:
            path = download(item, out, number)
            if path:
                Image.open(path).verify()
                rows.append({"file": path.name, "path": str(path), **item})
        except (OSError, UnidentifiedImageError) as error:
            print("skipped", item["url"], type(error).__name__)
    if not rows:
        sys.exit("No usable photos found on that page.")
    contact_sheet(rows, out / "sheet.png")
    popular = sum(bool(r["signals"]) for r in rows)
    ranking = (f"Best first: {popular} photo(s) carry the site's own bestseller, trending or rating marks"
               if popular else "The site shows no bestseller, trending or rating marks, so photos keep the site's own order")
    keep = ("file", "url", "width", "height", "resolution", "alt", "card_text", "signals", "page")
    manifest = {"source": args.url, "checked_on": date.today().isoformat(), "ranking": ranking,
                "photos": [{k: r.get(k) for k in keep} for r in rows]}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(len(rows), "photos in", out)
    print(ranking)
    low = sum(r.get("resolution") == "low" for r in rows)
    good = sum(r.get("resolution") == "good" for r in rows)
    print(f"Resolution: {good} sharp (at least {GOOD_SIDE} px), {len(rows) - good - low} fair, {low} low (under {LOW_SIDE} px).")
    if not good:
        print("WARNING: the site has no photo large enough to stay sharp in the ads. Ask the client for the original photos.")


def prepare(args):
    image = Image.open(args.photo).convert("RGB")
    white = Image.new("RGB", image.size, "white")
    box = ImageChops.difference(image, white).convert("L").point(lambda v: 255 if v > 14 else 0).getbbox()
    if box:
        image = image.crop(box)
    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    image.save(folder / args.name, quality=93)
    print(folder / args.name, f"{image.width}x{image.height}")


LIST_LOGOS = """() => {
  const out = [];
  const isLogo = n => /logo|brand/i.test([n.id, String(n.className?.baseVal ?? n.className ?? ''), n.getAttribute('alt') || '',
                                          n.getAttribute('src') || '', n.getAttribute('aria-label') || ''].join(' '));
  const inHeader = n => !!n.closest('header, nav, [class*=header i], [id*=header i], [class*=navbar i]');
  document.querySelectorAll('img, svg').forEach((n, i) => {
    const link = n.closest('a');
    const home = link && new URL(link.href, location.href).pathname.replace(/\\/index\\.html?$/, '/') === '/';
    const score = (isLogo(n) || (link && isLogo(link)) ? 3 : 0) + (inHeader(n) ? 2 : 0) + (home ? 1 : 0);
    const r = n.getBoundingClientRect();
    if (score >= 2 && r.width >= 40 && r.height >= 16) {
      n.setAttribute('data-logo-candidate', String(i));
      out.push({key: String(i), tag: n.tagName.toLowerCase(), url: n.currentSrc || n.src || '', score,
                width: Math.round(r.width), height: Math.round(r.height)});
    }
  });
  return out.sort((a, b) => b.score - a.score).slice(0, 6);
}"""


def logo(args):
    """Save the website's logo candidates as transparent PNGs, best guess first, for you to check."""
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        sys.exit(f"{out} is not empty. Give a new, empty folder.")
    saved = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, device_scale_factor=3)
        page.goto(args.url, wait_until="commit", timeout=90000)
        page.wait_for_timeout(8000)
        for n, item in enumerate(page.evaluate(LIST_LOGOS), 1):
            path = out / f"logo-{n}.png"
            suffix = Path(urlparse(item["url"]).path).suffix.lower()
            try:
                if item["tag"] == "img" and suffix in (".png", ".webp") and not item["url"].startswith("data:"):
                    request = urllib.request.Request(item["url"], headers={"User-Agent": "Mozilla/5.0"})
                    source = out / f"logo-{n}-original{suffix}"
                    source.write_bytes(urllib.request.urlopen(request, timeout=40).read())
                    Image.open(source).save(path)   # the original file keeps any transparency at full size
                    source.unlink()
                else:
                    # SVGs, JPGs and inline marks: a 3x screenshot of just the element, with no page background.
                    page.locator(f'[data-logo-candidate="{item["key"]}"]').screenshot(path=str(path), omit_background=True)
            except Exception as error:
                print("skipped a candidate:", type(error).__name__)
                continue
            saved.append(path)
            print(path, f"(shown {item['width']}x{item['height']} on the site)")
        browser.close()
    if not saved:
        sys.exit("No logo found on that page.")
    print("Open each one. Save the real logo as clients/<client-slug>/images/logo.png")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    three = commands.add_parser("logo")
    three.add_argument("url")
    three.add_argument("--out", required=True)
    one = commands.add_parser("collect")
    one.add_argument("url")
    one.add_argument("--out", required=True)
    one.add_argument("--also", action="append", default=[], help="another page of the same site, such as a category page")
    two = commands.add_parser("prepare")
    two.add_argument("photo")
    two.add_argument("folder")
    two.add_argument("--name", required=True)
    args = parser.parse_args()
    {"collect": collect, "prepare": prepare, "logo": logo}[args.command](args)


if __name__ == "__main__":
    main()
