#!/usr/bin/env python3
"""

Парсер удалённых вакансий (DS, ML, Python) по нескольким источникам:
- HeadHunter (api.hh.ru)
- Работа России (opendata.trudvsem.ru)
- Remote OK (remoteok.com/api)
- Хабр Карьера (RSS)
- Python.org Jobs (RSS)
- We Work Remotely (RSS)

Функции:
- Фильтрация по ключевым словам (DS / ML / Python / LLM) и стоп-словам
- Двойная дедупликация в SQLite (по очищенному URL и SHA-256 хэшу "название + компания")
- Отправка новых вакансий в Telegram с обработкой лимитов (HTTP 429)
- Режим тестового прогона (DRY RUN), если не задан TG_BOT_TOKEN
"""

import hashlib
import html
import logging
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import List

import requests

# ==============================================================================
# КОНФИГУРАЦИЯ (через переменные окружения или значения по умолчанию)
# ==============================================================================
TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN")
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "YOUR_TELEGRAM_CHAT_ID")
HH_TOKEN = os.getenv("HH_TOKEN", "")  # Опционально: токен приложения hh.ru

DB_PATH = os.getenv("VACANCIES_DB_PATH", "vacancies.db")
REQUEST_TIMEOUT = 15

# Ключевые слова для отбора вакансий (в нижнем регистре)
INCLUDE_KEYWORDS = (
    "python",
    "data scientist",
    "data science",
    "machine learning",
    "ml engineer",
    "ml-инженер",
    "deep learning",
    "nlp",
    "computer vision",
    "llm",
    "ai engineer",
    "аналитик данных",
)

