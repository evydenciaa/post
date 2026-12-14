"""Local multi-layer visual fingerprinting and geometric verification (no API required)."""
import hashlib
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

PHOTO = {".jpg", ".jpeg", ".png", ".webp"}
MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 50_000_000
COS = [[math.cos(math.pi * (2 * x + 1) * u / 64) for x in range(32)] for u in range(8)]


def _dct_phash(gray):
    grid = np.asarray(gray.resize((32, 32), Image.Resampling.LANCZOS), dtype=np.float32).ravel().tolist()
    tmp = [[sum(grid[y * 32 + x] * COS[u][x] for x in range(32)) for u in range(8)] for y in range(32)]
    coeff = [sum(tmp[y][u] * COS[v][y] for y in range(32)) for v in range(8) for u in range(8)]
    med = sorted(coeff[1:])[31]
    return sum((c > med) << i for i, c in enumerate(coeff))


def _dhash(gray):
    small = np.asarray(gray.resize((9, 8), Image.Resampling.LANCZOS), dtype=np.uint8).ravel().tolist()
    return sum((small[y * 9 + x] > small[y * 9 + x + 1]) << (y * 8 + x) for y in range(8) for x in range(8))


def fingerprint(raw, preview_max=960):
    """Compute byte, pixel, pHash and dHash fingerprints plus a preview JPEG."""
    if len(raw) > MAX_BYTES:
        raise ValueError("image too large")
    with Image.open(io.BytesIO(raw)) as source:
        if source.width * source.height > MAX_PIXELS:
            raise ValueError("too many pixels")
        im = ImageOps.exif_transpose(source).convert("RGB")
        pixel_hash = hashlib.sha256(f"{im.width}x{im.height}:".encode() + im.tobytes()).hexdigest()
        gray = im.convert("L")
        dh = _dhash(gray)
        ph = _dct_phash(gray)
        thumb = im.copy()
        thumb.thumbnail((preview_max, preview_max), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, format="JPEG", quality=90)
        fp = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "pixel_sha256": pixel_hash,
            "phash": f"{ph:016x}",
            "dhash": f"{dh:016x}",
            "width": im.width,
            "height": im.height,
            "ratio": im.width / im.height,
        }
        return fp, buf.getvalue()


def ensure_preview_thumb(source_bytes, dest_path, size=(320, 225)):
    """Create a cached JPEG thumbnail only when the file does not yet exist."""
    dest = Path(dest_path)
    if dest.is_file():
        return dest
    with Image.open(io.BytesIO(source_bytes)) as src:
        im = ImageOps.exif_transpose(src).convert("RGB")
        im.thumbnail(size, Image.Resampling.LANCZOS)
        dest.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        dest.write_bytes(buf.getvalue())
    return dest


def cached_fingerprint(db, raw):
    """Reuse stored fingerprints when SHA256 is unchanged; compute only on new bytes."""
    sha = hashlib.sha256(raw).hexdigest()
    row = db.execute("SELECT fp FROM local_fingerprint_cache WHERE sha256=?", (sha,)).fetchone()
    if row:
        fp = json.loads(row[0])
        if fp.get("sha256") == sha:
            return fp, None
    fp, preview = fingerprint(raw)
    with db:
        db.execute(
            "INSERT OR REPLACE INTO local_fingerprint_cache VALUES(?,?,?)",
            (sha, json.dumps(fp), datetime.now(timezone.utc).isoformat()),
        )
    return fp, preview


def perceptual_metrics(a, b):
    """Return Hamming distances and log-aspect ratio difference between fingerprints."""
    ph = (int(a["phash"], 16) ^ int(b["phash"], 16)).bit_count()
    dh = (int(a["dhash"], 16) ^ int(b["dhash"], 16)).bit_count()
    ratio = abs(math.log(max(a["ratio"], 1e-6) / max(b["ratio"], 1e-6)))
    return {"phash_dist": ph, "dhash_dist": dh, "ratio_diff": round(ratio, 4)}


