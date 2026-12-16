"""Load a client folder: brand.json, facts.json and scripts.json."""
import json
import os
from dataclasses import dataclass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")

BRAND_KEYS = ["name", "initial", "phone", "colors", "photos_dir", "logo_src", "logo_white", "logo_teal",
              "font_black", "phone_pages", "image_colors", "website"]
FACT_KEYS = ["claims", "photos"]
SCRIPT_KEYS = ["id", "name", "status", "voice", "lang", "scenes", "claims"]
SCENE_TYPES = {"hook", "circle", "phone", "chat", "pills", "end"}


class ClientError(Exception):
    pass


@dataclass
class Client:
    name: str
    dir: str
    brand: dict
    facts: dict
    scripts: list


def _read(path):
    if not os.path.exists(path):
        raise ClientError(f"missing file {path}")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise ClientError(f"{os.path.basename(path)} is not valid JSON: {e}") from e


def _need(obj, keys, where):
    for k in keys:
        if k not in obj:
            raise ClientError(f"{where}: missing field '{k}'")


def _strings(v, where):
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
        raise ClientError(f"{where}: must be a list of non-empty strings, e.g. [\"Message us on WhatsApp.\"]")


PATH_KEYS = ["photos_dir", "logo_src", "logo_white", "logo_teal", "font_black"]


def _resolve_paths(brand, client_dir):
    """Paths in brand.json may be relative to the client folder, so a client folder can carry its own assets."""
    fix = lambda p: p if os.path.isabs(p) else os.path.normpath(os.path.join(client_dir, p)).replace("\\", "/")
    for k in PATH_KEYS:
        brand[k] = fix(brand[k])
    brand["phone_pages"] = {n: fix(p) for n, p in brand["phone_pages"].items()}
    if "image_fonts" in brand:
        brand["image_fonts"] = {n: fix(p) for n, p in brand["image_fonts"].items()}


def load_client(name, root=ROOT):
    d = os.path.join(root, "clients", name)
    brand = _read(os.path.join(d, "brand.json"))
    facts = _read(os.path.join(d, "facts.json"))
    scripts = _read(os.path.join(d, "scripts.json")).get("scripts")
    _need(brand, BRAND_KEYS, "brand.json")
    _resolve_paths(brand, d)
    _need(facts, FACT_KEYS, "facts.json")
    from pipeline.images import DEFAULT_FONTS
    for path in [brand["font_black"], *{**DEFAULT_FONTS, **brand.get("image_fonts", {})}.values()]:
        if not os.path.exists(path):
            raise ClientError(f"brand.json: font file not found: {path} (set image_fonts or font_black to a font on this PC)")
    if not isinstance(scripts, list) or not scripts:
        raise ClientError("scripts.json: missing field 'scripts'")
    ids = [s.get("id") for s in scripts]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        raise ClientError(f"scripts.json: duplicate script id {', '.join(map(str, dup))}")
    for s in scripts:
        _need(s, SCRIPT_KEYS, f"scripts.json script {s.get('id', '?')}")
        _strings(s["claims"], f"scripts.json script {s['id']} claims")
        for i, sc in enumerate(s["scenes"]):
            _need(sc, ["type", "voice"], f"scripts.json script {s['id']} scene {i + 1}")
            _strings(sc["voice"], f"scripts.json script {s['id']} scene {i + 1} voice")
            if sc["type"] not in SCENE_TYPES:
                raise ClientError(f"scripts.json script {s['id']} scene {i + 1}: unknown type '{sc['type']}'")
    return Client(name=name, dir=d.replace("\\", "/"), brand=brand, facts=facts, scripts=scripts)


def approved(client):
    return [s for s in client.scripts if s["status"] == "approved-script"]
