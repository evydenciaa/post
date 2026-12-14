"""Offline policy lint and campaign coverage. Live schemas still mandatory."""
import argparse, json, re, sys
from pathlib import Path
from urllib.parse import urlsplit
ROOT = Path(__file__).resolve().parents[1]
PLATFORM_CONFIG = json.loads((ROOT/"config/platforms.json").read_text(encoding="utf-8"))
RULES = PLATFORM_CONFIG["platforms"]
AI_LABEL_ALLOWED = PLATFORM_CONFIG.get("ai_label_allowed", True)
PHOTOS = {".jpg",".jpeg",".png",".webp"}
VIDEOS = {".mp4"}
TIKTOK_PRIVACY = {"PUBLIC_TO_EVERYONE","MUTUAL_FOLLOW_FRIENDS","FOLLOWER_OF_CREATOR","SELF_ONLY"}
TIKTOK_BOOL_FIELDS = ("duet","stitch","comment","brand_content_toggle","brand_organic_toggle")
def units(text):
    if not isinstance(text,str): raise ValueError("text must be string")
    return len(text.encode("utf-16-le")) // 2
def validate_item(item, schemas=None):
    platform=item.get("platform")
    if platform not in RULES: raise ValueError("unknown or missing platform")
    rule=RULES[platform]
    live = schemas.get(platform) if schemas is not None else {}
    if not isinstance(live, dict):
        raise ValueError(f"{platform}: live schema missing")
    live_settings = live.get("settings") if isinstance(live.get("settings"), dict) else {}
    live_props = live_settings.get("properties") if isinstance(live_settings.get("properties"), dict) else {}
    caption_limit = min(rule["caption_max"], live.get("maxLength", rule["caption_max"]))
    fmt=item.get("format")
    if fmt not in rule["formats"]: raise ValueError("format unsupported by local policy")
    caption=item.get("caption")
    n=units(caption)
    if re.search(r"\b(?:TODO|REPLACE|PLACEHOLDER|TBD)\b|\[COLE AQUI",caption,re.I): raise ValueError("unfinished editorial caption")
    if not caption.strip() or n>caption_limit: raise ValueError(f"{platform}: caption {n}/{caption_limit}")
    settings=item.get("settings")
    if not isinstance(settings,dict): raise ValueError("settings object required")
    if "title" in settings:
        title=settings["title"]
        count=units(title)
        if re.search(r"\b(?:TODO|REPLACE|PLACEHOLDER|TBD)\b",title,re.I): raise ValueError("unfinished title")
        live_title = live_props.get("title", {}).get("maxLength") if isinstance(live_props.get("title"), dict) else None
        title_limits = [limit for limit in (rule.get("title_max"), live_title) if limit is not None]
        if title_limits and count>min(title_limits): raise ValueError("title exceeds limit")
    media=item.get("media")
    if not isinstance(media,list) or not media: raise ValueError("media required for Christmas campaign")
    types=[]
    for entry in media:
        ext=Path(entry["path"]).suffix.lower()
        if ext in PHOTOS: types.append("photo")
        elif ext in VIDEOS: types.append("video")
        else: raise ValueError("export to verified JPG/PNG/WebP or MP4 before posting")
    if fmt=="photo" and types!=["photo"]: raise ValueError("photo requires exactly one image")
    if fmt=="carousel" and (not 2<=len(types)<=rule["photo_max"] or set(types)!={"photo"}): raise ValueError("carousel requires allowed number of photos only")
    if fmt in ("video","reel"):
        expected=["video","photo"] if platform=="pinterest" else ["video"]
        if types!=expected: raise ValueError("video requires single MP4; Pinterest also needs photo cover")
    if fmt=="story" and (len(types)!=1 or (platform=="instagram" and types!=["photo"])): raise ValueError("story requires one compatible attachment")
    if platform in ("instagram","facebook"):
        expected="story" if fmt=="story" else "post"
        if settings.get("post_type")!=expected: raise ValueError("post_type mismatch")
        if "made_with_ai" in settings and not isinstance(settings["made_with_ai"],bool): raise ValueError("made_with_ai must be boolean")
        if not AI_LABEL_ALLOWED and settings.get("made_with_ai") is True: raise ValueError("AI label must stay disabled (made_with_ai=false)")
    if platform=="facebook" and ("url" in settings or ("title" in settings and fmt!="video")): raise ValueError("Facebook setting incompatible with media type")
    if platform=="tiktok":
        if item.get("campaign")=="natal-2026" and settings.get("brand_organic_toggle") is not True: raise ValueError("studio promotion requires TikTok brand_organic_toggle=true")
        if settings.get("content_posting_method")!="DIRECT_POST": raise ValueError("TikTok scheduling requires DIRECT_POST")
        privacy_enum = set(live_props.get("privacy_level", {}).get("enum", ())) or TIKTOK_PRIVACY
        privacy = settings.get("privacy_level")
        if not privacy: raise ValueError("TikTok privacy must be confirmed")
        if privacy not in privacy_enum: raise ValueError("invalid TikTok privacy_level")
        for flag in TIKTOK_BOOL_FIELDS:
            if not isinstance(settings.get(flag), bool): raise ValueError(f"TikTok boolean setting required: {flag}")
        music_enum = set(live_props.get("autoAddMusic", {}).get("enum", ())) or {"yes","no"}
        if settings.get("autoAddMusic") not in music_enum: raise ValueError("TikTok autoAddMusic must be yes or no")
        if fmt!="video" and settings.get("video_made_with_ai") is not None: raise ValueError("video AI flag is not applicable to photos")
        if not AI_LABEL_ALLOWED and settings.get("video_made_with_ai") is True: raise ValueError("AI label must stay disabled")
    if platform=="pinterest":
        board = settings.get("board")
        if not isinstance(board,str) or not re.fullmatch(r"[0-9]+",board): raise ValueError("Pinterest numeric board required")
        if "link" in settings:
            link = settings["link"]
            parsed = urlsplit(link) if isinstance(link,str) else None
            if not parsed or parsed.scheme not in ("http","https") or not parsed.netloc or any(c.isspace() for c in link):
                raise ValueError("Pinterest link must be a valid HTTP/HTTPS URL")
    return {"platform":platform,"format":fmt,"caption_units":n,"caption_limit":caption_limit,"editorial_target":[rule["editorial_min"],rule["editorial_max"]]}
