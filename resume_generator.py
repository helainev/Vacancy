#!/usr/bin/env python3
"""
Генератор адаптированного резюме (в Markdown и Word .docx) и сопроводительного письма
под каждую вакансию из файла vacancies_requirements.jsonl.

Особенности:
- Строгий фактчекинг: запрет LLM дописывать технологии, фреймворки и опыт, которых нет в base_resume.md
- Автоматический выбор языка: русский для РФ/СНГ (Хабр Карьера, HeadHunter, Работа России)
  и английский для зарубежных площадок (Python.org Jobs, We Work Remotely, Remote OK)
- Экспорт результата в Markdown (.md) и Word (.docx) с опциональной вставкой фото (photo.jpg/png)
- Поддержка бэкендов: lmstudio (по умолчанию), ollama, deepseek, openai

Требования:
- python-docx (установка: uv pip install python-docx)

uv run python resume_generator.py --limit 2 --all
python3 resume_generator.py --limit 2
python3 resume_generator.py --limit 3 --notify-tg
python3 resume_generator.py --provider ollama --model qwen2.5-coder:7b
python3 resume_generator.py --provider deepseek
python3 resume_generator.py --provider openai --model gpt-4o-mini
"""

import argparse
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.request

try:
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor
except ImportError:
    print("Ошибка: не установлена библиотека python-docx. Выполните: uv pip install python-docx")
    sys.exit(1)


BASE_DIR = Path(__file__).resolve().parent
REQUIREMENTS_FILE = BASE_DIR / "vacancies_requirements.jsonl"
BASE_RESUME_FILE = BASE_DIR / "base_resume.md"
PROCESSED_STATE_FILE = BASE_DIR / "resume_processed.json"
OUTPUT_DIR = BASE_DIR / "tailored_resumes"
LOG_FILE = BASE_DIR / "resume_generator.log"


