"""定期実行ワーカー（docker compose の `worker` サービス）。

API とプロセスを分けることで、API をスケールアウトしてもジョブが重複起動しない。
さらに各ジョブは PostgreSQL advisory lock で同時実行を防いでいる。
"""

from __future__ import annotations

import logging
import signal
import time

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import get_settings
from app.db import init_db
from app.ingestion.registry import build_registry
from app.ingestion.service import run_ingestion
from app.logging_setup import setup_logging
from app.notify.notifier import build_notifier
from app.screening.service import run_periodic_screening
from app.seed import seed_counterparties

log = logging.getLogger("app.worker")


def job_ingest_all() -> None:
    s = get_settings()
    notifier = build_notifier(s)
    for fetcher in build_registry(s).values():
        run_ingestion(fetcher, notifier, trigger="SCHEDULED", triggered_by="scheduler")


def job_periodic_screening() -> None:
    s = get_settings()
    r = run_periodic_screening(s, build_notifier(s), trigger="SCHEDULED", triggered_by="scheduler")
    log.info("periodic screening run=%s status=%s deltas=%s", r.run_id, r.status, r.delta_count)


def _wait_for_db(retries: int = 30) -> None:
    for i in range(retries):
        try:
            init_db()
            return
        except Exception as exc:
            log.warning("waiting for database (%d/%d): %s", i + 1, retries, type(exc).__name__)
            time.sleep(2)
    raise RuntimeError("database not available")


def main() -> None:
    s = get_settings()
    setup_logging(s.log_level)
    _wait_for_db()

    if s.seed_counterparties_on_startup:
        seed_counterparties(s)
    if s.run_on_startup:
        log.info("initial run: ingestion + periodic screening")
        job_ingest_all()
        job_periodic_screening()

    sched = BlockingScheduler(timezone=s.scheduler_timezone)
    sched.add_job(job_ingest_all, CronTrigger.from_crontab(s.ingest_cron, timezone=s.scheduler_timezone),
                  id="ingest", max_instances=1, coalesce=True)
    sched.add_job(job_periodic_screening, CronTrigger.from_crontab(s.screening_cron, timezone=s.scheduler_timezone),
                  id="screening", max_instances=1, coalesce=True)
    signal.signal(signal.SIGTERM, lambda *_: sched.shutdown(wait=False))
    log.info("scheduler started ingest_cron='%s' screening_cron='%s' tz=%s", s.ingest_cron, s.screening_cron,
             s.scheduler_timezone)
    sched.start()


if __name__ == "__main__":
    main()
