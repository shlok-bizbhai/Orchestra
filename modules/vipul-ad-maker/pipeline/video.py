"""Build and render the 9:16 HyperFrames video for one script. Ported from gen_ads_v4.py, but driven by
the script data, the client's brand and the voice timeline. Markup in text: {word} = highlighted word."""
import html
import json
import os
import re
import shutil
import subprocess

import imageio_ffmpeg
from PIL import Image

from pipeline import style_v4
from pipeline.client import ROOT

TEMPLATE = os.path.join(ROOT, "templates", "hyperframes")
GSAP = os.path.join(ROOT, "vendor", "gsap.min.js")
GSAP_CDN = "https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"  # used when vendor/gsap.min.js is not there
DRAFT = "DRAFT  |  PENDING OWNER APPROVAL"


class RenderError(Exception):
    pass


def _css(brand):
    c = brand["colors"]
    root = (f':root {{ --teal: {c["teal"]}; --teal2: {c["teal2"]}; --saffron: {c["saffron"]}; --coral: {c["coral"]}; '
            f'--sun: {c["sun"]}; --cream: {c["cream"]}; --green: {c["green"]};\n'
            '        --black: "Segoe UI Black", "Segoe UI", sans-serif; --serif: Georgia, "Times New Roman", serif; }')
    css = re.sub(r":root \{.*?\}", lambda m: root, style_v4.CSS, count=1, flags=re.S)
    return css + style_v4.EXTRA + style_v4.CSS2, style_v4.BG


def esc(t):
    return html.escape(str(t), quote=False)


def attr(t):
    return html.escape(str(t), quote=True)


def words(markup, cls="w"):
    out = []
    for tok in markup.split(" "):
        hl = tok.startswith("{")
        out.append(f'<span class="{cls}{" hl" if hl else ""}">{esc(tok.strip("{}"))}</span>')
    return " ".join(out)


def size_big(text, cap=200):
    return int(min(cap, 960 / (0.68 * max(1, len(text)))))


