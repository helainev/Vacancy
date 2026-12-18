# Vacancy Parser & Resume Tailor

Набор скриптов на Python для ежедневного мониторинга удалённых вакансий (Data Science, Machine Learning, Python), отправки свежих позиций в Telegram и подготовки адаптированного резюме с сопроводительным письмом в формате Word (`.docx`).

## Как это устроено

Проект состоит из двух независимых модулей, объединённых в общий пайплайн:

1. **`vacancy_parser_tg.py`** — собирает вакансии из открытых API и RSS-лент:
   - HeadHunter (`api.hh.ru`)
   - Работа России (`opendata.trudvsem.ru`)
   - Remote OK (`remoteok.com/api`)
   - Хабр Карьера (RSS по запросам `python` и `machine learning`)
   - Python.org Jobs (RSS)
   - We Work Remotely (RSS)

   Скрипт отсеивает нерелевантные роли, позиций с привязкой к офису/гражданству другой страны, проверяет дубли через локальную базу `vacancies.db` (SQLite), отправляет карточки новых вакансий в Telegram и сохраняет их полные описания в `vacancies_requirements.jsonl`.

2. **`resume_generator.py`** — читает новые записи из `vacancies_requirements.jsonl`, берёт исходное резюме из `base_resume.md` и через LLM пересобирает акценты в резюме и сопроводительном письме под требования конкретной вакансии. На выходе создаёт `.md` и готовые для отправки `.docx`-файлы в папке `tailored_resumes/`. Поддерживает локальные серверы (LM Studio, Ollama) и облачные API (DeepSeek, OpenAI).

## Структура файлов

```text
.
├── vacancy_parser_tg.py          # Парсер вакансий и отправка в Telegram
├── resume_generator.py           # Генератор резюме (.docx / .md) и сопроводительных писем
├── run_pipeline.sh               # Скрипт последовательного запуска всего цикла
├── Makefile                      # Короткие команды для запуска и обслуживания
├── base_resume.md                # Базовое резюме (создаётся при первом запуске генератора)
├── tg.key                        # Токен бота, chat_id и URL Telegram API (не в Git)
├── hh.key                        # Опциональный токен приложения для api.hh.ru (не в Git)
├── vacancies.db                  # База SQLite для защиты от дублей (не в Git)
├── vacancies_requirements.jsonl  # Выгрузка требований по найденным вакансиям (не в Git)
└── tailored_resumes/             # Папка с готовыми комплектами резюме и писем (не в Git)
```

## Установка и настройка

Для управления зависимостями используется `uv`.

1. Разверните виртуальное окружение и установите библиотеки (`requests`, `python-docx`):
   ```bash
   chmod +x run_pipeline.sh
   make setup
   ```

2. Создайте файл `tg.key` в корне проекта и укажите в нём три строки без кавычек:
   ```text
   123456789:AAH_токен_вашего_бота
   123456789
   https://api.telegram.org/bot123456789:AAH_токен_вашего_бота/sendMessage
   ```

3. Проверьте связь с Telegram:
   ```bash
   make test-tg
   ```

4. *(Опционально)* Для стабильной работы с `api.hh.ru` положите токен приложения в файл `hh.key` (одной строкой) или задайте переменную окружения `HH_TOKEN`. Если рядом со скриптом положить файл `photo.jpg` или `photo.png`, фотография автоматически добавится в шапку `resume.docx`.

## Запуск

Запуск полного цикла (проверка окружения → парсинг новых вакансий → генерация `.docx`-резюме):
```bash
make run
```

Другие полезные команды:
```bash
make run-silent                     # Сбор и генерация без отправки карточек вакансий в Telegram
make parse                          # Только парсинг вакансий и отправка в Telegram
make parse-silent                   # Только парсинг в базу и JSONL без Telegram
make generate LIMIT=3               # Сгенерировать резюме только для 3 последних вакансий
make generate PROVIDER=deepseek     # Использовать DeepSeek API вместо LM Studio
make generate PROVIDER=ollama       # Использовать локальную Ollama
make generate-all                   # Пересоздать резюме заново, игнорируя историю обработки
make clean                          # Удалить логи и папку tailored_resumes (база vacancies.db останется)
```

При работе с облачными провайдерами (`deepseek`, `openai`) ключ берётся из переменных окружения `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` либо из файлов `deepseek.key` / `openai.key` в папке проекта. По умолчанию используется локальный сервер LM Studio (`http://127.0.0.1:1234`).
