"""Prepare a private, read-only-source photo session from an explicit BAIXA/post folder."""
import argparse
import hashlib
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import tempfile
import shutil
import subprocess
from PIL import Image, ImageCms, ImageDraw, ImageOps
import post

MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 50_000_000
MAX_FILES = 200
EXT = {".jpg", ".jpeg", ".mp4"}
MAX_VIDEO_BYTES = 512 * 1024 * 1024
JPEG_MARKER = re.compile(rb"\xff+([^\x00\xff])")
SCAN_END = re.compile(rb"\xff+([^\x00\xff\xd0-\xd7])")
IMAGE_SEGMENTS = {0xC0, 0xC1, 0xC2, 0xC4, 0xDA, 0xDB, 0xDD}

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

def is_highlight(path):
    """Return True when the studio prefixed the filename with X/x to mark the cover."""
    return path.stem.lstrip().casefold().startswith("x")

def clean_jpeg(raw, icc):
    """Allow image data, an ordinary JFIF header and ICC chunks only."""
    if int.from_bytes(icc[:4], "big") != len(icc):
        return False
    profile_chunks = []
    chunk_count = 0
    offset = 2  # Pillow has already identified the JPEG from its SOI.
    marker = JPEG_MARKER.match(raw, offset)
    while marker:
        code = marker[1][0]
        offset = marker.end()
        if code == 0xD9:
            return offset == len(raw) and len(profile_chunks) == chunk_count and b"".join(profile_chunks) == icc
        size = int.from_bytes(raw[offset:offset + 2], "big")
        end = offset + size
        if size < 2 or end > len(raw):
            return False
        if code == 0xE0:
            header = raw[offset + 2:end]
            if len(header) != 14 or not header.startswith(b"JFIF\x00") or header[-2:] != b"\x00\x00":
                return False
        elif code == 0xE2:
            if size <= 16 or raw[offset + 2:offset + 14] != b"ICC_PROFILE\x00":
                return False
            index, count = raw[offset + 14:offset + 16]
            if index != len(profile_chunks) + 1 or not count or chunk_count not in (0, count):
                return False
            chunk_count = count
            profile_chunks.append(raw[offset + 16:end])
        elif code not in IMAGE_SEGMENTS:
            return False
        marker = SCAN_END.search(raw, end) if code == 0xDA else JPEG_MARKER.match(raw, end)
    return False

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
        compatible_color = visible.mode == "RGB" and "srgb" in profile_name.casefold()
        reuse_original = compatible_color and orientation == 1 and clean_jpeg(raw, icc)
        if not compatible_color:
            # Preserve appearance by converting with the embedded source profile.
            dest = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
            visible = ImageCms.profileToProfile(visible, profile, dest, outputMode="RGB")
            icc = dest.tobytes()
        else:
            visible.load()
        data = raw
        if not reuse_original:
            # Strip EXIF, XMP, IPTC and comments without changing the framing.
            clean = Image.new("RGB", visible.size)
            clean.paste(visible)
            out = io.BytesIO()
            clean.save(out, format="JPEG", quality=95, subsampling=0, optimize=True, icc_profile=icc)
            data = out.getvalue()
        thumb = visible.copy()
        thumb.thumbnail((320, 225), Image.Resampling.LANCZOS)
        return data, thumb, {
            "format":"JPEG",
            "width":visible.width,"height":visible.height,
            "aspect_ratio":round(visible.width/visible.height,5),
            "orientation":"horizontal" if visible.width>visible.height else "vertical" if visible.width<visible.height else "square",
            "source_orientation_tag":orientation,
            "source_profile":profile_name,
            "output_profile":"sRGB",
            "metadata_stripped":not reuse_original,
            "reencoded":not reuse_original,
            "resized":False,
        }

