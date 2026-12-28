"""Build a client's Meta campaign from ads/<slug>/7_campaign.json.

Usage:
  meta_launch.py ads/<slug>             Dry run: check everything, preview the campaign, create nothing.
  meta_launch.py ads/<slug> --create    Create the campaign, ad set and ads in Meta, all PAUSED.
  meta_launch.py ads/<slug> --go-live   Switch the created campaign on. It runs on its scheduled dates.
  meta_launch.py ads/<slug> --status    Show Meta's review status for each ad.
  meta_launch.py ads/<slug> --update    After editing the budget or dates in 7_campaign.json and
                                        approval.json, show what would change in Meta.
  meta_launch.py ads/<slug> --update --yes   Apply that change.

Nothing spends money until --go-live. --create and --go-live refuse to run unless
ads/<slug>/approval.json has been filled in by a person after the owner approved.
"""
import argparse
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
# META_GRAPH_URL exists so the launcher can be tested against a local mock server.
GRAPH = os.environ.get("META_GRAPH_URL", "https://graph.facebook.com/v27.0")
INDIA_OFFSET = "+0530"
VIDEO_WAIT_SECONDS = 600
WHATSAPP_LINK = "https://api.whatsapp.com/send"

GOALS = {
    "calls": {"objective": "OUTCOME_TRAFFIC", "destination_type": "PHONE_CALL", "optimization_goal": "QUALITY_CALL"},
    "whatsapp": {"objective": "OUTCOME_ENGAGEMENT", "destination_type": "WHATSAPP", "optimization_goal": "CONVERSATIONS"},
    "website": {"objective": "OUTCOME_TRAFFIC", "destination_type": "WEBSITE", "optimization_goal": "LANDING_PAGE_VIEWS"},
}


class MetaError(Exception):
    pass


def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def read_token():
    """Read META_ACCESS_TOKEN from the environment or the project's .env file. Never printed."""
    if os.environ.get("META_ACCESS_TOKEN"):
        return os.environ["META_ACCESS_TOKEN"]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            match = re.match(r'\s*META_ACCESS_TOKEN\s*[=:]\s*"?([^"\s]+)"?', line)
            if match:
                return match.group(1)
    return None


OWN_KEYS = ("campaign_name", "goal", "daily_budget_inr", "ads", "extra_campaigns")


def area(plan):
    return "all of " + ", ".join(plan["countries"]) if plan.get("countries") else f"{plan['radius_km']} km around the shop"


def campaign_plans(folder):
    """7_campaign.json is the main campaign. Its optional "extra_campaigns" list adds more campaigns (for example a
    WhatsApp one next to a website one); each has its own campaign_name, goal, daily_budget_inr and ads, and takes
    everything else (dates, area, ages, link) from the main plan unless it sets it itself."""
    base = load(folder / "7_campaign.json")
    if not base:
        return [None]
    shared = {k: v for k, v in base.items() if k not in OWN_KEYS}
    main = {k: v for k, v in base.items() if k != "extra_campaigns"}
    return [main] + [{**shared, **extra} for extra in base.get("extra_campaigns", [])]