def _load_gray(source, max_dim=960):
    raw = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    with Image.open(io.BytesIO(raw)) as src:
        im = ImageOps.exif_transpose(src).convert("L")
    arr = np.array(im)
    h, w = arr.shape[:2]
    scale = min(1.0, max_dim / float(max(h, w)))
    if scale < 1.0:
        arr = cv2.resize(arr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    return arr


def _create_detector():
    if hasattr(cv2, "SIFT_create"):
        try:
            return "SIFT", cv2.SIFT_create(nfeatures=1500), cv2.NORM_L2, 0.75
        except cv2.error:
            pass
    return "ORB", cv2.ORB_create(nfeatures=2000), cv2.NORM_HAMMING, 0.78


def _valid_homography(homography, src_pts, dst_pts, shape_q, shape_t):
    if homography is None or homography.shape != (3, 3):
        return False
    det = float(np.linalg.det(homography[:2, :2]))
    if not math.isfinite(det) or not (0.04 <= det <= 25.0):
        return False
    _, singular, _ = np.linalg.svd(homography[:2, :2])
    if singular[-1] <= 1e-6 or singular[0] / singular[-1] > 4.0:
        return False
    if len(src_pts) < 4 or len(dst_pts) < 4:
        return False
    qh, qw = shape_q[:2]
    th, tw = shape_t[:2]
    src_x = float(src_pts[:, 0].max() - src_pts[:, 0].min()) / max(qw, 1)
    src_y = float(src_pts[:, 1].max() - src_pts[:, 1].min()) / max(qh, 1)
    dst_x = float(dst_pts[:, 0].max() - dst_pts[:, 0].min()) / max(tw, 1)
    dst_y = float(dst_pts[:, 1].max() - dst_pts[:, 1].min()) / max(th, 1)
    return src_x >= 0.15 and src_y >= 0.15 and dst_x >= 0.15 and dst_y >= 0.15


def _overlap_ncc(gray_q, gray_t, homography):
    th, tw = gray_t.shape[:2]
    warped = cv2.warpPerspective(gray_q, homography, (tw, th))
    mask = cv2.warpPerspective(np.full_like(gray_q, 255), homography, (tw, th)) > 128
    area = int(mask.sum())
    if area < 400:
        return None
    q_blur = cv2.GaussianBlur(warped, (3, 3), 0)[mask].astype(np.float32)
    t_blur = cv2.GaussianBlur(gray_t, (3, 3), 0)[mask].astype(np.float32)
    q_std = float(q_blur.std())
    t_std = float(t_blur.std())
    if q_std < 2.0 or t_std < 2.0:
        return None
    ncc = float(np.mean(((q_blur - q_blur.mean()) / q_std) * ((t_blur - t_blur.mean()) / t_std)))
    return round(ncc, 4)


def extract_features(source, max_dim=960):
    """Load grayscale image and compute local keypoints/descriptors once for reuse."""
    if isinstance(source, dict) and "gray" in source:
        return source
    gray = _load_gray(source, max_dim=max_dim)
    name, detector, norm, ratio_thresh = _create_detector()
    kp, des = detector.detectAndCompute(gray, None)
    pts = np.float32([p.pt for p in kp]) if kp else np.empty((0, 2), dtype=np.float32)
    return {
        "gray": gray,
        "detector": name,
        "norm": norm,
        "ratio_thresh": ratio_thresh,
        "pts": pts,
        "des": des,
    }


def geometric_match(img_a, img_b, max_dim=960):
    """Compare two images (or cached feature dicts) with SIFT/ORB + Lowe ratio + RANSAC."""
    fa = extract_features(img_a, max_dim=max_dim)
    fb = extract_features(img_b, max_dim=max_dim)
    name = fa["detector"]
    base = {"matched": False, "detector": name, "good_matches": 0, "inliers": 0, "inlier_ratio": 0.0, "warp_ncc": None}
    if fa["detector"] != fb["detector"]:
        return base
    if fa["des"] is None or fb["des"] is None or len(fa["pts"]) < 12 or len(fb["pts"]) < 12:
        return base
    matcher = cv2.BFMatcher(fa["norm"])
    pairs = matcher.knnMatch(fa["des"], fb["des"], k=2)
    good = [m for pair in pairs if len(pair) == 2 for m, n in [pair] if m.distance < fa["ratio_thresh"] * n.distance]
    base["good_matches"] = len(good)
    if len(good) < 12:
        return base
    src_pts = np.float32([fa["pts"][m.queryIdx] for m in good]).reshape(-1, 1, 2)
    dst_pts = np.float32([fb["pts"][m.trainIdx] for m in good]).reshape(-1, 1, 2)
    homography, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, 5.0)
    if mask is None:
        return base
    inlier_flags = mask.ravel().astype(bool)
    inliers = int(inlier_flags.sum())
    inlier_ratio = inliers / len(good)
    base["inliers"] = inliers
    base["inlier_ratio"] = round(inlier_ratio, 4)
    if inliers < 10 or inlier_ratio < 0.22:
        return base
    inlier_src = np.float32([fa["pts"][m.queryIdx] for m, ok in zip(good, inlier_flags) if ok])
    inlier_dst = np.float32([fb["pts"][m.trainIdx] for m, ok in zip(good, inlier_flags) if ok])
    if not _valid_homography(homography, inlier_src, inlier_dst, fa["gray"].shape, fb["gray"].shape):
        return base
    warp_ncc = _overlap_ncc(fa["gray"], fb["gray"], homography)
    base["warp_ncc"] = warp_ncc
    if warp_ncc is not None and warp_ncc >= 0.40:
        base["matched"] = True
    return base


def compare_detail(a, b, img_a=None, img_b=None):
    """Classify two images conservatively as EXACT, POSSIBLE or None with evidence metrics."""
    if a["sha256"] == b["sha256"] or a["pixel_sha256"] == b["pixel_sha256"]:
        return {"match": "EXACT", "method": "EXACT_HASH", "metrics": {}}
    metrics = perceptual_metrics(a, b)
    perceptual_ok = metrics["phash_dist"] <= 10 and metrics["dhash_dist"] <= 12 and metrics["ratio_diff"] <= 0.22
    geom = geometric_match(img_a, img_b) if img_a is not None and img_b is not None else None
    if geom:
        metrics["geometric"] = geom
    if geom and geom["matched"]:
        method = f"GEOMETRIC_{geom['detector']}"
        if perceptual_ok:
            method = f"PERCEPTUAL+{geom['detector']}"
        return {"match": "POSSIBLE", "method": method, "metrics": metrics}
    if perceptual_ok:
        return {"match": "POSSIBLE", "method": "PERCEPTUAL", "metrics": metrics}
    return {"match": None, "method": None, "metrics": metrics}


def compare(a, b, img_a=None, img_b=None):
    """Backwards-compatible comparison wrapper returning 'EXACT', 'POSSIBLE', or None."""
    return compare_detail(a, b, img_a=img_a, img_b=img_b)["match"]