DEFAULT_BASE_RESUME = """# ДЕМИН АЛЕКСАНДР ВЛАДИМИРОВИЧ

**Контакты:**
- Телефон: 8-912-754-72-11
- E-mail: polmast2@gmail.com
- GitHub: https://github.com/helainev
- Локация: г. Ижевск (готов к удаленной работе)

**ЖЕЛАЕМАЯ ДОЛЖНОСТЬ:** Data Scientist / Python-разработчик
**Занятость:** Удаленная работа / Гибрид

## ПРОФЕССИОНАЛЬНЫЙ ПРОФИЛЬ
Data Scientist и Python-разработчик с фундаментальным математическим образованием (диплом с отличием, очная аспирантура). Более 25 лет опыта в FinTech (Сбербанк), анализе данных, математическом моделировании рисков и управлении командами.
Ключевая экспертиза: разработка прогностических моделей, сценарное стресс-тестирование, интеграция LLM (GigaChat), построение экспертных систем и классификаторов. Лауреат Государственной премии Удмуртской Республики за создание прогностического программного комплекса (2016). В данный момент углубляю ML/Data Science стек на основном курсе в «Школе 21».

## КЛЮЧЕВЫЕ КОМПЕТЕНЦИИ И НАВЫКИ (STACK)
- **Data Science & ML:** Python (Pandas, NumPy, Matplotlib, Seaborn, LightGBM), классическое машинное обучение, прогнозное моделирование, регрессионный анализ, скоринг.
- **AI & LLM:** Prompt Engineering, интеграция и дообучение больших языковых моделей (GigaChat).
- **Базы данных & Инструменты:** SQL, MS Excel (высший уровень, финансово-математическое моделирование), Project Expert, Альт-Инвест.
- **Смежный ИТ-опыт:** Компьютерное зрение (распознавание УЗИ-снимков), Delphi, C, InterBase, FoxPro.
- **Бизнес-анализ & Менеджмент:** Управление рисками (Risk Management), инвестиционный анализ, управление командами (до 20 человек), Agile, построение бизнес-процессов с нуля.

## ОПЫТ РАБОТЫ

### ФГБОУ ВО «ИжГТУ имени М.Т. Калашникова» | Март 2021 – текущий момент (5 лет)
**Позиция:** Преподаватель Института непрерывного профессионального образования (совместительство)
- **Преподавание FinTech-дисциплин:** Разработал и читаю авторский курс лекций «Учет кредитных операций банка».
- **Развитие Hard Skills:** Перевожу сложные банковские бизнес-процессы, экономические алгоритмы и финансовую терминологию на доступный академический язык.

### Сбербанк России / Удмуртское отделение | 1999 – июль 2026 (27 лет)
**Позиция:** Кредитный инспектор / Data & Risk Analyst / FinTech Expert (последние 5+ лет)
- **Прогнозное моделирование & Big Data:** Разрабатывал и оптимизировал прогностические модели оценки дефолтности клиентов (PD) и прогнозирования денежных потоков (Cash Flow) на основе больших массивов неструктурированных финансовых данных.
- **Математический и статистический анализ:** Проводил сценарное стресс-тестирование крупнейших корпоративных заемщиков (промышленность, АПК, строительство) для принятия решений по финансированию инвестиционных проектов.
- **Управление рисками:** Структурировал сложные сделки и выявлял скрытые триггеры рисков с помощью регрессионного анализа.
- **Ключевой результат:** За счет внедрения точечных математических моделей обеспечил качественный рост портфеля, увеличив лимиты финансирования ключевому клиенту на 15+ млрд рублей при сохранении заданного уровня риска.

**Позиция:** Заместитель руководителя дополнительного офиса (Team Lead)
- С нуля создал, укомплектовал и запустил Центр развития бизнеса для МСБ в Удмуртской Республике.
- Сформировал команду из 15+ сотрудников, выстроил сквозные операционные процессы и обеспечил стабильное выполнение плановых KPI.

**Позиция:** Сотрудник управления развития корпоративного бизнеса
- Оптимизировал управленческие процессы корпоративного блока, внедрял стандарты качества обслуживания, отвечал за бизнес-планирование.

### Удмуртский банк Сбербанка России | 1997 – 1999
**Позиция:** Ведущий инженер-программист
- Самостоятельно разработал и внедрил в промышленную эксплуатацию клиент-серверный программный комплекс для автоматизации кредитования физических лиц (InterBase, Delphi, FoxPro).
- Создал математические модели и экспертные системы для внутреннего риск-менеджмента банка.

### ООО НПФ «НИОТК», г. Ижевск | 1992 – 1997
**Позиция:** Программист-математик → Руководитель лаборатории
- **Computer Vision & Медицина:** Разработал систему распознавания графических изображений (медицинские снимки УЗИ) и алгоритмы классификации данных для ранней диагностики онкологических заболеваний.
- **Data Science в экологии:** Создал программный комплекс для моделирования, прогнозирования и защиты г. Ижевска от паводковых вод. Проект удостоен Государственной премии Удмуртской Республики (2016 г.).
- Разработал внутреннюю автоматизированную систему управления экономикой предприятия.

## ОБРАЗОВАНИЕ
- **2026 – 2027:** АНО «Школа 21» (Сбер) — Углубленное изучение ИТ-инженерии, алгоритмов, Data Science и Python.
- **1994 – 1997:** Очная аспирантура ИжГТУ им. М.Т. Калашникова — Кафедра «Прикладная математика и информатика».
- **1989 – 1994:** ИжГТУ им. М.Т. Калашникова — Специальность: «Прикладная математика», квалификация: Инженер-математик (Диплом с отличием).
- **2000 – 2006:** Российский новый университет (г. Москва) — Специальность: «Финансы и кредит», квалификация: Экономист.

**Дополнительное ИТ-обучение:**
- **2025:** Корпоративный университет Сбербанка — «Работа с LLM GigaChat» (промпт-инжиниринг, интеграция и применение больших языковых моделей).
- **2020:** Корпоративный университет Сбербанка — «Основы искусственного интеллекта».

## ЛИЧНЫЕ КАЧЕСТВА
Системное и аналитическое мышление, высокая скорость освоения сложных ИТ-технологий, способность переводить бизнес-задачи FinTech на язык математических алгоритмов, нацеленность на извлекаемую из данных прибыль (Data-driven подход).
Водительское удосторение: Категория B.
"""


def setup_logging() -> logging.Logger:
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(formatter)
    root.addHandler(sh)

    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(formatter)
    root.addHandler(fh)

    return logging.getLogger(__name__)


logger = setup_logging()