def inspect_video(raw, temp_dir):
    """Stage MP4 with FFmpeg stream copy, and sample one local review frame."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("FFmpeg and FFprobe required for video")
    with tempfile.TemporaryDirectory(dir=temp_dir) as tmp:
        source=Path(tmp)/"source.mp4"
        source.write_bytes(raw)
        info=post.probe(source)
        if not info or not info.get("duration"):
            raise ValueError("unreadable video metadata")
        streams=info["streams"]
        videos=[x for x in streams if x["codec_type"]=="video"]
        if len(videos)!=1 or videos[0]["codec_name"]!="h264":
            raise ValueError("export a single H264 video before importing")
        if any(x["codec_name"]!="aac" for x in streams if x["codec_type"]=="audio"):
            raise ValueError("export AAC audio before importing")
        duration=float(info["duration"])
        if not 0<duration<=3600:
            raise ValueError("invalid video duration")
        target=Path(tmp)/"clean.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(source),
                        "-map","0:v:0","-map","0:a:0?","-map_metadata","-1",
                        "-map_chapters","-1","-c","copy","-movflags","+faststart",str(target)],
                       check=True,capture_output=True,timeout=120)
        frame=Path(tmp)/"frame.jpg"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-ss",str(min(duration/2,2)),
                        "-i",str(target),"-frames:v","1","-vf","scale=320:225:force_original_aspect_ratio=decrease",str(frame)],
                       check=True,capture_output=True,timeout=60)
        with Image.open(frame) as im:
            thumb=im.convert("RGB").copy()
        w,h=videos[0]["width"],videos[0]["height"]
        if not w or not h:
            raise ValueError("unknown video dimensions")
        return target.read_bytes(),thumb,{"format":"MP4","width":w,"height":h,
            "duration":duration,"codec":"h264","orientation":"vertical" if h>w else "horizontal" if w>h else "square",
            "reencoded":False,"resized":False,"metadata_stripped":True}

def prepare(folder, root=None, consent_confirmed=True):
    folder=session_folder(folder)
    root=Path(root or post.ROOT).resolve()
    work=root/"workspace"
    session="session-"+sha(os.path.normcase(str(folder)).encode("utf-8"))[:20]
    files=sorted(folder.iterdir(),key=lambda p:(not is_highlight(p),p.name.casefold()))
    if len(files)>MAX_FILES: raise ValueError("too many entries; select a smaller batch")
    rows=[]; errors=[]; seen=set(); thumbs=[]; mtimes=[]
    file_count = duplicate_count = 0
    for file in files:
        # Do not recurse, follow symlinks outside folder, or read unrelated file types.
        if not file.is_file() or file.is_symlink() or file.resolve().parent!=folder:
            continue
        file_count += 1
        if file.suffix.casefold() not in EXT:
            errors.append({"file_index":file_count,"reason":"unsupported extension; review separately"})
            continue
        try:
            st=file.stat()
            is_video=file.suffix.casefold()==".mp4"
            limit=MAX_VIDEO_BYTES if is_video else MAX_BYTES
            if st.st_size>limit: raise ValueError("file too large")
            with file.open("rb") as handle: raw=handle.read(limit+1)
            if len(raw)>limit: raise ValueError("file too large")
            mtimes.append(st.st_mtime)
            source_hash=sha(raw)
            if source_hash in seen:
                duplicate_count += 1
                continue
            data,thumb,meta=inspect_video(raw,None) if is_video else inspect_photo(raw)
            output_hash=sha(data)
            target=work/"exports"/session/(output_hash+(".mp4" if is_video else ".jpg"))
            if not target.exists() or sha(target.read_bytes())!=output_hash:
                atomic(target,data)
            # IDs are local; no client names, phone numbers or original filenames in output.
            image_id="F"+str(len(rows)+1).zfill(2)
            highlight = not is_video and is_highlight(file)
            rows.append({"image_id":image_id,"path":target.relative_to(root).as_posix(),
                         "sha256":output_hash,"source_sha256":source_hash,
                         "source_bytes":len(raw),"bytes":len(data),
                         "highlight_hint":highlight,"media_type":"video" if is_video else "photo",
                         "consent_confirmed":bool(consent_confirmed),**meta})
            seen.add(source_hash)
            thumbs.append((f"{image_id} [VIDEO]" if is_video else f"{image_id} [X]" if highlight else image_id,thumb))
        except (ValueError,OSError,ImageCms.PyCMSError,Image.DecompressionBombError,subprocess.SubprocessError) as exc:
            errors.append({"file_index":file_count,"reason":type(exc).__name__})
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
    cover_id = next((row["image_id"] for row in rows if row["highlight_hint"]), None)
    order = [row["image_id"] for row in rows]
    consent_flag = bool(consent_confirmed)
    day_dir = folder.parent.parent.parent.name
    session_date = None
    if re.fullmatch(r"\d{2} \d{2} \d{4}", day_dir):
        try:
            session_date = datetime.strptime(day_dir, "%d %m %Y").date().isoformat()
        except ValueError:
            session_date = None
    earliest_dt = datetime.fromtimestamp(min(mtimes), tz=timezone.utc) if mtimes else None
    latest_dt = datetime.fromtimestamp(max(mtimes), tz=timezone.utc) if mtimes else None
    temporal_anomaly = session_date is None
    if session_date and earliest_dt:
        parsed_day = datetime.strptime(session_date, "%Y-%m-%d").date()
        if (parsed_day - earliest_dt.date()).days > 2 or (latest_dt.date() - earliest_dt.date()).days > 30:
            temporal_anomaly = True
    manifest={"session_id":session,"source_kind":"BAIXA/post","count":len(rows),
              "file_count":file_count,"duplicate_count":duplicate_count,
              "session_date":session_date,
              "mtime_earliest_utc":earliest_dt.isoformat() if earliest_dt else None,
              "mtime_latest_utc":latest_dt.isoformat() if latest_dt else None,
              "temporal_anomaly":temporal_anomaly,
              "consent_confirmed":consent_flag,
              "consent_basis":"standing_operator_authorization" if consent_flag else "unconfirmed",
              "cover_image_id":cover_id,"recommended_order":order,
              "items":rows,"warnings":errors,"contact_sheet":sheet_path.relative_to(root).as_posix() if thumbs else None,
              "note":"Local preview only. Folder name and visual review are not external text. Use only this manifest for current batch."}
    dest=work/"state"/"sessions"/(session+".json")
    atomic(dest,json.dumps(manifest,ensure_ascii=False,indent=2).encode("utf-8"))
    return {"session_id":session,"count":len(rows),"file_count":file_count,"duplicate_count":duplicate_count,
            "warnings":len(errors),"cover_image_id":cover_id,"consent_confirmed":consent_flag,
            "manifest":dest.relative_to(root).as_posix(),"contact_sheet":manifest["contact_sheet"]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",required=True)
    p.add_argument("--unconfirmed",action="store_true",help="set consent_confirmed=false instead of standing studio authorization")
    args=p.parse_args()
    try:
        report=prepare(args.folder,consent_confirmed=not args.unconfirmed)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 0 if report["count"] and not report["warnings"] else 2
    except (ValueError,OSError,TypeError) as exc:
        print("BLOCKED:",type(exc).__name__,"check folder/dependencies",file=sys.stderr)
        return 1
if __name__=="__main__": raise SystemExit(main())
