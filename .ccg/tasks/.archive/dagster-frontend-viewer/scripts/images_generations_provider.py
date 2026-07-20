"""
Images Generations API Provider for UX Prototype Generator.
Calls OpenAI-compatible /v1/images/generations (standard image-gen mode).

Differences vs chat_completions_api:
  - Endpoint: /v1/images/generations
  - Payload: {model, prompt, n, size, response_format="b64_json", image?}
  - Response: data[0].b64_json (+ optional revised_prompt)
  - No markdown/base64 extraction needed.

Sketch handling: configurable via config["images_with_sketch"].
  - True  : pass sketch base64 as "image" (gateway must support image reference on this endpoint)
  - False : text-only generation (sketch validated but not sent)
"""
import base64
import requests
from pathlib import Path
from typing import Dict, Any, Optional


class ImagesGenerationsProvider:
    """Provider for OpenAI-compatible /v1/images/generations API."""

    def __init__(self, config: Dict[str, Any]):
        self.endpoint = config.get("images_endpoint") or self._derive_endpoint(config.get("endpoint", ""))
        self.api_key = config.get("api_key", "")
        self.model = config.get("model", "gpt-image-2_1k")
        self.size = config.get("size", "1024x1024")
        self.with_sketch = bool(config.get("images_with_sketch", False))
        self.timeout = int(config.get("timeout", 300))

        if not self.endpoint:
            raise ValueError("Missing 'endpoint' (or 'images_endpoint') in configuration")
        if not self.api_key:
            raise ValueError("Missing 'api_key' in configuration")

    @staticmethod
    def _derive_endpoint(chat_endpoint: str) -> str:
        """Default /v1/chat/completions -> /v1/images/generations (same host)."""
        if not chat_endpoint:
            return ""
        return chat_endpoint.replace("/v1/chat/completions", "/v1/images/generations")

    def encode_image(self, image_path: str) -> str:
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")

    def build_payload(self, prompt: str, image_path: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "n": 1,
            "size": self.size,
            "response_format": "b64_json",
        }
        if self.with_sketch and image_path:
            payload["image"] = self.encode_image(image_path)
        return payload

    def generate(self, prompt: str, image_path: Optional[str] = None) -> Dict[str, Any]:
        try:
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            }
            payload = self.build_payload(prompt, image_path)
            response = requests.post(
                self.endpoint, headers=headers, json=payload, timeout=self.timeout
            )
            response.raise_for_status()
            data = response.json()

            items = data.get("data") or []
            if not items:
                return {
                    "success": False,
                    "error": "No data in images response",
                    "raw_content": str(data)[:2000],
                }

            item = items[0]
            b64 = item.get("b64_json")
            if not b64:
                return {
                    "success": False,
                    "error": "No b64_json in response item",
                    "raw_content": str(item)[:2000],
                }

            return {
                "success": True,
                "image_format": "png",
                "image_data": b64,
                "raw_content": item.get("revised_prompt", "") or str(data)[:500],
            }

        except requests.RequestException as e:
            body = ""
            if e.response is not None:
                try:
                    body = e.response.text[:1000]
                except Exception:
                    body = ""
            return {"success": False, "error": f"API request failed: {e}", "raw_content": body}
        except Exception as e:
            return {"success": False, "error": f"Unexpected error: {e}", "raw_content": ""}
