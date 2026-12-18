# Makefile для автоматизации сбора вакансий и генерации .docx-резюме

UV := uv
PYTHON := $(UV) run python
LIMIT ?= 5
PROVIDER ?= lmstudio
LANG_MODE ?= auto

.PHONY: help setup parse parse-silent test-tg generate generate-all run run-silent clean

help:
	@echo "Доступные команды:"
	@echo "  make setup         - Создать .venv и установить зависимости (requests, python-docx)"
	@echo "  make parse         - Собрать новые вакансии, отправить в Telegram и сохранить требования"
	@echo "  make parse-silent  - Собрать вакансии без отправки в Telegram (--no-tg)"
	@echo "  make test-tg       - Проверить отправку тестового сообщения в Telegram"
	@echo "  make generate      - Сгенерировать .docx-резюме и письма по новым вакансиям (LIMIT=$(LIMIT), PROVIDER=$(PROVIDER))"
	@echo "  make generate-all  - Перегенерировать .docx-резюме заново (игнорируя историю)"
	@echo "  make run           - Полный цикл: setup -> parse -> generate"
	@echo "  make run-silent    - Полный цикл без отправки вакансий в Telegram"
	@echo "  make clean         - Очистить логи, кэш и сгенерированные резюме (база vacancies.db сохраняется)"

setup:
	@test -d .venv || $(UV) venv
	$(UV) pip install requests python-docx
	@chmod +x run_pipeline.sh vacancy_parser_tg.py resume_generator.py

parse: setup
	$(PYTHON) vacancy_parser_tg.py

parse-silent: setup
	$(PYTHON) vacancy_parser_tg.py --no-tg

test-tg: setup
	$(PYTHON) vacancy_parser_tg.py --test-tg

generate: setup
	$(PYTHON) resume_generator.py --provider $(PROVIDER) --lang $(LANG_MODE) --limit $(LIMIT)

generate-all: setup
	$(PYTHON) resume_generator.py --provider $(PROVIDER) --lang $(LANG_MODE) --limit $(LIMIT) --all

run: setup
	./run_pipeline.sh --provider=$(PROVIDER) --lang=$(LANG_MODE) --limit=$(LIMIT)

run-silent: setup
	./run_pipeline.sh --no-tg --provider=$(PROVIDER) --lang=$(LANG_MODE) --limit=$(LIMIT)

clean:
	rm -f parser.log resume_generator.log resume_processed.json
	rm -rf tailored_resumes/ __pycache__/