def scene_html(i, sc, t0, t1, brand):
    sid = f"s{i}"
    dur = round(t1 - t0, 2)
    head = f'<div id="{sid}" class="scene clip" data-start="{t0}" data-duration="{dur}" data-track-index="{i}">'
    t = sc["type"]
    if t == "hook":
        s1 = size_big(sc["b1"])
        s2 = size_big(sc["b2"]) if sc.get("b2") else 0
        y1 = 1085
        y2 = y1 + int(s1 * 0.98)
        body = (f'<img class="cover" id="{sid}p" src="assets/{attr(sc["photo"])}" style="object-position:{attr(sc.get("pos", "50% 40%"))}" />'
                f'<div class="shade"></div><div class="tint"></div>'
                f'<div class="center k" style="top:1010px;font-size:{int(min(60, 980 / (0.5 * max(1, len(sc["kick"])))))}px;color:var(--cream)">{words(sc["kick"])}</div>'
                f'<div class="center big b1" style="top:{y1}px;font-size:{s1}px;color:var(--cream)"><span class="w">{esc(sc["b1"])}</span></div>')
        if sc.get("b2"):
            body += f'<div class="center big b2" style="top:{y2}px;font-size:{s2}px;color:var(--sun)"><span class="w">{esc(sc["b2"])}</span></div>'
        if sc.get("foot"):
            body += f'<div class="center foot" style="top:{y2 + int(s2 * 0.98) + 18}px"><span class="w">{esc(sc["foot"])}</span></div>'
    elif t == "circle":
        sz = size_big(sc["big"], 270)
        ty = min(1690, 1190 + int(sz * 0.95) + 30)
        kick = sc.get("kick", "")
        body = ('<div class="rays"></div>' + (f'<div class="center kick" style="top:230px;font-size:{int(min(64, 980 / (0.5 * len(kick))))}px;color:var(--teal)">{words(kick)}</div>' if kick else "")
                + f'<div class="circle" id="{sid}c" style="top:{380 if kick else 300}px"><img id="{sid}p" src="assets/{attr(sc["photo"])}" style="object-position:{attr(sc.get("pos", "50% 40%"))}" /></div>'
                f'<div class="center big bg" style="top:{1190 if kick else 1110}px;font-size:{sz}px;color:var(--teal);text-shadow:0 10px 0 rgba(255,244,230,0.55)"><span class="w">{esc(sc["big"])}</span></div>')
        if sc.get("tail"):
            body += f'<div class="center tl" style="top:{ty if kick else ty - 80}px;font-size:62px;color:var(--teal);font-weight:700">{words(sc["tail"])}</div>'
    elif t == "phone":
        hl = "<br />".join(words(l) for l in sc["lines"])
        body = (f'<div class="blob"></div><img class="plogo" src="assets/logo-teal.png" /><div class="center ph" style="top:290px;font-size:68px;color:var(--teal);line-height:86px;font-weight:700">{hl}</div>'
                f'<div class="phone3" id="{sid}ph"><div class="frame"></div><div class="screen"><div class="notch"></div><img class="pg" id="{sid}pg" src="assets/{attr(sc["page"])}" /></div></div>')
    elif t == "chat":
        h1 = "<br />".join(words(l) for l in sc["h1"])
        h2 = "<br />".join(words(l) for l in sc["h2"])
        msgs = "".join(f'<div class="msg {esc(w)}">{esc(txt)}</div>' for w, txt in sc["messages"])
        body = (f'<div class="blob"></div><img class="plogo" src="assets/logo-teal.png" />'
                f'<div class="center ph h1" style="top:290px;font-size:68px;color:var(--teal);line-height:86px;font-weight:700">{h1}</div>'
                f'<div class="center ph h2" style="top:290px;font-size:68px;color:var(--teal);line-height:86px;font-weight:700">{h2}</div>'
                f'<div class="phone3" id="{sid}ph"><div class="frame"></div><div class="screen"><div class="notch"></div><div class="chatwrap"><div class="chead"><div class="av">{esc(brand["initial"])}</div><div class="nm">{esc(brand["name"])}</div></div>'
                f'<div class="msgs">{msgs}</div><div class="illus">Illustrative example</div></div></div></div>')
    elif t == "pills":
        pills = ""
        for k, txt in enumerate(sc["items"]):
            fs = int(min(52, 700 / (0.5 * max(1, len(txt)))))
            pills += (f'<div class="pill" style="top:{850 + k * 180}px;font-size:{fs}px"><svg viewBox="0 0 48 48"><circle cx="24" cy="24" r="24" fill="#25d366"/>'
                      '<path class="tk" d="M13 25 L21 33 L36 15" fill="none" stroke="#fff" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round" pathLength="1" stroke-dasharray="1" stroke-dashoffset="1"/></svg>'
                      f'<span>{esc(txt)}</span></div>')
        body = f'<div class="card"><img id="{sid}p" src="assets/{attr(sc["photo"])}" style="object-position:{attr(sc.get("pos", "50% 30%"))}" /></div>{pills}'
    else:  # end
        s1 = int(min(96, 960 / (0.68 * max(1, len(sc["big1"])))))
        body = (f'<div class="center big endh" style="top:330px;font-size:{s1}px;color:var(--cream)"><span class="w">{esc(sc["big1"])}</span><br /><span class="w" style="color:var(--sun)">{esc(sc["big2"])}</span></div>'
                f'<div class="center kick h2" style="top:640px;font-size:76px;color:var(--cream)">{words(sc["h2"])}</div>'
                f'<img class="elogo" src="assets/logo-white.png" /><div class="center esub">{esc(sc["sub"])}</div>'
                f'<div class="btn">{esc(sc["button"])}</div><div class="center enum">{esc(brand["phone"])}</div>')
    return head + body + "</div>"


