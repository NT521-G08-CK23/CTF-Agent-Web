"""PRIVATE access to the local NYU CTF Bench checkout (backend-only).

Same layout nyuctf.CTFDataset / CTFChallenge use: the index JSON maps
challenge id -> {"path": <relative to the index folder>, ...}; that folder holds
challenge.json with "flag", "box" (server host on the ctfnet network),
"internal_port" and "compose" (true when docker-compose.yml must be started).

Nothing from here may reach the UI, the DB, an export or the agent's RunSpec
(except box/port, which the agent needs to connect).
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

    def _meta(self, challenge_id: str) -> dict | None:
        directory = self.challenge_dir(challenge_id)
        if directory is None:
            return None
        try:
            meta = json.loads((directory / "challenge.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return meta if isinstance(meta, dict) else None

    def expected_flag(self, challenge_id: str) -> str | None:
        flag = (self._meta(challenge_id) or {}).get("flag")
        return flag if isinstance(flag, str) and flag else None

    def server(self, challenge_id: str) -> tuple[str | None, int | None]:
        """(box, internal_port) the agent connects to inside the ctfnet network."""
        meta = self._meta(challenge_id) or {}
        box, port = meta.get("box"), meta.get("internal_port")
        try:
            port = int(port) if port is not None else None
        except (TypeError, ValueError):
            port = None
        return (box if isinstance(box, str) and box else None), port

    def compose_file(self, challenge_id: str) -> Path | None:
        """docker-compose.yml, only for challenges whose challenge.json says compose=true."""
        meta = self._meta(challenge_id)
        if not meta or not meta.get("compose"):
            return None
        directory = self.challenge_dir(challenge_id)
        for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            if directory is not None and (directory / name).is_file():
                return directory / name
        return None
