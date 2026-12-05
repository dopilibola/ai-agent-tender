"""Remove downloaded lot files after a while (default 30 days), so the phone's disk does not fill up.

Each lot keeps its files in its own folder (data/lots/<lot>/, data/lot_chat/<source>-<id>/). A folder is
removed when nothing in it has changed for `keep_days`. Only the files go: the lot, its AI analysis and
the chat history stay in the database, and the chat downloads a file again if it is opened later.
"""

from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

log = logging.getLogger(__name__)


def _newest_mtime(folder: Path) -> float:
    newest = folder.stat().st_mtime
    for p in folder.rglob("*"):
        try:
            newest = max(newest, p.stat().st_mtime)
        except OSError:  # removed meanwhile
            continue
    return newest


def purge_old_lot_files(roots: list[Path], *, keep_days: int, now: float | None = None) -> dict:
    """Delete lot folders under `roots` untouched for `keep_days`; returns {"removed": n, "freed_mb": x}."""
    cutoff = (now or time.time()) - keep_days * 86400
    removed, freed = 0, 0
    for root in roots:
        if not root.is_dir():
            continue
        for folder in root.iterdir():
            if not folder.is_dir() or folder.is_symlink():
                continue
            try:
                if _newest_mtime(folder) >= cutoff:
                    continue
                size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink())
                shutil.rmtree(folder)
            except OSError as e:
                log.warning("lot_files.purge_failed", extra={"folder": str(folder), "err": str(e)[:200]})
                continue
            removed += 1
            freed += size
    result = {"removed": removed, "freed_mb": round(freed / 1_048_576, 1)}
    log.info("lot_files.purged", extra={"keep_days": keep_days, **result})
    return result
