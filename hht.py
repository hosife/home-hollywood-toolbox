#!/usr/bin/env python3
"""
Home Hollywood Toolbox (hht) — a director's toolbox for independent AI cinema.

Chains image-to-video shots in a local ComfyUI (built for Wan 2.2): every shot starts
from the last frame of the previous one, then all shots are joined into one video.
Then you review each take: Keep, Redo or Variant.

Python 3.9+, standard library only. Needs ffmpeg on the PATH (or set "ffmpeg" in the config).

Commands (run `python hht.py <command> -h` for details):
  check                     check the config, ComfyUI, ffmpeg and the workflow
  families                  list the shot families and their default camera
  classify "text"           suggest a shot family for a request
  new-set NAME              create a "set": a sequence file the director fills in
  render SEQUENCE.txt       render a sequence (use --dry-run first)
  review SEQUENCE_FOLDER    Keep / Redo / Variant, shot by shot
  studio                    a small menu for double-click users
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = "0.1.0"

# ---------------------------------------------------------------- config

DEFAULT_CONFIG = {
    "comfy_host": "http://127.0.0.1:8188",
    "workflow": "workflows/my_wan22_i2v_api.json",
    "output_dir": "renders",
    "accepted_dir": "accepted",
    "sets_dir": "sets",
    "ffmpeg": "ffmpeg",
    "fps": 16,
    "seconds_per_shot_estimate": 200,
    "unload_ollama": False,
    "defaults": {"width": 848, "height": 480, "frames": 81, "seed": 301},
    "style": "Cinematic, 35mm film grain, shallow depth of field, photoreal, natural fluid motion.",
    "negative_extra": "",
    "prompt_template": "{action}. {camera}. {setting}. {style}",
    "node_map": {},
}

HEADER_KEYS = {
    # english key: aliases (French keys from the original toolbox still work)
    "start": ["start", "depart", "départ"],
    "seed": ["seed", "graine"],
    "frames": ["frames"],
    "width": ["width"],
    "height": ["height"],
    "negative_extra": ["negative_extra", "negatif_ajout"],
    "setting": ["setting", "decor", "décor"],
    "camera": ["camera", "cadrage"],
    "style": ["style"],
    "family": ["family", "famille"],
}
ALIAS = {a: k for k, al in HEADER_KEYS.items() for a in al}


class HHTError(Exception):
    pass


def resolve_path(p: str | None, base: Path) -> Path | None:
    if not p:
        return None
    q = Path(os.path.expandvars(os.path.expanduser(p)))
    return q if q.is_absolute() else (base / q)


def load_config(path: str | None) -> dict:
    cfg_path = Path(path) if path else Path(os.environ.get("HHT_CONFIG", HERE / "hht.config.json"))
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if cfg_path.exists():
        user = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
        base = cfg_path.resolve().parent
    else:
        base = HERE
    cfg["_path"] = str(cfg_path)
    cfg["_found"] = cfg_path.exists()
    for key in ("workflow", "output_dir", "accepted_dir", "sets_dir"):
        cfg[key] = str(resolve_path(cfg[key], base))
    cfg["comfy_host"] = cfg["comfy_host"].rstrip("/")
    return cfg


def load_families() -> dict:
    return json.loads((HERE / "families.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- sequence files

def parse_sequence(path: Path) -> tuple[dict, list[str]]:
    if not path.exists():
        raise HHTError(f"Sequence file not found: {path}")
    header, actions = {}, []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        t = line.strip()
        if not t:
            continue
        if t.startswith("#"):
            m = re.match(r"^#\s*([\wéÉ]+)\s*:\s*(.*)$", t)
            if m and m.group(1).lower() in ALIAS and m.group(2).strip():
                header[ALIAS[m.group(1).lower()]] = m.group(2).strip()
            continue
        actions.append(t)
    if not actions:
        raise HHTError(f"No action in {path}: write one non-empty line (not starting with #) per shot.")
    if any(re.fullmatch(r"_+", a) for a in actions):
        raise HHTError("The file still has ___ lines: replace each one with an action (one line = one shot).")
    return header, actions


def build_prompt(cfg: dict, header: dict, action: str) -> str:
    parts = {
        "action": action.rstrip(" ."),
        "camera": header.get("camera", "").rstrip(" ."),
        "setting": header.get("setting", "").rstrip(" ."),
        "style": header.get("style", cfg["style"]).rstrip(" ."),
    }
    text = cfg["prompt_template"].format(**parts)
    text = re.sub(r"(\s*\.\s*){2,}", ". ", text)  # drop empty parts
    return text.strip(" .") + "."


# ---------------------------------------------------------------- ComfyUI client

class Comfy:
    def __init__(self, host: str):
        self.host = host

    def get(self, path: str, timeout: int = 30):
        with urllib.request.urlopen(self.host + path, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def post_json(self, path: str, body: dict):
        req = urllib.request.Request(self.host + path, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise HHTError(f"ComfyUI refused the workflow: {e.read().decode('utf-8', 'replace')[:2000]}")

    def upload_image(self, path: Path, name: str, subfolder: str = "hht") -> str:
        boundary = uuid.uuid4().hex
        data = path.read_bytes()
        body = b""
        for k, v in (("subfolder", subfolder), ("overwrite", "true")):
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
                 f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(self.host + "/upload/image", data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            u = json.loads(r.read().decode("utf-8"))
        return f"{u['subfolder']}/{u['name']}" if u.get("subfolder") else u["name"]

    def download(self, f: dict, dest: Path):
        q = urllib.parse.urlencode({"filename": f["filename"], "subfolder": f.get("subfolder", ""),
                                    "type": f.get("type", "output")})
        with urllib.request.urlopen(f"{self.host}/view?{q}", timeout=300) as r, open(dest, "wb") as out:
            shutil.copyfileobj(r, out)

    def busy(self) -> bool:
        q = self.get("/queue", timeout=10)
        return bool(q.get("queue_running")) or bool(q.get("queue_pending"))


# ---------------------------------------------------------------- workflow detection

def _link(v):
    return v if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) else None


def _text_node(wf: dict, node_id: str, which: str, depth: int = 0):
    """Follow a conditioning link back to the node that holds the prompt text."""
    node = wf.get(node_id)
    if not node or depth > 6:
        return None
    inputs = node.get("inputs", {})
    if isinstance(inputs.get("text"), str):
        return node_id
    for key in (which, "conditioning", "conditioning_1", "conditioning_to"):
        ln = _link(inputs.get(key))
        if ln:
            found = _text_node(wf, ln[0], which, depth + 1)
            if found:
                return found
    return None


def detect_nodes(wf: dict, node_map: dict | None = None) -> dict:
    """Find the nodes hht needs to change. node_map in the config overrides any of them."""
    found = {"image": None, "positive": None, "negative": None, "size": None, "seeds": [], "outputs": []}
    for nid, node in wf.items():
        ct = node.get("class_type", "")
        inputs = node.get("inputs", {})
        if ct == "LoadImage" and not found["image"]:
            found["image"] = nid
        if all(k in inputs for k in ("width", "height", "length")) and not found["size"]:
            found["size"] = nid
        for sk in ("seed", "noise_seed"):
            if sk in inputs and not _link(inputs[sk]):
                found["seeds"].append((nid, sk))
        if "filename_prefix" in inputs:
            found["outputs"].append(nid)
        for which in ("positive", "negative"):
            ln = _link(inputs.get(which))
            if ln and not found[which]:
                found[which] = _text_node(wf, ln[0], which)
    for k, v in (node_map or {}).items():
        if k == "seeds":
            found["seeds"] = [tuple(x) for x in v]
        elif k == "outputs":
            found["outputs"] = list(v)
        else:
            found[k] = str(v)
    return found


def check_detection(found: dict) -> list[str]:
    missing = [k for k in ("image", "positive", "size") if not found[k]]
    if not found["seeds"]:
        missing.append("seeds")
    if not found["outputs"]:
        missing.append("outputs")
    return missing


def load_workflow(cfg: dict) -> tuple[dict, dict]:
    wf_path = Path(cfg["workflow"])
    if not wf_path.exists():
        raise HHTError(f"Workflow not found: {wf_path}\n  Export your Wan 2.2 image-to-video workflow from ComfyUI "
                       "with 'Export (API)' and set \"workflow\" in hht.config.json (see README).")
    wf = json.loads(wf_path.read_text(encoding="utf-8-sig"))
    if "nodes" in wf and "links" in wf:
        raise HHTError(f"{wf_path} is a regular ComfyUI save, not an API export. In ComfyUI use "
                       "Workflow > Export (API) and point the config to that file.")
    found = detect_nodes(wf, cfg.get("node_map"))
    missing = check_detection(found)
    if missing:
        raise HHTError(f"Could not find these parts in the workflow: {', '.join(missing)}. "
                       "Set them by hand in \"node_map\" (see README).")
    return wf, found


# ---------------------------------------------------------------- helpers

def ffmpeg_bin(cfg: dict) -> str:
    exe = shutil.which(cfg["ffmpeg"]) or (cfg["ffmpeg"] if Path(cfg["ffmpeg"]).exists() else None)
    if not exe:
        raise HHTError("ffmpeg not found. Install it (Windows: winget install Gyan.FFmpeg) or set \"ffmpeg\" in the config.")
    return exe


def last_frame(cfg: dict, video: Path, png: Path):
    exe = ffmpeg_bin(cfg)
    r = subprocess.run([exe, "-y", "-loglevel", "error", "-sseof", "-1", "-i", str(video),
                        "-update", "1", "-q:v", "1", str(png)], capture_output=True, text=True)
    if r.returncode != 0 or not png.exists():
        raise HHTError(f"Could not extract the last frame of {video}: {r.stderr.strip()}")


def join_clips(cfg: dict, clips: list[Path], out: Path):
    exe = ffmpeg_bin(cfg)
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{c.resolve().as_posix()}'\n" for c in clips), encoding="utf-8")
    r = subprocess.run([exe, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c", "copy", str(out)], capture_output=True, text=True)
    if r.returncode != 0:  # different encodings: re-encode
        r = subprocess.run([exe, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                            "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(out)],
                           capture_output=True, text=True)
    lst.unlink(missing_ok=True)
    if r.returncode != 0:
        raise HHTError(f"Joining failed: {r.stderr.strip()}")


def unload_ollama():
    exe = shutil.which("ollama")
    if not exe:
        return
    r = subprocess.run([exe, "ps"], capture_output=True, text=True)
    for line in r.stdout.splitlines()[1:]:
        name = line.split()[0] if line.split() else ""
        if ":" in name:
            print(f"Unloading Ollama model to free memory: {name}")
            subprocess.run([exe, "stop", name], capture_output=True)


def append_csv(path: Path, row: dict):
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(row.keys()))
        if new:
            w.writeheader()
        w.writerow(row)


def video_files(entry: dict) -> list[dict]:
    files = []
    for out in (entry.get("outputs") or {}).values():
        for kind in ("videos", "gifs", "images"):
            for f in out.get(kind, []) or []:
                if f.get("filename", "").lower().endswith((".mp4", ".webm", ".mov", ".mkv", ".gif", ".webp")):
                    files.append(f)
    files.sort(key=lambda f: not f["filename"].lower().endswith(".mp4"))
    return files


def open_file(p: Path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        print(f"(Could not open {p}: {e})")


def slug(s: str) -> str:
    return re.sub(r"[^\w\-]", "_", s).strip("_") or "sequence"


# ---------------------------------------------------------------- commands

def cmd_check(cfg: dict, args) -> int:
    ok = True
    print(f"hht {VERSION}")
    print(f"Config     : {cfg['_path']}" + ("" if cfg["_found"] else "  (not found: using defaults; copy hht.config.example.json)"))
    try:
        print(f"ffmpeg     : {ffmpeg_bin(cfg)}")
    except HHTError as e:
        print(f"ffmpeg     : MISSING. {e}"); ok = False
    try:
        stats = Comfy(cfg["comfy_host"]).get("/system_stats", timeout=10)
        dev = (stats.get("devices") or [{}])[0]
        vram = dev.get("vram_total")
        print(f"ComfyUI    : OK at {cfg['comfy_host']}" + (f" ({dev.get('name', '')}, {vram / 2**30:.0f} GB VRAM)" if vram else ""))
    except Exception as e:  # noqa: BLE001
        print(f"ComfyUI    : NOT RESPONDING at {cfg['comfy_host']} ({e}). Start ComfyUI first."); ok = False
    try:
        wf, found = load_workflow(cfg)
        print(f"Workflow   : {cfg['workflow']}")
        print(f"  start image node {found['image']}, prompt {found['positive']}, negative {found['negative']}, "
              f"size {found['size']}, seeds {[s[0] for s in found['seeds']]}, outputs {found['outputs']}")
    except HHTError as e:
        print(f"Workflow   : PROBLEM. {e}"); ok = False
    print("Ready." if ok else "Not ready yet: fix the lines above.")
    return 0 if ok else 1


def cmd_families(cfg: dict, args) -> int:
    fam = load_families()
    for fid, f in fam["families"].items():
        print(f"{fid:12} {f['label']}\n{'':12} route: {f['route']}  |  camera: {f['camera']}\n{'':12} {f['note']}\n")
    return 0


def classify(text: str, fam: dict) -> list[tuple[str, int]]:
    t = text.lower()
    scores = []
    for fid, f in fam["families"].items():
        s = sum(1 for kw in f["keywords"] if re.search(r"\b" + re.escape(kw.lower()), t))
        scores.append((fid, s))
    scores.sort(key=lambda x: -x[1])
    return scores


def cmd_classify(cfg: dict, args) -> int:
    fam = load_families()
    scores = classify(args.text, fam)
    best, s = scores[0]
    if s == 0:
        print("No clear family: defaulting to 'landscape' (local, cheapest). Say which one you mean if that's wrong.")
        best = "landscape"
    f = fam["families"][best]
    print(f"Family : {best} ({f['label']})\nRoute  : {f['route']}\nCamera : {f['camera']}\nNote   : {f['note']}")
    others = [x for x in scores[1:] if x[1] > 0]
    if others:
        print("Also possible: " + ", ".join(x[0] for x in others))
    return 0


SET_TEMPLATE = """# SET: {name}
# One line = one shot of about {seconds} s = one action, in English.
# Replace every ___ line with an action. Add or remove lines as you like.
# The header lines (starting with #) were prepared for you; change them if you want.
#
# family: {family}
# start: {start}
# setting: {setting}
# camera: {camera}
# seed: {seed}
# width: {width}
# height: {height}
# negative_extra:

___
___
___
"""

LAUNCH_CMD = r"""@echo off
chcp 65001 >nul
setlocal
rem Home Hollywood Toolbox - set launcher. You write the actions, you launch the render.
set "SEQ=%~dp0{file}"
set "HHT={hht_cmd}"
echo.
echo  1. Notepad opens: replace each ___ line with an action (one line = one shot).
echo  2. Save (Ctrl+S), close Notepad, then come back here.
echo.
start "" /wait notepad "%SEQ%"
echo.
echo  Checking (nothing is rendered yet):
call "%HHT%" render "%SEQ%" --dry-run
if errorlevel 1 (
  echo.
  echo  Something in the file needs fixing: fix it and run LAUNCH again.
  pause
  exit /b 1
)
echo.
choice /c YN /m " Render now? (Y = yes, N = no)"
if errorlevel 2 exit /b 0
call "%HHT%" render "%SEQ%"
echo.
choice /c YN /m " Review the takes now (Keep / Redo / Variant)?"
if errorlevel 2 exit /b 0
call "%HHT%" review --latest "%SEQ%"
pause
"""


def cmd_new_set(cfg: dict, args) -> int:
    fam = load_families()
    family = args.family or "landscape"
    if family not in fam["families"]:
        raise HHTError(f"Unknown family '{family}'. Choose one of: {', '.join(fam['families'])}")
    f = fam["families"][family]
    name = slug(args.name)
    dest = Path(cfg["sets_dir"]) / name
    if dest.exists():
        raise HHTError(f"This set already exists: {dest}")
    dest.mkdir(parents=True)
    d = cfg["defaults"]
    seq = dest / f"{name}.txt"
    seq.write_text(SET_TEMPLATE.format(
        name=name, family=family, start=args.start or "", setting=args.setting or "",
        camera=f["camera"], seed=d["seed"], width=d["width"], height=d["height"],
        seconds=round((d["frames"] - 1) / cfg["fps"])), encoding="utf-8")
    (dest / "LAUNCH.cmd").write_text(LAUNCH_CMD.format(file=seq.name, hht_cmd=str(HERE / "hht.cmd")),
                                     encoding="utf-8", newline="\r\n")
    print(f"Set created: {dest}\n  Sequence file: {seq}\n  Windows: double-click LAUNCH.cmd in that folder.\n"
          f"  Anywhere: python hht.py render \"{seq}\" --dry-run")
    if not args.start:
        print("  Remember to fill in '# start:' with your first image.")
    return 0


def plan_render(cfg: dict, args):
    seq = Path(args.sequence).resolve()
    header, actions = parse_sequence(seq)
    d = cfg["defaults"]
    seed = args.seed if args.seed is not None else int(header.get("seed", d["seed"]))
    frames = args.frames or int(header.get("frames", d["frames"]))
    width = args.width or int(header.get("width", d["width"]))
    height = args.height or int(header.get("height", d["height"]))
    if (frames - 1) % 4:
        raise HHTError(f"frames must be 4n+1 (49, 65, 81...). Got {frames}.")
    if not 1 <= args.from_shot <= len(actions):
        raise HHTError(f"--from-shot must be between 1 and {len(actions)}.")
    start = args.start or header.get("start")
    start_p = resolve_path(start, seq.parent) if start else None
    if args.from_shot > 1:
        if not args.resume:
            raise HHTError(f"--from-shot {args.from_shot} also needs --resume <folder of the started sequence>.")
        seq_dir = Path(args.resume)
    else:
        if not start_p:
            raise HHTError("Start image missing: use --start or a '# start:' line in the header.")
        if not start_p.exists():
            raise HHTError(f"Start image not found: {start_p}")
        seq_dir = Path(cfg["output_dir"]) / f"{slug(seq.stem)}_{dt.datetime.now():%Y%m%d-%H%M}"
    return seq, header, actions, seed, frames, width, height, start_p, seq_dir


def cmd_render(cfg: dict, args) -> int:
    seq, header, actions, seed, frames, width, height, start_p, seq_dir = plan_render(cfg, args)
    wf, found = load_workflow(cfg)
    fps = cfg["fps"]
    shot_s = (frames - 1) / fps
    if args.dry_run:
        print("DRY RUN: nothing is sent to ComfyUI, no folder is created.")
        print(f"Sequence  : {seq} ({len(actions)} shot(s), about {len(actions) * shot_s:.0f} s of video)")
        print(f"Workflow  : {cfg['workflow']}")
        print(f"Start     : {start_p}")
        print(f"Format    : {width}x{height}, {frames} frames per shot ({fps} fps)")
        if header.get("family"):
            print(f"Family    : {header['family']}")
        print(f"Folder    : {seq_dir}")
        for k in range(args.from_shot, len(actions) + 1):
            src = start_p if k == 1 else f"shot_{k - 1:02d}_last.png"
            print(f"  Shot {k:02d} | seed {seed + k - 1} | from {Path(str(src)).name}")
            print(f"           {build_prompt(cfg, header, actions[k - 1])}")
        n = len(actions) - args.from_shot + 1
        print(f"Estimated render time: about {-(-n * cfg['seconds_per_shot_estimate'] // 60)} min "
              f"(set seconds_per_shot_estimate in the config to match your machine).")
        if len(actions) > 4:
            print("Tip: the scene drifts after 3-4 chained shots. Consider restarting from an approved frame.")
        return 0

    comfy = Comfy(cfg["comfy_host"])
    try:
        comfy.get("/system_stats", timeout=10)
    except Exception:  # noqa: BLE001
        raise HHTError(f"ComfyUI is not responding at {cfg['comfy_host']}. Start it, then run again.")
    if cfg.get("unload_ollama"):
        unload_ollama()
    seq_dir.mkdir(parents=True, exist_ok=True)
    (seq_dir / "sequence_used.txt").write_text(seq.read_text(encoding="utf-8-sig"), encoding="utf-8")
    shots_csv = seq_dir / "shots.csv"
    stamp = seq_dir.name
    t_start = time.time()
    negative_extra = ", ".join(x for x in (cfg.get("negative_extra"), header.get("negative_extra")) if x)

    for k in range(args.from_shot, len(actions) + 1):
        action = actions[k - 1]
        shot_seed = seed + k - 1
        src = start_p if k == 1 else seq_dir / f"shot_{k - 1:02d}_last.png"
        if not src or not src.exists():
            raise HHTError(f"Start frame for shot {k} not found: {src}")
        print(f"\n=== Shot {k}/{len(actions)} (seed {shot_seed}): {action}")
        waited = False
        for _ in range(360):
            try:
                if not comfy.busy():
                    break
            except Exception:  # noqa: BLE001
                break
            if not waited:
                print("ComfyUI is busy with another render: waiting for it to finish...")
                waited = True
            time.sleep(10)
        t0 = time.time()
        status, note = "error", ""
        prompt_text = build_prompt(cfg, header, action)
        try:
            ref = comfy.upload_image(src, f"{stamp}_shot_{k:02d}_start{src.suffix}")
            g = json.loads(json.dumps(wf))
            g[found["image"]]["inputs"]["image"] = ref
            g[found["positive"]]["inputs"]["text"] = prompt_text
            if negative_extra and found["negative"]:
                neg = g[found["negative"]]["inputs"]["text"].rstrip(" ,")
                g[found["negative"]]["inputs"]["text"] = f"{neg}, {negative_extra}" if neg else negative_extra
            s = g[found["size"]]["inputs"]
            s["width"], s["height"], s["length"] = width, height, frames
            for nid, key in found["seeds"]:
                g[nid]["inputs"][key] = shot_seed
            for nid in found["outputs"]:
                g[nid]["inputs"]["filename_prefix"] = f"hht/{stamp}_shot_{k:02d}"
            resp = comfy.post_json("/prompt", {"prompt": g, "client_id": f"hht-{os.getpid()}"})
            pid = resp.get("prompt_id")
            if not pid:
                raise HHTError(f"Workflow refused: {resp}")
            deadline = time.time() + 45 * 60
            while True:
                time.sleep(5)
                if time.time() > deadline:
                    raise HHTError("Timed out (45 min).")
                entry = comfy.get(f"/history/{pid}").get(pid)
                st = (entry or {}).get("status", {}).get("status_str")
                if st in ("success", "error"):
                    break
            if st != "success":
                msgs = [m[1].get("exception_message", "") for m in entry["status"].get("messages", [])
                        if m and m[0] == "execution_error"]
                raise HHTError("Render error: " + " ".join(msgs))
            vids = video_files(entry)
            if not vids:
                raise HHTError("The workflow produced no video file. Does it end with a Save Video node?")
            ext = Path(vids[0]["filename"]).suffix
            clip = seq_dir / f"shot_{k:02d}{ext}"
            comfy.download(vids[0], clip)
            last_frame(cfg, clip, seq_dir / f"shot_{k:02d}_last.png")
            status = "success"
        except Exception as e:  # noqa: BLE001
            note = str(e)
        dur = int(time.time() - t0)
        append_csv(shots_csv, {"shot": k, "action": action, "prompt": prompt_text, "seed": shot_seed,
                               "start": str(src), "seconds": dur, "status": status, "note": note})
        if status != "success":
            print(f"ERROR at shot {k}: {note}")
            print("To resume from this shot:")
            print(f'  python hht.py render "{seq}" --from-shot {k} --resume "{seq_dir}" --seed {seed}')
            return 1
        print(f"Shot {k} done in {dur} s.")

    clips = sorted(p for p in seq_dir.glob("shot_[0-9][0-9].*") if not p.name.endswith(".png"))
    final = seq_dir / f"{slug(seq.stem)}_full.mp4"
    try:
        join_clips(cfg, clips, final)
    except HHTError as e:
        print(f"{e}\nThe shots are in {seq_dir}.")
        return 1
    total = int(time.time() - t_start)
    append_csv(Path(cfg["output_dir"]) / "journal.csv", {
        "date": f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}", "sequence": str(seq), "folder": str(seq_dir),
        "shots": f"{args.from_shot}-{len(actions)}", "seed": seed, "frames": frames,
        "size": f"{width}x{height}", "seconds": total, "file": str(final)})
    print(f"\nSequence done: {len(actions)} shot(s), rendered in {total} s.\nFull video: {final}")
    print(f'Next: python hht.py review "{seq_dir}"')
    return 0


def latest_render_for(cfg: dict, seq_file: str) -> Path:
    stem = slug(Path(seq_file).stem)
    cands = sorted(Path(cfg["output_dir"]).glob(f"{stem}_*"), key=lambda p: p.stat().st_mtime)
    if not cands:
        raise HHTError(f"No render found for {seq_file} in {cfg['output_dir']}")
    return cands[-1]


def cmd_review(cfg: dict, args) -> int:
    seq_dir = latest_render_for(cfg, args.latest) if args.latest else Path(args.folder)
    shots_csv = seq_dir / "shots.csv"
    if not shots_csv.exists():
        raise HHTError(f"No shots.csv in {seq_dir}: is this a render folder?")
    rows = {}
    with open(shots_csv, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["status"] == "success":
                rows[int(r["shot"])] = r  # last successful take wins
    used = seq_dir / "sequence_used.txt"
    header = parse_sequence(used)[0] if used.exists() else {}
    accepted = Path(cfg["accepted_dir"])
    review_csv = seq_dir / "review.csv"
    print(f"Reviewing {seq_dir.name}: {len(rows)} shot(s).")
    print("For each shot: [k]eep  [r]edo (same action, new seed)  [v]ariant (you type a new action)  [s]kip  [q]uit\n")
    redo_lines = []
    for k in sorted(rows):
        r = rows[k]
        clip = next((p for p in seq_dir.glob(f"shot_{k:02d}.*") if p.suffix != ".png"), None)
        if not clip:
            continue
        print(f"Shot {k:02d}: {r['action']}")
        if not args.no_play:
            open_file(clip)
        while True:
            c = input("  k / r / v / s / q > ").strip().lower()[:1]
            if c in ("k", "r", "v", "s", "q"):
                break
        if c == "q":
            break
        decision = {"k": "keep", "r": "redo", "v": "variant", "s": "skip"}[c]
        new_action = r["action"]
        if c == "k":
            accepted.mkdir(parents=True, exist_ok=True)
            shutil.copy2(clip, accepted / f"{seq_dir.name}_shot_{k:02d}{clip.suffix}")
        elif c == "v":
            new_action = input("  New action (English): ").strip() or r["action"]
        if c in ("r", "v"):
            redo_lines.append((k, new_action, int(r["seed"]) + 1000, r["start"]))
        append_csv(review_csv, {"date": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "shot": k,
                                "decision": decision, "action": new_action})
    for k, action, seed, start in redo_lines:
        p = seq_dir / f"redo_shot_{k:02d}.txt"
        lines = [f"# {key}: {header[key]}" for key in ("family", "setting", "camera", "width", "height",
                                                       "frames", "negative_extra") if header.get(key)]
        p.write_text("\n".join([f"# Retake of shot {k} from {seq_dir.name}", f"# start: {start}",
                                f"# seed: {seed}", *lines, "", action, ""]), encoding="utf-8")
        print(f"Retake file: {p}\n  python hht.py render \"{p}\" --dry-run")
    if redo_lines:
        print("Note: shots after a retake were chained from the old take. Re-render them from the retake's "
              "last frame if continuity matters.")
    print(f"Decisions saved in {review_csv}. Kept takes are in {accepted}.")
    return 0


def cmd_studio(cfg: dict, args) -> int:
    print("\n  HOME HOLLYWOOD TOOLBOX\n")
    print("   1. New set (you write the actions)")
    print("   2. Open an existing set")
    print("   3. Review the latest render")
    print("   4. Check my setup")
    c = input("\n  Your choice: ").strip()
    if c == "1":
        name = input("  Set name (e.g. ep01_dawn_field): ").strip()
        fam = load_families()
        print("  Families: " + ", ".join(fam["families"]))
        family = input("  Family [landscape]: ").strip() or "landscape"
        start = input("  Start image path (Enter to fill in later): ").strip().strip('"')
        ns = argparse.Namespace(name=name, family=family, start=start or None, setting=None)
        rc = cmd_new_set(cfg, ns)
        launch = Path(cfg["sets_dir"]) / slug(name) / "LAUNCH.cmd"
        if rc == 0 and sys.platform.startswith("win"):
            subprocess.call(["cmd.exe", "/c", str(launch)])
        return rc
    if c == "2":
        sets = sorted((p for p in Path(cfg["sets_dir"]).glob("*/LAUNCH.cmd")), key=lambda p: -p.stat().st_mtime)
        for i, p in enumerate(sets, 1):
            print(f"   {i}. {p.parent.name}")
        sel = input("  Number: ").strip()
        if sel.isdigit() and 1 <= int(sel) <= len(sets):
            if sys.platform.startswith("win"):
                return subprocess.call(["cmd.exe", "/c", str(sets[int(sel) - 1])])
            print(f"Run: python hht.py render \"{next(sets[int(sel) - 1].parent.glob('*.txt'))}\" --dry-run")
        return 0
    if c == "3":
        cands = sorted((p for p in Path(cfg["output_dir"]).glob("*/shots.csv")), key=lambda p: p.stat().st_mtime)
        if not cands:
            print("No render yet.")
            return 0
        return cmd_review(cfg, argparse.Namespace(folder=str(cands[-1].parent), latest=None, no_play=False))
    if c == "4":
        return cmd_check(cfg, args)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hht", description="Home Hollywood Toolbox: a director's toolbox for ComfyUI.")
    ap.add_argument("--config", help="path to hht.config.json (default: next to hht.py, or $HHT_CONFIG)")
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="check config, ComfyUI, ffmpeg and workflow")
    sub.add_parser("families", help="list the shot families")
    p = sub.add_parser("classify", help="suggest a shot family for a request")
    p.add_argument("text")
    p = sub.add_parser("new-set", help="create a set the director fills in")
    p.add_argument("name")
    p.add_argument("--family")
    p.add_argument("--start", help="start image")
    p.add_argument("--setting", help="setting / location description, in English")
    p = sub.add_parser("render", help="render a sequence file")
    p.add_argument("sequence")
    p.add_argument("--dry-run", action="store_true", help="check and show the plan, render nothing")
    p.add_argument("--start")
    p.add_argument("--seed", type=int)
    p.add_argument("--frames", type=int, default=0)
    p.add_argument("--width", type=int, default=0)
    p.add_argument("--height", type=int, default=0)
    p.add_argument("--from-shot", type=int, default=1)
    p.add_argument("--resume")
    p = sub.add_parser("review", help="Keep / Redo / Variant, shot by shot")
    p.add_argument("folder", nargs="?")
    p.add_argument("--latest", metavar="SEQUENCE", help="review the latest render of this sequence file")
    p.add_argument("--no-play", action="store_true", help="don't open each clip")
    sub.add_parser("studio", help="menu for double-click users")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    if args.cmd == "review" and not (args.folder or args.latest):
        ap.error("review needs a render folder or --latest SEQUENCE")
    fn = {"check": cmd_check, "families": cmd_families, "classify": cmd_classify, "new-set": cmd_new_set,
          "render": cmd_render, "review": cmd_review, "studio": cmd_studio}[args.cmd]
    try:
        return fn(cfg, args)
    except HHTError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