class Client:
    def __init__(self, folder, index=0):
        self.folder = folder.resolve()
        self.slug = self.folder.name
        folder = self.folder
        self.index = index
        self.brief = load(folder / "1_brief.json") or {}
        self.scripts = {a["id"]: a for a in (load(folder / "3_scripts.json") or {"ads": []})["ads"]}
        plans = campaign_plans(folder)
        self.campaign_count = len(plans)
        self.plan = plans[index]
        # Only ads switched on with "include": true are checked, approved and sent to Meta.
        self.excluded, self.bad_flags = [], []
        if self.plan:
            listed = self.plan["ads"]
            self.bad_flags = [a["id"] for a in listed if not isinstance(a.get("include"), bool)]
            self.excluded = [a for a in listed if a.get("include") is not True]
            self.plan["ads"] = [a for a in listed if a.get("include") is True]
        # Across all campaigns: what the owner approves as one package.
        self.all_included = {a["id"] for p in plans if p for a in p["ads"] if a.get("include") is True}
        self.total_budget = sum(int(p["daily_budget_inr"]) for p in plans if p)
        self.approval = load(folder / "approval.json")
        self.meta = load(ROOT / "clients" / self.slug / "meta.json")
        self.ids_path = folder / ("8_meta_ids.json" if index == 0 else f"8_meta_ids_{index + 1}.json")
        self.ids = load(self.ids_path) or {"images": {}, "videos": {}, "ads": {}}

    def save_ids(self):
        self.ids_path.write_text(json.dumps(self.ids, indent=2), encoding="utf-8")

    def files_for(self, ad):
        base = self.folder / "final"
        if ad["format"] == "video":
            return {"video": base / "videos" / f"{ad['angle']}_9x16.mp4",
                    "thumbnail": base / "images" / f"{ad['angle']}_9x16.png"}
        return {"image": base / "images" / f"{ad['angle']}_1x1.png"}

    def problems(self, updating=False):
        """Everything that must be fixed before --create. An empty list means ready.
        When updating a running campaign, a start date in the past is expected."""
        found = []
        if self.brief.get("fictional"):
            return ["This is a fictional demo client. It can never be published."]
        plan = self.plan
        if not plan:
            return ["No 7_campaign.json yet. Run step 7 first."]
        if plan["goal"] not in GOALS:
            found.append(f"7_campaign.json goal must be one of {', '.join(GOALS)}")
        if plan["goal"] == "calls" and not plan.get("link"):
            found.append("7_campaign.json needs a link: the client's website or Facebook Page address")
        try:
            start, end = date.fromisoformat(plan["start_date"]), date.fromisoformat(plan["end_date"])
            if end <= start:
                found.append("end_date must be after start_date")
            if start < date.today() and not updating:
                found.append(f"start_date {start} is in the past. Choose new dates and get them approved")
        except (KeyError, ValueError):
            found.append("7_campaign.json needs start_date and end_date as YYYY-MM-DD")
        if self.bad_flags:
            found.append('7_campaign.json: set "include" to true or false for: ' + ", ".join(self.bad_flags))
        if not plan["ads"]:
            found.append('7_campaign.json: no ad has "include": true')
        for ad in plan["ads"]:
            if ad["angle"] not in self.scripts:
                found.append(f"ad {ad['id']}: angle {ad['angle']} is not in 3_scripts.json")

        meta = self.meta
        if not meta:
            found.append(f"Missing clients/{self.slug}/meta.json with the client's Meta account details")
        else:
            needed = ["ad_account_id", "page_id"] + ([] if plan.get("countries") else ["latitude", "longitude"])
            if plan["goal"] == "whatsapp":
                needed.append("whatsapp_number")
            if plan["goal"] == "website" and not str(plan.get("link", "")).startswith("http"):
                found.append("7_campaign.json: a website campaign needs \"link\" (the catalogue page URL)")
            for key in needed:
                if meta.get(key) in (None, ""):
                    found.append(f"clients/{self.slug}/meta.json: fill in {key}")

        approval = self.approval
        if not approval or approval.get("approved") is not True:
            found.append("approval.json: not approved. A person fills this in after the owner approves")
        else:
            if not approval.get("approved_by") or not approval.get("approved_on"):
                found.append("approval.json: fill in approved_by and approved_on")
            unconfirmed = [k for k, v in approval.get("owner_confirmations", {}).items() if v is not True]
            if unconfirmed:
                found.append("approval.json: owner has not confirmed: " + "; ".join(unconfirmed))
            # With several campaigns, approval.json's daily_budget_inr is the total Meta budget across them.
            if approval.get("daily_budget_inr") != self.total_budget:
                label = "the plan" if self.campaign_count == 1 else "the total of all Meta campaigns"
                found.append(f"approval.json daily_budget_inr ({approval.get('daily_budget_inr')}) does not match "
                             f"{label} ({self.total_budget})")
            for key in ("start_date", "end_date"):
                if approval.get(key) != plan.get(key):
                    found.append(f"approval.json {key} ({approval.get(key)}) does not match the plan ({plan.get(key)})")
            approved = set(approval.get("approved_ads", []))
            missing = [a["id"] for a in plan["ads"] if a["id"] not in approved]
            if missing:
                found.append("approval.json: these ads are switched on but not approved: " + ", ".join(missing))
            dropped = sorted(approved - self.all_included)
            if dropped:
                found.append("The ads switched on no longer match what the owner approved (now off: " + ", ".join(dropped)
                             + "). The owner must approve the new list")
            for ad in plan["ads"]:
                for path in self.files_for(ad).values():
                    if not path.exists():
                        found.append(f"Missing {path.relative_to(ROOT)}. Run render.py with --final")
        return found

    # Meta API payloads

    def account(self):
        return "act_" + str(self.meta["ad_account_id"]).removeprefix("act_")

    def campaign_payload(self):
        return {"name": self.plan["campaign_name"], "objective": GOALS[self.plan["goal"]]["objective"],
                "status": "PAUSED", "special_ad_categories": [],
                "is_adset_budget_sharing_enabled": False}

    def adset_payload(self, campaign_id):
        plan, meta, goal = self.plan, self.meta, GOALS[self.plan["goal"]]
        payload = {
            "name": f"{plan['campaign_name']} - Ad set",
            "campaign_id": campaign_id,
            "daily_budget": int(plan["daily_budget_inr"]) * 100,
            "billing_event": "IMPRESSIONS",
            "optimization_goal": goal["optimization_goal"],
            "destination_type": goal["destination_type"],
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "start_time": f"{plan['start_date']}T09:00:00{INDIA_OFFSET}",
            "end_time": f"{plan['end_date']}T23:59:00{INDIA_OFFSET}",
            "status": "PAUSED",
            "targeting": {
                # "countries" (such as ["IN"]) shows the ads across those countries; otherwise a circle of
                # radius_km around the shop.
                "geo_locations": {"countries": plan["countries"], "location_types": ["home", "recent"]}
                if plan.get("countries") else {
                    "custom_locations": [{"latitude": meta["latitude"], "longitude": meta["longitude"],
                                          "radius": plan["radius_km"], "distance_unit": "kilometer"}],
                    "location_types": ["home", "recent"],
                },
                "age_min": plan["age_min"],
                "age_max": plan["age_max"],
                "targeting_automation": {"advantage_audience": plan["advantage_audience"]},
            },
        }
        if plan["goal"] == "whatsapp":
            payload["promoted_object"] = {"page_id": meta["page_id"], "whatsapp_phone_number": meta["whatsapp_number"]}
        return payload

    def call_to_action(self):
        if self.plan["goal"] == "calls":
            phone = "+" + re.sub(r"\D", "", self.plan["phone"])
            return {"type": "CALL_NOW", "value": {"link": f"tel:{phone}"}}
        if self.plan["goal"] == "website":
            return {"type": "SHOP_NOW", "value": {"link": self.plan["link"]}}
        return {"type": "WHATSAPP_MESSAGE", "value": {"app_destination": "WHATSAPP", "link": WHATSAPP_LINK}}

    def creative_payload(self, ad, image_hash=None, video_id=None, thumb_hash=None):
        copy = self.scripts[ad["angle"]]["copy"]
        text = copy["primary_text_alt_language"] if ad.get("language") == "alt" else copy["primary_text"]
        link = self.plan["link"] if self.plan["goal"] in ("calls", "website") else WHATSAPP_LINK
        spec = {"page_id": self.meta["page_id"]}
        if self.meta.get("instagram_user_id"):
            spec["instagram_user_id"] = self.meta["instagram_user_id"]
        if ad["format"] == "video":
            spec["video_data"] = {"video_id": video_id, "image_hash": thumb_hash, "message": text,
                                  "title": copy["headline"], "link_description": copy["description"],
                                  "call_to_action": self.call_to_action()}
        else:
            spec["link_data"] = {"image_hash": image_hash, "link": link, "message": text,
                                 "name": copy["headline"], "description": copy["description"],
                                 "call_to_action": self.call_to_action()}
        return {"name": f"{self.plan['campaign_name']} - {ad['id']}", "object_story_spec": spec}


