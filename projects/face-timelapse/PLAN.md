# face-timelapse: implementation plan

The goal is a script that takes a folder of photos of one person and produces a
video with every face in the same place, showing how facial features change over
time. A bonus is smooth but quick transitions between photos.

This file records the design, the alternatives considered at each step and the
roadmap after the MVP.

---

## 1. Core idea: align on landmarks, not on the face box

Centering the detector's bounding box is jittery: box size and position vary
between photos and between detectors. Every good face timelapse instead
**aligns on facial landmarks**:

1. Find the eye centers (or more landmarks).
2. Compute a **similarity transform** (rotation, uniform scale, translation)
   that maps the eyes to fixed target points in the output frame.
3. Warp the photo with `cv2.warpAffine`.

The eyes then sit on exactly the same pixels in every frame, level and the same
distance apart.

**MVP:** eyes-only closed-form similarity (`similarity_matrix()`), with targets set by
`--eye-y` and `--eye-dist`.

### Alignment alternatives

| Approach | Notes |
|---|---|
| **Eyes only, 2 points** (MVP) | Exact, simple, no fitting. Ignores the nose and mouth, so a head tilted up or down shifts the mouth between frames. |
| **5-point least squares** (`cv2.estimateAffinePartial2D` against a template) | ArcFace-style. Uses the eyes, nose and mouth corners, and averages out landmark noise. The eyes are no longer pinned exactly. |
| **Many-point Procrustes** (68 or 468 landmarks) | The most stable "whole face" fit. Needs a dense landmark model. |
| **Weighted fit** | Eyes weighted heavily, the rest lightly. A good compromise once dense landmarks exist. |
| **Temporal smoothing** | Not needed for still photos, but useful when pulling frames from videos. |

---

## 2. Face detection and landmarks

| Option | Landmarks | Identity | Install | Verdict |
|---|---|---|---|---|
| **OpenCV YuNet** (`cv2.FaceDetectorYN`) | 5 | No (pair with SFace) | `opencv-python` plus a 230 KB ONNX file | **MVP choice**: one dependency, fast, good on frontal faces |
| OpenCV SFace (`cv2.FaceRecognizerSF`) | — | Yes, 128-d | 37 MB ONNX file | Natural partner for YuNet for identity matching |
| MediaPipe Face Landmarker | 468 + blendshapes | No | `mediapipe` plus a `.task` model | Best for morphing (dense mesh). Wheels sometimes lag behind new Python versions. |
| `face_recognition` (dlib) | 68 | Yes, 128-d | dlib needs cmake/compiling | Classic and simple API, but painful to install |
| InsightFace (RetinaFace + ArcFace) | 5 (+106 with 2d106det) | Yes, state of the art | `insightface` + `onnxruntime`, ~300 MB of models | Most accurate; heavier |
| Haar cascades | eyes only | No | built into OpenCV | Too unreliable; not recommended |

**Why YuNet for the MVP:** `pip install opencv-python` is the only native
dependency, and five landmarks are enough for eye alignment.

---

## 3. Ordering

**MVP:** `--sort date` tries, in order:

1. EXIF `DateTimeOriginal`, then `DateTime`
2. A `YYYYMMDD` / `YYYY-MM-DD` / `YYYY_MM_DD` date in the filename
   (matches `IMG_20140603_…`, `2014-06-03.jpg`, WhatsApp names…)
3. File modification time

Plus `--sort name` and `--sort mtime`.

**Later:**
- A `dates.csv` override (`filename,date`) for scanned prints without EXIF.
- Accept year-only (`1998.jpg`) and year-month dates.
- Group photos by day, month or year and keep the best one of each (see §6).

---

## 4. Robustness for real-world photos

| Problem | MVP | Later |
|---|---|---|
| Sideways phone photos | `ImageOps.exif_transpose` | — |
| Several faces (group shots) | Biggest face × confidence | **Identity matching**: embed every face (SFace, dlib or ArcFace), compare to a `--reference` photo or the median embedding of single-face photos, pick the nearest, and skip if the distance is above a threshold. |
| No face | Skip and report | Retry with a lower threshold or with the image rotated by ±90° |
| Tiny faces | `--min-eye-px` | Upscale the face crop before detecting; optional super-resolution |
| Strong tilt (roll) | `--max-roll` | — (alignment already corrects moderate roll) |
| Profile or turned head (yaw) | Not handled | Estimate yaw from the nose offset relative to the eyes, or from `solvePnP` on dense landmarks; skip or flag above a threshold |
| Wrong detections | `--debug-dir` overlays | A small HTML/contact-sheet review step with accept/reject per photo, saved to a file |
| Slow reruns | Detection runs every time | **Cache** landmarks and embeddings in `.face_timelapse.json`, keyed by path, size and mtime |

