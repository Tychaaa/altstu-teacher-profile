from __future__ import annotations

import argparse
import logging
from datetime import datetime
from pathlib import Path

from fetcher import CachedHttpClient, HttpSettings
from matcher import choose_best_candidate
from models import ProfileResult
from reporting import print_cli_summary, write_html, write_json
from sources import NewsAdapter, ScheduleAdapter, StaffAdapter
from storage import SQLiteRepository
from utils import load_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build AltGTU teacher profile by FIO")
    parser.add_argument("fio", help="Target teacher full name")
    parser.add_argument("--department", default="", help="Department hint")
    parser.add_argument("--faculty", default="", help="Faculty hint")
    parser.add_argument("--config", default="config.json", help="Config file path")
    parser.add_argument("--out", default="out", help="Output directory")
    parser.add_argument("--db", default="data/app.db", help="SQLite database path")
    parser.add_argument("--refresh", action="store_true", help="Bypass cache and fetch fresh pages")
    parser.add_argument("--log-level", default="INFO", help="Logging level (DEBUG, INFO, WARNING, ERROR)")
    return parser.parse_args()


def build_result(args: argparse.Namespace) -> ProfileResult:
    config = load_config(args.config)
    http_cfg = config.get("http", {})
    settings = HttpSettings(
        timeout_seconds=int(http_cfg.get("timeout_seconds", 15)),
        retries=int(http_cfg.get("retries", 2)),
        user_agent=http_cfg.get("user_agent", "AltGTU-TeacherProfile-MVP/1.0"),
        cache_ttl_hours=int(http_cfg.get("cache_ttl_hours", 24)),
    )
    http_client = CachedHttpClient(settings=settings, raw_cache_dir=Path("data/raw"))
    source_cfg = config.get("sources", {})

    staff_adapter = StaffAdapter(source_cfg.get("staff", {}), http_client)
    schedule_adapter = ScheduleAdapter(source_cfg.get("schedule", {}), http_client)
    news_adapter = NewsAdapter(source_cfg.get("news", {}), http_client)

    candidates, staff_records = staff_adapter.search(args.fio, refresh=args.refresh)
    best, score, label = choose_best_candidate(
        args.fio,
        candidates,
        department=args.department,
        faculty=args.faculty,
    )

    schedule_items, schedule_records = schedule_adapter.search(args.fio, refresh=args.refresh)
    mentions, news_records = news_adapter.search(args.fio, refresh=args.refresh)

    return ProfileResult(
        query_fio=args.fio,
        best_person=best,
        confidence_score=score,
        confidence_label=label,
        schedule_items=schedule_items,
        mentions=mentions,
        source_records=staff_records + schedule_records + news_records,
    )


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    logger = logging.getLogger(__name__)
    repo = SQLiteRepository(args.db)
    started_at = datetime.now()
    try:
        logger.info("Starting profile build for query: %s", args.fio)
        result = build_result(args)
        repo.save_result(result)
        print_cli_summary(result)

        out_dir = Path(args.out)
        json_path = write_json(result, out_dir)
        html_path = write_html(result, out_dir)
        print(f"JSON: {json_path}")
        print(f"HTML: {html_path}")
        repo.save_run(args.fio, started_at, status="ok")
        logger.info("Profile build completed successfully.")
        return 0
    except Exception as exc:
        repo.save_run(args.fio, started_at, status="error", error=str(exc))
        logger.exception("Profile build failed.")
        print(f"Ошибка: {exc}")
        return 1
    finally:
        repo.close()


if __name__ == "__main__":
    raise SystemExit(main())
