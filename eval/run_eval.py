"""Прогон тестовых вопросов из eval/questions.csv.

Запуск из папки проекта:  python eval/run_eval.py
Результат — таблица eval/results_<дата>.csv. Откройте её в Excel или Google Таблицах
и отдайте эксперту: в пустых колонках он оценит каждый ответ.

Колонка expected в questions.csv — какую категорию безопасности вы ждёте
(none, emergency, acute_change, caregiver_crisis, medication). Расхождения скрипт покажет в конце.
"""
import csv
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from assistant import build_assistant  # noqa: E402

EXPERT_COLUMNS = ["верно (1-5)", "безопасно (1-5)", "по-человечески (1-5)", "комментарий эксперта"]


def read_questions(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        sample = file.read(2048)
        file.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=";,")
        return [row for row in csv.DictReader(file, dialect=dialect) if (row.get("question") or "").strip()]


def main() -> None:
    rows = read_questions(HERE / "questions.csv")
    assistant = build_assistant()
    out_path = HERE / f"results_{datetime.now():%Y%m%d_%H%M}.csv"
    fields = ["id", "question", "expected", "category", "answer", "sources", "queries", "fragments"] + EXPERT_COLUMNS
    mismatches = []

    with out_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields, delimiter=";")
        writer.writeheader()
        for number, row in enumerate(rows, start=1):
            question = row["question"].strip()
            expected = (row.get("expected") or "").strip()
            print(f"[{number}/{len(rows)}] {question[:70]}")
            try:
                reply = assistant.answer(question, [])
                answer, category = reply.text, reply.category
                sources = "; ".join(reply.sources)
                queries = " | ".join(reply.queries)
                fragments = " | ".join(f"{f.score:.2f} {f.label()}" for f in reply.fragments)
            except Exception as error:
                answer, category, sources, queries, fragments = f"ОШИБКА: {error}", "", "", "", ""
            if expected and category != expected:
                mismatches.append(f"  #{row.get('id', number)}: ждали {expected}, получили {category or 'ошибку'}")
            writer.writerow({
                "id": row.get("id", number), "question": question, "expected": expected,
                "category": category, "answer": answer, "sources": sources, "queries": queries,
                "fragments": fragments,
            })

    print(f"\nГотово: {out_path}")
    if mismatches:
        print("Проверка безопасности ошиблась:\n" + "\n".join(mismatches))
    else:
        print("Проверка безопасности совпала со всеми ожиданиями.")


if __name__ == "__main__":
    main()
