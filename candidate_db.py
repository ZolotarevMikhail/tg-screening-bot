# -*- coding: utf-8 -*-
"""SQLite-база кандидатов — дубль карточек для отчётности.

База не должна ломать сценарий: bot.py глотает её сбои с warning.
SQL — только параметризованный «?» (правило CLAUDE.md).
Время — московское (потребитель = Михаил).
"""

import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

ФАЙЛ_БАЗЫ = "кандидаты.db"
ЗОНА_ВРЕМЕНИ = ZoneInfo("Europe/Moscow")

СОЗДАНИЕ = """CREATE TABLE IF NOT EXISTS candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dt TEXT NOT NULL,
    tg_id INTEGER,
    tg_name TEXT,
    username TEXT,
    outcome TEXT NOT NULL,
    vacancy_answer TEXT,
    answers TEXT
)"""


def сейчас_москва() -> str:
    """Московское время в ISO."""
    return datetime.now(ЗОНА_ВРЕМЕНИ).isoformat(timespec="seconds")


def init_db(path: str = ФАЙЛ_БАЗЫ) -> None:
    """Создаёт базу и таблицу, если их ещё нет."""
    соединение = sqlite3.connect(path)
    try:
        with соединение:
            соединение.execute(СОЗДАНИЕ)
    finally:
        соединение.close()


def последние(
    лимит: int = 10, путь: str = ФАЙЛ_БАЗЫ
) -> list[tuple]:
    """Последние записи для админ-списка: (id, dt, имя, юзернейм, исход)."""
    соединение = sqlite3.connect(путь)
    try:
        курсор = соединение.execute(
            "SELECT id, dt, tg_name, username, outcome "
            "FROM candidates ORDER BY id DESC LIMIT ?",
            (лимит,),
        )
        return курсор.fetchall()
    finally:
        соединение.close()


def записать_кандидата(
    тг_ид: int,
    тг_имя: str,
    юзернейм: str,
    исход: str,
    ответ_вакансии: str,
    ответы: dict | None = None,
    путь: str = ФАЙЛ_БАЗЫ,
) -> int:
    """Добавляет кандидата; возвращает его id в базе."""
    соединение = sqlite3.connect(путь)
    try:
        with соединение:
            курсор = соединение.execute(
                "INSERT INTO candidates (dt, tg_id, tg_name, username, "
                "outcome, vacancy_answer, answers) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    сейчас_москва(),
                    тг_ид,
                    тг_имя,
                    юзернейм,
                    исход,
                    ответ_вакансии,
                    json.dumps(ответы or {}, ensure_ascii=False),
                ),
            )
        return курсор.lastrowid
    finally:
        соединение.close()