# Graph API calls

def graph(method, path, token, fields=None, files=None):
    fields = {k: v if isinstance(v, str) else json.dumps(v) for k, v in (fields or {}).items()}
    fields["access_token"] = token
    url = f"{GRAPH}/{path}"
    headers, body = {}, None
    if method == "GET":
        url += "?" + urllib.parse.urlencode(fields)
    elif files:
        boundary = uuid.uuid4().hex
        parts = []
        for key, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        for key, path_ in files.items():
            ctype = mimetypes.guess_type(path_.name)[0] or "application/octet-stream"
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{path_.name}"\r\n'
                         f"Content-Type: {ctype}\r\n\r\n".encode() + path_.read_bytes() + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    else:
        body = urllib.parse.urlencode(fields).encode()
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as err:
        try:
            error = json.loads(err.read()).get("error", {})
        except ValueError:
            error = {}
        detail = " ".join(str(error.get(k)) for k in ("message", "error_user_title", "error_user_msg") if error.get(k))
        codes = ", ".join(f"{label} {error[key]}" for label, key in (("code", "code"), ("trace", "fbtrace_id")) if error.get(key))
        message = f"Meta refused {method} {path}: {detail or err.reason}" + (f" ({codes})" if codes else "")
        raise MetaError(message.replace(token, "<token>")) from None


