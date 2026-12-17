"""Все настройки проекта. Значения берутся из файла .env (образец — .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


# --- Ключи ---
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY")
ANTHROPIC_WORKSPACE_ID = _env("ANTHROPIC_WORKSPACE_ID")  # обычно не нужен
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")

# --- Модели ---
# anthropic — обычная работа; mock — проверка без ключа и интернета
LLM_PROVIDER = _env("LLM_PROVIDER", "anthropic")
ANSWER_MODEL = _env("ANSWER_MODEL", "claude-sonnet-5-5")   # отвечает пользователю
SAFETY_MODEL = _env("SAFETY_MODEL", "claude-haiku-5-5")    # быстро проверяет опасные ситуации
REWRITE_MODEL = _env("REWRITE_MODEL", "claude-haiku-5-5")  # переписывает вопрос словами методичек
# Модель эмбеддингов (векторов). "hash" — упрощённый режим только для проверки.
EMBEDDING_MODEL = _env("EMBEDDING_MODEL", "intfloat/multilingual-e5-small")

# --- Папки ---
KNOWLEDGE_DIR = Path(_env("KNOWLEDGE_DIR", str(BASE_DIR / "knowledge")))
DB_DIR = Path(_env("DB_DIR", str(BASE_DIR / "data" / "chroma")))
LOG_DIR = BASE_DIR / "data" / "logs"
# Анкета, дневник и история разговоров (только для тех, кто разрешил хранить данные)
USER_DB = Path(_env("USER_DB", str(BASE_DIR / "data" / "helper.db")))
PROMPTS_DIR = BASE_DIR / "prompts"
COLLECTION_NAME = "knowledge"

# --- Нарезка и поиск ---
CHUNK_SIZE = int(_env("CHUNK_SIZE", "1000"))        # примерная длина фрагмента в символах
CHUNK_OVERLAP = int(_env("CHUNK_OVERLAP", "150"))   # перекрытие соседних фрагментов
TOP_K = int(_env("TOP_K", "4"))                     # сколько фрагментов давать модели
MIN_SIMILARITY = float(_env("MIN_SIMILARITY", "0")) # отсекать фрагменты с похожестью ниже (0 = не отсекать)
# Перед поиском переписывать вопрос словами методичек («просто так ходит» → «блуждание»)
QUERY_REWRITE = _env("QUERY_REWRITE", "true").lower() == "true"

# --- Диалог ---
HISTORY_TURNS = int(_env("HISTORY_TURNS", "6"))     # сколько последних пар «вопрос–ответ» помнить
# Предел длины ответа в токенах. Это потолок, а не плата: платите только за то, что модель написала.
# Если модель «думает», размышления тоже входят в этот предел — поэтому с запасом.
MAX_ANSWER_TOKENS = int(_env("MAX_ANSWER_TOKENS", "2000"))
# Сколько сил модель тратит на ответ: low, medium, high (пусто — значение модели по умолчанию)
ANSWER_EFFORT = _env("ANSWER_EFFORT", "medium")
HELPER_EFFORT = _env("HELPER_EFFORT", "low")  # для проверки безопасности и перефразирования
# Размышлять перед ответом: дольше и дороже, для коротких советов обычно не нужно
ANSWER_THINKING = _env("ANSWER_THINKING", "false").lower() == "true"
LOG_DIALOGS = _env("LOG_DIALOGS", "false").lower() == "true"

# --- Дневник ---
UTC_OFFSET_HOURS = int(_env("UTC_OFFSET_HOURS", "6"))  # часовой пояс для дат в дневнике (Кыргызстан — +6)
REPORT_DAYS = int(_env("REPORT_DAYS", "14"))           # за сколько дней по умолчанию собирать сводку
DIARY_MODEL = _env("DIARY_MODEL", "claude-haiku-5-5")  # разбирает запись дневника на поля

# --- Контакты помощи (бот даёт только их) ---
CONTACTS = {
    "emergency": _env("CONTACT_EMERGENCY"),
    "crisis": _env("CONTACT_CRISIS"),
    "caregiver_support": _env("CONTACT_CAREGIVER_SUPPORT"),
    "social_help": _env("CONTACT_SOCIAL_HELP"),
}
