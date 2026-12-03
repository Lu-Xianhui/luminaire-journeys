"""本地照片资料库状态。

旅程本身仍保存在照片目录的 ``.travel_log_index.json`` 中；这里仅保存最近
打开过的目录和当前目录，让应用重启后可以回到上次的位置。
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)
_state_lock = threading.RLock()
_MAX_RECENT = 8


def _blank_state() -> dict:
    return {"version": 1, "active_source": "", "recent_sources": []}


def load_library_state(state_file: Path) -> dict:
    """读取应用状态；损坏时备份并安全恢复。"""
    state_file = Path(state_file)
    with _state_lock:
        if not state_file.exists():
            return _blank_state()
        try:
            with state_file.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            logger.warning("本地资料库状态损坏，将恢复默认值: %s", exc)
            _backup(state_file)
            return _blank_state()

        if not isinstance(raw, dict):
            _backup(state_file)
            return _blank_state()

        recent = raw.get("recent_sources", [])
        if not isinstance(recent, list):
            recent = []
        recent = [str(Path(item)) for item in recent if isinstance(item, str) and item.strip()]
        active = raw.get("active_source", "")
        return {
            "version": 1,
            "active_source": str(active) if isinstance(active, str) else "",
            "recent_sources": list(dict.fromkeys(recent))[:_MAX_RECENT],
        }


def remember_source(state_file: Path, source: Path) -> dict:
    """把一个有效目录设为当前资料库，并原子写入状态文件。"""
    source = Path(source).expanduser().resolve()
    if not source.is_dir():
        raise ValueError("照片资料库目录不存在")

    state_file = Path(state_file)
    with _state_lock:
        state = load_library_state(state_file)
        source_text = str(source)
        if state.get("active_source") == source_text and state.get("recent_sources", [None])[0] == source_text:
            return state
        recent = [source_text] + [item for item in state["recent_sources"] if item != source_text]
        state.update(
            {
                "active_source": source_text,
                "recent_sources": recent[:_MAX_RECENT],
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        _save(state_file, state)
        return state


def valid_recent_sources(state_file: Path) -> list[str]:
    """只返回当前仍可访问的最近目录。"""
    state = load_library_state(state_file)
    valid: list[str] = []
    for item in state["recent_sources"]:
        try:
            if Path(item).is_dir():
                valid.append(item)
        except OSError:
            continue
    return valid


def choose_source(state_file: Path, requested: str | None = None) -> Path | None:
    """验证显式目录，或在请求未指定目录时恢复最近资料库。

    ``requested is not None`` 表示调用方明确提供了 ``source``。这时即使
    值为空、路径不存在或不可访问，也不能静默改用上次打开的资料库；否则
    一个失效的旧链接或写请求可能会读写到完全不同的旅程。
    """
    if requested is not None:
        requested_text = str(requested).strip()
        candidates = [requested_text] if requested_text else []
    else:
        state = load_library_state(state_file)
        candidates = []
        if state.get("active_source"):
            candidates.append(state["active_source"])
        candidates.extend(state.get("recent_sources", []))

    for item in dict.fromkeys(candidates):
        try:
            path = Path(item).expanduser().resolve()
            if path.is_dir():
                return path
        except (OSError, ValueError):
            continue
    return None


def _save(state_file: Path, state: dict) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.with_suffix(state_file.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, state_file)


def _backup(state_file: Path) -> None:
    if not state_file.exists():
        return
    backup = state_file.with_suffix(state_file.suffix + ".bak")
    try:
        shutil.copy2(state_file, backup)
    except OSError as exc:
        logger.warning("资料库状态备份失败: %s", exc)