def scene_js(i, sc, t0, brand, line_starts=()):
    sid, t = f"#s{i}", sc["type"]
    c = brand["colors"]
    cut = {"hook": c["cream"], "circle": c["cream"], "phone": c["saffron"], "chat": c["saffron"], "pills": c["teal"], "end": c["cream"]}
    js = []
    if i > 1:
        js.append(f'cut("{sid}", "#s{i - 1}", {t0}, "{cut[t]}");')
    if t == "hook":
        js += [f'tl.fromTo("{sid}p", {{scale:1.0}}, {{scale:1.3, duration:3.2, ease:"power1.in"}}, {t0});',
               f'rise("{sid} .k .w", {t0 + 0.1:.2f});', f'slam("{sid} .b1 .w", {t0 + 0.55:.2f});']
        if sc.get("b2"):
            js += [f'slam("{sid} .b2 .w", {t0 + 0.95:.2f});', f'tl.to("{sid} .b2", {{x:8, duration:0.05, yoyo:true, repeat:5}}, {t0 + 1.3:.2f});']
        if sc.get("foot"):
            js.append(f'rise("{sid} .foot .w", {t0 + 1.4:.2f});')
    elif t == "circle":
        js += [f'tl.fromTo("{sid} .rays", {{rotation:0}}, {{rotation:40, duration:3.1, ease:"none"}}, {t0});']
        if sc.get("kick"):
            js.append(f'rise("{sid} .kick .w", {t0 + 0.2:.2f});')
        js += [f'tl.fromTo("{sid}c", {{scale:0.2, opacity:0}}, {{scale:1, opacity:1, duration:0.6, ease:"back.out(1.6)"}}, {t0 + 0.25:.2f});',
               f'tl.fromTo("{sid}p", {{scale:1.25}}, {{scale:1.0, duration:3.0, ease:"power1.out"}}, {t0 + 0.2:.2f});',
               f'slam("{sid} .bg .w", {t0 + 0.8:.2f});']
        if sc.get("tail"):
            js.append(f'rise("{sid} .tl .w", {t0 + 1.2:.2f});')
    elif t == "phone":
        a, b = sc["scroll"]
        js += [f'rise("{sid} .ph .w", {t0 + 0.3:.2f}, 0.07);',
               f'tl.fromTo("{sid}ph", {{rotationY:-42, transformPerspective:1300, y:160, opacity:0}}, {{rotationY:0, y:0, opacity:1, duration:0.7, ease:"power3.out"}}, {t0 + 0.25:.2f});',
               f'tl.to("{sid}pg", {{y:{a}, duration:1.7, ease:"power2.inOut"}}, {t0 + 0.9:.2f});',
               f'tl.to("{sid}pg", {{y:{b}, duration:0.55, ease:"power2.inOut"}}, {t0 + 2.65:.2f});']
    elif t == "chat":
        # the second caption appears as the second voice line starts (v4's fixed t0+3.15 when there is one line)
        swap = max(t0 + 1.5, line_starts[1] - 0.3) if len(line_starts) > 1 else t0 + 3.15
        js += [f'rise("{sid} .h1 .w", {t0 + 0.3:.2f}, 0.07);',
               f'tl.to("{sid} .h1 .w", {{opacity:0, y:-30, duration:0.3, stagger:0.02}}, {swap:.2f});',
               f'rise("{sid} .h2 .w", {swap + 0.3:.2f}, 0.07);',
               f'tl.fromTo("{sid}ph", {{rotationY:-42, transformPerspective:1300, y:160, opacity:0}}, {{rotationY:0, y:0, opacity:1, duration:0.7, ease:"power3.out"}}, {t0 + 0.25:.2f});']
        ats = [0.9, 1.9, 4.1, 5.1]
        for k in range(len(sc["messages"])):
            at = t0 + (ats[k] if k < len(ats) else 5.1 + 0.8 * (k - 3))
            js.append(f'tl.fromTo(document.querySelectorAll("{sid} .msg")[{k}], {{opacity:0, y:30, scale:0.9}}, {{opacity:1, y:0, scale:1, duration:0.4, ease:"back.out(1.6)"}}, {at:.2f});')
    elif t == "pills":
        js += [f'tl.fromTo("{sid} .card", {{y:-80, opacity:0}}, {{y:0, opacity:1, duration:0.55, ease:"power3.out"}}, {t0 + 0.2:.2f});',
               f'tl.fromTo("{sid}p", {{scale:1.0}}, {{scale:1.18, duration:2.8, ease:"none"}}, {t0 + 0.2:.2f});',
               f'document.querySelectorAll("{sid} .pill").forEach((p, k) => {{ const at = {t0 + 0.7:.2f} + k * 0.7; '
               f'tl.fromTo(p, {{opacity:0, x: k % 2 ? 700 : -700}}, {{opacity:1, x:0, duration:0.5, ease:"back.out(1.5)"}}, at); '
               f'tl.to(p.querySelector(".tk"), {{strokeDashoffset:0, duration:0.35, ease:"power2.out"}}, at + 0.25); }});']
    else:
        js += [f'slam("{sid} .endh .w", {t0 + 0.3:.2f}, 0.1);', f'rise("{sid} .h2 .w", {t0 + 0.9:.2f});',
               f'tl.fromTo("{sid} .elogo", {{opacity:0, scale:0.6}}, {{opacity:1, scale:1, duration:0.6, ease:"back.out(1.8)"}}, {t0 + 0.9:.2f});',
               f'tl.fromTo("{sid} .esub", {{opacity:0}}, {{opacity:1, duration:0.4}}, {t0 + 1.3:.2f});',
               f'tl.fromTo("{sid} .btn", {{opacity:0, scale:0.4}}, {{opacity:1, scale:1, duration:0.55, ease:"back.out(2.2)"}}, {t0 + 1.5:.2f});',
               f'tl.to("{sid} .btn", {{scale:1.04, duration:0.45, ease:"sine.inOut", yoyo:true, repeat:3}}, {t0 + 2.1:.2f});',
               f'tl.fromTo("{sid} .enum", {{opacity:0}}, {{opacity:1, duration:0.4}}, {t0 + 1.9:.2f});']
    return "\n      ".join(js)


