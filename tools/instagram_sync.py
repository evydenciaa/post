"""Authorized read-only Instagram history via Graph API; no publishing, no token logs."""
import argparse, hashlib, json, os, re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode,urlsplit,parse_qs
from urllib.request import Request,build_opener,HTTPRedirectHandler
import post
import visual_history as vh
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
OPENER=build_opener(NoRedirect())
FIELDS="id,media_type,media_url,permalink,timestamp"
def fetch(url,token=None,limit=64*1024*1024):
    u=urlsplit(url)
    if u.scheme!="https" or u.username or u.password or u.port not in (None,443):raise ValueError("invalid URL")
    host=u.hostname or ""
    if token:
        if host not in {"graph.instagram.com","graph.facebook.com"}:raise ValueError("invalid Graph host")
    elif not any(host==suffix or host.endswith("."+suffix) for suffix in ("cdninstagram.com","fbcdn.net")):
        raise ValueError("unexpected media CDN")
    req=Request(url,headers={"Authorization":"Bearer "+token} if token else {})
    with OPENER.open(req,timeout=40) as response:
        raw=response.read(limit+1)
    if len(raw)>limit:raise ValueError("response too large")
    return raw
def graph(host,version,edge,params,token):
    if not re.fullmatch(r"v\d+\.\d+",version) or not re.fullmatch(r"(?:me|\d+)(?:/media|/children)?",edge):raise ValueError("invalid Graph path")
    result=json.loads(fetch("https://"+host+"/"+version+"/"+edge+"?"+urlencode(params),token,8*1024*1024))
    if "error" in result:raise ValueError("Graph API error")
    return result
def pages(host,version,edge,fields,token):
    after=None;seen=set()
    for _ in range(1000):
        params={"fields":fields,"limit":50}
        if after:params["after"]=after
        response=graph(host,version,edge,params,token)
        if not isinstance(response.get("data"),list):raise ValueError("missing data")
        yield from response["data"]
        paging=response.get("paging",{})
        if not paging.get("next"):return
        after=paging.get("cursors",{}).get("after")
        if not after or after in seen:raise ValueError("pagination incomplete")
        seen.add(after)
    raise ValueError("page budget exhausted")
def sync(db,scope,account,ig_id,username,token,version,host="graph.instagram.com",since=vh.START,root=None):
    root=Path(root or post.ROOT)
    started=datetime.now(timezone.utc);rows=[];issues=0
    # Validate account binding independently of the provider integration ID.
    ident=graph(host,version,ig_id,{"fields":"id,username"},token)
    if str(ident.get("id"))!=ig_id or ident.get("username","").casefold()!=username.lstrip("@").casefold():raise ValueError("Instagram account mismatch")
    try:
        for media in pages(host,version,ig_id+"/media",FIELDS,token):
            published=media.get("timestamp")
            if not published:issues+=1;continue
            if post.aware(published)<since:continue
            try:
                children=list(pages(host,version,str(media["id"])+"/children","id,media_type,media_url",token)) if media["media_type"]=="CAROUSEL_ALBUM" else [media]
                if not children:issues+=1
                for child in children:
                    try:
                        if child.get("media_type")!="IMAGE" or not child.get("media_url"):issues+=1;continue
                        fp,preview=vh.fingerprint(fetch(child["media_url"]))
                        name=hashlib.sha256((scope+":"+account+":"+str(child["id"])).encode()).hexdigest()+".jpg"
                        path=root/"workspace"/"cache"/"social-media"/name
                        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(preview)
                        rows.append({"post_id":str(media["id"]),"child_id":str(child["id"]),"permalink":media["permalink"],"published":published,"fp":fp,"preview":path.relative_to(root).as_posix()})
                    except (OSError,ValueError,KeyError):issues+=1
            except (OSError,ValueError,KeyError):issues+=1
    except (OSError,ValueError,KeyError):issues+=1
    finished=datetime.now(timezone.utc)
    vh.put_history(db,scope,account,rows,since.isoformat(),started.isoformat(),finished.isoformat(),issues==0)
    return {"account":account,"images":len(rows),"issues":issues,"complete":issues==0}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scope",required=True);p.add_argument("--account",required=True);p.add_argument("--ig-id",required=True);p.add_argument("--username",required=True);p.add_argument("--version",required=True)
    p.add_argument("--token-env",required=True);p.add_argument("--host",choices=["graph.instagram.com","graph.facebook.com"],default="graph.instagram.com")
    args=p.parse_args()
    try:
        token=os.environ.get(args.token_env)
        if not token:raise ValueError("missing token environment variable")
        with vh.connect() as db:result=sync(db,args.scope,args.account,args.ig_id,args.username,token,args.version,args.host)
        print(json.dumps(result));return 0 if result["complete"] else 2
    except (OSError,ValueError,KeyError):
        print("BLOCKED: verify API permission, account binding and token; no credentials logged");return 1
if __name__=="__main__":raise SystemExit(main())
