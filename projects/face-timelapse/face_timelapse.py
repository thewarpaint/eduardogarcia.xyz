#!/usr/bin/env python3
"""
face_timelapse.py: turn a folder of photos of one person into a video where
every face is aligned on the eyes, so you can watch facial features change.

MVP pipeline:
    load -> sort (EXIF date / filename date / mtime) -> detect face + landmarks
    (OpenCV YuNet) -> similarity transform on the eyes -> blurred background fill
    -> smoothstep crossfade -> MP4 (H.264 via imageio-ffmpeg, OpenCV fallback)

Usage:
    python face_timelapse.py ./photos -o timelapse.mp4
    python face_timelapse.py ./photos --size 1080x1920 --hold 0.3 --fade 0.2 --label

See PLAN.md for the roadmap and alternative approaches.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

YUNET_URL = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/"
    "models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
DEFAULT_MODEL = Path(__file__).resolve().parent / "models" / "face_detection_yunet_2023mar.onnx"

# Longest side used for detection; big photos are downscaled for speed and the
# landmarks are scaled back to full resolution afterwards.
DETECT_MAX_SIDE = 1280

EXIF_IFD = 0x8769
EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATETIME = 306

FILENAME_DATE_RE = re.compile(r"(19|20)(\d{2})[-_.]?(\d{2})[-_.]?(\d{2})")


# --------------------------------------------------------------------------- #
# Loading and sorting
# --------------------------------------------------------------------------- #

@dataclass
class Photo:
    path: Path
    taken: datetime
    date_source: str  # "exif" | "filename" | "mtime"


def exif_date(img: Image.Image) -> datetime | None:
    try:
        exif = img.getexif()
    except Exception:
        return None
    raw = exif.get_ifd(EXIF_IFD).get(EXIF_DATETIME_ORIGINAL) or exif.get(EXIF_DATETIME)
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def filename_date(name: str) -> datetime | None:
    m = FILENAME_DATE_RE.search(name)
    if not m:
        return None
    try:
        return datetime(int(m.group(1) + m.group(2)), int(m.group(3)), int(m.group(4)))
    except ValueError:
        return None


def collect_photos(folder: Path, sort: str) -> list[Photo]:
    photos = []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in IMAGE_EXTS or not p.is_file():
            continue
        taken, source = None, ""
        if sort == "date":
            try:
                with Image.open(p) as im:
                    taken = exif_date(im)
                source = "exif" if taken else ""
            except Exception:
                pass
            if taken is None:
                taken = filename_date(p.name)
                source = "filename" if taken else ""
        if taken is None:
            taken, source = datetime.fromtimestamp(p.stat().st_mtime), "mtime"
        photos.append(Photo(p, taken, source))

    if sort == "name":
        photos.sort(key=lambda ph: ph.path.name.lower())
    else:  # "date" or "mtime"
        photos.sort(key=lambda ph: (ph.taken, ph.path.name.lower()))
    return photos


def load_bgr(path: Path) -> np.ndarray:
    """Load an image respecting EXIF orientation, return a BGR uint8 array."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


# --------------------------------------------------------------------------- #
# Face detection
# --------------------------------------------------------------------------- #

def ensure_model(path: Path) -> Path:
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading YuNet face model to {path} ...", file=sys.stderr)
    tmp = path.with_suffix(".part")
    urllib.request.urlretrieve(YUNET_URL, tmp)
    if tmp.stat().st_size < 100_000:  # an error page, not a model
        tmp.unlink()
        sys.exit(f"Model download failed; download it manually from:\n  {YUNET_URL}\n"
                 f"and pass --model /path/to/file.onnx")
    tmp.rename(path)
    return path


class FaceDetector:
    def __init__(self, model: Path, min_score: float):
        try:  # OpenCV 5 warns about DNN targets on every run; it's harmless
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        except AttributeError:
            pass
        self.det = cv2.FaceDetectorYN.create(str(model), "", (320, 320), min_score, 0.3, 5000)

    def detect(self, img: np.ndarray) -> np.ndarray:
        """Return an (N, 15) array: x, y, w, h, 5 landmark pairs, score."""
        h, w = img.shape[:2]
        scale = min(1.0, DETECT_MAX_SIDE / max(h, w))
        small = cv2.resize(img, (round(w * scale), round(h * scale)),
                           interpolation=cv2.INTER_AREA) if scale < 1 else img
        self.det.setInputSize((small.shape[1], small.shape[0]))
        _, faces = self.det.detect(small)
        if faces is None:
            return np.empty((0, 15), np.float32)
        faces = faces.copy()
        faces[:, :14] /= scale
        return faces


def pick_face(faces: np.ndarray) -> np.ndarray | None:
    """MVP heuristic: the biggest face, weighted slightly by confidence."""
    if len(faces) == 0:
        return None
    areas = faces[:, 2] * faces[:, 3]
    return faces[int(np.argmax(areas * faces[:, 14]))]


