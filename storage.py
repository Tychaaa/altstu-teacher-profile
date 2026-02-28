from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from models import MentionItem, PersonCandidate, ProfileResult, ScheduleItem, SourceRecord


class SQLiteRepository:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cursor = self.conn.cursor()
        cursor.executescript(
            """
            CREATE TABLE IF NOT EXISTS persons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query_fio TEXT NOT NULL,
                fio TEXT,
                department TEXT,
                position TEXT,
                email TEXT,
                phone TEXT,
                room TEXT,
                confidence_score REAL,
                confidence_label TEXT,
                source_url TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS schedule_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id INTEGER NOT NULL,
                item_date TEXT,
                item_time TEXT,
                discipline TEXT,
                group_name TEXT,
                room TEXT,
                item_format TEXT,
                source_url TEXT,
                FOREIGN KEY(person_id) REFERENCES persons(id)
            );

            CREATE TABLE IF NOT EXISTS mentions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id INTEGER NOT NULL,
                title TEXT,
                mention_date TEXT,
                url TEXT,
                snippet TEXT,
                FOREIGN KEY(person_id) REFERENCES persons(id)
            );

            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id INTEGER NOT NULL,
                source_name TEXT,
                url TEXT,
                fetched_at TEXT,
                success INTEGER,
                error TEXT,
                FOREIGN KEY(person_id) REFERENCES persons(id)
            );

            CREATE TABLE IF NOT EXISTS fetch_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query_fio TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT
            );
            """
        )
        self.conn.commit()

    def save_result(self, result: ProfileResult) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        cursor = self.conn.cursor()

        person = result.best_person or PersonCandidate(fio=result.query_fio)
        cursor.execute(
            """
            INSERT INTO persons (
                query_fio, fio, department, position, email, phone, room,
                confidence_score, confidence_label, source_url, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.query_fio,
                person.fio,
                person.department,
                person.position,
                person.email,
                person.phone,
                person.room,
                result.confidence_score,
                result.confidence_label,
                person.source_url,
                now,
            ),
        )
        person_id = int(cursor.lastrowid)

        for item in result.schedule_items:
            cursor.execute(
                """
                INSERT INTO schedule_items (
                    person_id, item_date, item_time, discipline, group_name, room, item_format, source_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    person_id,
                    item.date,
                    item.time,
                    item.discipline,
                    item.group_name,
                    item.room,
                    item.format,
                    item.source_url,
                ),
            )

        for mention in result.mentions:
            cursor.execute(
                """
                INSERT INTO mentions (person_id, title, mention_date, url, snippet)
                VALUES (?, ?, ?, ?, ?)
                """,
                (person_id, mention.title, mention.date, mention.url, mention.snippet),
            )

        for source_record in result.source_records:
            cursor.execute(
                """
                INSERT INTO sources (person_id, source_name, url, fetched_at, success, error)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    person_id,
                    source_record.source_name,
                    source_record.url,
                    source_record.fetched_at.isoformat(timespec="seconds"),
                    1 if source_record.success else 0,
                    source_record.error,
                ),
            )

        self.conn.commit()
        return person_id

    def save_run(self, query_fio: str, started_at: datetime, status: str, error: str = "") -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO fetch_runs (query_fio, started_at, finished_at, status, error)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                query_fio,
                started_at.isoformat(timespec="seconds"),
                datetime.now().isoformat(timespec="seconds"),
                status,
                error,
            ),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
