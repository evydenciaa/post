"""Prepare a private, read-only-source photo session from an explicit BAIXA/post folder."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from PIL import Image, ImageCms, ImageDraw, ImageOps
import post

MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 50_000_000
MAX_FILES = 200
EXT = {".jpg", ".jpeg"}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        temp = Path(fh.name)
        try:
            fh.write(data)
        except BaseException:
            fh.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)

def session_folder(folder):
    p = Path(folder).resolve(strict=True)
    if not p.is_dir() or p.name.casefold() != "post" or p.parent.name.casefold() != "baixa":
        raise ValueError("select an explicit BAIXA/post folder")
    return p

def inspect_photo(raw):
    # Check before decoding; only single-frame, real JPEG files.
    with Image.open(io.BytesIO(raw)) as im:
        if im.format != "JPEG" or im.width * im.height > MAX_PIXELS:
            raise ValueError("unsupported image or pixel limit")
        orientation = im.getexif().get(274, 1)
        icc = im.info.get("icc_profile")
        if not icc:
            raise ValueError("no ICC profile; confirm color space manually")
        profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        profile_name = ImageCms.getProfileName(profile).strip()
        visible = ImageOps.exif_transpose(im)
        if visible.mode != "RGB" or "srgb" not in profile_name.casefold():
            # Preserve appearance by converting with the embedded source profile.
            dest = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
            visible = ImageCms.profileToProfile(visible, profile, dest, outputMode="RGB")
            icc = dest.tobytes()
        else:
            visible.load()
        # Clean copy retains pixels and visible watermark; strips EXIF, XMP, IPTC, comments.
        # One high-quality JPEG encode; no resize or crop.
        clean = Image.new("RGB", visible.size)
        clean.paste(visible)
        out = io.BytesIO()
        clean.save(out, format="JPEG", quality=95, subsampling=0, optimize=True, icc_profile=icc)
        data = out.getvalue()
        thumb = clean.copy()
        thumb.thumbnail((320, 225), Image.Resampling.LANCZOS)
        return data, thumb, {
            "width":clean.width,"height":clean.height,
            "aspect_ratio":round(clean.width/clean.height,5),
            "orientation":"horizontal" if clean.width>clean.height else "vertical" if clean.width<clean.height else "square",
            "source_orientation_tag":orientation,
            "source_profile":profile_name,
            "output_profile":"sRGB",
            "metadata_stripped":True,
            "resized":False,
        }

def prepare(folder, root=None):
    folder=session_folder(folder)
    root=Path(root or post.ROOT).resolve()
    work=root/"workspace"
    session="session-"+sha(os.path.normcase(str(folder)).encode("utf-8"))[:20]
    files=sorted(folder.iterdir(),key=lambda p:p.name.casefold())
    if len(files)>MAX_FILES: raise ValueError("too many entries; select a smaller batch")
    rows=[]; errors=[]; seen=set(); thumbs=[]
    for file in files:
        # Do not recurse, follow symlinks outside folder, or read unrelated file types.
        if not file.is_file() or file.is_symlink() or file.resolve().parent!=folder:
            continue
        if file.suffix.casefold() not in EXT:
            errors.append({"file_index":len(rows)+len(errors)+1,"reason":"unsupported extension; review separately"})
            continue
        try:
            if file.stat().st_size>MAX_BYTES: raise ValueError("file too large")
            with file.open("rb") as handle: raw=handle.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES: raise ValueError("file too large")
            source_hash=sha(raw)
            if source_hash in seen: continue
            data,thumb,meta=inspect_photo(raw)
            output_hash=sha(data)
            target=work/"exports"/session/(output_hash+".jpg")
            if not target.exists() or sha(target.read_bytes())!=output_hash:
                atomic(target,data)
            # IDs are local; no client names, phone numbers or original filenames in output.
            image_id="F"+str(len(rows)+1).zfill(2)
            rows.append({"image_id":image_id,"path":target.relative_to(root).as_posix(),
                         "sha256":output_hash,"source_sha256":source_hash,
                         "source_bytes":len(raw),"bytes":len(data),
                         "consent_confirmed":False,**meta})
            seen.add(source_hash)
            thumbs.append((image_id,thumb))
        except (ValueError,OSError,ImageCms.PyCMSError,Image.DecompressionBombError) as exc:
            errors.append({"file_index":len(rows)+len(errors)+1,"reason":type(exc).__name__})
    # Only a small local review sheet; never use this file as a publishable asset.
    sheet_path=work/"reports"/session/"contact.jpg"
    if thumbs:
        sheet=Image.new("RGB",(990,255*((len(thumbs)+2)//3)),"white")
        draw=ImageDraw.Draw(sheet)
        for i,(name,thumb) in enumerate(thumbs):
            x=(i%3)*330; y=(i//3)*255
            sheet.paste(thumb,(x+(330-thumb.width)//2,y))
            draw.text((x+8,y+230),name,fill="black")
        out=io.BytesIO(); sheet.save(out,format="JPEG",quality=85)
        atomic(sheet_path,out.getvalue())
    manifest={"session_id":session,"source_kind":"BAIXA/post","count":len(rows),
              "items":rows,"warnings":errors,"contact_sheet":sheet_path.relative_to(root).as_posix() if thumbs else None,
              "note":"Local preview only. Folder name and visual review are not consent. Use only this manifest for current batch."}
    dest=work/"state"/"sessions"/(session+".json")
    atomic(dest,json.dumps(manifest,ensure_ascii=False,indent=2).encode("utf-8"))
    return {"session_id":session,"count":len(rows),"warnings":len(errors),"manifest":dest.relative_to(root).as_posix(),"contact_sheet":manifest["contact_sheet"]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",required=True)
    args=p.parse_args()
    try:
        report=prepare(args.folder)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 0 if report["count"] and not report["warnings"] else 2
    except (ValueError,OSError,TypeError) as exc:
        print("BLOCKED:",type(exc).__name__,"check folder/dependencies",file=sys.stderr)
        return 1
if __name__=="__main__": raise SystemExit(main())
