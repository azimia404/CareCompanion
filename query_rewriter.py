"""Перефразирование вопроса перед поиском.

Люди пишут бытовыми словами («просто так ходит»), а в методичке тема названа иначе
(«блуждание»). Поиск по смыслу такие пары иногда не связывает. Поэтому быстрая модель
(REWRITE_MODEL) переписывает сообщение в несколько поисковых запросов словами методичек,
и поиск идёт по исходному вопросу и по всем вариантам сразу.

Заодно модель отмечает, описывает ли сообщение конкретный случай с близким: тогда бот
предлагает записать его в дневник.

Промпт и словарик тем — prompts/query_rewriter.md. Выключить — QUERY_REWRITE=false в .env.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import config

MAX_QUERIES = 3


@dataclass
class Rewrite:
    queries: list[str] = field(default_factory=list)
    episode: bool = False  # сообщение описывает конкретный случай — можно записать в дневник


class QueryRewriter:
    def __init__(self, llm=None):
        self.llm = llm  # None — не перефразировать, искать только по исходному вопросу
        self.prompt = (config.PROMPTS_DIR / "query_rewriter.md").read_text(encoding="utf-8")

    def rewrite(self, user_text: str, history: list[dict] | None = None) -> list[str]:
        return self.analyze(user_text, history).queries

    def analyze(self, user_text: str, history: list[dict] | None = None) -> Rewrite:
        if self.llm is None:
            return Rewrite()
        # Прошлые вопросы нужны, чтобы понять короткие уточнения вроде «а если она откажется?»
        previous = [m["content"][:500] for m in (history or []) if m["role"] == "user"][-2:]
        content = ""
        if previous:
            content += "Предыдущие сообщения пользователя:\n" + "\n".join(f"- {p}" for p in previous) + "\n\n"
        content += f"Последнее сообщение:\n{user_text}"
        try:
            raw = self.llm.complete(
                system=self.prompt,
                messages=[{"role": "user", "content": content}],
                model=config.REWRITE_MODEL,
                max_tokens=500,
                effort=config.HELPER_EFFORT,
                thinking=False,
            )
            data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
            queries = [str(query).strip()[:200] for query in data["queries"] if str(query).strip()]
            episode = data.get("episode") is True
        except Exception:
            return Rewrite()  # не получилось — ищем по исходному вопросу, ответ всё равно будет
        return Rewrite(queries=queries[:MAX_QUERIES], episode=episode)
