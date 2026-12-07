"""What survives a page reload: login sessions, the user's screen state, the history of checks and questions.

Files under data/store (not in git):
  sessions.json                       token -> {user, exp}
  users/<user>/state.json             tab, language, AI choice, chat, the open check
  users/<user>/checks/<id>.json       one check: plan reading, findings, improvement ...
  users/<user>/checks/<id>_*.png      the plan, the marked plan, the improved plan

On Streamlit Community Cloud the disk lives as long as the app container: it survives reloads and
sleeping tabs, but a redeploy or a reboot of the app clears it.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "data" / "store"
SESSION_DAYS = 14
_lock = threading.Lock()


def _safe(name: str) -> str:
    return re.sub(r"[^a-z0-9_.-]", "_", name.lower())[:64] or "_"


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    os.replace(tmp, path)


# ---- sessions --------------------------------------------------------------------

def new_session(user: str) -> str:
    token = secrets.token_urlsafe(24)
    with _lock:
        s = _read(ROOT / "sessions.json", {})
        now = time.time()
        s = {k: v for k, v in s.items() if v.get("exp", 0) > now}
        s[token] = {"user": user, "exp": now + SESSION_DAYS * 86400}
        _write(ROOT / "sessions.json", s)
    return token


def user_for(token: str | None) -> str | None:
    if not token:
        return None
    v = _read(ROOT / "sessions.json", {}).get(token)
    if v and v.get("exp", 0) > time.time():
        return v["user"]
    return None


def drop_session(token: str | None) -> None:
    if not token:
        return
    with _lock:
        s = _read(ROOT / "sessions.json", {})
        if s.pop(token, None) is not None:
            _write(ROOT / "sessions.json", s)


# ---- screen state ----------------------------------------------------------------

def _udir(user: str) -> Path:
    return ROOT / "users" / _safe(user)


def load_state(user: str) -> dict:
    return _read(_udir(user) / "state.json", {})


def save_state(user: str, state: dict) -> None:
    with _lock:
        _write(_udir(user) / "state.json", state)


# ---- checks ------------------------------------------------------------------------

def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def save_check(user: str, cid: str, record: dict, images: dict[str, bytes] | None = None) -> None:
    d = _udir(user) / "checks"
    with _lock:
        _write(d / f"{cid}.json", record)
        for name, data in (images or {}).items():
            if data:
                (d / f"{cid}_{name}.png").write_bytes(data)


def load_check(user: str, cid: str) -> dict | None:
    d = _udir(user) / "checks"
    rec = _read(d / f"{_safe(cid)}.json", None)
    if rec is None:
        return None
    rec["images"] = {}
    for p in d.glob(f"{_safe(cid)}_*.png"):
        rec["images"][p.stem.split("_", 1)[1]] = p.read_bytes()
    return rec


def image(user: str, cid: str, name: str) -> bytes | None:
    p = _udir(user) / "checks" / f"{_safe(cid)}_{name}.png"
    return p.read_bytes() if p.exists() else None


def list_checks(user: str) -> list[dict]:
    """Short records, newest first."""
    out = []
    for p in (_udir(user) / "checks").glob("*.json"):
        r = _read(p, None)
        if r:
            out.append({k: r.get(k) for k in ("id", "ts", "file_name", "building", "klass", "counts", "model", "summary", "improved_counts")})
    return sorted(out, key=lambda r: r.get("ts") or 0, reverse=True)


def delete_check(user: str, cid: str) -> None:
    d = _udir(user) / "checks"
    with _lock:
        for p in d.glob(f"{_safe(cid)}*"):
            p.unlink(missing_ok=True)