def upload_image(client, token, path):
    if path.name not in client.ids["images"]:
        response = graph("POST", f"{client.account()}/adimages", token, files={"filename": path})
        client.ids["images"][path.name] = next(iter(response["images"].values()))["hash"]
        client.save_ids()
    return client.ids["images"][path.name]


def upload_video(client, token, path):
    if path.name not in client.ids["videos"]:
        response = graph("POST", f"{client.account()}/advideos", token, fields={"name": path.stem}, files={"source": path})
        client.ids["videos"][path.name] = response["id"]
        client.save_ids()
    video_id = client.ids["videos"][path.name]
    waited = 0
    while True:
        status = graph("GET", video_id, token, fields={"fields": "status"})["status"]["video_status"]
        if status == "ready":
            return video_id
        if status == "error" or waited >= VIDEO_WAIT_SECONDS:
            raise MetaError(f"Meta could not process {path.name} (status: {status})")
        print(f"  waiting for Meta to process {path.name}...")
        time.sleep(10)
        waited += 10


def check_account(client, token):
    info = graph("GET", client.account(), token, fields={"fields": "name,currency,account_status,timezone_name"})
    if info.get("currency") != "INR":
        raise MetaError(f"Ad account currency is {info.get('currency')}, but the plan's budget is in INR")
    if info.get("account_status") != 1:
        raise MetaError(f"Ad account is not active (account_status {info.get('account_status')})")
    return info


def create(client, token):
    info = check_account(client, token)
    print(f"Ad account: {info['name']} ({info['timezone_name']})")
    if "campaign" not in client.ids:
        client.ids["campaign"] = graph("POST", f"{client.account()}/campaigns", token, client.campaign_payload())["id"]
        client.save_ids()
    print("campaign", client.ids["campaign"])
    if "adset" not in client.ids:
        client.ids["adset"] = graph("POST", f"{client.account()}/adsets", token,
                                    client.adset_payload(client.ids["campaign"]))["id"]
        client.save_ids()
    print("ad set", client.ids["adset"])
    for ad in client.plan["ads"]:
        if ad["id"] in client.ids["ads"]:
            print("ad", ad["id"], "already created")
            continue
        files = client.files_for(ad)
        if ad["format"] == "video":
            payload = client.creative_payload(ad, video_id=upload_video(client, token, files["video"]),
                                              thumb_hash=upload_image(client, token, files["thumbnail"]))
        else:
            payload = client.creative_payload(ad, image_hash=upload_image(client, token, files["image"]))
        creative = graph("POST", f"{client.account()}/adcreatives", token, payload)["id"]
        created = graph("POST", f"{client.account()}/ads", token,
                        {"name": payload["name"], "adset_id": client.ids["adset"],
                         "creative": {"creative_id": creative}, "status": "PAUSED"})["id"]
        client.ids["ads"][ad["id"]] = {"creative": creative, "ad": created}
        client.save_ids()
        print("ad", ad["id"], created)
    account_number = client.account().removeprefix("act_")
    print(f"\nCreated, all PAUSED. Check it in Ads Manager: "
          f"https://adsmanager.facebook.com/adsmanager/manage/campaigns?act={account_number}")


