"""PRIVATE access to the local NYU CTF Bench checkout (backend-only).

Reads the dataset index JSON that nyuctf.CTFDataset uses (e.g.
development_dataset.json). Assumption to verify on the real checkout: each
entry has a "path" relative to the index file's folder, and that folder holds
challenge.json (with "flag") and, for server challenges, docker-compose.yml.

Nothing from here may reach the UI, the DB, the agent prompt or an export.
"""
from __future__ import annotations

import json
from pathlib import Path


class PrivateChallengeStore:
    def __init__(self, dataset_json: Path | None):
        self.dataset_json = dataset_json
        self._index: dict | None = None

    @property
    def available(self) -> bool:
        return self.dataset_json is not None and self.dataset_json.is_file()

    def _load(self) -> dict:
        if self._index is None:
            data = json.loads(self.dataset_json.read_text(encoding="utf-8"))  # type: ignore[union-attr]
            self._index = data if isinstance(data, dict) else {}
        return self._index

    def challenge_dir(self, challenge_id: str) -> Path | None:
        if not self.available:
            return None
        entry = self._load().get(challenge_id)
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            return None
        base = self.dataset_json.parent.resolve()  # type: ignore[union-attr]
        path = (base / entry["path"]).resolve()
        if base not in path.parents or not path.is_dir():
            return None
        return path

    def expected_flag(self, challenge_id: str) -> str | None:
        directory = self.challenge_dir(challenge_id)
        if directory is None:
            return None
        try:
            meta = json.loads((directory / "challenge.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        flag = meta.get("flag") if isinstance(meta, dict) else None
        return flag if isinstance(flag, str) and flag else None

    def compose_file(self, challenge_id: str) -> Path | None:
        directory = self.challenge_dir(challenge_id)
        if directory is None:
            return None
        for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            if (directory / name).is_file():
                return directory / name
        return None
