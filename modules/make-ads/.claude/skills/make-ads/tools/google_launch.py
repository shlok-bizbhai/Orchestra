"""Build a client's Google Ads campaigns from ads/<slug>/9_google.json.

Usage:
  google_launch.py --auth                 One time: log in as BizBhAI and save GOOGLE_ADS_REFRESH_TOKEN to .env.
  google_launch.py --auth-youtube         Per client (optional): log in as the client's YouTube channel and save
                                          YOUTUBE_REFRESH_TOKEN, so the Shorts upload themselves.
  google_launch.py ads/<slug>             Dry run: check everything, preview the requests, create nothing.
  google_launch.py ads/<slug> --validate  Send the requests to Google with validate-only: Google checks them,
                                          nothing is created.
  google_launch.py ads/<slug> --create    Upload the Shorts to YouTube (if needed) and create both campaigns, PAUSED.
  google_launch.py ads/<slug> --go-live   Switch the created campaigns on. They run on their scheduled dates.
  google_launch.py ads/<slug> --status    Show each campaign's status and each ad's review status.

Two campaigns, both sending people to final_url:
  Search      responsive search ads + phrase keywords + call and callout assets
  Demand Gen  the 9:16 videos as YouTube Shorts / in-feed ads

Nothing spends money until --go-live. --create and --go-live refuse to run unless the client is real and
approval.json is approved. Everything is created PAUSED.

Credentials (BizBhAI, in .env): GOOGLE_ADS_DEVELOPER_TOKEN, GOOGLE_ADS_CLIENT_ID, GOOGLE_ADS_CLIENT_SECRET,
GOOGLE_ADS_REFRESH_TOKEN, GOOGLE_ADS_LOGIN_CUSTOMER_ID (the MCC id). Per client: clients/<slug>/google.json.
"""
import argparse
import base64
import http.server
import io
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
API_VERSION = os.environ.get("GOOGLE_ADS_API_VERSION", "v26")   # v26 released Oct 2026; each version lives about a year
ADS = f"https://googleads.googleapis.com/{API_VERSION}"
TOKEN_URL = "https://oauth2.googleapis.com/token"
COUNTRIES = {"IN": 2356}   # Google geo target constants
LANGUAGES = {"en": 1000, "hi": 1023}
ENV_KEYS = ["GOOGLE_ADS_DEVELOPER_TOKEN", "GOOGLE_ADS_CLIENT_ID", "GOOGLE_ADS_CLIENT_SECRET",
            "GOOGLE_ADS_REFRESH_TOKEN", "GOOGLE_ADS_LOGIN_CUSTOMER_ID"]
LIMITS = {"headline": 30, "description": 90, "path": 15, "dg_headline": 40, "dg_long": 90, "dg_description": 90}


class GoogleError(Exception):
    pass


# ---------- settings ----------

def env(name):
    """Read a value from the environment or the project's .env file. Never printed."""
    if os.environ.get(name):
        return os.environ[name].strip()
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(rf'\s*{name}\s*=\s*"?([^"\s#]*)"?', line)
            if m:
                return m.group(1)
    return ""


def save_env(name, value):
    path = ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for i, line in enumerate(lines):
        if re.match(rf"\s*{name}\s*=", line):
            lines[i] = f"{name}={value}"
            break
    else:
        lines.append(f"{name}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def digits(value):
    return re.sub(r"\D", "", str(value or ""))


# ---------- login ----------

def auth(scope, key):
    """Browser login (installed-app flow on localhost). Saves the refresh token to .env under `key`."""
    cid, secret = env("GOOGLE_ADS_CLIENT_ID"), env("GOOGLE_ADS_CLIENT_SECRET")
    if not (cid and secret):
        sys.exit("Fill in GOOGLE_ADS_CLIENT_ID and GOOGLE_ADS_CLIENT_SECRET in .env first (Google Cloud > Credentials > OAuth client, type Desktop app).")
    state, box = secrets.token_urlsafe(16), {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            box.update({k: v[0] for k, v in q.items()})
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(b"<h2>Done. You can close this tab and go back to the terminal.</h2>")

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": scope,
        "access_type": "offline", "prompt": "consent", "state": state})
    print("Opening the Google login in your browser. If it does not open, visit:\n" + url)
    webbrowser.open(url)
    while "code" not in box and "error" not in box:
        server.handle_request()
    if box.get("error") or box.get("state") != state:
        sys.exit(f"Login cancelled or failed: {box.get('error', 'state mismatch')}")
    data = post_form(TOKEN_URL, {"code": box["code"], "client_id": cid, "client_secret": secret,
                                 "redirect_uri": redirect, "grant_type": "authorization_code"})
    if not data.get("refresh_token"):
        sys.exit("Google did not return a refresh token. Remove the app's access at myaccount.google.com/permissions and run again.")
    save_env(key, data["refresh_token"])
    print(f"Saved {key} to .env.")


