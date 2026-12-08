# Your workflow goes here

hht does not ship a model or a workflow. It drives **your** ComfyUI workflow, so you keep full
control of models, steps, LoRAs and quality settings.

## Export it in the format hht needs (API format)

1. Open ComfyUI and load your image-to-video workflow. If you don't have one yet:
   **Workflow > Browse Templates > Video > Wan 2.2 14B Image to Video** (or the 5B version if your GPU has less than 16 GB).
2. Run it once by hand and check that you like the result.
3. **Workflow > Export (API)**. Save the file here, for example `workflows/my_wan22_i2v_api.json`.
4. Put that path in `hht.config.json` under `"workflow"`.
5. Run `python hht.py check`. It shows which nodes it found.

## What hht changes in your workflow, and nothing else

| Part | How hht finds it |
|---|---|
| Start image | the first `LoadImage` node |
| Prompt | the text node linked to a `positive` input |
| Negative prompt | the text node linked to a `negative` input (hht only *adds* `negative_extra`) |
| Size and length | the node with `width`, `height` and `length` inputs (for example `WanImageToVideo`) |
| Seed | every `seed` / `noise_seed` input that is a number |
| Output name | every node with a `filename_prefix` input |

The workflow must end with a **Save Video** node (or VHS Video Combine). hht downloads the clip and
takes its last frame with ffmpeg to start the next shot.

## If detection fails

Open your API file in a text editor, find the node ids (the numbers in quotes) and set them in the config:

```json
"node_map": {
  "image": "52",
  "positive": "6",
  "negative": "7",
  "size": "50",
  "seeds": [["57", "noise_seed"]],
  "outputs": ["61"]
}
```

You only need to give the keys that were not found.
