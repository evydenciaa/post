"""Local-only publishing helpers. Never calls a publishing API."""
import argparse, hashlib, importlib.util, json, re, shutil, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
from platform_rules import validate_item
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "workspace"
EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".mp4", ".mov", ".mkv", ".avi"}
def init():
    for name in ("inbox", "exports", "plans", "state", "reports"):
        (WORK / name).mkdir(parents=True, exist_ok=True)
def digest(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()
def probe(p):
    exe = shutil.which("ffprobe")
    if not exe: return None
    try:
        r = subprocess.run([exe,"-v","error","-show_streams","-show_format","-of","json",str(p)],capture_output=True,text=True,timeout=30,check=True)
        data = json.loads(r.stdout)
        return {"streams":[{k:s.get(k) for k in ("codec_type","codec_name","width","height","duration")} for s in data.get("streams",[])],"duration":data.get("format",{}).get("duration")}
    except (OSError,ValueError,subprocess.SubprocessError): return None
def inventory():
    init()
    rows = []
    for p in sorted((WORK/"inbox").rglob("*")):
        if p.is_file() and p.suffix.lower() in EXT and p.resolve().is_relative_to((WORK/"inbox").resolve()):
            rows.append({"path":p.relative_to(ROOT).as_posix(),"sha256":digest(p),"bytes":p.stat().st_size,"metadata":probe(p)})
    dest = WORK/"state"/"inventory.json"
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(dest)
    print(json.dumps({"count":len(rows),"unique":len({r["sha256"] for r in rows}),"output":str(dest)},ensure_ascii=False))
def aware(s):
    if isinstance(s, str) and s.endswith("Z"):
        s = s[:-1] + "+00:00"
    d = datetime.fromisoformat(s)
    if d.utcoffset() is None: raise ValueError("offset required")
    return d

def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

def item_key(item):
    dt = aware(item["scheduled_at"]).astimezone(timezone.utc).isoformat()
    hashes = [m["sha256"] for m in item["media"]]
    return hashlib.sha256(canonical([item["integration_id"], hashes, item["caption"], dt, item["format"], item["settings"]]).encode("utf-8")).hexdigest()

def media_hashes(media):
    exported = media["sha256"]
    if "source_sha256" not in media:
        return [exported]
    source = media["source_sha256"]
    if not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source):
        raise ValueError("invalid source SHA256")
    return [exported, source] if source != exported else [exported]

def validate(plan, now=None, schemas=None):
    now = now or datetime.now(timezone.utc)
    if not plan.get("approved_by"): raise ValueError("approval missing")
    if aware(plan["approved_at"]) > now: raise ValueError("approval in future")
    if not isinstance(plan.get("items"),list) or not plan["items"]: raise ValueError("empty plan")
    slots=set(); keys=set()
    for item in plan["items"]:
        if item.get("ready_to_schedule") is False:
            raise ValueError("draft item awaits visual audit completion (NOT_FOUND_RELEVANT_SCAN required)")
        validate_item(item, schemas)
        account=item["integration_id"]
        if not isinstance(account,str) or not account.strip() or account=="REPLACE": raise ValueError("invalid account")
        if not item.get("caption","").strip() or not item.get("format","").strip(): raise ValueError("caption/format missing")
        if not isinstance(item.get("settings"),dict): raise ValueError("settings must be object")
        dt=aware(item["scheduled_at"])
        if dt <= now: raise ValueError("past schedule")
        slot=(account,dt.astimezone(timezone.utc))
        if slot in slots: raise ValueError("duplicate account/time")
        slots.add(slot)
        if not item.get("media"): raise ValueError("missing media")
        if item.get("session_id") and item["session_id"] != plan.get("session_id"):
            raise ValueError("session identity mismatch")
        if item.get("session_signature") and item["session_signature"] != plan.get("session_signature"):
            raise ValueError("session signature mismatch")
        cover=item.get("cover_sha256")
        if cover:
            video=item["format"] in ("video","reel")
            if not video or item["platform"]=="pinterest":
                position=1 if video else 0
                if len(item["media"])<=position or item["media"][position]["sha256"]!=cover:
                    raise ValueError("X cover must remain in approved position")
        seen_media=set()
        for m in item["media"]:
            if not isinstance(m.get("path"),str) or "\\" in m["path"]: raise ValueError("use forward slashes in media path")
            p=(ROOT/m["path"]).resolve()
            if not any(p.is_relative_to((WORK/x).resolve()) for x in ("inbox","exports")) or not p.is_file() or p.suffix.lower() not in EXT: raise ValueError("invalid media path")
            if m.get("consent_confirmed") is not True: raise ValueError("consent missing")
            sha=digest(p)
            if sha!=m["sha256"]: raise ValueError("media changed")
            identities = media_hashes(m)
            if seen_media.intersection(identities): raise ValueError("duplicate media within item")
            seen_media.update(identities)
        key=item_key(item)
        if key in keys: raise ValueError("duplicate post")
        keys.add(key)
    return sorted(keys)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["init","doctor","inventory","validate"])
    parser.add_argument("plan",nargs="?")
    parser.add_argument("--schemas",help="optional live platform schemas JSON")
    args=parser.parse_args()
    if args.command=="init": init()
    elif args.command=="doctor":
        status = {x:bool(shutil.which(x)) for x in ("node","npm","codex","ihateposting","ffmpeg","ffprobe")}
        status["pillow"] = importlib.util.find_spec("PIL") is not None
        status["opencv"] = importlib.util.find_spec("cv2") is not None
        print(json.dumps(status))
    elif args.command=="inventory": inventory()
    else:
        if not args.plan: parser.error("plan required")
        try:
            schemas=json.loads(Path(args.schemas).read_text(encoding="utf-8-sig")) if args.schemas else None
            keys=validate(json.loads(Path(args.plan).read_text(encoding="utf-8-sig")),schemas=schemas)
            print(json.dumps({"valid":True,"keys":keys,"note":"local validation only; verify approval and remote state"}))
        except (ValueError,KeyError,TypeError,OSError,AttributeError) as e:
            print("INVALID:",e,file=sys.stderr); return 1
    return 0
if __name__=="__main__": sys.exit(main())