def go_live(client, token):
    missing = [a["id"] for a in client.plan["ads"] if a["id"] not in client.ids["ads"]]
    if "adset" not in client.ids or missing:
        raise MetaError("The campaign is not fully created. Run --create first.")
    for ad in client.plan["ads"]:
        graph("POST", client.ids["ads"][ad["id"]]["ad"], token, {"status": "ACTIVE"})
    graph("POST", client.ids["adset"], token, {"status": "ACTIVE"})
    graph("POST", client.ids["campaign"], token, {"status": "ACTIVE"})
    print(f"Switched on. Meta reviews each ad first, then it runs from {client.plan['start_date']} "
          f"to {client.plan['end_date']}.")
    status(client, token)


def plan_values(client):
    plan = client.plan
    return {"daily_budget_inr": int(plan["daily_budget_inr"]),
            "start_date": plan["start_date"], "end_date": plan["end_date"]}


def meta_values(client, token):
    """Read the ad set's current budget and dates from Meta, in the plan's units."""
    info = graph("GET", client.ids["adset"], token, fields={"fields": "daily_budget,start_time,end_time"})
    return {"daily_budget_inr": int(info["daily_budget"]) // 100,
            "start_date": info["start_time"][:10], "end_date": info["end_time"][:10]}


def max_spend(values):
    days = (date.fromisoformat(values["end_date"]) - date.fromisoformat(values["start_date"])).days + 1
    return values["daily_budget_inr"] * days


def update(client, token, apply):
    if "adset" not in client.ids:
        raise MetaError("Nothing has been built in Meta for this client yet. Use --create.")
    now, new = meta_values(client, token), plan_values(client)
    changed = {k: (now[k], new[k]) for k in new if now[k] != new[k]}
    if not changed:
        print("Meta already matches 7_campaign.json. Nothing to change.")
        return
    labels = {"daily_budget_inr": "Daily budget (Rs)", "start_date": "Start date", "end_date": "End date"}
    print("Changes to apply in Meta:")
    for key, (old, value) in changed.items():
        print(f"  {labels[key]}: {old} -> {value}")
    print(f"  Maximum spend: Rs {max_spend(now):,} -> Rs {max_spend(new):,}")
    if "start_date" in changed and date.fromisoformat(now["start_date"]) <= date.today():
        raise MetaError("The campaign has already started, so Meta will not change its start date. "
                        "Put the original start date back in both files.")
    if not apply:
        print("\nNothing changed yet. Run again with --yes to apply.")
        return
    fields = {"daily_budget": new["daily_budget_inr"] * 100,
              "end_time": f"{new['end_date']}T23:59:00{INDIA_OFFSET}"}
    if "start_date" in changed:
        fields["start_time"] = f"{new['start_date']}T09:00:00{INDIA_OFFSET}"
    graph("POST", client.ids["adset"], token, fields)
    client.ids.setdefault("changes", []).append(
        {"on": date.today().isoformat(), "changed": {k: {"from": o, "to": n} for k, (o, n) in changed.items()}})
    client.save_ids()
    print("\nUpdated in Meta.")


def status(client, token):
    if "campaign" not in client.ids:
        raise MetaError("Nothing has been created in Meta for this client yet.")
    campaign = graph("GET", client.ids["campaign"], token, fields={"fields": "name,effective_status"})
    print(f"campaign: {campaign['effective_status']}")
    for ad_id, entry in client.ids["ads"].items():
        info = graph("GET", entry["ad"], token, fields={"fields": "effective_status,ad_review_feedback"})
        feedback = info.get("ad_review_feedback")
        print(f"  {ad_id}: {info['effective_status']}" + (f" - {json.dumps(feedback)}" if feedback else ""))
    if "adset" in client.ids:
        now, new = meta_values(client, token), plan_values(client)
        if now != new:
            print(f"\nWARNING: Meta and 7_campaign.json disagree. Meta: {now}. Files: {new}. "
                  "Run --update to see the difference.")


