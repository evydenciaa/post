"""Local-only publishing helpers. Never calls a publishing API."""
import argparse, hashlib, json, shutil, subprocess, sys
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
    d = datetime.fromisoformat(s)
    if d.utcoffset() is None: raise ValueError("offset required")
    return d
def validate(plan, now=None):
    now = now or datetime.now(timezone.utc)
    if not plan.get("approved_by"): raise ValueError("approval missing")
    if aware(plan["approved_at"]) > now: raise ValueError("approval in future")
    if not isinstance(plan.get("items"),list) or not plan["items"]: raise ValueError("empty plan")
    slots=set(); keys=set()
    for item in plan["items"]:
        validate_item(item)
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
        hashes=[]
        for m in item["media"]:
            p=(ROOT/m["path"]).resolve()
            if not any(p.is_relative_to((WORK/x).resolve()) for x in ("inbox","exports")) or not p.is_file() or p.suffix.lower() not in EXT: raise ValueError("invalid media path")
            if m.get("consent_confirmed") is not True: raise ValueError("consent missing")
            sha=digest(p)
            if sha!=m["sha256"]: raise ValueError("media changed")
            if sha in hashes: raise ValueError("duplicate media within item")
            hashes.append(sha)
        canonical=json.dumps([account,hashes,item["caption"],dt.astimezone(timezone.utc).isoformat(),item["format"],item["settings"]],sort_keys=True,ensure_ascii=False)
        key=hashlib.sha256(canonical.encode()).hexdigest()
        if key in keys: raise ValueError("duplicate post")
        keys.add(key)
    return sorted(keys)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["init","doctor","inventory","validate"])
    parser.add_argument("plan",nargs="?")
    args=parser.parse_args()
    if args.command=="init": init()
    elif args.command=="doctor": print(json.dumps({x:bool(shutil.which(x)) for x in ("node","npm","codex","ihateposting","ffmpeg","ffprobe")}))
    elif args.command=="inventory": inventory()
    else:
        if not args.plan: parser.error("plan required")
        try:
            keys=validate(json.loads(Path(args.plan).read_text(encoding="utf-8-sig")))
            print(json.dumps({"valid":True,"keys":keys,"note":"local validation only; verify approval and remote state"}))
        except (ValueError,KeyError,TypeError,OSError,AttributeError) as e:
            print("INVALID:",e,file=sys.stderr); return 1
    return 0
if __name__=="__main__": sys.exit(main())
