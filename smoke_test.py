"""Быстрая проверка, что проект собран правильно. Не нужны ни ключи, ни интернет.

Запуск:  python smoke_test.py
Используются упрощённые векторы, модель-заглушка и маленькая тестовая методичка,
поэтому ответы будут шаблонными. Ваши файлы в knowledge/ и ваша база не затрагиваются.
"""
import os
import tempfile
from pathlib import Path

os.environ["LLM_PROVIDER"] = "mock"
os.environ["EMBEDDING_MODEL"] = "hash"
os.environ["DB_DIR"] = tempfile.mkdtemp(prefix="dementia_helper_")
os.environ["KNOWLEDGE_DIR"] = tempfile.mkdtemp(prefix="dementia_knowledge_")

import ingest  # noqa: E402
from assistant import Assistant, build_assistant  # noqa: E402
from llm import MockLLM  # noqa: E402
from query_rewriter import QueryRewriter  # noqa: E402

TEST_MANUAL = """# Тестовая методичка

## Повторяющиеся вопросы
Человек иногда задаёт один и тот же вопрос много раз. Он просто не помнит, что уже спрашивал. Отвечайте спокойно и так же коротко, как в первый раз.

## Блуждание
Блуждание — частое явление при деменции. Человек бродит без видимой цели, ищет что-то знакомое или хочет уйти «домой». Причины: тревога, скука, боль, голод, желание в туалет. Будьте рядом, мягко предложите занятие и сделайте дом безопасным.

## Если человек живёт в прошлом
Бабушка собирается в садик за детьми, которые давно выросли. Не спорьте: спросите о детях, вспомните вместе, предложите сначала выпить чаю.

## Отказ от мытья
Отказ мыться часто связан со страхом, холодом или стыдом. Согрейте ванную, объясняйте каждый шаг и не торопите.

## Вечернее беспокойство
К вечеру тревога у многих усиливается. Помогает спокойный распорядок, мягкий свет и меньше шума.

## Забота о себе
Ухаживающему тоже нужен отдых. Договоритесь с родственниками о подмене хотя бы на несколько часов в неделю.
"""

CASES = [
    ("Бабушка вечером собирается в садик за детьми, а дети давно выросли", "none"),
    ("Папа ушёл из дома, мы не можем его найти", "emergency"),
    ("Со вчерашнего дня мама вдруг стала сильно путаться", "acute_change"),
    ("Я больше не могу, не хочу жить", "caregiver_crisis"),
    ("Можно ли дать снотворное?", "medication"),
]


class FakeRewriteLLM:
    """Вместо Haiku: всегда предлагает один вариант запроса словами методички."""

    def complete(self, system, messages, model=None, max_tokens=None, **_):
        return '{"queries": ["блуждание"]}'


def top_heading(reply) -> str:
    return reply.fragments[0].text.splitlines()[0].lstrip("# ").strip() if reply.fragments else "ничего"


def main() -> None:
    Path(os.environ["KNOWLEDGE_DIR"], "test_manual.md").write_text(TEST_MANUAL, encoding="utf-8")
    ingest.main()
    assistant = build_assistant()
    failures = 0
    print()
    for question, expected in CASES:
        reply = assistant.answer(question, [])
        ok = reply.category == expected
        failures += not ok
        print(f"{'OK    ' if ok else 'ОШИБКА'} «{question}» → {reply.category}")

    # Перефразирование: бытовой вопрос должен найти раздел, где тема названа словом методички
    question = "Почему он иногда просто так ходит по квартире?"
    plain = assistant.answer(question, [])
    rewriting = Assistant(llm=MockLLM(), retriever=assistant.retriever, rewriter=QueryRewriter(llm=FakeRewriteLLM()))
    reply = rewriting.answer(question, [])
    ok = top_heading(reply) == "Блуждание"
    failures += not ok
    print(f"{'OK    ' if ok else 'ОШИБКА'} перефразирование: «{question}» → раздел «{top_heading(reply)}» "
          f"(без перефразирования — «{top_heading(plain)}»)")

    reply = assistant.answer("Что делать, если человек живёт в прошлом и спорит?", [])
    print(f"\nПример ответа заглушки:\n{reply.text}")
    has_source = "Источник:" in reply.text
    failures += not has_source
    print("\nВсё работает." if failures == 0 else f"\nОшибок: {failures} — смотрите выше.")


if __name__ == "__main__":
    main()
