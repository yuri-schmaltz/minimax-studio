# Timeline editor

The editor turns finished clips into one finished video: cut, order, sound
and titles, then export a single MP4.

Open it from **Editör** in the Studio menu, or at `/editor`.

## Model

A project is a small JSON document in `studio/data/editor/<id>.json`. It
stores decisions, never media:

```json
{
  "name": "My film",
  "aspect": "16:9",
  "quality": 736,
  "clips":  [{"id": "...", "job_id": "...", "source": "...", "in": 0.0, "out": 5.0, "volume": 1.0, "muted": false}],
  "audio":  [{"id": "...", "source": "...", "in": 0.0, "out": 5.0, "start": 0.0, "volume": 1.0}],
  "titles": [{"id": "...", "text": "Hello", "start": 0.0, "duration": 3.0, "size": 48}]
}
```

Editing a project never rewrites a generated clip, and deleting a project
never touches the gallery. Export is the only step that writes a new file,
into `studio/data/editor_exports/`.

## What it does

- **Video track** — clips play back to back in list order. Trim each one
  with *in* / *out*, reorder with the move buttons, mute or set its volume.
- **Audio track** — extra audio placed at any timeline position and mixed
  under the clips.
- **Titles** — text shown between a start and an end time, burned into the
  picture at export.
- **Export** — one ffmpeg pass: trim, scale and pad every clip to the
  project canvas, concatenate, mix audio, burn titles, encode H.264 + AAC.

## Rules

- Only files inside the Studio media folders (`clips`, `gallery`, `refs`,
  `editor_media`, Comfy output) can be added. Anything else is refused.
- A clip must stay at least 0.2 s long; a timeline is capped at one hour.
- The canvas is the project's aspect ratio at its short edge, rounded to
  even pixels, so a 16:9 clip and a 9:16 clip can share one timeline.
- If ffmpeg cannot burn text (no `drawtext` filter or no usable font) the
  export still succeeds and says so in `warnings`. Read them before
  publishing: the title is missing from the file.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/editor/projects` | List projects |
| POST | `/api/editor/projects` | Create (`name`, `aspect`, `quality`) |
| GET | `/api/editor/projects/{id}` | Read one project |
| PATCH | `/api/editor/projects/{id}` | Rename, change aspect or resolution |
| DELETE | `/api/editor/projects/{id}` | Delete the project |
| POST | `/api/editor/projects/{id}/clips` | Add a clip (`job_id` or `local_path`) |
| PATCH | `/api/editor/projects/{id}/clips/{clip_id}` | Trim, volume, mute, label |
| POST | `/api/editor/projects/{id}/clips/{clip_id}/move` | Reorder (`index`) |
| DELETE | `/api/editor/projects/{id}/clips/{clip_id}` | Remove |
| POST/PATCH/DELETE | `/api/editor/projects/{id}/audio[/{audio_id}]` | Audio track |
| POST/PATCH/DELETE | `/api/editor/projects/{id}/titles[/{title_id}]` | Titles |
| POST | `/api/editor/projects/{id}/export` | Export; returns `url`, `duration`, `warnings` |
| GET | `/api/editor/exports/{key}` | Download the MP4 |
| GET | `/api/editor/media` | Gallery clips the editor can import |

## Limits

One video track, no transitions, no per-clip effects, no keyframes. That is
deliberate: it covers cutting, ordering, sound and captions without becoming
a second product to maintain.
