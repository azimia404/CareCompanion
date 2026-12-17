"""Дневник случаев и сводка для врача.

Запись словами пользователя («дед ночью ходил по квартире, искал работу, успокоился после чая»)
быстрая модель (DIARY_MODEL) раскладывает на поля: когда, что, что было перед этим, что помогло.
Сводку для врача собирает код, без модели: в ней только то, что записала семья, и простые подсчёты.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, datetime, timedelta

import config
from storage import local_now

BEHAVIORS = ["блуждание", "беспокойство", "агрессия", "отказ от ухода", "нарушения сна", "спутанность",
             "повторяющиеся вопросы", "галлюцинации или бред", "падение", "другое"]
TIMES_OF_DAY = ["утро", "день", "вечер", "ночь"]
MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
PROFILE_LABELS = {
    "who": "О близком",
    "diagnosis": "Диагноз и стадия",
    "medications": "Лекарства",
    "caregiver": "Кто ухаживает",
}


def time_of_day(hhmm: str) -> str:
    hour = int(hhmm[:2])
    if 5 <= hour < 11:
        return "утро"
    if 11 <= hour < 17:
        return "день"
    if 17 <= hour < 23:
        return "вечер"
    return "ночь"


def short_date(iso: str | None) -> str:
    if not iso:
        return "дата не указана"
    d = date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]}"


class DiaryParser:
    def __init__(self, llm=None):
        self.llm = llm  # None — запись сохраняется как есть, с сегодняшней датой
        self.prompt = (config.PROMPTS_DIR / "diary_parser.md").read_text(encoding="utf-8")

    def parse(self, text: str, now: datetime | None = None) -> dict:
        now = now or local_now()
        entry = {"date": None, "time": None, "time_of_day": None, "behavior": "другое",
                 "details": text.strip()[:300], "trigger": None, "helped": None}
        if self.llm is not None:
            content = (f"Сейчас: {now:%Y-%m-%d} ({WEEKDAYS[now.weekday()]}), {now:%H:%M}.\n\n"
                       f"Запись:\n{text}")
            try:
                raw = self.llm.complete(system=self.prompt, messages=[{"role": "user", "content": content}],
                                        model=config.DIARY_MODEL, max_tokens=600,
                                        effort=config.HELPER_EFFORT, thinking=False)
                data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
                entry.update({key: value for key, value in data.items() if key in entry and value})
            except Exception:
                pass  # не разобралось — сохраним запись целиком, она всё равно попадёт в сводку
        return self._validate(entry, now)

    @staticmethod
    def _validate(entry: dict, now: datetime) -> dict:
        """Модель может ошибиться в формате — в базу попадает только то, что прошло проверку."""
        clean = {key: (str(value).strip()[:300] if value else None) for key, value in entry.items()}
        today = now.date()
        try:
            day = date.fromisoformat(clean["date"] or "")
            clean["date"] = day.isoformat() if today - timedelta(days=366) <= day <= today else today.isoformat()
        except ValueError:
            clean["date"] = today.isoformat()
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", clean["time"] or ""):
            clean["time"] = None
        if clean["time"] and clean["time_of_day"] not in TIMES_OF_DAY:
            clean["time_of_day"] = time_of_day(clean["time"])
        if clean["time_of_day"] not in TIMES_OF_DAY:
            clean["time_of_day"] = None
        if clean["behavior"] not in BEHAVIORS:
            clean["behavior"] = "другое"
        return clean


def describe(entry: dict) -> str:
    """Одна строка о случае: «16 дек, 03:00 — блуждание. Искал работу. Помогло: чай»."""
    when = short_date(entry.get("occurred_date") or entry.get("date"))
    clock = entry.get("occurred_time") or entry.get("time")
    part = entry.get("time_of_day")
    if clock:
        when += f", {clock}"
    elif part:
        when += f", {part}"
    line = f"{when} — {entry.get('behavior') or 'другое'}."
    if entry.get("details"):
        line += f" {entry['details'].rstrip('.')}."
    if entry.get("trigger"):
        line += f" Перед этим: {entry['trigger'].rstrip('.')}."
    if entry.get("helped"):
        line += f" Помогло или пробовали: {entry['helped'].rstrip('.')}."
    return line


def profile_text(profile: dict) -> str:
    return "\n".join(f"{label}: {profile[key]}" for key, label in PROFILE_LABELS.items() if profile.get(key))


def family_context(profile: dict, episodes: list[dict]) -> str:
    """Что модель узнаёт о семье перед ответом: анкета и последние записи дневника."""
    parts = []
    if profile_text(profile):
        parts.append("Анкета:\n" + profile_text(profile))
    if episodes:
        parts.append("Последние записи дневника:\n" + "\n".join(f"- {describe(e)}" for e in episodes))
    return "\n\n".join(parts)


def build_report(profile: dict, episodes: list[dict], days: int, today: date | None = None) -> str:
    """Сводка для врача за последние days дней. Только записи семьи и подсчёты — без участия модели."""
    today = today or local_now().date()
    start = today - timedelta(days=days - 1)
    period = [e for e in episodes if e.get("occurred_date") and start.isoformat() <= e["occurred_date"] <= today.isoformat()]

    lines = ["СВОДКА ДЛЯ ВРАЧА",
             f"Период: {short_date(start.isoformat())} — {short_date(today.isoformat())} {today.year} ({days} дн.)",
             "Составлено по дневнику, который вела семья. Подсчёты сделала программа, выводов она не делает."]
    if profile_text(profile):
        lines += ["", profile_text(profile)]
    lines += ["", f"Всего записей: {len(period)}"]
    if not period:
        return "\n".join(lines)

    behaviors = Counter(e["behavior"] or "другое" for e in period)
    lines += ["", "Что происходило:"] + [f"— {name}: {count}" for name, count in behaviors.most_common()]

    parts = Counter(e["time_of_day"] or "не указано" for e in period)
    order = TIMES_OF_DAY + ["не указано"]
    lines += ["", "Время суток:"] + [f"— {name}: {parts[name]}" for name in order if parts[name]]

    days_with = len({e["occurred_date"] for e in period})
    lines += ["", f"Дней, когда что-то случалось: {days_with} из {days}."]
    pairs = Counter((e["behavior"], e["time_of_day"]) for e in period if e["time_of_day"])
    if pairs:
        (behavior, part), count = pairs.most_common(1)[0]
        if count >= 2:
            lines += [f"Чаще всего: {behavior}, {part} — {count} из {len(period)}."]

    helped = [e for e in period if e.get("helped")]
    if helped:
        lines += ["", "Что пробовала семья:"] + [
            f"— {short_date(e['occurred_date'])}: {e['helped'].rstrip('.')}" for e in helped]

    lines += ["", "Все записи:"] + [describe(e) for e in period]
    return "\n".join(lines)