def eyes_of(face: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (eye on image-left, eye on image-right).

    YuNet orders landmarks as subject's right eye, subject's left eye, nose,
    right mouth corner, left mouth corner. Sort by x to be safe.
    """
    a, b = face[4:6], face[6:8]
    return (a, b) if a[0] <= b[0] else (b, a)


# --------------------------------------------------------------------------- #
# Alignment and compositing
# --------------------------------------------------------------------------- #

def similarity_matrix(src_l, src_r, dst_l, dst_r) -> np.ndarray:
    """2x3 matrix (rotation + uniform scale + translation) mapping src eyes onto dst eyes."""
    sv, dv = np.subtract(src_r, src_l), np.subtract(dst_r, dst_l)
    scale = math.hypot(*dv) / max(math.hypot(*sv), 1e-6)
    angle = math.atan2(dv[1], dv[0]) - math.atan2(sv[1], sv[0])
    c, s = scale * math.cos(angle), scale * math.sin(angle)
    rot = np.array([[c, -s], [s, c]])
    t = np.asarray(dst_l) - rot @ np.asarray(src_l)
    return np.hstack([rot, t[:, None]]).astype(np.float64)


def align(img, face, size, eye_y, eye_dist, bg) -> np.ndarray:
    W, H = size
    left, right = eyes_of(face)
    half = eye_dist * W / 2
    dst_l = (W / 2 - half, eye_y * H)
    dst_r = (W / 2 + half, eye_y * H)
    M = similarity_matrix(left, right, dst_l, dst_r)

    fg = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LANCZOS4,
                        borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    if bg == "black":
        return fg

    # Mask of where real pixels landed, feathered so the seam is soft.
    mask = cv2.warpAffine(np.full(img.shape[:2], 255, np.uint8), M, (W, H),
                          flags=cv2.INTER_LINEAR, borderValue=0)
    if mask.min() == 255:
        return fg
    mask = cv2.erode(mask, np.ones((5, 5), np.uint8))
    mask = cv2.GaussianBlur(mask, (0, 0), max(W, H) / 200).astype(np.float32)[..., None] / 255

    # Background: the same warp with edges reflected, blurred at low res and dimmed.
    back = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REFLECT_101)
    small = cv2.resize(back, (max(W // 16, 1), max(H // 16, 1)), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), 2)
    back = cv2.resize(small, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) * 0.7

    out = fg.astype(np.float32) * mask + back * (1 - mask)
    return np.clip(out, 0, 255).astype(np.uint8)


def draw_label(frame: np.ndarray, text: str) -> np.ndarray:
    H = frame.shape[0]
    scale = H / 900
    thick = max(1, round(H / 400))
    (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)
    org = (round(H * 0.03), H - round(H * 0.03))
    cv2.putText(frame, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thick + 3, cv2.LINE_AA)
    cv2.putText(frame, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), thick, cv2.LINE_AA)
    return frame


# --------------------------------------------------------------------------- #
# Video output
# --------------------------------------------------------------------------- #

class VideoOut:
    """H.264 via imageio-ffmpeg when available (plays everywhere), else OpenCV mp4v."""

    def __init__(self, path: Path, fps: int, size: tuple[int, int]):
        self.cv = None
        try:
            import imageio.v2 as imageio
            self.writer = imageio.get_writer(
                str(path), fps=fps, codec="libx264", quality=8,
                pixelformat="yuv420p", macro_block_size=2,
                ffmpeg_log_level="error")
        except Exception as exc:  # imageio / ffmpeg missing
            print(f"imageio-ffmpeg unavailable ({exc}); falling back to OpenCV mp4v.",
                  file=sys.stderr)
            self.writer = None
            self.cv = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)

    def write(self, bgr: np.ndarray):
        if self.cv is not None:
            self.cv.write(bgr)
        else:
            self.writer.append_data(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))

    def close(self):
        if self.cv is not None:
            self.cv.release()
        else:
            self.writer.close()


def smoothstep(t: float) -> float:
    return t * t * (3 - 2 * t)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def parse_size(s: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d+)[xX](\d+)", s)
    if not m:
        raise argparse.ArgumentTypeError("size must look like 1080x1080")
    w, h = int(m.group(1)), int(m.group(2))
    return w - w % 2, h - h % 2  # H.264 + yuv420p wants even dimensions


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("folder", type=Path, help="folder with photos of one person")
    ap.add_argument("-o", "--output", type=Path, default=Path("timelapse.mp4"))
    ap.add_argument("--size", type=parse_size, default=(1080, 1080), help="output WxH")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--hold", type=float, default=0.35, help="seconds each photo is shown still")
    ap.add_argument("--fade", type=float, default=0.25, help="seconds of crossfade between photos")
    ap.add_argument("--sort", choices=["date", "name", "mtime"], default="date",
                    help="date = EXIF, then a date in the filename, then file mtime")
    ap.add_argument("--eye-y", type=float, default=0.42,
                    help="vertical eye position as a fraction of the height")
    ap.add_argument("--eye-dist", type=float, default=0.22,
                    help="distance between the eyes as a fraction of the width (bigger = closer crop)")
    ap.add_argument("--bg", choices=["blur", "black"], default="blur",
                    help="how to fill areas outside the original photo")
    ap.add_argument("--label", action="store_true", help="burn the photo date into each frame")
    ap.add_argument("--min-score", type=float, default=0.8, help="face detector confidence threshold")
    ap.add_argument("--min-eye-px", type=float, default=20,
                    help="skip faces whose eyes are closer than this many source pixels")
    ap.add_argument("--max-roll", type=float, default=45,
                    help="skip faces tilted more than this many degrees")
    ap.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="YuNet .onnx model path")
    ap.add_argument("--debug-dir", type=Path,
                    help="also save each aligned frame and a landmark overlay here")
    args = ap.parse_args(argv)

    if not args.folder.is_dir():
        ap.error(f"{args.folder} is not a folder")

    photos = collect_photos(args.folder, args.sort)
    if not photos:
        sys.exit(f"No images found in {args.folder}")
    print(f"Found {len(photos)} images, sorted by {args.sort}.")

    detector = FaceDetector(ensure_model(args.model), args.min_score)
    if args.debug_dir:
        args.debug_dir.mkdir(parents=True, exist_ok=True)

    W, H = args.size
    hold_n = max(1, round(args.hold * args.fps))
    fade_n = max(0, round(args.fade * args.fps))

    video = None
    prev = None
    used, skipped = 0, []

    for i, ph in enumerate(photos, 1):
        prefix = f"[{i}/{len(photos)}] {ph.path.name}"
        try:
            img = load_bgr(ph.path)
        except Exception as exc:
            skipped.append((ph.path.name, f"unreadable: {exc}"))
            print(f"{prefix}: skipped (unreadable)")
            continue

        faces = detector.detect(img)
        face = pick_face(faces)
        if face is None:
            skipped.append((ph.path.name, "no face found"))
            print(f"{prefix}: skipped (no face)")
            continue

        left, right = eyes_of(face)
        eye_px = math.hypot(*(right - left))
        roll = math.degrees(math.atan2(right[1] - left[1], right[0] - left[0]))
        if eye_px < args.min_eye_px:
            skipped.append((ph.path.name, f"face too small ({eye_px:.0f}px between eyes)"))
            print(f"{prefix}: skipped (face too small)")
            continue
        if abs(roll) > args.max_roll:
            skipped.append((ph.path.name, f"head tilted {roll:.0f} degrees"))
            print(f"{prefix}: skipped (tilted {roll:.0f} degrees)")
            continue

        frame = align(img, face, (W, H), args.eye_y, args.eye_dist, args.bg)
        if args.label:
            frame = draw_label(frame, ph.taken.strftime("%Y-%m-%d"))

        if args.debug_dir:
            stem = f"{i:04d}_{ph.path.stem}"
            cv2.imwrite(str(args.debug_dir / f"{stem}_aligned.jpg"), frame)
            dbg = img.copy()
            x, y, w, h = face[:4].astype(int)
            r = max(2, round(max(img.shape[:2]) / 300))
            cv2.rectangle(dbg, (x, y), (x + w, y + h), (0, 255, 0), r)
            for k in range(5):
                cv2.circle(dbg, tuple(face[4 + 2 * k:6 + 2 * k].astype(int)), r * 2, (0, 0, 255), -1)
            cv2.imwrite(str(args.debug_dir / f"{stem}_landmarks.jpg"), dbg)

        if video is None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            video = VideoOut(args.output, args.fps, (W, H))

        if prev is not None:
            a, b = prev.astype(np.float32), frame.astype(np.float32)
            for f in range(1, fade_n + 1):
                t = smoothstep(f / (fade_n + 1))
                video.write((a * (1 - t) + b * t).astype(np.uint8))
        for _ in range(hold_n):
            video.write(frame)

        prev = frame
        used += 1
        print(f"{prefix}: ok ({ph.taken:%Y-%m-%d} from {ph.date_source}, {len(faces)} face(s))")

    if video is None:
        sys.exit("No usable faces found; nothing written.")
    for _ in range(hold_n):  # linger a little on the last photo
        video.write(prev)
    video.close()

    seconds = (used * hold_n + max(used - 1, 0) * fade_n + hold_n) / args.fps
    print(f"\nWrote {args.output} ({used} photos, {seconds:.1f}s at {args.fps}fps).")
    if skipped:
        print(f"Skipped {len(skipped)}:")
        for name, why in skipped:
            print(f"  - {name}: {why}")


if __name__ == "__main__":
    main()
