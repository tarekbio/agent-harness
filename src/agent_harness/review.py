"""The review queue: readings the guards would not write but a person might. One JSON line each."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path


class ReviewQueue:
    def __init__(self, path: str | Path = "data/review.jsonl") -> None:
        self.path = Path(path)

    def _all(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _save(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")

    def add(self, task: dict, reading: dict, reason: str) -> str:
        items = self._all()
        item = {"id": uuid.uuid4().hex[:8], "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": "open",
                "task": task, "reading": reading, "reason": reason}
        items.append(item)
        self._save(items)
        return item["id"]

    def list(self, status: str | None = "open") -> list[dict]:
        return [i for i in self._all() if status is None or i["status"] == status]

    def decide(self, item_id: str, approve: bool, note: str = "") -> dict:
        items = self._all()
        for i in items:
            if i["id"] == item_id:
                if i["status"] != "open":
                    raise ValueError(f"{item_id} is already {i['status']}")
                i["status"] = "approved" if approve else "rejected"
                i["decided"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                i["note"] = note
                self._save(items)
                return i
        raise KeyError(item_id)
