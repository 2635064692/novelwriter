"""
UX Prototype Generator Bridge — /v1/images/generations mode.
Drop-in variant of the skill's ux_generator_bridge.py: identical CLI args and
JSON output contract, but uses ImagesGenerationsProvider instead of chat mode.

Use this when the chat-completions gateway times out on long prompt+sketch.
"""
from __future__ import annotations

import json
import sys
import os
import argparse
import base64
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional

sys.path.insert(0, str(Path(__file__).parent))

from images_generations_provider import ImagesGenerationsProvider


def load_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    if config_path is None:
        config_path = Path.home() / ".config" / "ux-prototype-generator" / "config.json"
    else:
        config_path = Path(config_path)
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_image(image_data: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(base64.b64decode(image_data))


def generate_output_path(project_root: str, function_dir: str, variant_name: str) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(project_root) / "ux" / function_dir / f"{timestamp}_{variant_name}.png"


def emit_progress(message: str, data: Optional[Dict[str, Any]] = None) -> None:
    progress = {"type": "progress", "message": message, "timestamp": datetime.now().isoformat()}
    if data:
        progress.update(data)
    print(json.dumps(progress, ensure_ascii=False), flush=True)


def main() -> None:
    if os.name == "nt":
        for stream in (sys.stdout, sys.stderr):
            rec = getattr(stream, "reconfigure", None)
            if callable(rec):
                try:
                    rec(encoding="utf-8")
                except (ValueError, OSError):
                    pass

    parser = argparse.ArgumentParser(description="UX Prototype Generator Bridge (images-generations mode)")
    parser.add_argument("--PROMPT", required=True)
    parser.add_argument("--cd", required=True)
    parser.add_argument("--sketch", default=None)
    parser.add_argument("--function-dir", required=True)
    parser.add_argument("--variant-name", required=True)
    parser.add_argument("--config", default=None)
    args = parser.parse_args()

    result = {"success": False, "generated_images": [], "failed_images": [], "error": None}

    try:
        emit_progress("Loading configuration...")
        config = load_config(args.config)
        emit_progress(
            "Configuration loaded",
            {
                "images_endpoint": (config.get("images_endpoint")
                                    or ImagesGenerationsProvider._derive_endpoint(config.get("endpoint", ""))),
                "model": config.get("model"),
                "with_sketch": bool(config.get("images_with_sketch", False)),
                "size": config.get("size", "1024x1024"),
            },
        )

        sketch_path = None
        if args.sketch:
            sketch_path = Path(args.sketch)
            if not sketch_path.exists():
                raise FileNotFoundError(f"Sketch file not found: {args.sketch}")
            if sketch_path.suffix.lower() not in [".png", ".jpg", ".jpeg"]:
                raise ValueError(f"Unsupported sketch format: {sketch_path.suffix}")
            emit_progress(f"Sketch file validated: {sketch_path.name}")
        else:
            emit_progress("No sketch provided — text-only generation")

        emit_progress("Initializing images-generations provider...")
        provider = ImagesGenerationsProvider(config)
        emit_progress(f"Generating UX prototype for variant: {args.variant_name}")
        emit_progress("Calling /v1/images/generations API...")

        gen = provider.generate(args.PROMPT, str(sketch_path) if sketch_path else None)

        if gen["success"]:
            output_path = generate_output_path(args.cd, args.function_dir, args.variant_name)
            emit_progress(f"Saving generated image to: {output_path}")
            save_image(gen["image_data"], output_path)
            result["generated_images"].append({
                "path": str(output_path),
                "sketch": str(sketch_path) if sketch_path else None,
                "function_dir": args.function_dir,
                "variant_name": args.variant_name,
            })
            emit_progress(f"Image saved successfully: {output_path}")
            result["success"] = True
        else:
            err = gen.get("error", "Unknown error")
            emit_progress(f"Generation failed: {err}", {"level": "error"})
            result["failed_images"].append({
                "sketch": str(sketch_path) if sketch_path else None,
                "error": err,
                "raw_content": gen.get("raw_content", ""),
            })
            result["error"] = err
    except Exception as e:
        result["error"] = str(e)
        emit_progress(f"Error: {e}", {"level": "error"})

    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