def post_form(url, fields):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode())
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        raise GoogleError(f"Google login failed ({e.code}): {e.read().decode()[:300]}")


def access_token(refresh_key="GOOGLE_ADS_REFRESH_TOKEN"):
    return post_form(TOKEN_URL, {"client_id": env("GOOGLE_ADS_CLIENT_ID"), "client_secret": env("GOOGLE_ADS_CLIENT_SECRET"),
                                 "refresh_token": env(refresh_key), "grant_type": "refresh_token"})["access_token"]


# ---------- client ----------

class Client:
    def __init__(self, folder):
        self.folder = folder.resolve()
        self.slug = self.folder.name
        self.brief = load(self.folder / "1_brief.json") or {}
        self.plan = load(self.folder / "9_google.json")
        self.approval = load(self.folder / "approval.json") or {}
        self.google = load(ROOT / "clients" / self.slug / "google.json")
        self.ids_path = self.folder / "9_google_ids.json"
        self.ids = load(self.ids_path) or {}

    @property
    def cid(self):
        return digits(self.google["customer_id"])

    def save(self):
        self.ids_path.write_text(json.dumps(self.ids, indent=2), encoding="utf-8")

    def save_plan(self):
        (self.folder / "9_google.json").write_text(json.dumps(self.plan, ensure_ascii=False, indent=2), encoding="utf-8")

    def problems(self):
        found = []
        if self.brief.get("fictional"):
            return ["This is a fictional demo client. It can never be published."]
        p = self.plan
        if not p:
            return [f"Missing ads/{self.slug}/9_google.json (the Google Ads plan)"]
        if not str(p.get("final_url", "")).startswith("http"):
            found.append("9_google.json: final_url must be the website address")
        banned = [t.lower() for t in self.brief.get("banned_terms", [])]

        def check(text, kind, where):
            if len(text) > LIMITS[kind]:
                found.append(f"{where}: '{text}' is {len(text)} characters, max {LIMITS[kind]}")
            for t in banned:
                if re.search(rf"\b{re.escape(t)}\b", text, re.I):
                    found.append(f"{where}: banned term '{t}' in '{text}'")

        s = p.get("search")
        if s:
            for g in s["ad_groups"]:
                if not 3 <= len(g["headlines"]) <= 15 or not 2 <= len(g["descriptions"]) <= 4:
                    found.append(f"search ad group {g['name']}: needs 3-15 headlines and 2-4 descriptions")
                for h in g["headlines"]:
                    check(h, "headline", f"search/{g['name']}")
                for d in g["descriptions"]:
                    check(d, "description", f"search/{g['name']}")
                for path in (g.get("path1", ""), g.get("path2", "")):
                    check(path, "path", f"search/{g['name']}")
                if not g["keywords"]:
                    found.append(f"search ad group {g['name']}: no keywords")
        d = p.get("demand_gen")
        if d:
            for h in d["headlines"]:
                check(h, "dg_headline", "demand_gen")
            for h in d["long_headlines"]:
                check(h, "dg_long", "demand_gen")
            for x in d["descriptions"]:
                check(x, "dg_description", "demand_gen")
            for v in d["videos"]:
                if not v.get("youtube_id") and not (self.folder / v["file"]).exists():
                    found.append(f"demand_gen: {v['file']} not found. Run render.py with --final (approved ads, no draft banner)")
                if "final/" not in v["file"].replace("\\", "/"):
                    found.append(f"demand_gen: {v['file']} is a draft; use the final/ version (no draft banner)")
            if any(not v.get("youtube_id") for v in d["videos"]) and not env("YOUTUBE_REFRESH_TOKEN"):
                found.append("demand_gen: videos are not on YouTube yet. Run --auth-youtube once (client's channel), "
                             "or upload them as Unlisted and put each youtube_id in 9_google.json")
            if not self.logo_path():
                found.append(f"demand_gen: no logo in clients/{self.slug}/images (logo.png or logo.jpg)")
        if not self.google:
            found.append(f"Missing clients/{self.slug}/google.json with the client's Google Ads details")
        else:
            if len(digits(self.google.get("customer_id"))) != 10:
                found.append(f"clients/{self.slug}/google.json: fill in customer_id (10 digits, like 123-456-7890)")
            for key in ([] if self.plan.get("countries") else ["latitude", "longitude"]):
                if self.google.get(key) in (None, ""):
                    found.append(f"clients/{self.slug}/google.json: fill in {key}")
        if self.approval.get("approved") is not True:
            found.append("approval.json: not approved. A person fills this in after the owner approves")
        for key in ENV_KEYS:
            if not env(key):
                found.append(f".env: {key} is empty")
        return found

    def logo_path(self):
        for name in ("logo.png", "logo.jpg", "logo.jpeg"):
            path = ROOT / "clients" / self.slug / "images" / name
            if path.exists():
                return path
        return None

    def square_logo_b64(self):
        """Demand Gen needs a square logo: centre the client's logo on a white 1200x1200 square."""
        from PIL import Image
        logo = Image.open(self.logo_path()).convert("RGBA")
        box = logo.getchannel("A").point(lambda a: 255 if a > 24 else 0).getbbox()
        if box:
            logo = logo.crop(box)
        logo.thumbnail((1000, 1000))
        canvas = Image.new("RGB", (1200, 1200), "white")
        canvas.paste(logo, ((1200 - logo.width) // 2, (1200 - logo.height) // 2), logo)
        buf = io.BytesIO(); canvas.save(buf, "PNG")
        return base64.b64encode(buf.getvalue()).decode()

    # ---------- request builders ----------

    def common_campaign(self, rn, name, budget_rn, channel):
        p = self.plan
        return {"resourceName": rn, "name": name, "status": "PAUSED", "advertisingChannelType": channel,
                "campaignBudget": budget_rn, "targetSpend": {},
                "startDateTime": f"{p['start_date']} 00:00:00", "endDateTime": f"{p['end_date']} 23:59:59",
                # Only people who are in (or regularly in) the area; Google's default also reaches people
                # elsewhere who merely show interest in it, which wastes a local shop's budget.
                "geoTargetTypeSetting": {"positiveGeoTargetType": "PRESENCE"},
                "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}

    def targeting(self, campaign_rn):
        g, p = self.google or {}, self.plan
        if p.get("countries"):   # whole countries, such as ["IN"]
            ops = [{"campaignCriterionOperation": {"create": {"campaign": campaign_rn, "location": {
                "geoTargetConstant": f"geoTargetConstants/{COUNTRIES[c]}"}}}} for c in p["countries"]]
        else:                    # a circle of radius_km around the shop
            ops = [{"campaignCriterionOperation": {"create": {"campaign": campaign_rn, "proximity": {
                "geoPoint": {"latitudeInMicroDegrees": int(float(g.get("latitude") or 0) * 1e6),
                             "longitudeInMicroDegrees": int(float(g.get("longitude") or 0) * 1e6)},
                "radius": p["radius_km"], "radiusUnits": "KILOMETERS"}}}}]
        for lang in p.get("languages", []):
            ops.append({"campaignCriterionOperation": {"create": {"campaign": campaign_rn,
                        "language": {"languageConstant": f"languageConstants/{LANGUAGES[lang]}"}}}})
        return ops

    def budget(self, rn, name, inr):
        return {"campaignBudgetOperation": {"create": {"resourceName": rn, "name": f"{name} - budget",
                "amountMicros": str(int(inr) * 1_000_000), "deliveryMethod": "STANDARD", "explicitlyShared": False}}}

    def search_ops(self, cid):
        p, s = self.plan, self.plan["search"]
        c = f"customers/{cid}"
        budget_rn, camp_rn = f"{c}/campaignBudgets/-1", f"{c}/campaigns/-2"
        camp = self.common_campaign(camp_rn, s["name"], budget_rn, "SEARCH")
        camp["networkSettings"] = {"targetGoogleSearch": True, "targetSearchNetwork": False,
                                   "targetContentNetwork": False, "targetPartnerSearchNetwork": False}
        ops = [self.budget(budget_rn, s["name"], s["daily_budget_inr"]), {"campaignOperation": {"create": camp}}]
        ops += self.targeting(camp_rn)
        for kw in s.get("negative_keywords", []):
            ops.append({"campaignCriterionOperation": {"create": {"campaign": camp_rn, "negative": True,
                        "keyword": {"text": kw, "matchType": "PHRASE"}}}})
        temp = -3
        for g in s["ad_groups"]:
            ag_rn = f"{c}/adGroups/{temp}"; temp -= 1
            ops.append({"adGroupOperation": {"create": {"resourceName": ag_rn, "name": g["name"], "campaign": camp_rn,
                        "status": "ENABLED", "type": "SEARCH_STANDARD"}}})
            ops.append({"adGroupAdOperation": {"create": {"adGroup": ag_rn, "status": "ENABLED", "ad": {
                "finalUrls": [p["final_url"]], "responsiveSearchAd": {
                    "headlines": [{"text": h} for h in g["headlines"]],
                    "descriptions": [{"text": d} for d in g["descriptions"]],
                    "path1": g.get("path1", ""), "path2": g.get("path2", "")}}}}})
            for kw in g["keywords"]:
                ops.append({"adGroupCriterionOperation": {"create": {"adGroup": ag_rn, "status": "ENABLED",
                            "keyword": {"text": kw, "matchType": "PHRASE"}}}})
        if p.get("phone"):
            a_rn = f"{c}/assets/{temp}"; temp -= 1
            call = {"countryCode": "IN", "phoneNumber": "+" + digits(p["phone"])}
            if p.get("call_hours"):   # [start, end] in 24-hour clock: the Call button shows only while calls are answered
                start, end = p["call_hours"]
                call["adScheduleTargets"] = [{"dayOfWeek": day, "startHour": int(start), "startMinute": "ZERO",
                                              "endHour": int(end), "endMinute": "ZERO"}
                                             for day in ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")]
            ops.append({"assetOperation": {"create": {"resourceName": a_rn, "callAsset": call}}})
            ops.append({"campaignAssetOperation": {"create": {"campaign": camp_rn, "asset": a_rn, "fieldType": "CALL"}}})
        for text in s.get("callouts", []):
            a_rn = f"{c}/assets/{temp}"; temp -= 1
            ops.append({"assetOperation": {"create": {"resourceName": a_rn, "calloutAsset": {"calloutText": text}}}})
            ops.append({"campaignAssetOperation": {"create": {"campaign": camp_rn, "asset": a_rn, "fieldType": "CALLOUT"}}})
        return ops

    def demand_gen_ops(self, cid, logo_b64="<square logo, made at --create>"):
        p, d = self.plan, self.plan["demand_gen"]
        c = f"customers/{cid}"
        budget_rn, camp_rn, ag_rn = f"{c}/campaignBudgets/-1", f"{c}/campaigns/-2", f"{c}/adGroups/-3"
        ops = [self.budget(budget_rn, d["name"], d["daily_budget_inr"]),
               {"campaignOperation": {"create": self.common_campaign(camp_rn, d["name"], budget_rn, "DEMAND_GEN")}}]
        ops += self.targeting(camp_rn)
        ops.append({"adGroupOperation": {"create": {"resourceName": ag_rn, "name": f"{d['name']} - Shorts",
                    "campaign": camp_rn, "status": "ENABLED"}}})
        temp, videos = -4, []
        for v in d["videos"]:
            a_rn = f"{c}/assets/{temp}"; temp -= 1
            ops.append({"assetOperation": {"create": {"resourceName": a_rn, "name": f"{d['name']} - {v['ad']}",
                        "youtubeVideoAsset": {"youtubeVideoId": v.get("youtube_id") or f"<{v['ad']}: uploaded at --create>"}}}})
            videos.append({"asset": a_rn})
        logo_rn = f"{c}/assets/{temp}"
        ops.append({"assetOperation": {"create": {"resourceName": logo_rn, "name": f"{d['business_name']} logo",
                    "type": "IMAGE", "imageAsset": {"data": logo_b64}}}})
        ops.append({"adGroupAdOperation": {"create": {"adGroup": ag_rn, "status": "ENABLED", "ad": {
            "name": f"{d['name']} - video ad", "finalUrls": [p["final_url"]], "demandGenVideoResponsiveAd": {
                "headlines": [{"text": h} for h in d["headlines"]],
                "longHeadlines": [{"text": h} for h in d["long_headlines"]],
                "descriptions": [{"text": x} for x in d["descriptions"]],
                "videos": videos, "logoImages": [{"asset": logo_rn}],
                "businessName": {"text": d["business_name"]}}}}}})
        return ops


# ---------- API calls ----------

def call(method, url, token, body=None, extra=None):
    headers = {"Authorization": f"Bearer {token}", "developer-token": env("GOOGLE_ADS_DEVELOPER_TOKEN"),
               "login-customer-id": digits(env("GOOGLE_ADS_LOGIN_CUSTOMER_ID")), "Content-Type": "application/json"}
    headers.update(extra or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise GoogleError(explain(e.read().decode()))


def explain(raw):
    try:
        err = json.loads(raw)["error"]
        lines = [err.get("message", "")]
        for det in err.get("details", []):
            for x in det.get("errors", []):
                where = ".".join(str(f.get("fieldName", "")) for f in x.get("location", {}).get("fieldPathElements", []))
                lines.append(f"  - {x.get('message')} {('[' + where + ']') if where else ''}")
        return "Google refused the request:\n" + "\n".join(lines)
    except Exception:
        return "Google refused the request: " + raw[:600]


def mutate(client, token, ops, validate=False):
    return call("POST", f"{ADS}/customers/{client.cid}/googleAds:mutate", token,
                {"mutateOperations": ops, "validateOnly": validate, "partialFailure": False})


def upload_youtube(client, video):
    """Resumable upload to the client's YouTube channel as Unlisted. Returns the video id."""
    token = access_token("YOUTUBE_REFRESH_TOKEN")
    path = client.folder / video["file"]
    meta = {"snippet": {"title": video["title"][:100], "description": video["description"][:4900], "categoryId": "26"},
            "status": {"privacyStatus": "unlisted", "selfDeclaredMadeForKids": False}}
    req = urllib.request.Request("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                                 data=json.dumps(meta).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                          "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(path.stat().st_size)})
    try:
        location = urllib.request.urlopen(req, timeout=60).headers["Location"]
        put = urllib.request.Request(location, data=path.read_bytes(), method="PUT", headers={"Content-Type": "video/mp4"})
        return json.load(urllib.request.urlopen(put, timeout=600))["id"]
    except urllib.error.HTTPError as e:
        raise GoogleError(f"YouTube upload of {path.name} failed ({e.code}): {e.read().decode()[:300]}")


def created(result, kind):
    return [r[kind]["resourceName"] for r in result.get("mutateOperationResponses", []) if kind in r]


def create(client, validate=False):
    token = access_token()
    p = client.plan
    jobs = []
    if p.get("search"):
        jobs.append(("search", lambda: client.search_ops(client.cid)))
    if p.get("demand_gen"):
        if not validate:
            for v in p["demand_gen"]["videos"]:
                if not v.get("youtube_id"):
                    print(f"Uploading {v['file']} to YouTube (Unlisted)...")
                    v["youtube_id"] = upload_youtube(client, v)
                    client.save_plan()
        if validate and any(not v.get("youtube_id") for v in p["demand_gen"]["videos"]):
            print("demand_gen: skipped in --validate until the videos are on YouTube (they upload at --create)")
        else:
            jobs.append(("demand_gen", lambda: client.demand_gen_ops(client.cid, client.square_logo_b64())))
    for key, build in jobs:
        if not validate and key in client.ids:
            print(f"{key}: already created ({client.ids[key]['campaign']}), skipped")
            continue
        result = mutate(client, token, build(), validate=validate)
        if validate:
            print(f"{key}: Google accepted the requests (validate-only, nothing created)")
            continue
        client.ids[key] = {"campaign": created(result, "campaignResult")[0],
                           "ads": created(result, "adGroupAdResult")}
        client.save()
        print(f"{key}: created, PAUSED  {client.ids[key]['campaign']}")
    if not validate:
        print(f"\nCheck it in Google Ads: https://ads.google.com/aw/campaigns?ocid=&__c={client.cid}\n"
              "Nothing runs until --go-live.")


def go_live(client):
    token = access_token()
    if not client.ids:
        sys.exit("Nothing created yet. Run --create first.")
    ops = [{"campaignOperation": {"update": {"resourceName": v["campaign"], "status": "ENABLED"}, "updateMask": "status"}}
           for v in client.ids.values()]
    mutate(client, token, ops)
    print("Switched on. The campaigns run on their scheduled dates.")
    status(client)


def status(client):
    token = access_token()
    if not client.ids:
        sys.exit("Nothing created yet.")
    names = ", ".join(f"'{v['campaign']}'" for v in client.ids.values())
    q = ("SELECT campaign.name, campaign.status, ad_group_ad.ad.id, ad_group_ad.policy_summary.approval_status, "
         f"ad_group_ad.policy_summary.review_status FROM ad_group_ad WHERE campaign.resource_name IN ({names})")
    res = call("POST", f"{ADS}/customers/{client.cid}/googleAds:search", token, {"query": q})
    for row in res.get("results", []):
        c, a = row["campaign"], row["adGroupAd"]
        pol = a.get("policySummary", {})
        print(f"{c['name']} [{c['status']}]  ad {a['ad']['id']}: {pol.get('approvalStatus', '?')} ({pol.get('reviewStatus', '?')})")


def dry_run(client, problems):
    p = client.plan
    if p:
        print(f"Final URL: {p['final_url']}\nDates: {p['start_date']} to {p['end_date']}. Area: {'all of ' + ', '.join(p['countries']) if p.get('countries') else str(p['radius_km']) + ' km around the shop'}. "
              f"Languages: {', '.join(p.get('languages', []))}")
        days = 1 + (__import__('datetime').date.fromisoformat(p['end_date']) - __import__('datetime').date.fromisoformat(p['start_date'])).days
        total = 0
        if p.get("search"):
            s = p["search"]; total += s["daily_budget_inr"]
            print(f"Search: Rs {s['daily_budget_inr']}/day, {len(s['ad_groups'])} ad groups, "
                  f"{sum(len(g['keywords']) for g in s['ad_groups'])} keywords, {len(s.get('negative_keywords', []))} negatives")
        if p.get("demand_gen"):
            d = p["demand_gen"]; total += d["daily_budget_inr"]
            print(f"YouTube Shorts (Demand Gen): Rs {d['daily_budget_inr']}/day, {len(d['videos'])} videos "
                  f"({sum(1 for v in d['videos'] if v.get('youtube_id'))} already on YouTube)")
        print(f"Total: Rs {total}/day for {days} days = Rs {total * days:,} + 18% GST = Rs {round(total * days * 1.18):,}")
        cid = client.cid if client.google and len(client.cid) == 10 else "CUSTOMER_ID"
        preview = {"search": client.search_ops(cid) if p.get("search") else [],
                   "demand_gen": client.demand_gen_ops(cid) if p.get("demand_gen") else []}
        (client.folder / "9_google_preview.json").write_text(json.dumps(preview, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Exact Google requests saved to {client.folder.name}/9_google_preview.json")
    if problems:
        print("\nNeeded before --create:\n  - " + "\n  - ".join(problems))
    else:
        print("\nReady. Run with --validate to have Google check it, then --create to build it, paused.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    for flag in ("--auth", "--auth-youtube", "--validate", "--create", "--go-live", "--status"):
        mode.add_argument(flag, action="store_true")
    args = parser.parse_args()
    if args.auth:
        return auth("https://www.googleapis.com/auth/adwords", "GOOGLE_ADS_REFRESH_TOKEN")
    if args.auth_youtube:
        return auth("https://www.googleapis.com/auth/youtube.upload", "YOUTUBE_REFRESH_TOKEN")
    if not args.folder:
        sys.exit("Give the client folder, for example: google_launch.py ads/bespoke-jewellery")
    client = Client(args.folder)
    problems = client.problems()
    if not (args.validate or args.create or args.go_live or args.status):
        return dry_run(client, problems)
    if client.brief.get("fictional"):
        sys.exit("Stopped: this is a fictional demo client. It can never be published.")
    blocking = [x for x in problems if not (args.validate and x.startswith("approval.json"))]
    if (args.validate or args.create or args.go_live) and blocking:
        sys.exit("Stopped. Needed first:\n  - " + "\n  - ".join(blocking))
    try:
        if args.validate:
            create(client, validate=True)
        elif args.create:
            create(client)
        elif args.go_live:
            go_live(client)
        else:
            status(client)
    except GoogleError as err:
        sys.exit(f"Stopped: {err}\nAnything created so far is saved in 9_google_ids.json and is skipped on the next run.")


if __name__ == "__main__":
    main()
