#!/bin/bash
# Starts both model servers on the RunPod pod. Run after every pod start:
#   bash /workspace/seo-automation/start.sh
#
# Layout (see README.md):
#   /workspace/seo-automation  network volume: venv, this script, image_server.py, logs
#   /workspace-global  global volume: model files only (it can't hold a venv)
# Logs: /workspace/seo-automation/logs/vllm.log and image.log
set -euo pipefail

APP=/workspace/seo-automation
MODELS=/workspace-global
TEXT_MODEL="$MODELS/Qwen3-8B-AWQ"
IMAGE_MODEL="$MODELS/z-image-turbo"
# Qwen3-8B (~14 GB) + Z-Image Turbo (~20 GB) fit in the A40's 46 GB, so the image
# model stays fully on the GPU. Set to 1 if it runs out of GPU memory.
IMAGE_LOW_VRAM=0
export HF_HOME="$APP/hf"   # any stray downloads go to the normal disk

: "${LLM_API_KEY:?Set LLM_API_KEY in the pod's environment variables}"
: "${IMAGE_API_KEY:?Set IMAGE_API_KEY in the pod's environment variables}"
for dir in "$TEXT_MODEL" "$IMAGE_MODEL"; do
  [ -f "$dir/config.json" ] || [ -f "$dir/model_index.json" ] || {
    echo "$dir is not a complete model folder (no config.json / model_index.json)."; exit 1; }
done

source "$APP/venv/bin/activate"
mkdir -p "$APP/logs"

# 1. Text model first: vLLM reserves its share of GPU memory at startup.
nohup vllm serve "$TEXT_MODEL" \
  --served-model-name article-writer \
  --api-key "$LLM_API_KEY" \
  --max-model-len 32768 \
  --gpu-memory-utilization 0.30 \
  --host 0.0.0.0 --port 8000 \
  > "$APP/logs/vllm.log" 2>&1 &

echo "Waiting for vLLM (loading from the global volume can take a few minutes)..."
until curl -sf http://127.0.0.1:8000/health > /dev/null; do
  if ! pgrep -f "vllm serve" > /dev/null; then
    echo "vLLM stopped. Last lines of $APP/logs/vllm.log:"; tail -n 30 "$APP/logs/vllm.log"; exit 1
  fi
  sleep 5
done
echo "vLLM is up on port 8000."

# 2. Image model in the memory that is left.
cd "$APP"
MODEL_ID="$IMAGE_MODEL" LOW_VRAM="$IMAGE_LOW_VRAM" \
  nohup uvicorn image_server:app --host 0.0.0.0 --port 7860 \
  > "$APP/logs/image.log" 2>&1 &

echo "Waiting for the image server..."
until curl -sf http://127.0.0.1:7860/health > /dev/null; do
  if ! pgrep -f "uvicorn image_server" > /dev/null; then
    echo "Image server stopped. Last lines of $APP/logs/image.log:"; tail -n 30 "$APP/logs/image.log"; exit 1
  fi
  sleep 5
done
echo "Image server is up on port 7860. Both servers are running."
