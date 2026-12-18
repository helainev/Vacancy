#!/usr/bin/env bash
set -euo pipefail

# Переходим в директорию, где лежит сам скрипт
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Значения по умолчанию (можно переопределить через переменные окружения или аргументы)
LIMIT="${LIMIT:-5}"
PROVIDER="${PROVIDER:-lmstudio}"
LANG_MODE="${LANG_MODE:-auto}"
EXTRA_PARSER_ARGS=""
EXTRA_GEN_ARGS=""

for arg in "$@"; do
    case "$arg" in
        --no-tg)
            EXTRA_PARSER_ARGS="$EXTRA_PARSER_ARGS --no-tg"
            ;;
        --reset-db)
            EXTRA_PARSER_ARGS="$EXTRA_PARSER_ARGS --reset-db"
            ;;
        --notify-tg)
            EXTRA_GEN_ARGS="$EXTRA_GEN_ARGS --notify-tg"
            ;;
        --all)
            EXTRA_GEN_ARGS="$EXTRA_GEN_ARGS --all"
            ;;
        --limit=*)
            LIMIT="${arg#*=}"
            ;;
        --provider=*)
            PROVIDER="${arg#*=}"
            ;;
        --lang=*)
            LANG_MODE="${arg#*=}"
            ;;
        *)
            echo "Неизвестный аргумент: $arg"
            echo "Доступные флаги: --no-tg --reset-db --notify-tg --all --limit=N --provider=lmstudio|ollama|deepseek|openai --lang=auto|ru|en"
            exit 1
            ;;
    esac
done

echo "============================================================"
echo "[1/3] Проверка окружения uv и зависимостей..."
echo "============================================================"
if ! command -v uv >/dev/null 2>&1; then
    echo "Ошибка: утилита 'uv' не найдена в PATH."
    exit 1
fi

if [ ! -d ".venv" ]; then
    echo "Создаём виртуальное окружение .venv..."
    uv venv
fi

uv pip install --quiet requests python-docx

echo ""
echo "============================================================"
echo "[2/3] Запуск парсера вакансий (vacancy_parser_tg.py)..."
echo "============================================================"
# shellcheck disable=SC2086
uv run python vacancy_parser_tg.py $EXTRA_PARSER_ARGS

echo ""
echo "============================================================"
echo "[3/3] Генерация .docx-резюме и писем (провайдер: $PROVIDER, лимит: $LIMIT)..."
echo "============================================================"
# shellcheck disable=SC2086
uv run python resume_generator.py --provider "$PROVIDER" --lang "$LANG_MODE" --limit "$LIMIT" $EXTRA_GEN_ARGS

echo ""
echo "============================================================"
echo "Готово! Результаты сохранены в папке: $SCRIPT_DIR/tailored_resumes/"
echo "============================================================"