def _copy_assets(client, script, proj):
    b = client.brand
    a = os.path.join(proj, "assets")
    os.makedirs(os.path.join(a, "fonts"), exist_ok=True)
    shutil.copy(b["font_black"], os.path.join(a, "fonts", "seguibl.ttf"))
    if os.path.exists(GSAP):
        shutil.copy(GSAP, os.path.join(a, "gsap.min.js"))  # GSAP 3.15.0, kept in vendor/ so renders need no CDN
    shutil.copy(b["logo_white"], os.path.join(a, "logo-white.png"))
    shutil.copy(b["logo_teal"], os.path.join(a, "logo-teal.png"))
    for sc in script["scenes"]:
        if sc.get("photo"):
            src = os.path.join(b["photos_dir"], sc["photo"])
            if not os.path.exists(src):
                raise FileNotFoundError(f"photo not found: {src}")
            shutil.copy(src, os.path.join(a, sc["photo"]))
        if sc.get("page"):
            im = Image.open(b["phone_pages"][sc["page"]]).convert("RGB")
            im.crop((0, 0, min(780, im.width), min(4300, im.height))).save(os.path.join(a, sc["page"]))


def build_project(client, script, tl, proj_dir):
    os.makedirs(proj_dir, exist_ok=True)
    for f in ("hyperframes.json", "meta.json"):
        shutil.copy(os.path.join(TEMPLATE, f), os.path.join(proj_dir, f))
    pkg = json.load(open(os.path.join(TEMPLATE, "package.json"), encoding="utf-8"))
    pkg["scripts"].pop("publish", None)  # this pipeline never publishes, even if a template adds it
    with open(os.path.join(proj_dir, "package.json"), "w", encoding="utf-8") as f:
        json.dump(pkg, f, indent=2)
    _copy_assets(client, script, proj_dir)
    css, bg = _css(client.brand)
    gsap_src = "assets/gsap.min.js" if os.path.exists(GSAP) else GSAP_CDN
    scenes = script["scenes"]
    starts = tl.scene_starts
    html_s, js_s, extra = [], [], []
    for i, sc in enumerate(scenes, 1):
        t0 = starts[i - 1]
        t1 = starts[i] + 0.4 if i < len(scenes) else tl.total
        html_s.append(scene_html(i, sc, t0, t1, client.brand))
        js_s.append(scene_js(i, sc, t0, client.brand, tl.line_starts[i - 1]))
        if bg[sc["type"]]:
            extra.append(f"#s{i} {{ {bg[sc['type']]} }}")
    doc = f"""<!doctype html>
<html lang="en" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <script src="{gsap_src}"></script>
    <style>{css}
      {" ".join(extra)}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{tl.total}" data-width="1080" data-height="1920">
      {chr(10).join("      " + h for h in html_s)}
      <div id="wipe"></div>
      <div id="draft">{DRAFT}</div>
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      const slam = (sel, at, st = 0.12) =>
        tl.fromTo(sel, {{ opacity: 0, scale: 2.3, filter: "blur(16px)", transformOrigin: "50% 50%" }},
          {{ opacity: 1, scale: 1, filter: "blur(0px)", duration: 0.38, ease: "expo.out", stagger: st }}, at);
      const rise = (sel, at, st = 0.08) =>
        tl.fromTo(sel, {{ opacity: 0, y: 60, filter: "blur(10px)" }},
          {{ opacity: 1, y: 0, filter: "blur(0px)", duration: 0.45, ease: "power3.out", stagger: st }}, at);
      function cut(id, prev, at, wipeCol) {{
        tl.fromTo(id, {{ x: 1080 }}, {{ x: 0, duration: 0.5, ease: "power4.out" }}, at);
        tl.to(prev, {{ x: -360, duration: 0.5, ease: "power3.in" }}, at);
        tl.set("#wipe", {{ background: wipeCol, opacity: 1 }}, at);
        tl.fromTo("#wipe", {{ x: 1500 }}, {{ x: -1700, duration: 0.55, ease: "power2.inOut" }}, at - 0.05);
        tl.set("#wipe", {{ opacity: 0 }}, at + 0.6);
      }}
      {chr(10).join("      " + j for j in js_s)}
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""
    with open(os.path.join(proj_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(doc)
    with open(os.path.join(proj_dir, "timeline.json"), "w", encoding="utf-8") as f:
        json.dump({"scene_starts": tl.scene_starts, "line_starts": tl.line_starts, "total": tl.total}, f)
    return proj_dir


def mux_args(video_mp4, audio_wav, dst_mp4):
    """ffmpeg arguments that put the mix on the silent render. The mix already fades out, so only fade in here."""
    return [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", video_mp4, "-i", audio_wav, "-map", "0:v", "-map", "1:a",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-af", "afade=t=in:st=0:d=0.4", "-shortest", dst_mp4]


def render(proj_dir, audio_wav, dst_mp4):
    rd = os.path.join(proj_dir, "renders")
    if os.path.isdir(rd):
        shutil.rmtree(rd)
    r = subprocess.run("npm run render", cwd=proj_dir, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
    vids = sorted(f for f in os.listdir(rd) if f.endswith(".mp4")) if os.path.isdir(rd) else []
    if not vids:
        raise RenderError(((r.stdout or "") + (r.stderr or ""))[-800:])
    p = subprocess.run(mux_args(os.path.join(rd, vids[-1]), audio_wav, dst_mp4), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode or not os.path.exists(dst_mp4):
        raise RenderError(p.stderr[-800:])
    shutil.rmtree(rd, ignore_errors=True)  # the muxed copy is the one to keep
