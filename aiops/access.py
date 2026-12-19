"""Who may read what. A document is visible when the person holds at least one of its access tags."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class User:
    id: str
    name: str
    tags: frozenset[str]
    role: str = "client"
    title: str = ""


def load_users(path: Path) -> dict[str, User]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        uid: User(uid, u["name"], frozenset(u["tags"]), u.get("role", "client"), u.get("title", ""))
        for uid, u in raw.items()
    }


def allowed(user_tags: Iterable[str], doc_access: Iterable[str]) -> bool:
    return bool(set(user_tags) & set(doc_access))
