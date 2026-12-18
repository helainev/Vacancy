#!/usr/bin/env python3
"""
Парсер удалённых вакансий (DS, ML, Python) по нескольким источникам:
- HeadHunter (api.hh.ru + поддержка HH_TOKEN / hh.key)
- Работа России (opendata.trudvsem.ru)
- Remote OK (remoteok.com/api)
- Хабр Карьера (RSS)
- Python.org Jobs (RSS)
- We Work Remotely (RSS)

Функции:
- Фильтр недоступных локаций и визовых ограничений (US citizen, W-2, East Coast-based, on-site и т.д.)
- Флаг --no-tg: сбор вакансий в vacancies.db и vacancies_requirements.jsonl без отправки в Telegram
- Флаг --reset-db: очистка базы перед запуском
- Флаг --test-tg: проверка отправки тестового сообщения в Telegram

uv run python vacancy_parser_tg.py --reset-db --no-tg
python3 vacancy_parser_tg.py --test-tg
python3 vacancy_parser_tg.py --test-tg --test-msg "Проверка связи с ботом"
python3 vacancy_parser_tg.py --reset-db --no-tg
"""

import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import List
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


BASE_DIR = Path(__file__).resolve().parent
LOG_FILE = BASE_DIR / "parser.log"
REQUIREMENTS_FILE = BASE_DIR / "vacancies_requirements.jsonl"
DB_PATH = Path(os.getenv("VACANCIES_DB_PATH", str(BASE_DIR / "vacancies.db")))
REQUEST_TIMEOUT = 25


def setup_logging() -> logging.Logger:
    log_formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(log_formatter)
    root_logger.addHandler(console_handler)

    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(log_formatter)
    root_logger.addHandler(file_handler)

    return logging.getLogger(__name__)


logger = setup_logging()


