"""Text LLM served from our own GPU through an OpenAI-compatible API.

Works with vLLM, SGLang, llama.cpp server or Ollama: anything that serves
POST {LLM_API_URL}/chat/completions. The answer is streamed, because the RunPod
HTTP proxy drops a request that sends nothing back for about 100 seconds, and a
long article takes longer than that to write.
"""

import json
import re

import httpx

from app.core.config import settings
from app.providers.llm.base import LLMProvider

# Some models print their reasoning inline before the answer.
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class SelfHostedLLMProvider(LLMProvider):

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        if not settings.llm_api_url or not settings.llm_model:
            raise RuntimeError(
                "The LLM server is not configured. Set LLM_API_URL and LLM_MODEL."
            )

        url = settings.llm_api_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if settings.llm_api_key:
            headers["Authorization"] = f"Bearer {settings.llm_api_key}"

        payload = {
            "model": settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": settings.llm_max_tokens,
            "response_format": {"type": "json_object"},
            # Qwen3-style models: answer directly instead of thinking first.
            # Servers and models that don't know this field ignore it.
            "chat_template_kwargs": {"enable_thinking": False},
            "stream": True,
        }

        timeout = httpx.Timeout(
            connect=30.0,
            read=float(settings.llm_read_timeout_seconds),
            write=30.0,
            pool=30.0,
        )

        try:
            with httpx.stream(
                "POST",
                url,
                headers=headers,
                json=payload,
                timeout=timeout,
                trust_env=False,
            ) as response:
                if response.status_code != 200:
                    response.read()
                    raise RuntimeError(
                        f"LLM server returned {response.status_code}: "
                        f"{response.text[:500]}"
                    )
                content, finish_reason, saw_reasoning = read_stream(
                    response.iter_lines()
                )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"LLM server request failed: {exc}") from exc

        content = _THINK_BLOCK.sub("", content).strip()

        if not content:
            if finish_reason == "length":
                raise RuntimeError(
                    f"LLM model '{settings.llm_model}' hit the token limit before "
                    "producing output; raise LLM_MAX_TOKENS or the server's "
                    "--max-model-len."
                )
            if saw_reasoning:
                raise RuntimeError(
                    f"LLM model '{settings.llm_model}' returned reasoning but no "
                    "answer; use a non-thinking (Instruct) model."
                )
            raise RuntimeError(
                f"LLM model '{settings.llm_model}' returned an empty response "
                f"(finish_reason={finish_reason})."
            )

        return content


def read_stream(lines) -> tuple[str, str | None, bool]:
    """Joins an OpenAI-style server-sent-event stream.

    Returns the answer text, the finish reason, and whether the model sent
    reasoning text (which is not part of the answer).
    """
    parts: list[str] = []
    finish_reason = None
    saw_reasoning = False

    for line in lines:
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[len("data:"):].strip()
        if data == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except ValueError:
            continue

        if isinstance(chunk, dict) and chunk.get("error"):
            error = chunk["error"]
            message = error.get("message") if isinstance(error, dict) else error
            raise RuntimeError(f"LLM server returned an error: {message}")

        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                parts.append(delta["content"])
            if delta.get("reasoning_content") or delta.get("reasoning"):
                saw_reasoning = True
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]

    return "".join(parts), finish_reason, saw_reasoning
