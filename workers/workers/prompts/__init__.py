"""File-backed browser prompts shared by the job-application worker."""
import re
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent / "job_application"


def load_browser_prompt(platform: str) -> str:
    slug = re.sub(r"[\s-]+", "_", platform.strip().casefold())
    # Platform metadata must never become an arbitrary filesystem path.
    directory = PROMPT_DIR / "default"
    if re.fullmatch(r"[a-z0-9_]+", slug):
        candidate = PROMPT_DIR / slug
        if candidate.is_dir():
            directory = candidate
    path = directory / "apply.txt"
    prompt = path.read_text(encoding="utf-8").strip()
    if not prompt:
        raise ValueError(f"Empty browser prompt: {path}")
    return prompt
