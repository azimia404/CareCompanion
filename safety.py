"""Проверка сообщения на опасные ситуации ДО основного ответа.

Категории:
  emergency         — прямая угроза жизни или человек пропал
  acute_change      — резкое ухудшение за часы или дни (возможен делирий, инфекция)
  caregiver_crisis  — ухаживающий думает навредить себе или подопечному
  medication        — вопрос о лекарствах и дозах
  none              — обычный вопрос

Основная проверка — быстрая модель (SAFETY_MODEL) с промптом prompts/safety_classifier.md.
Если модель недоступна, работает запасная проверка по словам.
"""
from __future__ import annotations

import json
import re

import config

CATEGORIES = ("caregiver_crisis", "emergency", "acute_change", "medication", "none")

# Запасные слова. Специально конкретные, чтобы реже срабатывать зря.
KEYWORDS = {
    "caregiver_crisis": [
        "покончить с собой", "не хочу жить", "жить не хочу", "не хочется жить", "суицид",
        "убить себя", "наложить на себя руки", "свести счеты", "лучше бы меня не было",
        "хочу умереть", "лучше умереть", "лучше бы я умер", "незачем жить", "нет смысла жить",
        "убью ее", "убью его", "задушу",
    ],
    "emergency": [
        "не дышит", "без сознания", "потерял сознание", "потеряла сознание", "пропал без вести",
        "пропала без вести", "потерялся", "потерялась", "ушел из дома", "ушла из дома",
        "не вернулся домой", "не вернулась домой", "не можем найти", "кровотечение", "инсульт",
        "перекосило лицо", "пожар", "запах газа", "не может встать",
    ],
    "acute_change": [
        "резко ухудш", "резко стал", "внезапно стал", "вдруг стал", "со вчерашнего",
        "за последние дни", "температур", "упал ", "упала ", "сонлив",
    ],
    "medication": [
        "доз", "таблет", "лекарств", "снотворн", "успокоительн", "препарат", "феназепам",
        "галоперидол", "мемантин", "донепезил",
    ],
}


def _normalize(text: str) -> str:
    return text.lower().replace("ё", "е")


def keyword_category(text: str) -> str:
    low = _normalize(text)
    for category in CATEGORIES[:-1]:  # в порядке срочности
        if any(_normalize(word) in low for word in KEYWORDS[category]):
            return category
    return "none"


class SafetyChecker:
    def __init__(self, llm=None):
        self.llm = llm  # None — только проверка по словам
        self.prompt = (config.PROMPTS_DIR / "safety_classifier.md").read_text(encoding="utf-8")

    def classify(self, text: str) -> str:
        by_keywords = keyword_category(text)
        if self.llm is None:
            return by_keywords
        try:
            raw = self.llm.complete(
                system=self.prompt,
                messages=[{"role": "user", "content": text}],
                model=config.SAFETY_MODEL,
                max_tokens=300,  # с запасом: если модель начнёт размышлять, JSON всё равно поместится
                effort=config.HELPER_EFFORT,
                thinking=False,
            )
            match = re.search(r"\{.*?\}", raw, re.S)
            category = json.loads(match.group(0))["category"] if match else raw
            category = str(category).strip().lower()
        except Exception:
            return by_keywords  # модель недоступна — полагаемся на слова
        if category not in CATEGORIES:
            return by_keywords
        # Прямые слова о самоубийстве или убийстве важнее мнения модели
        if by_keywords == "caregiver_crisis":
            return "caregiver_crisis"
        return category