def ensure_base_resume() -> str:
    if not BASE_RESUME_FILE.exists():
        BASE_RESUME_FILE.write_text(DEFAULT_BASE_RESUME.strip() + "\n", encoding="utf-8")
        logger.info("Создан файл базового резюме: %s", BASE_RESUME_FILE)
    return BASE_RESUME_FILE.read_text(encoding="utf-8")


def load_api_key(env_var: str, key_filename: str) -> str:
    val = os.getenv(env_var, "").strip()
    if val:
        return val
    key_path = BASE_DIR / key_filename
    if key_path.exists():
        return key_path.read_text(encoding="utf-8").strip()
    return ""


class LLMClient:
    """Универсальный клиент для OpenAI-совместимых API (LM Studio, Ollama, DeepSeek, OpenAI)."""

    PROVIDERS = {
        "lmstudio": {
            "url": "http://127.0.0.1:1234/v1/chat/completions",
            "default_model": "qwopus3.5-9b-coder-flash-v2",
            "api_key": "lm-studio",
        },
        "ollama": {
            "url": "http://127.0.0.1:11434/v1/chat/completions",
            "default_model": "qwen2.5-coder:7b",
            "api_key": "ollama",
        },
        "deepseek": {
            "url": "https://api.deepseek.com/v1/chat/completions",
            "default_model": "deepseek-chat",
            "env_key": "DEEPSEEK_API_KEY",
            "file_key": "deepseek.key",
        },
        "openai": {
            "url": "https://api.openai.com/v1/chat/completions",
            "default_model": "gpt-4o-mini",
            "env_key": "OPENAI_API_KEY",
            "file_key": "openai.key",
        },
    }

    def __init__(
        self,
        provider: str = "lmstudio",
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 180,
    ):
        if provider not in self.PROVIDERS:
            raise ValueError(f"Неизвестный провайдер: {provider}. Доступны: {list(self.PROVIDERS)}")

        cfg = self.PROVIDERS[provider]
        self.provider = provider
        self.url = base_url or cfg["url"]
        self.model = model or cfg["default_model"]
        self.timeout = timeout

        if "api_key" in cfg:
            self.api_key = cfg["api_key"]
        else:
            self.api_key = load_api_key(cfg["env_key"], cfg["file_key"])
            if not self.api_key:
                raise ValueError(
                    f"Не найден API-ключ для {provider}. Укажите переменную {cfg['env_key']} "
                    f"или создайте файл {cfg['file_key']} в папке скрипта."
                )

    def generate(self, system_prompt: str, user_prompt: str, temperature: float = 0.2) -> str:
        payload = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": 3500,
            "stream": False,
        }).encode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        req = urllib.request.Request(self.url, data=payload, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
            return cleaned


# ==============================================================================
# ЭКСПОРТ MARKDOWN В WORD (.DOCX)
# ==============================================================================
def _add_formatted_runs(paragraph, text: str) -> None:
    parts = re.split(r"(\*\*.*?\*\*)", text)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        else:
            paragraph.add_run(part)


def markdown_to_docx(md_text: str, output_path: Path, photo_path: Optional[Path] = None) -> None:
    doc = Document()

    for section in doc.sections:
        section.top_margin = Inches(0.65)
        section.bottom_margin = Inches(0.65)
        section.left_margin = Inches(0.75)
        section.right_margin = Inches(0.75)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(0x22, 0x22, 0x22)

    accent_color = RGBColor(0x1B, 0x4F, 0x72)
    sub_color = RGBColor(0x2E, 0x40, 0x53)

    photo_inserted = False

    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if not line or line == "---":
            continue

        if line.startswith("# ") and not line.startswith("## "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(4)
            run = p.add_run(line[2:].strip())
            run.bold = True
            run.font.size = Pt(16)
            run.font.color.rgb = accent_color

            if photo_path and photo_path.exists() and not photo_inserted:
                p_img = doc.add_paragraph()
                p_img.paragraph_format.space_after = Pt(6)
                p_img.add_run().add_picture(str(photo_path), width=Inches(1.35))
                photo_inserted = True

        elif line.startswith("## ") and not line.startswith("### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(10)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.keep_with_next = True
            run = p.add_run(line[3:].strip())
            run.bold = True
            run.font.size = Pt(12)
            run.font.color.rgb = accent_color

        elif line.startswith("### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(7)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            run = p.add_run(line[4:].strip())
            run.bold = True
            run.font.size = Pt(11)
            run.font.color.rgb = sub_color

        elif line.startswith("- ") or line.startswith("* "):
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            _add_formatted_runs(p, line[2:].strip())

        else:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.line_spacing = 1.15
            _add_formatted_runs(p, line)

    doc.save(str(output_path))


# ==============================================================================
# СОСТОЯНИЕ, АВТОВЫБОР ЯЗЫКА И СТРОГИЙ ПРОМПТ
# ==============================================================================
def load_processed_uids() -> set:
    if not PROCESSED_STATE_FILE.exists():
        return set()
    try:
        data = json.loads(PROCESSED_STATE_FILE.read_text(encoding="utf-8"))
        return set(data.get("processed_uids", []))
    except Exception:
        return set()


def save_processed_uids(uids: set) -> None:
    PROCESSED_STATE_FILE.write_text(
        json.dumps({"processed_uids": sorted(uids)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_vacancies(limit: int, only_new: bool, processed_uids: set) -> List[Dict[str, Any]]:
    if not REQUIREMENTS_FILE.exists():
        logger.error("Файл %s не найден. Сначала запустите парсер вакансий.", REQUIREMENTS_FILE)
        return []

    records: List[Dict[str, Any]] = []
    with REQUIREMENTS_FILE.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if only_new and rec.get("uid") in processed_uids:
                    continue
                records.append(rec)
            except json.JSONDecodeError:
                continue

    return records[-limit:] if limit > 0 else records


def slugify(text: str, max_len: int = 45) -> str:
    text = re.sub(r"[^a-zA-Zа-яА-Я0-9_-]+", "_", text).strip("_")
    return text[:max_len] or "vacancy"


def detect_target_language(vacancy: Dict[str, Any], force_lang: str) -> str:
    """Определяет язык выходного резюме по площадке (или берёт принудительный из --lang)."""
    if force_lang in ("ru", "en"):
        return force_lang

    source = vacancy.get("source", "").lower()
    en_sources = ("python.org", "we work remotely", "remote ok")
    if any(src in source for src in en_sources):
        return "en"

    ru_sources = ("хабр", "headhunter", "работа россии")
    if any(src in source for src in ru_sources):
        return "ru"

    title = vacancy.get("title", "")
    has_cyrillic = bool(re.search(r"[а-яА-ЯёЁ]", title))
    return "ru" if has_cyrillic else "en"


def build_prompts(base_resume: str, vacancy: Dict[str, Any], target_lang: str) -> tuple[str, str]:
    if target_lang == "en":
        lang_rule = (
            "1. LANGUAGE: Write both the tailored resume and the cover letter strictly in professional English "
            "(the job is from an international board). Translate Russian job titles, degrees, and achievements accurately "
            "(e.g., 'State Prize of the Udmurt Republic', 'Sberbank Corporate University', 'School 21')."
        )
    else:
        lang_rule = (
            "1. ЯЗЫК ОТВЕТА: Составь и адаптированное резюме, и сопроводительное письмо СТРОГО НА РУССКОМ ЯЗЫКЕ "
            "(оставляя в оригинале только названия языков и библиотек из исходного резюме: Python, Pandas, NumPy, LightGBM, SQL, GigaChat)."
        )

    system_prompt = (
        "Ты — строгий карьерный редактор и технический рекрутер в области Data Science и Python. "
        "Твоя задача — адаптировать резюме кандидата под целевую вакансию и написать сопроводительное письмо БЕЗ ЕДИНОЙ ВЫДУМКИ.\n"
        "ЖЕЛЕЗНЫЕ ПРАВИЛА (НАРУШЕНИЕ ЗАПРЕЩЕНО):\n"
        f"{lang_rule}\n"
        "2. ЗАПРЕТ НА ВЫДУМАННЫЕ ТЕХНОЛОГИИ: Категорически запрещено добавлять в резюме или письмо названия библиотек, "
        "фреймворков, протоколов и инструментов, которых НЕТ в тексте исходного резюме! "
        "В частности, НЕЛЬЗЯ приписывать кандидату GraphQL, LangGraph, LangChain, CrewAI, FastAPI, Django, Flask, PyTorch, "
        "Kafka, Airflow, Docker, Kubernetes, AWS, GCP, pytest или 'опыт построения production AI-агентов', если их нет в исходном резюме.\n"
        "3. РАЗРЕШЁННЫЙ СТЕК КАНДИДАТА (используй только его): Python (Pandas, NumPy, Matplotlib, Seaborn, LightGBM), "
        "машинное обучение, прогнозное моделирование, регрессионный анализ, скоринг, сценарное стресс-тестирование, "
        "Prompt Engineering, интеграция и дообучение LLM (GigaChat), SQL, MS Excel, Computer Vision (распознавание УЗИ-снимков), "
        "клиент-серверная разработка (Delphi, C, InterBase, FoxPro), управление командами до 20 человек, Agile.\n"
        "4. КАК АДАПТИРОВАТЬ ЧЕСТНО: Не меняй названия реальных должностей кандидата. Переставь акценты в разделе «Профессиональный профиль» "
        "и порядок пунктов в навыках и опыте так, чтобы релевантные реальные достижения кандидата (математическое моделирование рисков, "
        "рост портфеля на +15 млрд руб., Госпремия УР за прогностическое ПО, интеграция LLM GigaChat, обучение в «Школе 21» Сбера) "
        "находились наверху. Если в вакансии требуется технология, которой нет в базе (например, LangGraph или FastAPI), в письме можно "
        "честно написать о быстром освоении смежного стека в рамках текущего обучения в «Школе 21», но не выдавать её за прошлый опыт.\n"
        "5. Сохрани все реальные контакты, даты, места работы и образование.\n"
        "6. Верни ответ строго в формате с двумя разделителями:\n"
        "===RESUME===\n"
        "<текст адаптированного резюме в Markdown>\n"
        "===COVER_LETTER===\n"
        "<текст сопроводительного письма>"
    )

    user_prompt = (
        f"### ИСХОДНОЕ РЕЗЮМЕ КАНДИДАТА (ЕДИНСТВЕННЫЙ ИСТОЧНИК ФАКТОВ):\n{base_resume}\n\n"
        f"### ЦЕЛЕВАЯ ВАКАНСИЯ:\n"
        f"- Источник: {vacancy.get('source', '')}\n"
        f"- Должность: {vacancy.get('title', '')}\n"
        f"- Компания: {vacancy.get('company', '')}\n"
        f"- Зарплата: {vacancy.get('salary', '')}\n"
        f"- Локация: {vacancy.get('location', '')}\n"
        f"- Ссылка: {vacancy.get('url', '')}\n"
        f"- Требования:\n{vacancy.get('requirements', '')}\n"
        f"- Полное описание:\n{vacancy.get('description', '')[:3000]}\n"
    )
    return system_prompt, user_prompt


def parse_llm_output(raw_text: str) -> tuple[str, str]:
    if "===RESUME===" in raw_text and "===COVER_LETTER===" in raw_text:
        part1 = raw_text.split("===RESUME===", 1)[1]
        resume_text, cover_text = part1.split("===COVER_LETTER===", 1)
        return resume_text.strip(), cover_text.strip()
    return raw_text.strip(), "Не удалось автоматически отделить сопроводительное письмо. См. resume.md."


def find_photo_file() -> Optional[Path]:
    for name in ("photo.jpg", "photo.jpeg", "photo.png", "avatar.jpg", "avatar.png"):
        candidate = BASE_DIR / name
        if candidate.exists():
            return candidate
    return None


def send_tg_notification(summary_text: str) -> None:
    tg_key = BASE_DIR / "tg.key"
    if not tg_key.exists():
        return
    lines = [l.strip() for l in tg_key.read_text(encoding="utf-8").splitlines() if l.strip()]
    if len(lines) < 3:
        return
    token, chat_id, url = lines[0], lines[1], lines[2]
    if "{token}" in url:
        url = url.format(token=token)
    elif url.rstrip("/").endswith("api.telegram.org"):
        url = f"{url.rstrip('/')}/bot{token}/sendMessage"

    payload = json.dumps({"chat_id": chat_id, "text": summary_text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
    except Exception as exc:
        logger.warning("Не удалось отправить уведомление о генерации в Telegram: %s", exc)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Генератор адаптированного резюме (DOCX + MD) и сопроводительного письма без выдуманного стека."
    )
    parser.add_argument(
        "--provider",
        choices=["lmstudio", "ollama", "deepseek", "openai"],
        default="lmstudio",
        help="Провайдер LLM (по умолчанию: lmstudio на http://127.0.0.1:1234)",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Имя модели (по умолчанию для lmstudio: qwopus3.5-9b-coder-flash-v2)",
    )
    parser.add_argument(
        "--url",
        type=str,
        default=None,
        help="Свой URL эндпоинта /v1/chat/completions",
    )
    parser.add_argument(
        "--lang",
        choices=["auto", "ru", "en"],
        default="auto",
        help="Язык резюме: auto (ru для РФ, en для зарубежных площадок), ru или en",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Сколько последних вакансий обработать за один запуск (по умолчанию: 5)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Игнорировать историю resume_processed.json и перегенерировать заново",
    )
    parser.add_argument(
        "--notify-tg",
        action="store_true",
        help="Отправлять готовое сопроводительное письмо в Telegram (через tg.key)",
    )
    args = parser.parse_args()

    base_resume = ensure_base_resume()
    processed_uids = set() if args.all else load_processed_uids()
    vacancies = load_vacancies(limit=args.limit, only_new=not args.all, processed_uids=processed_uids)
    photo_path = find_photo_file()

    if not vacancies:
        logger.info("Новых необработанных вакансий в %s нет.", REQUIREMENTS_FILE)
        return 0

    try:
        client = LLMClient(provider=args.provider, model=args.model, base_url=args.url)
    except Exception as exc:
        logger.error("Ошибка инициализации LLM-клиента: %s", exc)
        return 1

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    logger.info(
        "Запуск генерации резюме (%s / %s, язык: %s). Вакансий в очереди: %d",
        client.provider,
        client.model,
        args.lang,
        len(vacancies),
    )

    generated_count = 0
    for idx, vac in enumerate(vacancies, start=1):
        title = vac.get("title", "Без названия")
        company = vac.get("company", "Компания")
        source = vac.get("source", "source")
        uid = vac.get("uid", "")
        target_lang = detect_target_language(vac, args.lang)

        logger.info("[%d/%d] Обработка (%s): %s (%s)", idx, len(vacancies), target_lang.upper(), title, company)
        sys_prompt, usr_prompt = build_prompts(base_resume, vac, target_lang)

        try:
            t0 = time.time()
            raw_reply = client.generate(sys_prompt, usr_prompt)
            elapsed = time.time() - t0

            resume_md, cover_md = parse_llm_output(raw_reply)
            date_prefix = datetime.now().strftime("%Y%m%d_%H%M")
            folder_name = f"{date_prefix}_{target_lang}_{slugify(source, 15)}_{slugify(title, 35)}"
            vac_dir = OUTPUT_DIR / folder_name
            vac_dir.mkdir(parents=True, exist_ok=True)

            (vac_dir / "resume.md").write_text(resume_md + "\n", encoding="utf-8")
            (vac_dir / "cover_letter.md").write_text(cover_md + "\n", encoding="utf-8")
            markdown_to_docx(resume_md, vac_dir / "resume.docx", photo_path=photo_path)
            markdown_to_docx(cover_md, vac_dir / "cover_letter.docx")

            (vac_dir / "vacancy_info.json").write_text(
                json.dumps(vac, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            if uid:
                processed_uids.add(uid)
                save_processed_uids(processed_uids)

            generated_count += 1
            logger.info("Готово за %.1f сек -> %s (resume.docx + cover_letter.docx)", elapsed, vac_dir)

            if args.notify_tg:
                msg = (
                    f"Готово резюме ({target_lang.upper()}) под вакансию:\n"
                    f"{title} ({company})\n"
                    f"Ссылка: {vac.get('url', '')}\n\n"
                    f"Сопроводительное письмо:\n{cover_md[:3200]}"
                )
                send_tg_notification(msg)

        except urllib.error.URLError as exc:
            logger.error(
                "Не удалось подключиться к %s (%s). Убедитесь, что сервер LM Studio / Ollama запущен: %s",
                client.provider,
                client.url,
                exc,
            )
            break
        except Exception as exc:
            logger.error("Ошибка при генерации для '%s': %s", title, exc)

    logger.info("Завершено. Сгенерировано комплектов резюме: %d", generated_count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
