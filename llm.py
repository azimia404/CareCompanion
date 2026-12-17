"""Обращение к языковой модели.

Чтобы сменить провайдера (например, на YandexGPT или GigaChat), достаточно
написать здесь класс с таким же методом complete(...) и вернуть его в get_llm().
"""
from __future__ import annotations

import logging
import re

import config

log = logging.getLogger(__name__)

# Конец предложения: точка, ! ? … и, возможно, закрывающая кавычка или скобка
SENTENCE_END = re.compile(r"[.!?…][»\")\]]*(?=\s|$)")


def thinking_off(model: str) -> dict:
    """Как выключить размышления перед ответом. У моделей это задаётся по-разному:
    Haiku понимает "disabled", а Sonnet — только "between_tools"."""
    return {"type": "disabled"} if "haiku" in model else {"type": "between_tools"}


def trim_to_sentence(text: str) -> str:
    """Обрезанный посередине ответ укорачивает до последнего законченного предложения."""
    ends = list(SENTENCE_END.finditer(text))
    if ends and ends[-1].end() > len(text) // 3:
        return text[: ends[-1].end()].rstrip()
    return text.rstrip() + "…"


class ClaudeLLM:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        import anthropic

        key = api_key or config.ANTHROPIC_API_KEY
        if not key:
            raise RuntimeError("Не задан ANTHROPIC_API_KEY в файле .env")
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=key)
        self.model = model or config.ANSWER_MODEL

    def complete(self, system: str, messages: list[dict], model: str | None = None,
                 max_tokens: int | None = None, effort: str | None = None, thinking: bool | None = None) -> str:
        model = model or self.model
        effort = config.ANSWER_EFFORT if effort is None else effort
        thinking = config.ANSWER_THINKING if thinking is None else thinking
        request = {
            "model": model,
            "max_tokens": max_tokens or config.MAX_ANSWER_TOKENS,
            "system": system,
            "messages": messages,
        }
        if config.ANTHROPIC_WORKSPACE_ID:
            request["workspace_id"] = config.ANTHROPIC_WORKSPACE_ID
        settings = {}
        if effort:
            settings["output_config"] = {"effort": effort}
        if not thinking:
            settings["thinking"] = thinking_off(model)

        try:
            response = self.client.messages.create(**request, **settings)
        except self.anthropic.BadRequestError as error:
            # Другая модель может не знать этих настроек — тогда спрашиваем без них
            if not settings or not any(word in str(error) for word in ("thinking", "effort", "output_config")):
                raise
            log.warning("Модель %s не приняла настройки %s, повторяю без них", model, list(settings))
            response = self.client.messages.create(**request)

        text = "".join(block.text for block in response.content if block.type == "text").strip()
        if response.stop_reason == "max_tokens":
            log.warning("Ответ упёрся в предел max_tokens=%s (модель %s) — обрезаю до конца предложения",
                        request["max_tokens"], model)
            text = trim_to_sentence(text) if text else ""
        return text


class MockLLM:
    """Заглушка без ключа и интернета: проверяет, что весь конвейер работает."""

    def complete(self, system: str, messages: list[dict], model: str | None = None,
                 max_tokens: int | None = None, **_) -> str:
        last = messages[-1]["content"]
        text = "Это тестовый ответ без настоящей модели."
        if "[1]" in last:
            text += " Совет основан на первом найденном фрагменте [1]."
        return text + "\nЧто вы уже пробовали?"


def get_llm():
    if config.LLM_PROVIDER == "mock":
        return MockLLM()
    return ClaudeLLM()
