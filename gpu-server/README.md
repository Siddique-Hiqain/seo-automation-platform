# GPU server (RunPod)

The platform needs two HTTP endpoints on the GPU pod:

| What | Server | Pod port | Goes into the platform `.env` |
|---|---|---|---|
| Article writing, topics, profiles | vLLM (OpenAI-compatible) | 8000 | `LLM_API_URL`, `LLM_API_KEY`, `LLM_MODEL` |
| Featured images | `image_server.py` (this folder) | 7860 | `IMAGE_API_URL`, `IMAGE_API_KEY` |

## 1. Pod settings

- Template: a PyTorch / CUDA 12 image (keep using the same one: the Python environment
  below is built against its Python).
- **Expose HTTP ports:** `8000,7860`.
- Storage (the container disk is wiped on stop, so nothing important goes there):

  | Where | Holds | Size |
  |---|---|---|
  | Network volume at `/workspace` | Python environment, `start.sh`, `image_server.py`, logs | ~20 GB |
  | Global volume at `/workspace-global` | Model files only | ~50 GB |

  A global volume is object storage: no executable files or symlinks, so a Python
  environment (or the normal Hugging Face cache, which uses symlinks) can't live on it.
- Environment variables:
  - `LLM_API_KEY=<long random string>`
  - `IMAGE_API_KEY=<another long random string>`

RunPod then gives each port a public URL:
`https://<pod-id>-8000.proxy.runpod.net` and `https://<pod-id>-7860.proxy.runpod.net`.

Commands below are for one **A40 (48 GB)** running both models:

| | Model | GPU memory |
|---|---|---|
| Text | Qwen3-8B (AWQ) | 30% of the card ≈ 14 GB (~6 GB model, rest for working memory) |
| Images | Z-Image Turbo | ≈ 20 GB |
| Spare | | ≈ 12 GB |

Start vLLM **first**: it reserves its share of the card at startup and refuses to start if
the image model already took the memory.

## 2. One-time setup

Copy `image_server.py` and `start.sh` from this folder into `/workspace/seo-automation/` (Jupyter upload
or `scp`), then in the pod's terminal:

```bash
# Python environment on the network volume
python -m venv /workspace/seo-automation/venv
source /workspace/seo-automation/venv/bin/activate
pip install vllm diffusers transformers accelerate sentencepiece protobuf fastapi uvicorn

```

Models on the global volume (downloaded as plain files with `--local-dir`):

```bash
# /workspace-global/Qwen3-8B-AWQ (text) is already there
hf download Tongyi-MAI/Z-Image-Turbo --local-dir /workspace-global/z-image-turbo
```

If a download fails writing to the global volume, download into the container disk
(`/root/...`) first and `cp -r` the folder across. (`/workspace-global/sdxl-base-1.0` is an
ONNX export and cannot be loaded by this server.)

## 3. Every time the pod starts

```bash
bash /workspace/seo-automation/start.sh
```

It starts vLLM (Qwen3-8B, port 8000), waits until it is ready, then starts the image server
(Z-Image Turbo, port 7860), loading both from `/workspace-global`. Logs are in
`/workspace/seo-automation/logs/`. The servers keep running after you close the terminal.

Notes:
- Qwen3-8B's built-in "thinking" step is switched off by the platform on every request.
  For a smaller/faster model, download `Qwen/Qwen3-4B-Instruct-2507` and point
  `TEXT_MODEL` in `start.sh` at it.
- Loading from the global volume is slower than from a local disk, so a start takes a few
  minutes. Once loaded, the models run from GPU memory at full speed.
- The image server also supports FLUX.1-schnell and SDXL (diffusers format): point
  `IMAGE_MODEL` in `start.sh` at their folder. `IMAGE_LOW_VRAM=1` keeps only the working
  part of the model on the GPU (the rest waits in CPU RAM); slower, but saves memory.

## 4. Check from your PC

```bash
curl https://<pod-id>-8000.proxy.runpod.net/v1/models -H "Authorization: Bearer <LLM_API_KEY>"
curl https://<pod-id>-7860.proxy.runpod.net/health
```

## 5. Platform `.env`

```
LLM_API_URL=https://<pod-id>-8000.proxy.runpod.net/v1
LLM_API_KEY=<LLM_API_KEY>
LLM_MODEL=article-writer
IMAGE_API_URL=https://<pod-id>-7860.proxy.runpod.net/v1
IMAGE_API_KEY=<IMAGE_API_KEY>
```

The pod URL changes if the pod is recreated (not on a plain stop/start), so update these
then.
