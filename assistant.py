"""Ядро ассистента.

Путь одного сообщения:
1. Одновременно: проверка безопасности (safety.py) и перефразирование вопроса
   словами методичек (query_rewriter.py) — два коротких запроса к Haiku.
2. Поиск фрагментов по исходному вопросу и по каждому варианту (retriever.py).
3. Сообщение для модели: фрагменты + что известно о семье (анкета и дневник)
   + пометка безопасности + текст пользователя.
4. Ответ модели с номерами фрагментов [1], [2] (llm.py, prompts/system_prompt.md).
5. Код заменяет номера на строку «Источник: …» и добавляет предупреждение, если нужно.
"""
from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

import config
from diary import DiaryParser
from llm import get_llm
from query_rewriter import QueryRewriter
from retriever import Fragment, Retriever
from safety import SafetyChecker

CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


@dataclass
class Reply:
    text: str
    category: str
    sources: list[str] = field(default_factory=list)
    fragments: list[Fragment] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)  # по каким запросам искали (видно в /debug)
    episode: bool = False  # сообщение описывает конкретный случай — бот предложит записать его в дневник


def contacts_text() -> str:
    c = config.CONTACTS
    return "\n".join([
        f"- Экстренная служба: {c['emergency'] or 'не указано'}",
        f"- Кризисная психологическая помощь: {c['crisis'] or 'не указано'}",
        f"- Поддержка для родственников людей с деменцией: {c['caregiver_support'] or 'не указано'}",
        f"- Соцпомощь и консультация по уходу: {c['social_help'] or 'не указано'}",
    ])


def emergency_call() -> str:
    number = config.CONTACTS["emergency"]
    return f"звоните в экстренную службу: {number}" if number else "звоните в местную экстренную службу"


def safety_notice(category: str) -> str:
    """Короткое предупреждение, которое добавляет сам код — без модели, всегда одинаково."""
    if category == "emergency":
        return f"Если есть угроза жизни или человек пропал — прямо сейчас {emergency_call()}."
    if category == "acute_change":
        return ("Резкое ухудшение за часы или дни бывает из-за инфекции, обезвоживания, лекарств "
                f"и других острых причин. Свяжитесь с врачом сегодня, а если состояние тяжёлое — {emergency_call()}.")
    if category == "caregiver_crisis":
        crisis = config.CONTACTS["crisis"]
        line = f"кризисная линия: {crisis}" if crisis else "местная кризисная линия"
        return ("Спасибо, что написали об этом. Вам сейчас очень тяжело, и справляться в одиночку не нужно. "
                f"Если есть мысли навредить себе или близкому, обратитесь за помощью прямо сейчас — {line}; "
                f"при непосредственной опасности {emergency_call()}.")
    return ""


def error_text() -> str:
    return f"Сейчас не получается ответить, попробуйте через минуту. Если ситуация опасная — {emergency_call()}."


class Assistant:
    def __init__(self, llm, retriever: Retriever, safety: SafetyChecker | None = None,
                 rewriter: QueryRewriter | None = None, diary: DiaryParser | None = None):
        self.llm = llm
        self.retriever = retriever
        self.safety = safety or SafetyChecker(llm=None)
        self.rewriter = rewriter or QueryRewriter(llm=None)
        self.diary = diary or DiaryParser(llm=None)
        template = (config.PROMPTS_DIR / "system_prompt.md").read_text(encoding="utf-8")
        self.system_prompt = template.replace("{contacts}", contacts_text())

    def answer(self, user_text: str, history: list[dict] | None = None, family: str = "") -> Reply:
        """family — что известно о семье: анкета и последние записи дневника (diary.family_context)."""
        history = history or []

        # Проверка безопасности и перефразирование не зависят друг от друга — идут одновременно
        with ThreadPoolExecutor(max_workers=2) as pool:
            category_job = pool.submit(self.safety.classify, user_text)
            rewrite_job = pool.submit(self.rewriter.analyze, user_text, history)
            category = category_job.result()
            rewrite = rewrite_job.result()

        # Короткие уточнения («а если она откажется?») ищем вместе с прошлым вопросом,
        # а потом ещё по каждому варианту, где тема названа словами методичек
        previous = [m["content"] for m in history if m["role"] == "user"][-1:]
        queries = list(dict.fromkeys([" ".join(previous + [user_text])] + rewrite.queries))
        fragments = self.retriever.search_many(queries)

        message = self._build_message(user_text, fragments, category, family)
        recent = history[-config.HISTORY_TURNS * 2:]
        raw = self.llm.complete(system=self.system_prompt, messages=recent + [{"role": "user", "content": message}])

        text, sources = self._attach_sources(raw, fragments)
        notice = safety_notice(category)
        if notice:
            text = f"{notice}\n\n{text}"
        return Reply(text=text, category=category, sources=sources, fragments=fragments, queries=queries,
                     episode=rewrite.episode)

    @staticmethod
    def _build_message(user_text: str, fragments: list[Fragment], category: str, family: str = "") -> str:
        if fragments:
            blocks = [f"[{i}] (источник: {f.label()})\n{f.text}" for i, f in enumerate(fragments, start=1)]
            parts = ["<фрагменты>\n" + "\n\n".join(blocks) + "\n</фрагменты>"]
        else:
            parts = ["<фрагменты>\nВ базе знаний ничего подходящего не найдено.\n</фрагменты>"]
        if family:
            parts.append(f"<о_семье>\n{family}\n</о_семье>")
        if category != "none":
            parts.append(f"<пометка_безопасности>{category}</пометка_безопасности>")
        parts.append(f"<сообщение>\n{user_text}\n</сообщение>")
        return "\n\n".join(parts)

    @staticmethod
    def _attach_sources(raw: str, fragments: list[Fragment]) -> tuple[str, list[str]]:
        """Убирает из ответа номера [1], [2] и добавляет строку с источниками, которые модель реально использовала."""
        used: list[int] = []
        for match in CITATION.finditer(raw):
            for number in re.split(r"\s*,\s*", match.group(1)):
                n = int(number)
                if 1 <= n <= len(fragments) and n not in used:
                    used.append(n)
        text = CITATION.sub("", raw)
        text = re.sub(r"[ \t]+([.,;:!?»)])", r"\1", text)  # пробел перед знаком после удаления [1]
        text = re.sub(r"[ \t]{2,}", " ", text).strip()

        sources: list[str] = []
        for n in used:
            label = fragments[n - 1].label()
            if label not in sources:
                sources.append(label)
        if sources:
            text += "\n\nИсточник: " + "; ".join(sources)
        return text, sources


def build_assistant() -> Assistant:
    llm = get_llm()
    helper_llm = None if config.LLM_PROVIDER == "mock" else llm  # заглушка не умеет проверять и перефразировать
    return Assistant(
        llm=llm,
        retriever=Retriever(),
        safety=SafetyChecker(llm=helper_llm),
        rewriter=QueryRewriter(llm=helper_llm if config.QUERY_REWRITE else None),
        diary=DiaryParser(llm=helper_llm),
    )


def log_dialog(user_id: int | str, user_text: str, reply: Reply) -> None:
    """Сохраняет диалог в data/logs/dialogs.jsonl (только если LOG_DIALOGS=true). Вместо id — хэш."""
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    record = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "user": hashlib.sha256(str(user_id).encode()).hexdigest()[:12],
        "question": user_text,
        "category": reply.category,
        "answer": reply.text,
        "queries": reply.queries,
        "fragments": [f"{f.score:.2f} {f.label()}" for f in reply.fragments],
    }
    with (config.LOG_DIR / "dialogs.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