---

## 5. Transitions ("smooth but quick")

| Style | Look | Cost | Status |
|---|---|---|---|
| Hard cut (`--fade 0`) | Flickery, "stop-motion" | none | MVP |
| Linear crossfade | Ghosting at the midpoint | trivial | — |
| **Smoothstep crossfade** | Eases in and out; aligned faces make it look good | trivial | **MVP default** |
| **Landmark morph** | Features actually move between faces | Delaunay triangulation + per-triangle affine warp | Top roadmap item |
| Optical-flow interpolation (Farnebäck, DIS) | Smooth, artifacts around hair and edges | moderate | Alternative to morphing |
| Learned frame interpolation (RIFE, FILM) | The smoothest | needs GPU/PyTorch | Optional extra |

### Landmark morph details (planned `--transition morph`)
1. Use dense landmarks (MediaPipe 468 points, or dlib 68) on the *aligned* frames.
2. Add the 4 corners and 4 edge midpoints so the background warps too.
3. Delaunay-triangulate the *average* point set once per pair (`cv2.Subdiv2D` or `scipy.spatial.Delaunay`).
4. For each in-between `t`: points = lerp(A, B, t); warp each triangle of A and of B
   to those points (`cv2.getAffineTransform` + masked `warpAffine`), then blend with
   `smoothstep(t)`.
5. To keep it quick, morph at half resolution and upscale, or vectorize with
   `cv2.remap` over a full displacement field built from the triangles.

### Pacing
- MVP: fixed `--hold` and `--fade`, in seconds.
- Later:
  - `--duration 20`: fit the whole video into N seconds, deriving hold and fade from the photo count.
  - Pace by real time: longer holds where more time passed between photos.
  - Speed ramp: slow at the start and end, fast in the middle.
  - Optionally drop the holds entirely ("continuous morph") for big daily-selfie sets.

---

## 6. Visual polish

| Feature | MVP | Plan |
|---|---|---|
| Fill outside the photo | `--bg blur` (blurred, dimmed reflected copy with feathered seam) or `black` | `--bg color:#222`; or auto-crop to the area covered by every frame |
| Exposure/color consistency | — | `--normalize`: CLAHE on L (LAB), or histogram matching to a reference frame; `--gray` |
| Date label | `--label` (OpenCV Hershey font) | Pillow + TTF font, format string (`--label-format "%Y"`), age overlay with `--birthdate` |
| Best photo per period | — | `--one-per month`: keep the sharpest (Laplacian variance) and most frontal photo in each bucket |
| Output formats | MP4 (H.264, yuv420p) | GIF/WebP export, `--reverse`, `--boomerang`, music track |
| Face mask / vignette | — | Optional oval vignette so the background matters less |

---

## 7. Performance and memory

- MVP streams frames: only the previous and current aligned frames are kept in
  memory, so hundreds of photos are fine.
- Detection runs on a copy downscaled to 1280 px on the longest side; landmarks are
  scaled back so warping uses full resolution.
- Later: a detection pass over a process pool (`concurrent.futures`) before
  rendering, plus the landmark cache from §4.

---

## 8. Project structure (when it outgrows one file)

```
face_timelapse/
  cli.py          # argparse, orchestration
  io.py           # loading, EXIF, sorting, cache
  detect.py       # detector backends behind one interface
  align.py        # transforms, background fill
  transitions.py  # cut, fade, morph, flow
  render.py       # video writers, labels
```

Detector backends share one interface,
`detect(img) -> list[Face(box, landmarks: Nx2, score, embedding | None)]`, selected
with `--backend yunet|mediapipe|insightface`.

---

## 9. Testing

- Synthetic set: one face photo rotated, scaled and shifted onto canvases of different
  sizes. After alignment, the detected eye positions should land within ~2 px of the
  targets. (The MVP was checked this way.)
- A photo with no face and a face cut off at the edge should both be skipped and reported.
- `ffprobe` on the output: codec h264, pix_fmt yuv420p, expected frame count
  `n·hold + (n−1)·fade + hold`.

---

## Roadmap (in order)

1. ✅ MVP: YuNet, eye alignment, date sorting, blurred fill, smoothstep crossfade, H.264
2. Landmark cache JSON, plus `--duration`
3. Identity matching with SFace and `--reference`
4. Yaw estimation and filtering; review contact sheet
5. Color normalization (`--normalize`, `--gray`)
6. MediaPipe backend plus `--transition morph`
7. `--one-per` period selection with sharpness and frontality scoring
8. GIF/WebP export, nicer labels, age overlay
