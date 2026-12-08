"""Turn a local image path into a public https URL Instagram can download."""
import os
from pathlib import Path

from .config import ROOT


def public_url(path: Path, cfg: dict) -> str:
    host = cfg["images"]["host"]
    rel = path.relative_to(ROOT).as_posix()
    if host == "github_raw":
        repo = os.environ.get("GITHUB_REPOSITORY")  # set by GitHub Actions, e.g. owner/name
        branch = os.environ.get("GITHUB_REF_NAME", "main")
        if not repo:
            raise SystemExit("GITHUB_REPOSITORY is not set; run inside GitHub Actions or set it")
        return f"https://raw.githubusercontent.com/{repo}/{branch}/{rel}"
    if host == "base_url":
        return cfg["images"]["base_url"].rstrip("/") + "/" + rel
    raise SystemExit(f"Unknown images.host: {host}")
