"""Discover only explicitly authorized NATAL/month/day/session/BAIXA/post folders."""
import argparse, json, os, re, stat
from datetime import datetime, timezone
from pathlib import Path
import post

MEDIA={".jpg",".jpeg",".mp4"}
MONTHS={"JANEIRO","FEVEREIRO","MARÇO","MARCO","ABRIL","MAIO","JUNHO","JULHO","AGOSTO","SETEMBRO","OUTUBRO","NOVEMBRO","DEZEMBRO"}

def safe_dir(p):
    if p.is_symlink(): return False
    info=p.lstat()
    return stat.S_ISDIR(info.st_mode) and not (getattr(info,"st_file_attributes",0)&0x400)

def children(p):
    return sorted((x for x in p.iterdir() if safe_dir(x)),key=lambda x:x.name.casefold())

def date_dir(p):
    if not re.fullmatch(r"\d{2} \d{2} \d{4}",p.name): return False
    try: datetime.strptime(p.name,"%d %m %Y"); return True
    except ValueError: return False

def named(p,name):
    matches=[x for x in children(p) if x.name.casefold()==name.casefold()]
    if len(matches)>1: raise ValueError("ambiguous directory")
    return matches[0] if matches else None

def discover(value):
    raw=Path(value)
    if not raw.is_absolute() or not safe_dir(raw): raise ValueError("use existing absolute directory, not a link")
    root=raw.resolve(strict=True)
    if root.name.casefold()=="post" and root.parent.name.casefold()=="baixa":
        sessions=[(root.parent.parent,root)]
        days={root.parent.parent.parent} if date_dir(root.parent.parent.parent) else set()
    elif root.name.upper() in MONTHS:
        day_dirs=[d for d in children(root) if date_dir(d)]
        days=set(day_dirs)
        sessions=[(s,None) for d in day_dirs for s in children(d)]
    elif date_dir(root):
        days={root}
        sessions=[(s,None) for s in children(root)]
    elif date_dir(root.parent):
        days={root.parent}
        sessions=[(root,None)]
    else: raise ValueError("select month, date, session or BAIXA/post")
    rows=[]; missing=empty=issues=photos_total=videos_total=0; warnings=[]
    for session,folder in sessions:
        if folder is None:
            baixa=named(session,"BAIXA")
            folder=named(baixa,"post") if baixa else None
        if folder is None:
            missing+=1;continue
        if not folder.resolve().is_relative_to(root) and root!=folder.resolve():
            warnings.append("directory outside selected root");continue
        eligible=[]; photos=videos=other=0; latest_mtime=0.0
        for item in folder.iterdir():
            if item.is_symlink(): other+=1;continue
            info=item.lstat()
            if getattr(info,"st_file_attributes",0)&0x400: other+=1;continue
            if not stat.S_ISREG(info.st_mode): continue
            ext=item.suffix.lower()
            if ext in MEDIA and info.st_size>0:
                eligible.append(item)
                if ext==".mp4": videos+=1
                else: photos+=1
                latest_mtime=max(latest_mtime,info.st_mtime)
            else:
                other+=1
        if not eligible:
            empty+=1
            if other: issues+=1
            continue
        photos_total+=photos; videos_total+=videos
        if other: issues+=1
        day=session.parent.name
        if not re.fullmatch(r"\d{2} \d{2} \d{4}",day): day=None
        rows.append({
            "folder":str(folder),
            "session_date":day,
            "media_count":len(eligible),
            "photos_count":photos,
            "videos_count":videos,
            "other_files":other,
            "has_issues":bool(other),
            "latest_mtime_utc":datetime.fromtimestamp(latest_mtime,tz=timezone.utc).isoformat() if latest_mtime else None,
        })
    rows.sort(key=lambda x:(datetime.strptime(x["session_date"],"%d %m %Y") if x["session_date"] else datetime.min,x["folder"].casefold()),reverse=True)
    return {
        "folders":rows,
        "days_found":len(days),
        "total_client_folders":len(sessions),
        "sessions_found":len(rows),
        "without_post":missing,
        "empty_post":empty,
        "photos_total":photos_total,
        "videos_total":videos_total,
        "sessions_with_issues":issues,
        "warnings":warnings,
    }

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--output",default="workspace/state/discovered-sessions.json")
    args=p.parse_args()
    try:
        out=Path(args.output).resolve()
        if not out.is_relative_to((post.WORK/"state").resolve()): raise ValueError("output must stay in workspace/state")
        result=discover(args.root);out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps({k:v for k,v in result.items() if k!="folders"}))
        return 0
    except (OSError,ValueError) as e:
        print("BLOCKED:",type(e).__name__);return 1
if __name__=="__main__": raise SystemExit(main())
