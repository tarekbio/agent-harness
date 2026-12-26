"""The review queue: readings the guards would not write but a person might. One JSON line each.

Adding and deciding read the whole file and write it back, so both hold a lock on a file beside it.
The new content replaces the old in one step: a crash leaves the old queue or the new one, never half.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
except ImportError:  # Windows
    import msvcrt

    def _lock(fd: int) -> None:
        while True:
            try:
                return msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError:
                time.sleep(0.02)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


class ReviewQueue:
    def __init__(self, path: str | Path = "data/review.jsonl") -> None:
        self.path = Path(path)

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(f"{self.path}.lock", os.O_RDWR | os.O_CREAT, 0o644)
        try:
            _lock(fd)
            try:
                yield
            finally:
                _unlock(fd)
        finally:
            os.close(fd)

    def _all(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _save(self, items: list[dict]) -> None:
        tmp = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}")
        try:
            with open(tmp, "x", encoding="utf-8") as f:
                f.write("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def add(self, task: dict, reading: dict, reason: str) -> str:
        item = {"id": uuid.uuid4().hex[:8], "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": "open",
                "task": task, "reading": reading, "reason": reason}
        with self._locked():
            self._save([*self._all(), item])
        return item["id"]

    def list(self, status: str | None = "open") -> list[dict]:
        return [i for i in self._all() if status is None or i["status"] == status]

    def decide(self, item_id: str, approve: bool, note: str = "") -> dict:
        with self._locked():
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
