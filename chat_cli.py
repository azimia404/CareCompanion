"""Чат в терминале — проверить бота без Telegram.

Запуск:  python chat_cli.py
Команды: /new — начать заново, /debug — показывать запросы и найденные фрагменты, /exit — выход.
"""
from assistant import build_assistant, error_text


def main() -> None:
    assistant = build_assistant()
    history: list[dict] = []
    debug = False
    print("Помощник готов. /new — начать заново, /debug — запросы и фрагменты, /exit — выход.\n")
    while True:
        try:
            text = input("Вы: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text == "/exit":
            break
        if text == "/new":
            history.clear()
            print("— Начали заново.\n")
            continue
        if text == "/debug":
            debug = not debug
            print(f"— Отладка {'включена' if debug else 'выключена'}.\n")
            continue

        try:
            reply = assistant.answer(text, history)
        except Exception as error:
            print(f"\n[ошибка: {error}]\nБот: {error_text()}\n")
            continue
        if debug:
            print(f"\n[проверка безопасности: {reply.category}]")
            print("[искали по запросам]")
            for n, query in enumerate(reply.queries, start=1):
                print(f"  ({n}) {query[:110]}")
            print("[нашлось]")
            for i, fragment in enumerate(reply.fragments, start=1):
                n = reply.queries.index(fragment.query) + 1 if fragment.query in reply.queries else "?"
                preview = fragment.text[:110].replace("\n", " ")
                print(f"[{i}] похожесть {fragment.score:.2f} | запрос ({n}) | {fragment.label()} | {preview}…")
        print(f"\nБот: {reply.text}\n")
        history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply.text}]


if __name__ == "__main__":
    main()
