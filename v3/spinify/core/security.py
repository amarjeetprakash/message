"""Security helpers: safe file staging, phone masking, escaping, owner guard."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Optional

from .config import get_settings


def escape_html(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def mask_phone(phone: Optional[str], enabled: bool = True) -> str:
    if not phone:
        return "Unknown"
    p = str(phone).strip()
    if not enabled or len(p) <= 6:
        return p
    return f"{p[:4]}••••{p[-3:]}"


def is_owner(user_id: Optional[int]) -> bool:
    owner_id = get_settings().owner_id
    return bool(owner_id and user_id is not None and int(user_id) == int(owner_id))


def sanitize_filename(name: str, max_len: int = 80) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "file").strip("._")
    return (cleaned or "file")[:max_len]


def resolve_safe_staged_path(raw_path: Optional[str], user_id: int, base_dir: Path) -> Optional[Path]:
    """
    Ensure a user-staged media/PFP path lives strictly inside `<base_dir>/<user_id>/`
    to prevent path traversal or cross-user file access.
    """
    if not raw_path:
        return None
    try:
        base = (base_dir / str(int(user_id))).resolve()
        candidate = Path(raw_path).resolve()
        candidate.relative_to(base)
        return candidate
    except (ValueError, OSError):
        return None


def make_user_stage_dir(base_dir: Path, user_id: int) -> Path:
    target = (base_dir / str(int(user_id))).resolve()
    target.mkdir(parents=True, exist_ok=True)
    return target