def dry_run(client, problems):
    plan = client.plan
    if "campaign" in client.ids:
        print("This campaign is already built in Meta. To change its budget or dates, edit 7_campaign.json "
              "and approval.json, then run --update.\n")
    if plan:
        days = (date.fromisoformat(plan["end_date"]) - date.fromisoformat(plan["start_date"])).days + 1
        print(f"Campaign: {plan['campaign_name']}")
        print(f"Goal: {plan['goal']}. Budget: Rs {plan['daily_budget_inr']}/day for {days} days "
              f"= Rs {plan['daily_budget_inr'] * days:,} maximum")
        print(f"Dates: {plan['start_date']} to {plan['end_date']}. Area: {area(plan)}. "
              f"Ages {plan['age_min']}-{plan['age_max']}.")
        print(f"Ads switched on: {len(plan['ads'])} ({', '.join(a['id'] for a in plan['ads'])})")
        if client.excluded:
            print(f"Ads switched off: {len(client.excluded)} ({', '.join(a['id'] for a in client.excluded)})")
        if client.meta and plan["goal"] in GOALS:
            meta = {k: v if v not in (None, "") else f"<{k}>" for k, v in client.meta.items()}
            preview_client = Client(client.folder, client.index)
            preview_client.meta = meta
            preview = {"campaign": preview_client.campaign_payload(),
                       "adset": preview_client.adset_payload("<campaign id>"),
                       "creatives": [preview_client.creative_payload(ad, "<image hash>", "<video id>", "<thumbnail hash>")
                                     for ad in plan["ads"] if ad["angle"] in client.scripts]}
            name = "8_meta_preview.json" if client.index == 0 else f"8_meta_preview_{client.index + 1}.json"
            (client.folder / name).write_text(json.dumps(preview, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Exact Meta requests saved to {(client.folder / name).relative_to(ROOT)}")
    if not read_token():
        problems = problems + ["META_ACCESS_TOKEN is not set (environment or .env)"]
    if problems:
        print("\nNeeded before --create:")
        for p in problems:
            print("  -", p)
    else:
        print("\nReady. Run with --create to build it in Meta, paused.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--create", action="store_true")
    mode.add_argument("--go-live", action="store_true")
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--update", action="store_true")
    parser.add_argument("--yes", action="store_true", help="with --update: apply the change")
    args = parser.parse_args()

    first = Client(args.folder)
    clients = [first] + [Client(args.folder, i) for i in range(1, first.campaign_count)]
    if args.yes and not args.update:
        sys.exit("--yes only works with --update.")
    if not (args.create or args.go_live or args.status or args.update):
        if first.campaign_count > 1:
            print(f"{first.campaign_count} Meta campaigns. Total Meta budget: Rs {first.total_budget}/day.\n")
        for i, client in enumerate(clients):
            if i:
                print("\n" + "-" * 60 + "\n")
            dry_run(client, client.problems())
        return
    if first.brief.get("fictional"):
        sys.exit("Stopped: this is a fictional demo client. It can never be published.")
    if args.create or args.go_live or args.update:
        problems = sorted({p for c in clients for p in c.problems(updating=args.update)})
        if problems:
            sys.exit("Stopped. Needed first:\n  - " + "\n  - ".join(problems))
    token = read_token()
    if not token:
        sys.exit("Stopped: META_ACCESS_TOKEN is not set (environment or .env).")
    for client in clients:
        if len(clients) > 1:
            print(f"\n=== {client.plan['campaign_name']} ({client.plan['goal']}) ===")
        try:
            if args.create:
                create(client, token)
            elif args.go_live:
                go_live(client, token)
            elif args.update:
                update(client, token, apply=args.yes)
            else:
                status(client, token)
        except MetaError as err:
            sys.exit(f"Stopped: {err}\nAnything created so far is saved in {client.ids_path.name} and is reused on the next run.")


if __name__ == "__main__":
    main()
