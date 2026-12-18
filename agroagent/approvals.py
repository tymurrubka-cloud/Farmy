"""Human approval for a spot treatment.

The voice agent writes one file per request and waits. The map page reads
that file and writes the answer. One file per request keeps the two processes
from editing the same document.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from agroagent.env import ROOT

STORE = ROOT / "data" / "approvals"


def create(issue: str, product: str, where: str) -> dict:
    STORE.mkdir(parents=True, exist_ok=True)
    record = {
        "id": uuid.uuid4().hex[:8],
        "issue": _clip(issue),
        "product": _clip(product),
        "where": _clip(where),
        "status": "pending",
        "created": time.time(),
    }
    _write(record)
    return record


def get(approval_id: str) -> dict | None:
    path = _path(approval_id)
    if path is None or not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def list_recent() -> list[dict]:
    if not STORE.is_dir():
        return []
    records = []
    for path in STORE.glob("*.json"):
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    records.sort(key=lambda item: item.get("created", 0), reverse=True)
    return records[:12]


def set_status(approval_id: str, status: str) -> dict | None:
    if status not in {"approved", "denied"}:
        raise ValueError("Status must be approved or denied.")
    record = get(approval_id)
    if record is None:
        return None
    if record["status"] == "pending":
        record["status"] = status
        record["answered"] = time.time()
        _write(record)
    return record


def wait(approval_id: str, timeout: float = 50) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        record = get(approval_id)
        if record is None:
            raise RuntimeError("The approval request disappeared.")
        if record["status"] != "pending":
            return record
        time.sleep(1)
    record = get(approval_id)
    if record is None:
        raise RuntimeError("The approval request disappeared.")
    return record


def _write(record: dict) -> None:
    path = STORE / f"{record['id']}.json"
    path.write_text(json.dumps(record), encoding="utf-8")


def _path(approval_id: str) -> Path | None:
    if not approval_id or any(char not in "0123456789abcdef" for char in approval_id):
        return None
    return STORE / f"{approval_id}.json"


def _clip(value: str, limit: int = 400) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]
