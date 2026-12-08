"""サンプル取引先の投入（取引先が 0 件のときのみ）。"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import func, select

from app.config import Settings
from app.db import session_scope
from app.models import Counterparty

log = logging.getLogger(__name__)


def seed_counterparties(settings: Settings, force: bool = False) -> int:
    path = Path(settings.fixtures_dir) / "counterparties.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    with session_scope() as s:
        if not force and s.scalar(select(func.count()).select_from(Counterparty)):
            log.info("counterparties already exist; skip seeding")
            return 0
        for item in data:
            s.add(Counterparty(**item))
    log.info("seeded %d counterparties", len(data))
    return len(data)