# Стоп-слова для отсева нерелевантных позиций
EXCLUDE_KEYWORDS = (
    "преподаватель",
    "репетитор",
    "наставник",
    "куратор",
    "автор курса",
    "1с",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) VacancyParserBot/1.0 (+https://github.com/local)",
    "Accept": "application/json, application/xml, text/xml, */*",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


@dataclass
class Vacancy:
    source: str
    title: str
    company: str
    url: str
    salary: str = "Не указана"
    location: str = "Удалённо"

    @property
    def clean_url(self) -> str:
        return self.url.split("?")[0].rstrip("/").lower()

    @property
    def uid(self) -> str:
        """Уникальный хэш по нормализованному названию и компании."""
        norm_key = f"{self.title.strip().lower()}|{self.company.strip().lower()}"
        return hashlib.sha256(norm_key.encode("utf-8")).hexdigest()


# ==============================================================================
# ХРАНИЛИЩЕ ДЛЯ ДЕДУПЛИКАЦИИ (SQLite)
# ==============================================================================
class VacancyStorage:
    def __init__(self, db_path: str = DB_PATH):
        self.conn = sqlite3.connect(db_path)
        self._init_db()

    def _init_db(self) -> None:
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_vacancies (
                    uid TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    url TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_urls (
                    clean_url TEXT PRIMARY KEY
                )
                """
            )

    def is_new(self, vacancy: Vacancy) -> bool:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT 1 FROM seen_vacancies WHERE uid = ? UNION SELECT 1 FROM seen_urls WHERE clean_url = ?",
            (vacancy.uid, vacancy.clean_url),
        )
        return cur.fetchone() is None

    def mark_seen(self, vacancy: Vacancy) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO seen_vacancies (uid, source, title, company, url)
                VALUES (?, ?, ?, ?, ?)
                """,
                (vacancy.uid, vacancy.source, vacancy.title, vacancy.company, vacancy.url),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO seen_urls (clean_url) VALUES (?)",
                (vacancy.clean_url,),
            )

    def close(self) -> None:
        self.conn.close()


# ==============================================================================
# ФИЛЬТРАЦИЯ И ОЧИСТКА ТЕКСТА
# ==============================================================================
def is_relevant(title: str, extra_text: str = "") -> bool:
    text = f"{title} {extra_text}".lower()
    if any(bad in text for bad in EXCLUDE_KEYWORDS):
        return False
    return any(good in text for good in INCLUDE_KEYWORDS)


def clean_html(raw_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw_html or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


# ==============================================================================
# ПАРСЕРЫ ИСТОЧНИКОВ
# ==============================================================================
def fetch_hh() -> List[Vacancy]:
    """1. HeadHunter API (api.hh.ru) — удалённые вакансии РФ/СНГ."""
    results: List[Vacancy] = []
    queries = ("Python developer", "Data Scientist", "Machine Learning")
    headers = HEADERS.copy()
    if HH_TOKEN:
        headers["Authorization"] = f"Bearer {HH_TOKEN}"

    for query in queries:
        try:
            params = {
                "text": query,
                "schedule": "remote",
                "per_page": 50,
                "order_by": "publication_time",
            }
            resp = requests.get(
                "https://api.hh.ru/vacancies",
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            for item in resp.json().get("items", []):
                title = item.get("name", "")
                if not is_relevant(title):
                    continue
                company = item.get("employer", {}).get("name", "Не указана")
                url = item.get("alternate_url", "")
                sal = item.get("salary")
                salary_str = "Не указана"
                if sal:
                    s_from = sal.get("from")
                    s_to = sal.get("to")
                    curr = sal.get("currency", "")
                    if s_from and s_to:
                        salary_str = f"{s_from} – {s_to} {curr}"
                    elif s_from:
                        salary_str = f"от {s_from} {curr}"
                    elif s_to:
                        salary_str = f"до {s_to} {curr}"
                results.append(
                    Vacancy(
                        source="HeadHunter",
                        title=title,
                        company=company,
                        url=url,
                        salary=salary_str,
                        location="Удалённо (РФ/СНГ)",
                    )
                )
            time.sleep(0.3)
        except Exception as exc:
            logger.warning("Ошибка парсинга HH (%s): %s", query, exc)
    return results


def fetch_trudvsem() -> List[Vacancy]:
    """2. Работа России (opendata.trudvsem.ru) — открытый REST API без ключа."""
    results: List[Vacancy] = []
    for kw in ("Python", "Data Scientist", "Machine Learning"):
        try:
            resp = requests.get(
                "https://opendata.trudvsem.ru/api/v1/vacancies",
                params={"text": kw, "limit": 50},
                headers=HEADERS,
                timeout=REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            vacancies = resp.json().get("results", {}).get("vacancies", [])
            for entry in vacancies:
                v = entry.get("vacancy", {})
                schedule = str(v.get("schedule", "")).lower()
                if "удален" not in schedule and "дистанц" not in schedule:
                    continue
                title = v.get("job-name", "")
                if not is_relevant(title):
                    continue
                company = v.get("company", {}).get("name", "Не указана")
                url = v.get("vac_url", "")
                s_min = v.get("salary_min")
                s_max = v.get("salary_max")
                salary_str = "Не указана"
                if s_min and s_max:
                    salary_str = f"{s_min} – {s_max} RUB"
                elif s_min:
                    salary_str = f"от {s_min} RUB"
                results.append(
                    Vacancy(
                        source="Работа России",
                        title=title,
                        company=company,
                        url=url,
                        salary=salary_str,
                        location="Удалённо (РФ)",
                    )
                )
        except Exception as exc:
            logger.warning("Ошибка парсинга Работа России (%s): %s", kw, exc)
    return results


def fetch_remoteok() -> List[Vacancy]:
    """3. Remote OK (remoteok.com/api) — зарубежный JSON API без ключа."""
    results: List[Vacancy] = []
    try:
        resp = requests.get(
            "https://remoteok.com/api",
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        for item in data[1:]:  # первый элемент в API — юридическое уведомление
            title = item.get("position", "")
            tags = " ".join(item.get("tags", []))
            if not is_relevant(title, tags):
                continue
            company = item.get("company", "Unknown")
            url = item.get("url", "")
            s_min = item.get("salary_min")
            s_max = item.get("salary_max")
            salary_str = f"${s_min} – ${s_max}" if (s_min and s_max) else "Не указана"
            loc = item.get("location") or "Worldwide"
            results.append(
                Vacancy(
                    source="Remote OK",
                    title=title,
                    company=company,
                    url=url,
                    salary=salary_str,
                    location=loc,
                )
            )
    except Exception as exc:
        logger.warning("Ошибка парсинга Remote OK: %s", exc)
    return results


def fetch_rss_feed(source_name: str, rss_url: str, default_location: str) -> List[Vacancy]:
    """4. Универсальный парсер RSS-лент (Хабр Карьера, Python.org, We Work Remotely)."""
    results: List[Vacancy] = []
    try:
        resp = requests.get(rss_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item"):
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = clean_html(item.findtext("description") or "")
            if not raw_title or not link:
                continue
            if not is_relevant(raw_title, desc[:300]):
                continue

            company = source_name
            title = raw_title
            if ": " in raw_title and source_name == "We Work Remotely":
                company, title = raw_title.split(": ", 1)
            elif " — " in raw_title:
                title, company = raw_title.rsplit(" — ", 1)

            results.append(
                Vacancy(
                    source=source_name,
                    title=title.strip(),
                    company=company.strip(),
                    url=link,
                    location=default_location,
                )
            )
    except Exception as exc:
        logger.warning("Ошибка парсинга RSS %s (%s): %s", source_name, rss_url, exc)
    return results


# ==============================================================================
# ОТПРАВКА В TELEGRAM
# ==============================================================================
def send_telegram_message(vacancy: Vacancy) -> bool:
    if not TG_BOT_TOKEN or TG_BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN":
        logger.info(
            "[DRY RUN] %s | %s (%s) -> %s",
            vacancy.source,
            vacancy.title,
            vacancy.company,
            vacancy.url,
        )
        return True

    api_url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    text = (
        f"<b>[{html.escape(vacancy.source)}]</b> {html.escape(vacancy.title)}\n"
        f"🏢 <b>Компания:</b> {html.escape(vacancy.company)}\n"
        f"💰 <b>Зарплата:</b> {html.escape(vacancy.salary)}\n"
        f"🌍 <b>Локация:</b> {html.escape(vacancy.location)}\n"
        f"🔗 <a href=\"{html.escape(vacancy.url)}\">Открыть вакансию</a>"
    )
    payload = {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(api_url, json=payload, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 429:
            retry_after = resp.json().get("parameters", {}).get("retry_after", 5)
            logger.warning("Telegram rate limit, ждём %s сек...", retry_after)
            time.sleep(retry_after)
            resp = requests.post(api_url, json=payload, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return True
    except Exception as exc:
        logger.error("Не удалось отправить сообщение в Telegram: %s", exc)
        return False


# ==============================================================================
# ОСНОВНОЙ ПАЙПЛАЙН
# ==============================================================================
def run_pipeline() -> None:
    storage = VacancyStorage(DB_PATH)
    all_vacancies: List[Vacancy] = []

    logger.info("Запуск сбора вакансий...")
    all_vacancies.extend(fetch_hh())
    all_vacancies.extend(fetch_trudvsem())
    all_vacancies.extend(fetch_remoteok())

    rss_sources = [
        (
            "Хабр Карьера",
            "https://career.habr.com/vacancies/rss?remote=true&q=python",
            "Удалённо (РФ)",
        ),
        (
            "Хабр Карьера (ML/DS)",
            "https://career.habr.com/vacancies/rss?remote=true&q=machine+learning",
            "Удалённо (РФ)",
        ),
        (
            "Python.org Jobs",
            "https://www.python.org/jobs/feed/rss/",
            "Remote / Worldwide",
        ),
        (
            "We Work Remotely",
            "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
            "Remote / Worldwide",
        ),
    ]
    for name, url, loc in rss_sources:
        all_vacancies.extend(fetch_rss_feed(name, url, loc))

    logger.info("Всего кандидатов после первичной фильтрации: %d", len(all_vacancies))

    new_count = 0
    for vac in all_vacancies:
        if not storage.is_new(vac):
            continue
        if send_telegram_message(vac):
            storage.mark_seen(vac)
            new_count += 1
            time.sleep(0.5)

    storage.close()
    logger.info("Готово. Отправлено новых уникальных вакансий: %d", new_count)


if __name__ == "__main__":
    run_pipeline()
