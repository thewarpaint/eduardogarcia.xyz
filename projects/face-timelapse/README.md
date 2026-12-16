# face-timelapse

Point it at a folder of photos of one person and get a video where every face is
aligned on the eyes, so the only thing that changes from frame to frame is the face
itself. Photos are ordered by date and joined with short, eased crossfades.

## Setup

```sh
cd projects/face-timelapse
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

On the first run the script downloads the OpenCV YuNet face model (~230 KB) to
`models/`. If the download is blocked, get the file from
[opencv_zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
and pass it with `--model`.

## Usage

```sh
python face_timelapse.py ~/Pictures/me -o me.mp4
```

Useful options:

| Option | Default | What it does |
|---|---|---|
| `--size 1080x1920` | `1080x1080` | Output resolution (vertical, square…) |
| `--hold 0.35` | `0.35` | Seconds each photo stays still |
| `--fade 0.25` | `0.25` | Seconds of crossfade between photos (`0` for hard cuts) |
| `--fps 30` | `30` | Frame rate |
| `--sort date\|name\|mtime` | `date` | `date` tries EXIF, then a date in the filename (`IMG_20140603…`), then file mtime |
| `--eye-dist 0.22` | `0.22` | Eye spacing as a fraction of width; bigger means a tighter crop |
| `--eye-y 0.42` | `0.42` | Eye height as a fraction of height |
| `--bg blur\|black` | `blur` | Fill for areas outside the original photo |
| `--label` | off | Burn the date into the bottom-left corner |
| `--debug-dir DIR` | — | Save each aligned frame plus a landmark overlay, to find bad detections |
| `--min-score`, `--min-eye-px`, `--max-roll` | `0.8`, `20`, `45` | Filters for weak, tiny or very tilted faces |

The script prints which photos it skipped and why, so you can fix or remove them.

## Notes

- With several faces in a photo, the MVP picks the biggest one. Identity matching
  is the first item in [PLAN.md](PLAN.md).
- Output is H.264 / yuv420p through imageio-ffmpeg, so it plays in browsers and on
  phones. If imageio is missing it falls back to OpenCV's `mp4v`.

See [PLAN.md](PLAN.md) for the design, the alternatives considered and the roadmap.
