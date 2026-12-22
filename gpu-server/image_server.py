"""Minimal OpenAI-compatible image server for the SEO platform (runs on the GPU pod).

    POST /v1/images/generations  {"prompt": "...", "size": "1344x768", "n": 1}
    ->   {"created": 0, "data": [{"b64_json": "<png>"}]}

Environment:
    IMAGE_API_KEY    required bearer token (put the same value in the platform's .env)
    MODEL_ID         model folder or Hugging Face id. The family is detected from it:
                       Z-Image Turbo (path contains "z-image"/"zimage", ~20 GB VRAM)
                       FLUX.1-schnell (path contains "flux", ~24 GB+)
                       anything else is treated as SDXL (~8 GB)
    STEPS, GUIDANCE  defaults suit the family: Z-Image Turbo 9 / 0.0,
                     FLUX.1-schnell 4 / 0.0, SDXL 25 / 6.0
    LOW_VRAM=1       move idle model parts to CPU RAM (slower, saves memory)

Run:  uvicorn image_server:app --host 0.0.0.0 --port 7860
"""

import base64
import io
import os
import secrets
import threading
import time

import torch
from diffusers import DiffusionPipeline
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

MODEL_ID = os.environ.get("MODEL_ID", "stabilityai/stable-diffusion-xl-base-1.0")
_name = MODEL_ID.lower()
if "z-image" in _name or "zimage" in _name:
    FAMILY = "zimage"
elif "flux" in _name:
    FAMILY = "flux"
else:
    FAMILY = "sdxl"

# family: (steps, guidance, dtype). Z-Image Turbo: 9 steps = 8 model passes, and
# guidance must be 0 for the distilled Turbo model.
_DEFAULTS = {
    "zimage": (9, 0.0, torch.bfloat16),
    "flux": (4, 0.0, torch.bfloat16),
    "sdxl": (25, 6.0, torch.float16),
}
_steps, _guidance, _dtype = _DEFAULTS[FAMILY]
STEPS = int(os.environ.get("STEPS", _steps))
GUIDANCE = float(os.environ.get("GUIDANCE", _guidance))
NEGATIVE_PROMPT = "text, words, letters, watermark, logo, blurry, low quality, deformed"
API_KEY = os.environ.get("IMAGE_API_KEY", "")
MAX_SIDE = 1536

if not API_KEY:
    raise SystemExit("Set IMAGE_API_KEY before starting the image server.")

try:
    pipe = DiffusionPipeline.from_pretrained(MODEL_ID, torch_dtype=_dtype)
except (OSError, ValueError):
    # Folders that hold only the half-precision files (*.fp16.safetensors).
    pipe = DiffusionPipeline.from_pretrained(MODEL_ID, torch_dtype=_dtype, variant="fp16")
if os.environ.get("LOW_VRAM") == "1":
    pipe.enable_model_cpu_offload()
else:
    pipe.to("cuda")

# One GPU, one image at a time.
_lock = threading.Lock()

app = FastAPI(title="Image server")


class GenerationRequest(BaseModel):
    prompt: str
    n: int = 1
    size: str = "1344x768"
    model: str | None = None
    response_format: str = "b64_json"


def _check_key(authorization: str = Header(default="")):
    if not secrets.compare_digest(authorization, f"Bearer {API_KEY}"):
        raise HTTPException(status_code=401, detail="Invalid API key")


def _parse_size(size: str) -> tuple[int, int]:
    try:
        width, height = (int(v) for v in size.lower().split("x"))
    except ValueError:
        raise HTTPException(status_code=400, detail="size must look like 1344x768")
    # Both model families need multiples of 16.
    clamp = lambda v: max(256, min(MAX_SIDE, v - v % 16))
    return clamp(width), clamp(height)


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_ID, "family": FAMILY}


@app.post("/v1/images/generations", dependencies=[Depends(_check_key)])
def generate(request: GenerationRequest):
    if not request.prompt.strip():
        raise HTTPException(status_code=400, detail="prompt is empty")
    width, height = _parse_size(request.size)
    images = []
    with _lock:
        for _ in range(max(1, min(request.n, 4))):
            options = dict(
                prompt=request.prompt,
                width=width,
                height=height,
                num_inference_steps=STEPS,
                guidance_scale=GUIDANCE,
            )
            if FAMILY == "flux":
                options["max_sequence_length"] = 256
            elif FAMILY == "sdxl":
                options["negative_prompt"] = NEGATIVE_PROMPT
            # Z-Image Turbo runs without guidance, so a negative prompt would be ignored.
            image = pipe(**options).images[0]
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            images.append({"b64_json": base64.b64encode(buffer.getvalue()).decode()})
    return {"created": int(time.time()), "data": images}
