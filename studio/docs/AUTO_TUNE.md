# Auto-Tune

Auto-Tune reads this machine and proposes one starting point for a render,
so the first attempt does not run out of memory or waste a capable GPU.

## Using it

- **Auto-Tune** button (bottom right of the Studio) opens the panel.
- Choose a **goal** and a **mode**, then read the proposal.
- **Apply to Scene** writes the values into the Scene controls (duration,
  quality, steps, sampler, scheduler).

From an agent, call the `h3_autotune` MCP tool or `POST /api/autotune/recommend`.

## What it measures

Board-level facts only, with no model loaded and no CUDA context:

| Field | Source |
|---|---|
| `gpu_name`, `vram_total_gb`, `vram_free_gb`, `driver`, `compute_cap` | `nvidia-smi` |
| `ram_total_gb` | `psutil`, falling back to `/proc/meminfo` |
| `cpu_threads` | `os.cpu_count()` |

## Tiers

| Tier | VRAM | Short edge | Steps (no speed LoRA) | Longest clip | Offload |
|---|---|---|---|---|---|
| entry | any | 480 | 10 | 4 s | full |
| compact | 10 GB+ | 608 | 12 | 5 s | full |
| mainstream | 14 GB+ | 736 | 14 | 6 s | partial |
| performance | 22 GB+ | 768 | 18 | 10 s | partial |
| workstation | 30 GB+ | 1088 | 20 | 15 s | none |

Goals move the baseline: **draft** lowers the resolution, caps the clip at
5 s and assumes a speed LoRA; **quality** adds steps and lengthens the clip
where offloading allows it. Reference modes (ref, face, v2v, continue) keep
more conditioning in memory, so the clip gets one step shorter. Less than
32 GB of system RAM shortens it again and warns about offload cost.

A requested duration or resolution is honoured when the tier allows it and
clamped otherwise; the clamping is always reported in `warnings`.

## API

- `GET /api/autotune/profile?goal=balanced&mode=t2v` — hardware plus a proposal.
- `POST /api/autotune/recommend` — body: `goal`, `mode`, and optionally
  `duration`, `quality`, `turbo_lora`, or a `hardware` object to evaluate a
  different machine.

The response carries `tier`, `settings` (keys the generator understands),
`limits`, `warnings` and `notes`.

## Limits

The policy is a table, not a benchmark. It is a safe first attempt, not a
guarantee: a long reference chain or another application holding VRAM can
still push a render over the edge. Treat a failure as a signal to drop one
step on the ladder, not as a bug in the tier.
