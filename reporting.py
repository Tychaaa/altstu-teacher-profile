from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from models import ProfileResult
from utils import slugify


def _display(value: str) -> str:
    return value if value else "-"


def _result_to_dict(result: ProfileResult) -> dict:
    person = asdict(result.best_person) if result.best_person else {}
    if person:
        person = {
            "fio": _display(person.get("fio", "")),
            "department": _display(person.get("department", "")),
            "position": _display(person.get("position", "")),
            "email": _display(person.get("email", "")),
            "phone": _display(person.get("phone", "")),
            "room": _display(person.get("room", "")),
            "source_url": _display(person.get("source_url", "")),
        }
    return {
        "query_fio": result.query_fio,
        "confidence_score": round(result.confidence_score, 4),
        "confidence_label": result.confidence_label,
        "person": person,
        "schedule_items": [
            {
                "date": _display(item.date),
                "time": _display(item.time),
                "discipline": _display(item.discipline),
                "group_name": _display(item.group_name),
                "room": _display(item.room),
                "format": _display(item.format),
                "source_url": _display(item.source_url),
            }
            for item in result.schedule_items
        ],
        "mentions": [asdict(item) for item in result.mentions],
        "sources": [
            {
                "source_name": src.source_name,
                "url": src.url,
                "fetched_at": src.fetched_at.isoformat(timespec="seconds"),
                "success": src.success,
                "error": src.error,
            }
            for src in result.source_records
        ],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def print_cli_summary(result: ProfileResult) -> None:
    person = result.best_person
    found = "найден" if person else "не найден"
    print(f"Запрос: {result.query_fio}")
    print(f"Статус: {found}")
    print(f"Уверенность: {result.confidence_label} ({result.confidence_score:.2f})")
    print(f"Расписание: {len(result.schedule_items)} записей")
    print(f"Упоминания: {len(result.mentions)}")
    if person:
        print("---- Профиль ----")
        print(f"ФИО: {_display(person.fio)}")
        print(f"Кафедра: {_display(person.department)}")
        print(f"Должность: {_display(person.position)}")
        print(f"E-mail: {_display(person.email)}")
        print(f"Телефон: {_display(person.phone)}")
        print(f"Кабинет: {_display(person.room)}")


def write_json(result: ProfileResult, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    file_name = f"{slugify(result.query_fio)}_profile.json"
    out_path = out_dir / file_name
    out_path.write_text(json.dumps(_result_to_dict(result), ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def write_html(result: ProfileResult, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    file_name = f"{slugify(result.query_fio)}_profile.html"
    out_path = out_dir / file_name
    person = result.best_person

    if result.schedule_items:
        schedule_rows = "\n".join(
            f"<tr><td>{_display(i.date)}</td><td>{_display(i.time)}</td><td>{_display(i.discipline)}</td><td>{_display(i.group_name)}</td><td>{_display(i.room)}</td></tr>"
            for i in result.schedule_items
        )
    else:
        schedule_rows = "<tr><td colspan='5'>Нет расписания (или преподаватель не ведет пары)</td></tr>"
    if result.mentions:
        mention_rows = "\n".join(
            f"<tr><td>{_display(m.date)}</td><td><a href='{m.url}'>{_display(m.title)}</a></td><td>{_display(m.snippet)}</td></tr>"
            for m in result.mentions
        )
    else:
        mention_rows = "<tr><td colspan='3'>Нет упоминаний в новостях</td></tr>"
    source_rows = "\n".join(
        f"<tr><td>{s.source_name}</td><td><a href='{s.url}'>{s.url}</a></td><td>{'ok' if s.success else 'error'}</td><td>{s.error or ''}</td></tr>"
        for s in result.source_records
    )

    html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <title>Профиль преподавателя</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 24px; }}
    table {{ border-collapse: collapse; width: 100%; margin-bottom: 18px; }}
    th, td {{ border: 1px solid #ddd; padding: 8px; vertical-align: top; }}
    th {{ background: #f4f4f4; text-align: left; }}
    .meta {{ margin-bottom: 12px; }}
  </style>
</head>
<body>
  <h1>Профиль преподавателя</h1>
  <div class="meta">
    <div><b>Запрос:</b> {result.query_fio}</div>
    <div><b>Уверенность:</b> {result.confidence_label} ({result.confidence_score:.2f})</div>
    <div><b>Сформировано:</b> {datetime.now().isoformat(timespec="seconds")}</div>
  </div>
  <h2>Профиль</h2>
  <table>
    <tr><th>Поле</th><th>Значение</th></tr>
    <tr><td>ФИО</td><td>{_display(person.fio) if person else "-"}</td></tr>
    <tr><td>Кафедра</td><td>{_display(person.department) if person else "-"}</td></tr>
    <tr><td>Должность</td><td>{_display(person.position) if person else "-"}</td></tr>
    <tr><td>Email</td><td>{_display(person.email) if person else "-"}</td></tr>
    <tr><td>Телефон</td><td>{_display(person.phone) if person else "-"}</td></tr>
    <tr><td>Кабинет</td><td>{_display(person.room) if person else "-"}</td></tr>
  </table>
  <h2>Расписание</h2>
  <table>
    <tr><th>Дата</th><th>Время</th><th>Дисциплина</th><th>Группа</th><th>Аудитория</th></tr>
    {schedule_rows}
  </table>
  <h2>Упоминания</h2>
  <table>
    <tr><th>Дата</th><th>Заголовок</th><th>Фрагмент</th></tr>
    {mention_rows}
  </table>
  <h2>Источники</h2>
  <table>
    <tr><th>Тип</th><th>URL</th><th>Статус</th><th>Ошибка</th></tr>
    {source_rows}
  </table>
</body>
</html>"""
    out_path.write_text(html, encoding="utf-8")
    return out_path
