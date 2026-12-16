"""Feed (1080x1080) and story (1080x1920) images from real photos and the script's image text.
Ported from make_ad_images.py; colours, logo and website come from brand.json."""
import os

from PIL import Image, ImageDraw, ImageFont

WHITE = (255, 255, 255)
DEFAULT_FONTS = {"head": "C:/Windows/Fonts/georgiab.ttf", "body": "C:/Windows/Fonts/segoeui.ttf",
                 "bold": "C:/Windows/Fonts/segoeuib.ttf"}  # brand.json "image_fonts" can override these
F_HEAD, F_BODY, F_BOLD = DEFAULT_FONTS["head"], DEFAULT_FONTS["body"], DEFAULT_FONTS["bold"]


def font(p, s):
    return ImageFont.truetype(p, s)


def logo_white(src, h):
    logo = Image.open(src).convert("RGBA")
    w = round(logo.width * h / logo.height)
    a = logo.split()[3].resize((w, h), Image.LANCZOS)
    img = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    img.putalpha(a)
    return img


def wrap(draw, text, fnt, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=fnt) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def cover(img, w, h, crop):
    W, H = img.size
    l, t, r, b = crop
    img = img.crop((int(W * l), int(H * t), int(W * r), int(H * b)))
    s = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def _cols(brand):
    c = brand["image_colors"]
    return tuple(c["terra"]), tuple(c["deep"])


def draw_text_block(d, x, y, ad, maxw, big, terra):
    fh, fs, fc, ft = font(F_HEAD, 86 if big else 78), font(F_BODY, 38), font(F_BOLD, 36), font(F_BODY, 30)
    for ln in wrap(d, ad["head"], fh, maxw):
        d.text((x, y), ln, font=fh, fill=WHITE)
        y += fh.size + 8
    y += 14
    for ln in wrap(d, ad["sub"], fs, maxw):
        d.text((x, y), ln, font=fs, fill=(244, 236, 226))
        y += fs.size + 10
    y += 26
    tw = d.textlength(ad["cta"], font=fc)
    d.rounded_rectangle((x, y, x + tw + 72, y + 74), radius=37, fill=terra)
    d.text((x + 36, y + 17), ad["cta"], font=fc, fill=WHITE)
    y += 74 + 22
    d.text((x, y), ad["tag"], font=ft, fill=(228, 216, 202))
    return y + ft.size


def feed(ad, brand):
    terra, deep = _cols(brand)
    S, P = 1080, 640
    im = Image.new("RGB", (S, S), deep)
    im.paste(cover(Image.open(os.path.join(brand["photos_dir"], ad["photo"])).convert("RGB"), S, P, ad["fcrop"]), (0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, P, S, P + 8), fill=terra)
    fh, fs, fc, ft = font(F_HEAD, 66), font(F_BODY, 32), font(F_BOLD, 30), font(F_BODY, 26)
    x, y, maxw = 60, P + 34, S - 120
    for ln in wrap(d, ad["head"], fh, maxw):
        d.text((x, y), ln, font=fh, fill=WHITE)
        y += fh.size + 8
    y += 6
    for ln in wrap(d, ad["sub"], fs, maxw):
        d.text((x, y), ln, font=fs, fill=(244, 236, 226))
        y += fs.size + 8
    y += 16
    tw = d.textlength(ad["cta"], font=fc)
    d.rounded_rectangle((x, y, x + tw + 60, y + 62), radius=31, fill=terra)
    d.text((x + 30, y + 14), ad["cta"], font=fc, fill=WHITE)
    tag_w = d.textlength(ad["tag"], font=ft)
    if x + tw + 60 + 28 + tag_w <= S - 60:
        d.text((x + tw + 60 + 28, y + 17), ad["tag"], font=ft, fill=(228, 216, 202))
    else:
        d.text((x, y + 62 + 16), ad["tag"], font=ft, fill=(228, 216, 202))
    lg = logo_white(brand["logo_src"], 70)
    im.paste(lg, (x, S - 92), lg)
    d.text((x + lg.width + 20, S - 64), brand["website"], font=font(F_BOLD, 28), fill=WHITE)
    return im


def story(ad, brand):
    terra, deep = _cols(brand)
    W, H, P = 1080, 1920, 1080
    im = Image.new("RGB", (W, H), deep)
    im.paste(cover(Image.open(os.path.join(brand["photos_dir"], ad["photo"])).convert("RGB"), W, P, ad["crop"]), (0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, P, W, P + 8), fill=terra)
    draw_text_block(d, 70, P + 70, ad, W - 140, True, terra)
    lg = logo_white(brand["logo_src"], 112)
    im.paste(lg, (70, H - 190), lg)
    d.text((70 + lg.width + 24, H - 140), brand["website"], font=font(F_BOLD, 34), fill=WHITE)
    return im


def make_images(client, script, out_dir):
    global F_HEAD, F_BODY, F_BOLD
    ad = script.get("image")
    if not ad:
        return []
    f = {**DEFAULT_FONTS, **client.brand.get("image_fonts", {})}
    F_HEAD, F_BODY, F_BOLD = f["head"], f["body"], f["bold"]
    os.makedirs(out_dir, exist_ok=True)
    files = []
    for name, fn in (("feed-1080.png", feed), ("story-1080x1920.png", story)):
        p = os.path.join(out_dir, name)
        fn(ad, client.brand).save(p)
        files.append(p)
    return files
