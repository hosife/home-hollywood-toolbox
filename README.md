# Home Hollywood Toolbox

*A director's toolbox for independent AI cinema, on your own computer.*
[Version française](README.fr.md)

You direct. The machine shoots. You decide what stays.

Home Hollywood Toolbox (`hht`) sits on top of [ComfyUI](https://github.com/comfyanonymous/ComfyUI)
and an image-to-video model such as **Wan 2.2**. It turns a plain text file, one line per shot,
into a continuous sequence:

1. **You write the shots.** One line = one shot of about 5 seconds = one action.
2. **hht chains them.** Each shot starts from the *last frame* of the previous one, so the scene
   flows instead of jumping. All shots are then joined into one video.
3. **You review each take**: **Keep**, **Redo** (same action, new seed) or **Variant** (you type a new action).
   Kept takes go to an `accepted/` folder; retakes get a ready-to-render file.

It also gives you **shot families** (landscape, detail, closeness, dialogue, movement, the machine's eye),
each with a default camera language and a suggested route: your own GPU (free, private)
or a paid cloud service (faster, better lip sync, costs money).

And it ships a **Claude skill**, so you can simply *talk* to Claude ("dawn over the field, mist,
three shots") and let it classify, write the sequence file, dry-run, render and bring you the takes.

> Built by an independent filmmaker learning ComfyUI, for people in the same place.
> Explanations are kept plain on purpose.

---

## What you need

| | |
|---|---|
| A computer with an NVIDIA GPU | 16 GB VRAM is comfortable for Wan 2.2 14B (fp8). 8-12 GB: use the Wan 2.2 5B model. |
| [ComfyUI](https://www.comfy.org/download) | Desktop app or portable version. |
| Wan 2.2 models | Downloaded once into ComfyUI (see below). |
| Python 3.9+ | ComfyUI already includes one; any Python works. No extra packages. |
| ffmpeg | Windows: `winget install Gyan.FFmpeg`. macOS: `brew install ffmpeg`. Linux: your package manager. |

## Install, step by step

### 1. ComfyUI and Wan 2.2

1. Install ComfyUI and start it. It opens at `http://127.0.0.1:8188`.
2. In ComfyUI: **Workflow > Browse Templates > Video**, choose **Wan 2.2 14B Image to Video**
   (or **Wan 2.2 5B** for smaller GPUs). ComfyUI tells you which model files are missing and offers to download them.
   For reference, the 14B image-to-video files are (from the [ComfyUI Wan 2.2 guide](https://docs.comfy.org/tutorials/video/wan/wan2_2)):
   - `models/diffusion_models/`: `wan2.2_i2v_high_noise_14B_…safetensors` and `wan2.2_i2v_low_noise_14B_…safetensors`
     (the `fp8_scaled` versions fit a 16 GB card)
   - `models/text_encoders/`: `umt5_xxl_fp8_e4m3fn_scaled.safetensors`
   - `models/vae/`: `wan_2.1_vae.safetensors`
   All are on [Comfy-Org/Wan_2.2_ComfyUI_Repackaged](https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged).
3. Load a start image, write a prompt, press **Run**. If you get a video, ComfyUI works.

### 2. The toolbox

```bash
git clone https://github.com/hosife/home-hollywood-toolbox.git
cd home-hollywood-toolbox
cp hht.config.example.json hht.config.json      # Windows: copy hht.config.example.json hht.config.json
```

### 3. Give hht your workflow

In ComfyUI, with your working Wan 2.2 workflow open: **Workflow > Export (API)**, save it as
`workflows/my_wan22_i2v_api.json`. Details in [workflows/README.md](workflows/README.md).

### 4. Check

```bash
python hht.py check
```

You should see `ComfyUI: OK`, the ffmpeg path, and the nodes hht found in your workflow. Then `Ready.`

On Windows you can also double-click **`Studio.cmd`**: a small menu (new set, open a set, review, check).

---

## Your first sequence

Write a text file, for example `scenes/dawn.txt`:

```text
# start: dawn_start.png
# setting: a small flower field at the edge of a pine forest, morning mist
# camera: Wide establishing shot, slow lateral tracking
# seed: 301

Mist drifts slowly over the flowers as the first sunlight touches the pines
A light wind moves through the wheat, the mist begins to lift
The sun rises above the forest edge, dew sparkles on the petals
```

Lines starting with `#` are settings. Every other line is a shot. Write actions in English: the models understand it best.

```bash
python hht.py render scenes/dawn.txt --dry-run   # shows the plan and the exact prompts, renders nothing
python hht.py render scenes/dawn.txt             # renders
python hht.py review renders/dawn_20261208-0930  # Keep / Redo / Variant
```

What you get in `renders/dawn_<date>/`: `shot_01.mp4`, `shot_01_last.png`, … `dawn_full.mp4`,
`shots.csv` (prompt, seed, time of every shot) and, after review, `review.csv`.
Every render is also logged in `renders/journal.csv`.

### Settings you can put in the header

| Key | Meaning | Default |
|---|---|---|
| `start` | first image (path, relative to the text file) | required |
| `setting` | the place and light, in English | empty |
| `camera` | shot size and camera movement | from the family |
| `style` | look added to every prompt | from the config |
| `seed` | shot *k* uses seed + (k − 1): every shot differs, the whole sequence is repeatable | 301 |
| `frames` | frames per shot, must be 4n+1 (81 = 5 s at 16 fps) | 81 |
| `width`, `height` | | 848 × 480 |
| `negative_extra` | words added to the negative prompt | empty |
| `family` | shot family, for your notes and for Claude | empty |

French keys from the original toolbox also work: `depart`, `decor`, `cadrage`, `negatif_ajout`.

### If something stops halfway

hht prints the exact command to resume, for example:

```bash
python hht.py render scenes/dawn.txt --from-shot 3 --resume renders/dawn_20261208-0930 --seed 301
```

---

## Sets: the director writes, the machine waits

A **set** is a prepared folder: start image, setting, camera and seed are filled in, and the action
lines are left as `___` for the director to write.

```bash
python hht.py new-set ep01_dawn --family landscape --start dawn_start.png
```

On Windows, double-click `sets/ep01_dawn/LAUNCH.cmd`: Notepad opens, you replace the `___` lines,
save and close. hht dry-runs the file, asks **Render now? Y/N**, renders, then offers the review.

This is useful when you want an assistant (human or AI) to prepare everything technical while
the director keeps the writing of the action and the decision to shoot.

---

## Shot families and routes

```bash
python hht.py families
python hht.py classify "close-up on her hands holding the ring"
```

| Family | Default camera | Route |
|---|---|---|
| landscape | Wide establishing shot, slow lateral tracking, subtle handheld drift | local |
| detail | Extreme close-up, macro lens, very shallow focus, slow push-in | local |
| intimacy (non-explicit) | Close-up on the face, handheld breathing camera, shallow depth of field | local, cloud if the face must hold |
| dialogue | Medium close-up, eye level, gentle handheld | cloud (needs audio + lip sync) |
| movement | Handheld medium shot following the movement | local, 3-4 chained shots max |
| observer | Static high-angle surveillance view, slow mechanical pan | local |

Edit [`families.json`](families.json) to make the families yours: your camera grammar, your keywords, your routes.
The classifier is deliberately simple (keywords): it suggests, you decide.

**Local or cloud?** hht itself renders locally. The "cloud" route is advice: use the online service of
your choice (or let the Claude skill do it if you've connected one), and always look at the price first.

### Field notes (Wan 2.2, 16 GB GPU)

- About 3-4 minutes per 5-second shot at 848×480. Set `seconds_per_shot_estimate` to your own timing.
- After 3-4 chained shots the scene drifts (faces, light, decor). Pick a good frame, use it as a new `start`.
- One job at a time: hht waits if ComfyUI is already busy. If you also run a local LLM (Ollama),
  set `"unload_ollama": true` so hht frees the memory before rendering.

---

## The Claude skill

`skills/home-hollywood-toolbox/SKILL.md` teaches Claude to act as your first assistant director:
read your request, pick the family and route (and say why), write the sequence file, dry-run,
render on your machine, then bring you the takes for Keep / Redo / Variant. It never makes the final
artistic call and always announces cloud costs before spending anything.

To use it with Claude Code, copy the folder to `~/.claude/skills/` (or your project's `.claude/skills/`).
On claude.ai, upload it in **Settings > Capabilities > Skills**.

---

## Responsible use

This is a tool for making films. Please:

- don't depict real people without their consent, and don't make content meant to deceive;
- never create sexual content involving minors, or anyone who has not consented;
- respect the licences of the models you use and the rules of any cloud service you send work to.

The toolbox contains no model weights and no adult workflows, and won't get any.

## Tests

```bash
python -m unittest discover -s tests -v
```

The tests use a fake ComfyUI server, so they run without a GPU (ffmpeg is needed).

## Licence

MIT. See [LICENSE](LICENSE).