class Config:
    def __init__(self, key_file: Path = BASE_DIR / "tg.key"):
        self.key_file = key_file
        self.telegram_bot_token = ""
        self.telegram_chat_id = ""
        self.telegram_url = ""
        self._load_tg_key()

    def _load_tg_key(self) -> None:
        if not self.key_file.exists():
            logger.warning("Файл %s не найден. Отправка в Telegram отключена.", self.key_file)
            return

        lines = [
            line.strip()
            for line in self.key_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if len(lines) < 3:
            raise ValueError(
                f"Файл {self.key_file} должен содержать 3 непустые строки: "
                "1) telegram_bot_token, 2) telegram_chat_id, 3) telegram_url"
            )

        self.telegram_bot_token = lines[0]
        self.telegram_chat_id = lines[1]
        self.telegram_url = lines[2]

        if "{token}" in self.telegram_url:
            self.telegram_url = self.telegram_url.format(token=self.telegram_bot_token)
        elif self.telegram_url.rstrip("/").endswith("api.telegram.org"):
            self.telegram_url = (
                f"{self.telegram_url.rstrip('/')}/bot{self.telegram_bot_token}/sendMessage"
            )


def load_hh_token() -> str:
    env_token = os.getenv("HH_TOKEN", "").strip()
    if env_token:
        return env_token
    hh_key_file = BASE_DIR / "hh.key"
    if hh_key_file.exists():
        return hh_key_file.read_text(encoding="utf-8").strip()
    return ""


config = Config()
HH_TOKEN = load_hh_token()


def create_http_session() -> requests.Session:
    session = requests.Session()
    retry_strategy = Retry(
        total=3,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json, application/xml, text/xml, */*",
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    })
    return session


http_session = create_http_session()

TITLE_KEYWORDS = (
    "python",
    "data scientist",
    "data science",
    "machine learning",
    "ml engineer",
    "ml-инженер",
    "ml разработчик",
    "ml-разработчик",
    "deep learning",
    "nlp",
    "computer vision",
    "llm",
    "ai engineer",
    "ии-инженер",
    "аналитик данных",
)

EXCLUDE_KEYWORDS = (
    "преподаватель",
    "репетитор",
    "наставник",
    "куратор",
    "автор курса",
    "1с",
    "outreach",
    "coordinator",
    "sales",
    "recruiter",
)

# Стоп-фразы в описании/требованиях, означающие жёсткую привязку к другой стране, гражданству или офису
INELIGIBLE_LOCATION_MARKERS = (
    "us citizen",
    "u.s. citizen",
    "citizenship required",
    "security clearance",
    "work on a w-2",
    "w-2 basis",
    "w2 only",
    "authorized to work in the us",
    "authorized to work in the united states",
    "east coast-based",
    "west coast-based",
    "us only",
    "usa only",
    "must be located in the us",
    "must reside in the us",
    "based in the usa or latam",
    "on-site, 6-month internship",
    "on-site in hyderabad",
    "in-person interviews are required",
    "barcelona-based",
)


@dataclass
class Vacancy:
    source: str
    title: str
    company: str
    url: str
    salary: str = "Не указана"
    location: str = "Удалённо"
    requirements: str = ""
    description: str = ""
    tags: str = ""

    @property
    def clean_url(self) -> str:
        return self.url.split("?")[0].rstrip("/").lower()

    @property
    def uid(self) -> str:
        norm_key = f"{self.title.strip().lower()}|{self.company.strip().lower()}"
        return hashlib.sha256(norm_key.encode("utf-8")).hexdigest()


# ==============================================================================
# ХРАНИЛИЩЕ ДЛЯ ДЕДУПЛИКАЦИИ И ЗАПИСЬ ТРЕБОВАНИЙ
# ==============================================================================
class VacancyStorage:
    def __init__(self, db_path: Path = DB_PATH):
        self.conn = sqlite3.connect(str(db_path))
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


def save_vacancy_requirements(vacancy: Vacancy, file_path: Path = REQUIREMENTS_FILE) -> None:
    record = {
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "uid": vacancy.uid,
        "source": vacancy.source,
        "title": vacancy.title,
        "company": vacancy.company,
        "salary": vacancy.salary,
        "location": vacancy.location,
        "url": vacancy.url,
        "tags": vacancy.tags,
        "requirements": vacancy.requirements,
        "description": vacancy.description,
    }
    with file_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ==============================================================================
# ОТПРАВЩИК В TELEGRAM
# ==============================================================================
class TelegramNotifier:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled

    def send_telegram_message(self, message: str) -> str:
        if not self.enabled:
            logger.info("[NO-TG] %s", message.replace("\n", " | "))
            return '{"ok": true, "no_tg": true}'

        if not config.telegram_url or not config.telegram_chat_id:
            logger.info("[DRY RUN] %s", message.replace("\n", " | "))
            return '{"ok": true, "dry_run": true}'

        logging.debug("Sending message to Telegram: %s", message)
        payload = json.dumps({
            "chat_id": config.telegram_chat_id,
            "text": message,
        }).encode("utf-8")

        req = urllib.request.Request(
            config.telegram_url,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
            return response.read().decode("utf-8")

    def notify_vacancy(self, vacancy: Vacancy) -> bool:
        message = (
            f"[{vacancy.source}] {vacancy.title}\n"
            f"Компания: {vacancy.company}\n"
            f"Зарплата: {vacancy.salary}\n"
            f"Локация: {vacancy.location}\n"
            f"Ссылка: {vacancy.url}"
        )
        try:
            self.send_telegram_message(message)
            return True
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                retry_after = 5
                try:
                    body = json.loads(exc.read().decode("utf-8"))
                    retry_after = body.get("parameters", {}).get("retry_after", 5)
                except Exception:
                    pass
                logger.warning("Telegram rate limit (429), ждём %s сек...", retry_after)
                time.sleep(retry_after)
                try:
                    self.send_telegram_message(message)
                    return True
                except Exception as retry_exc:
                    logger.error("Повторная отправка в Telegram не удалась: %s", retry_exc)
                    return False
            logger.error("HTTP ошибка Telegram (%s): %s", exc.code, exc.reason)
            return False
        except Exception as exc:
            logger.error("Не удалось отправить сообщение в Telegram: %s", exc)
            return False


# ==============================================================================
# ФИЛЬТРАЦИЯ ПО СТЕКУ И ДОСТУПНОСТИ ЛОКАЦИИ
# ==============================================================================
def is_relevant(title: str) -> bool:
    title_lower = title.lower()
    if any(bad in title_lower for bad in EXCLUDE_KEYWORDS):
        return False
    return any(good in title_lower for good in TITLE_KEYWORDS)


def is_location_eligible(title: str, location: str, description: str) -> bool:
    """Отсекает вакансии с требованием гражданства США, W-2, релокации или работы в офисе другой страны."""
    combined = f"{title} {location} {description}".lower()
    for marker in INELIGIBLE_LOCATION_MARKERS:
        if marker in combined:
            logger.info("Отсеяно по фильтру локации ('%s'): %s", marker, title)
            return False
    return True


def clean_html(raw_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw_html or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def extract_requirements_block(text: str) -> str:
    if not text:
        return ""
    patterns = [
        r"(?:требования|ожидаем от вас|что нужно знать|навыки|requirements|what we expect|qualifications)[:\s-]+(.{50,1500})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return match.group(1).strip()
    return text[:1500]


# ==============================================================================
# ПАРСЕРЫ ИСТОЧНИКОВ
# ==============================================================================
def fetch_hh() -> List[Vacancy]:
    results: List[Vacancy] = []
    queries = ("Python", "Data Scientist", "Machine Learning")
    headers = {
        "HH-User-Agent": "VacancyParser/1.0 (polmast2@gmail.com)",
        "User-Agent": "VacancyParser/1.0 (polmast2@gmail.com)",
        "Accept": "application/json",
    }
    if HH_TOKEN:
        headers["Authorization"] = f"Bearer {HH_TOKEN}"

    for query in queries:
        try:
            params = {
                "text": query,
                "schedule": "remote",
                "per_page": 50,
            }
            resp = requests.get(
                "https://api.hh.ru/vacancies",
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            )
            if resp.status_code in (400, 403):
                logger.warning(
                    "HH вернул %s для '%s': %s",
                    resp.status_code,
                    query,
                    resp.text[:250],
                )
                break
            resp.raise_for_status()
            for item in resp.json().get("items", []):
                title = item.get("name", "")
                if not is_relevant(title):
                    continue
                company = item.get("employer", {}).get("name", "Не указана")
                url = item.get("alternate_url", "")
                snippet = item.get("snippet") or {}
                req_text = clean_html(snippet.get("requirement", ""))
                resp_text = clean_html(snippet.get("responsibility", ""))
                full_desc = f"Требования: {req_text}\nОбязанности: {resp_text}".strip()

                if not is_location_eligible(title, "Удалённо", full_desc):
                    continue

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
                        requirements=req_text,
                        description=full_desc,
                    )
                )
            time.sleep(0.4)
        except Exception as exc:
            logger.warning("Ошибка парсинга HH (%s): %s", query, exc)
    logger.info("HeadHunter: найдено %d релевантных вакансий", len(results))
    return results


def fetch_trudvsem() -> List[Vacancy]:
    results: List[Vacancy] = []
    for kw in ("Python", "Data Scientist", "Machine Learning"):
        try:
            resp = http_session.get(
                "https://opendata.trudvsem.ru/api/v1/vacancies",
                params={"text": kw, "limit": 50},
                timeout=(10, 45),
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
                duty = clean_html(str(v.get("duty", "")))
                qual = clean_html(str(v.get("requirement", {}).get("qualification", "")))

                if not is_location_eligible(title, "Удалённо (РФ)", f"{qual} {duty}"):
                    continue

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
                        requirements=qual or extract_requirements_block(duty),
                        description=duty,
                    )
                )
        except Exception as exc:
            logger.warning("Ошибка парсинга Работа России (%s): %s", kw, exc)
    logger.info("Работа России: найдено %d релевантных вакансий", len(results))
    return results


def fetch_remoteok() -> List[Vacancy]:
    results: List[Vacancy] = []
    try:
        resp = http_session.get(
            "https://remoteok.com/api",
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        for item in data[1:]:
            title = item.get("position", "")
            if not is_relevant(title):
                continue
            company = item.get("company", "Unknown")
            url = item.get("url", "")
            tags = ", ".join(item.get("tags", []))
            desc = clean_html(item.get("description", ""))
            loc = item.get("location") or "Worldwide"

            if not is_location_eligible(title, loc, desc):
                continue

            s_min = item.get("salary_min")
            s_max = item.get("salary_max")
            salary_str = f"${s_min} – ${s_max}" if (s_min and s_max) else "Не указана"

            results.append(
                Vacancy(
                    source="Remote OK",
                    title=title,
                    company=company,
                    url=url,
                    salary=salary_str,
                    location=loc,
                    tags=tags,
                    requirements=extract_requirements_block(desc),
                    description=desc,
                )
            )
    except Exception as exc:
        logger.warning("Ошибка парсинга Remote OK: %s", exc)
    logger.info("Remote OK: найдено %d релевантных вакансий", len(results))
    return results


def fetch_rss_feed(source_name: str, rss_url: str, default_location: str) -> List[Vacancy]:
    results: List[Vacancy] = []
    try:
        resp = http_session.get(rss_url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item"):
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = clean_html(item.findtext("description") or "")
            if not raw_title or not link:
                continue
            if not is_relevant(raw_title):
                continue
            if not is_location_eligible(raw_title, default_location, desc):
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
                    requirements=extract_requirements_block(desc),
                    description=desc,
                )
            )
    except Exception as exc:
        logger.warning("Ошибка парсинга RSS %s (%s): %s", source_name, rss_url, exc)
    logger.info("%s: найдено %d релевантных вакансий", source_name, len(results))
    return results


# ==============================================================================
# РЕЖИМ ТЕСТИРОВАНИЯ TELEGRAM И ОСНОВНОЙ ПАЙПЛАЙН
# ==============================================================================
def run_telegram_test(custom_message: str) -> int:
    logger.info("Запуск режима тестирования Telegram (без парсинга сайтов)...")
    if not config.telegram_url or not config.telegram_chat_id:
        logger.error("Файл tg.key не загружен или пуст. Проверьте наличие файла в папке скрипта.")
        return 1

    notifier = TelegramNotifier(enabled=True)
    try:
        response_text = notifier.send_telegram_message(custom_message)
        logger.info("Успешно! Ответ Telegram API: %s", response_text)
        return 0
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        logger.error("Ошибка HTTP %s (%s): %s", exc.code, exc.reason, error_body)
        return 1
    except Exception as exc:
        logger.error("Ошибка при отправке тестового сообщения: %s", exc)
        return 1


def run_pipeline(no_tg: bool = False, reset_db: bool = False) -> None:
    if reset_db and DB_PATH.exists():
        DB_PATH.unlink()
        logger.info("База дедупликации %s очищена (--reset-db).", DB_PATH)

    storage = VacancyStorage(DB_PATH)
    notifier = TelegramNotifier(enabled=not no_tg)
    all_vacancies: List[Vacancy] = []

    if no_tg:
        logger.info("Запуск сбора вакансий в режиме --no-tg (без отправки в Telegram)...")
    else:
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
        if notifier.notify_vacancy(vac):
            storage.mark_seen(vac)
            save_vacancy_requirements(vac)
            new_count += 1
            if not no_tg:
                time.sleep(0.5)

    storage.close()
    action_label = "Сохранено (без отправки в Telegram)" if no_tg else "Отправлено"
    logger.info(
        "Готово. %s новых уникальных вакансий: %d. Требования сохранены в %s",
        action_label,
        new_count,
        REQUIREMENTS_FILE,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Парсер удалённых вакансий DS/ML/Python с отправкой в Telegram."
    )
    parser.add_argument(
        "--no-tg",
        action="store_true",
        help="Собирать вакансии в vacancies.db и vacancies_requirements.jsonl без отправки в Telegram.",
    )
    parser.add_argument(
        "--reset-db",
        action="store_true",
        help="Очистить vacancies.db перед сбором, чтобы заново выгрузить текущие вакансии в JSONL.",
    )
    parser.add_argument(
        "--test-tg",
        action="store_true",
        help="Режим тестирования: отправить одно тестовое сообщение в Telegram и выйти.",
    )
    parser.add_argument(
        "--test-msg",
        type=str,
        default="Тестовое сообщение от парсера вакансий: связь с Telegram работает!",
        help="Свой текст для тестового сообщения (используется вместе с --test-tg).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.test_tg:
        sys.exit(run_telegram_test(args.test_msg))
    run_pipeline(no_tg=args.no_tg, reset_db=args.reset_db)