def lint(plan,schemas=None):
    items=plan.get("items")
    if not isinstance(items,list) or not items: raise ValueError("empty plan")
    reports=[]
    for i,item in enumerate(items):
        try: reports.append({"index":i,"ok":True,**validate_item(item,schemas)})
        except (ValueError,TypeError,KeyError,AttributeError) as exc: reports.append({"index":i,"ok":False,"error":str(exc)})
    return reports
def coverage(plan,snapshot,schemas=None):
    if isinstance(snapshot,dict): snapshot=snapshot.get("output")
    if not isinstance(snapshot,list) or not snapshot: raise ValueError("nonempty current integrations snapshot required")
    all_accounts={}
    for a in snapshot:
        if not isinstance(a.get("id"),str) or not a["id"] or a["id"] in all_accounts: raise ValueError("invalid or duplicate integration ID")
        if not isinstance(a.get("disabled"),bool): raise ValueError("snapshot requires explicit disabled status")
        all_accounts[a["id"]]=a
    enabled={k:v for k,v in all_accounts.items() if not v["disabled"]}
    seen=set(); errors=[]
    for i,item in enumerate(plan.get("items",[])):
        ident=item.get("integration_id")
        if ident not in enabled:
            errors.append({"index":i,"reason":"disabled" if ident in all_accounts else "unknown integration"})
        elif item.get("platform")!=enabled[ident].get("platform"):
            errors.append({"index":i,"reason":"platform mismatch"})
        else:
            try: validate_item(item,schemas)
            except (ValueError,TypeError,KeyError,AttributeError) as exc: errors.append({"index":i,"reason":str(exc)})
            else: seen.add(ident)
    missing=sorted(set(enabled)-seen)
    return {"ok":bool(enabled) and not missing and not errors,"enabled":len(enabled),"covered":len(seen),"missing":missing,"errors":errors}
def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    q=sub.add_parser("lint");q.add_argument("plan");q.add_argument("--schemas")
    q=sub.add_parser("coverage");q.add_argument("plan");q.add_argument("snapshot");q.add_argument("--schemas")
    args=p.parse_args()
    try:
        schemas=read(args.schemas) if args.schemas else None
        if args.cmd=="lint":
            rows=lint(read(args.plan),schemas);result={"ok":all(r["ok"] for r in rows),"items":rows}
        else: result=coverage(read(args.plan),read(args.snapshot),schemas)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result["ok"] else 1
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
        print("BLOCKED:",exc,file=sys.stderr);return 1
if __name__=="__main__": raise SystemExit(main())
