---
name: scene-images
description: Generate 9:16 scene images for a storytelling Short from a script or topic, using Cloudflare Workers AI flux-2-klein-4b (free tier), ready for MoneyPrinterTurbo rendering. Use when asked to "make scene images", "generate images for this script", or redo a scene's image.
---

# Scene images

Turns a script into 6–8 scene images in `jobs/<job>/scenes/`. The web dashboard (`web.py`) uses the same files, so a job prepared here can be rendered from the dashboard.

Run every command from the repo root with the project venv: `.venv\Scripts\python`.

## Steps

1. **Create the job.**
   `.venv\Scripts\python -c "import pipeline; print(pipeline.new_job('<topic>'))"`
   Note the printed job folder.

2. **Write the script.** Save it to `<job>\script.txt`. If the user gave only a topic, write a 130–160 word spoken story with a hook in the first sentence and plain narration only (no headings, emojis or stage directions).

3. **Write `<job>\scenes.json`.** Split the script into 6–8 consecutive scenes of similar length, keeping its wording:

   ```json
   {"title": "max 70 chars", "hashtags": ["3 to 5", "no hash sign"],
    "scenes": [{"narration": "exact script text", "image_prompt": "one vertical illustration of this moment"}]}
   ```

   Check it parses: `.venv\Scripts\python -c "import pipeline, pathlib; pipeline.parse_scenes(pathlib.Path(r'<job>\scenes.json').read_text(encoding='utf-8'))"`

4. **Generate the images.**
   `.venv\Scripts\python -c "import pipeline, pathlib; pipeline.load_env(); [print(p) for p in pipeline.gen_images(pathlib.Path(r'<job>\scenes.json'))]"`
   `style.txt` is prefixed to every prompt automatically, and `ref.png` is sent as a character reference when it exists.

5. **Show the images.** Read each file in `<job>\scenes\` and show it to the user with its scene number and narration.

6. **Redo rejected scenes.** Rewrite that scene's `image_prompt` in `scenes.json`, then run:
   `.venv\Scripts\python -c "import pipeline, pathlib; pipeline.load_env(); pipeline.gen_images(pathlib.Path(r'<job>\scenes.json'), {3, 5})"`
   Only the listed scenes are regenerated.

7. **Hand off for rendering.** When the user approves every image:
   `.venv\Scripts\python -c "import pipeline as p; p.set_status(p.Path(r'<job>'), 'images_ok')"`
   Then tell the user to open the job on the dashboard (http://127.0.0.1:8765) and click Retry to render it, or restart the dashboard, which resumes stalled jobs.

## Rules

- Never edit `style.txt` unless the user asks; it keeps the series consistent.
- No real people's likeness, no logos, no text in images.
- Stories only: no health, financial or legal advice (monetization rules).
- If the tool reports a quota error, stop. The Cloudflare free allowance resets at 00:00 UTC.
