"""Index a normalized, authorized native platform export or documented manual history.
Never downloads arbitrary URLs. Completeness is an explicit operator attestation,
not an API guarantee. All inputs and outputs are local.
"""
import argparse, hashlib, json
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlsplit
import post,visual_history as vh

def run(db, manifest, folder, root=None):
    root=Path(root or post.ROOT).resolve()
    folder=Path(folder).resolve(strict=True)
    scope,account=manifest["scope"],manifest["account"]
    if not all(isinstance(x,str) and x.strip() for x in (scope,account,manifest["verified_by"],manifest["source"])):
        raise ValueError("scope/account/source/reviewer required")
    if manifest.get("platform") not in {"instagram","facebook","tiktok","pinterest"}:
        raise ValueError("unknown platform")
    since=post.aware(manifest["since"]);through=post.aware(manifest["through"])
    now=datetime.now(timezone.utc)
    if not since<=through<=now:raise ValueError("invalid history interval")
    rows=[];missing=0;seen=set()
    for item in manifest["items"]:
        pid,cid=str(item["post_id"]),str(item["child_id"])
        if (pid,cid) in seen:raise ValueError("duplicate native media identity")
        seen.add((pid,cid))
        published=post.aware(item["published"])
        if not since<=published<=through:raise ValueError("publication outside export interval")
        link=urlsplit(item["permalink"])
        if link.scheme!="https" or not link.hostname:raise ValueError("native permalink required")
        path=(folder/item["path"]).resolve(strict=True)
        if not path.is_relative_to(folder) or not path.is_file():raise ValueError("export file outside selected folder")
        if path.suffix.lower() not in vh.PHOTO:missing+=1;continue
        fp,preview=vh.fingerprint(path.read_bytes())
        name=hashlib.sha256((scope+":"+account+":"+pid+":"+cid).encode()).hexdigest()+".jpg"
        dest=root/"workspace"/"cache"/"social-media"/name
        dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(preview)
        rows.append({"post_id":pid,"child_id":cid,"permalink":item["permalink"],"published":item["published"],"fp":fp,"preview":dest.relative_to(root).as_posix()})
    # Only attest full coverage if all in-scope photo children AND video/reel
    # content capable of containing these photos were reviewed and indexed.
    complete=(manifest.get("complete") is True and manifest.get("all_children_reviewed") is True
              and manifest.get("video_coverage_verified") is True and not missing
              and since<=vh.START and now-through<=vh.MAX_AGE)
    vh.put_history(db,scope,account,rows,since.isoformat(),since.isoformat(),through.isoformat(),complete)
    return {"account":account,"images":len(rows),"missing":missing,"complete":complete}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--manifest",required=True);p.add_argument("--folder",required=True)
    a=p.parse_args()
    try:
        manifest=json.loads(Path(a.manifest).read_text(encoding="utf-8-sig"))
        with vh.connect() as db:result=run(db,manifest,a.folder)
        print(json.dumps(result));return 0 if result["complete"] else 2
    except (OSError,ValueError,KeyError):print("BLOCKED: invalid or incomplete local history");return 1
if __name__=="__main__":raise SystemExit(main())
