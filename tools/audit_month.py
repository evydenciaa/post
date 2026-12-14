"""Discover authorized folders, import and compare against each enabled account."""
import argparse,json
from pathlib import Path
import post,import_session as imp,discover_sessions as ds,visual_history as vh

def run(folder,integrations,scope,root=None):
    root=Path(root or post.ROOT)
    if isinstance(integrations,dict):integrations=integrations["output"]
    accounts=[x for x in integrations if x.get("disabled") is False]
    if not accounts or len({x["id"] for x in accounts})!=len(accounts):raise ValueError("invalid integration snapshot")
    found=ds.discover(folder)
    result=[]
    with vh.connect(root/"workspace"/"state"/"visual-index.sqlite3") as db:
        for source in found["folders"]:
            try:
                imported=imp.prepare(source["folder"],root=root,consent_confirmed=True)
                manifest=json.loads((root/imported["manifest"]).read_text(encoding="utf-8"))
                if not manifest["items"]:raise ValueError("empty manifest")
                states=[vh.audit(db,scope,a["id"],manifest,root) for a in accounts]
                result.append({"session_id":manifest["session_id"],"date":source["session_date"],"folder":source["folder"],"states":states,"warnings":imported["warnings"]})
            except (ValueError,OSError,KeyError):
                result.append({"date":source["session_date"],"folder":source["folder"],"status":"IMPORT_BLOCKED","states":[]})
    return {"discovery":{k:v for k,v in found.items() if k!="folders"},"accounts":[{"id":a["id"],"name":a["name"] if "name" in a else a["id"],"platform":a["platform"]} for a in accounts],"sessions":result}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--scope",required=True);p.add_argument("--integrations",default="workspace/state/integrations.json")
    a=p.parse_args()
    try:
        data=run(a.root,json.loads(Path(a.integrations).read_text(encoding="utf-8-sig")),a.scope)
        out=post.WORK/"reports"/"monthly-audit.json";out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        counts={}
        for session in data["sessions"]:
            for row in session["states"]:counts[row["state"]]=counts.get(row["state"],0)+1
        print(json.dumps({"discovery":data["discovery"],"states":counts,"report":str(out.relative_to(post.ROOT))},ensure_ascii=False))
        return 0
    except (OSError,ValueError,KeyError):print("BLOCKED: review selected root and integration snapshot");return 1
if __name__=="__main__":raise SystemExit(main())
