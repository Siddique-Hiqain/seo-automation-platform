import httpx
from app.core.config import settings
from app.providers.llm.base import LLMProvider


class OpenRouterProvider(LLMProvider):

    API_URL = (
        "https://openrouter.ai/api/v1/chat/completions"
    )

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> str:

        headers = {
            "Authorization": (
                f"Bearer {settings.openrouter_api_key}"
            ),
            "Content-Type": "application/json",
        }

        payload = {
            "model": settings.llm_model,
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
            "temperature": 0.2,
            "max_completion_tokens": 10000,
            "response_format": {
                "type": "json_object"
            },
            "include_reasoning": False,
        }

        try:
            response = httpx.post(
                self.API_URL,
                headers=headers,
                json=payload,
                timeout=180.0,
            )

            response.raise_for_status()

        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"OpenRouter request failed: {exc}"
            ) from exc

        data = response.json()

        # OpenRouter can return HTTP 200 with an error object in the
        # body (bad model slug, rate limit on the routed provider,
        # etc.), which raise_for_status() does not catch.
        if isinstance(data, dict) and data.get("error"):
            error = data["error"]
            message = (
                error.get("message")
                if isinstance(error, dict)
                else error
            )
            raise RuntimeError(
                f"OpenRouter returned an error: {message}"
            )

        try:
            choice = data["choices"][0]
            message = choice["message"]
            content = message.get("content")

        except (
            KeyError,
            IndexError,
            TypeError,
        ) as exc:
            raise RuntimeError(
                f"OpenRouter returned an unexpected response: {data}"
            ) from exc

        if not content:
            finish_reason = choice.get("finish_reason")
            model = data.get("model", settings.llm_model)

            # Reasoning-style models sometimes place their output in a
            # 'reasoning' field and leave 'content' empty.
            if message.get("reasoning"):
                raise RuntimeError(
                    f"OpenRouter model '{model}' returned reasoning but "
                    "no content; set include_reasoning or choose a "
                    "non-reasoning model."
                )

            if finish_reason == "length":
                raise RuntimeError(
                    f"OpenRouter model '{model}' hit the token limit "
                    "before producing output (finish_reason=length); "
                    "raise max_completion_tokens or pick another model."
                )

            raise RuntimeError(
                f"OpenRouter model '{model}' returned an empty "
                f"response (finish_reason={finish_reason})."
            )

        return content.strip()