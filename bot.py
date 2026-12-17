"""Telegram-бот.

Запуск:  python bot.py   (остановить — Ctrl+C)
Бот работает, пока запущена эта программа. Для работы 24/7 её запускают на сервере.

Если человек разрешил хранить данные, бот помнит разговор после перезапуска, знает анкету
о близком и ведёт дневник случаев (storage.py, diary.py). Если нет — помнит только
текущий разговор, пока программа запущена.
"""
import asyncio
import logging
from datetime import timedelta

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BotCommand, BufferedInputFile, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)
from aiogram.utils.chat_action import ChatActionSender

import config
from assistant import Assistant, build_assistant, emergency_call, error_text, log_dialog
from diary import build_report, describe, family_context, profile_text
from storage import Storage, local_now

COMMANDS = [
    ("diary", "записать случай в дневник"),
    ("report", "сводка для врача за 2 недели"),
    ("profile", "анкета о близком"),
    ("new", "начать разговор заново"),
    ("delete", "удалить всё о себе"),
]
COMMANDS_TEXT = "\n".join(f"/{name} — {description}" for name, description in COMMANDS)

WELCOME = (
    "Здравствуйте! Я ИИ-помощник для тех, кто ухаживает за близким с деменцией.\n\n"
    "Опишите ситуацию своими словами — например: «мама вечером собирается домой, хотя она дома». "
    "Я подскажу, как можно отреагировать, и отвечу на вопросы об уходе.\n\n"
    "Я не врач и не заменяю консультацию специалиста. "
    f"Если ситуация опасная — {emergency_call()}.\n\n"
    f"{COMMANDS_TEXT}"
)
CONSENT = (
    "Я могу запоминать наш разговор, короткую анкету о вашем близком и дневник случаев. "
    "Тогда советы будут точнее, а через пару недель я соберу сводку, которую можно показать врачу.\n\n"
    "Данные хранятся у того, кто запустил этого бота. Чтобы ответить, я отправляю сообщения "
    "в сервис Claude компании Anthropic. Удалить всё о себе можно в любой момент командой /delete.\n\n"
    "Запоминать?"
)
NEED_CONSENT = "Для этого мне нужно разрешение хранить данные. Включить — /start."
QUESTIONS = [
    ("who", "Кто ваш близкий и сколько ему лет? Например: «дедушка, 82 года»."),
    ("diagnosis", "Что сказал врач: какой диагноз и стадия? Если не знаете — так и напишите."),
    ("medications", "Какие лекарства принимает ваш близкий? Советовать по лекарствам я не буду, "
                    "но смогу вовремя подсказать обсудить их с врачом."),
    ("caregiver", "Кто ухаживает за вашим близким? Вы живёте вместе?"),
]
DIARY_PROMPT = ("Опишите случай одной-двумя фразами: что было, когда, что этому предшествовало и что помогло. "
                "Например: «Сегодня в 3 ночи дед ходил по квартире, искал работу. Успокоился после чая».")


class Form(StatesGroup):
    profile = State()  # отвечает на вопросы анкеты
    diary = State()    # пишет запись в дневник


dp = Dispatcher()
assistant: Assistant | None = None
storage: Storage | None = None
memory: dict[int, list[dict]] = {}  # история тех, кто не разрешил хранить данные: только до перезапуска


def buttons(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows])


def split_message(text: str, limit: int = 4000) -> list[str]:
    """Telegram не принимает сообщения длиннее 4096 символов."""
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > 0 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip()
    parts.append(text)
    return parts


async def hide_buttons(callback: CallbackQuery) -> None:
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass  # старое сообщение уже нельзя изменить — не страшно


def remembers(user_id: int) -> bool:
    return storage.consent(user_id) is True


# --- Начало, согласие, справка ---

@dp.message(CommandStart())
async def on_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(WELCOME)
    if not remembers(message.chat.id):
        await message.answer(CONSENT, reply_markup=buttons([("Да, запоминать", "consent:yes"),
                                                            ("Нет, без памяти", "consent:no")]))


@dp.message(Command("help"))
async def on_help(message: Message) -> None:
    await message.answer(WELCOME)


@dp.callback_query(F.data == "consent:yes")
async def on_consent_yes(callback: CallbackQuery, state: FSMContext) -> None:
    user_id = callback.message.chat.id
    storage.set_consent(user_id, True)
    await hide_buttons(callback)
    await callback.answer()
    if profile_text(storage.profile(user_id)):
        await callback.message.answer("Хорошо, запоминаю. Опишите, что происходит.")
        return
    await callback.message.answer("Спасибо. Четыре коротких вопроса, чтобы советы подходили вашей семье. "
                                  "Любой можно пропустить.")
    await ask_question(callback.message, state, 0)


@dp.callback_query(F.data == "consent:no")
async def on_consent_no(callback: CallbackQuery) -> None:
    storage.set_consent(callback.message.chat.id, False)
    storage.clear_history(callback.message.chat.id)
    await hide_buttons(callback)
    await callback.answer()
    await callback.message.answer("Хорошо, ничего не сохраняю. Просто опишите, что происходит. "
                                  "Передумаете — /start.")


# --- Анкета ---

async def ask_question(message: Message, state: FSMContext, step: int) -> None:
    if step >= len(QUESTIONS):
        await state.clear()
        await message.answer("Готово, буду учитывать это в ответах. Изменить анкету — /profile.\n\n"
                             "Опишите, что происходит. Если случилось что-то, что стоит показать врачу, "
                             "запишите это в дневник — /diary.")
        return
    await state.set_state(Form.profile)
    await state.update_data(step=step)
    number = f"{step + 1}/{len(QUESTIONS)}. "
    await message.answer(number + QUESTIONS[step][1], reply_markup=buttons([("Пропустить", "profile:skip")]))


@dp.message(Command("profile"))
async def on_profile(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not remembers(message.chat.id):
        await message.answer(NEED_CONSENT)
        return
    text = profile_text(storage.profile(message.chat.id)) or "Анкета пока пустая."
    await message.answer(text, reply_markup=buttons([("Заполнить заново", "profile:restart")]))


@dp.callback_query(F.data == "profile:restart")
async def on_profile_restart(callback: CallbackQuery, state: FSMContext) -> None:
    storage.clear_profile(callback.message.chat.id)
    await hide_buttons(callback)
    await callback.answer()
    await ask_question(callback.message, state, 0)


@dp.callback_query(F.data == "profile:skip", StateFilter(Form.profile))
async def on_profile_skip(callback: CallbackQuery, state: FSMContext) -> None:
    step = (await state.get_data()).get("step", 0)
    await hide_buttons(callback)
    await callback.answer()
    await ask_question(callback.message, state, step + 1)


# --- Дневник и сводка ---

async def save_episode(message: Message, user_id: int, text: str, message_id: int | None = None) -> None:
    async with ChatActionSender.typing(bot=message.bot, chat_id=message.chat.id):
        entry = await asyncio.to_thread(assistant.diary.parse, text)
    storage.add_episode(user_id, entry, text, message_id)
    await message.answer(f"Записал в дневник:\n{describe(entry)}\n\nСводка для врача — /report")


@dp.message(Command("diary"))
async def on_diary(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    if not remembers(message.chat.id):
        await message.answer(NEED_CONSENT)
        return
    if command.args:
        await save_episode(message, message.chat.id, command.args)
        return
    await state.set_state(Form.diary)
    await message.answer(DIARY_PROMPT)


@dp.callback_query(F.data.startswith("diary:"))
async def on_diary_button(callback: CallbackQuery) -> None:
    user_id = callback.message.chat.id
    message_id = int(callback.data.split(":")[1])
    await hide_buttons(callback)
    await callback.answer()
    text = storage.message_text(user_id, message_id) if remembers(user_id) else None
    if text is None:
        await callback.message.answer("Не нашёл это сообщение. Запишите случай командой /diary.")
    elif storage.episode_from_message(user_id, message_id):
        await callback.message.answer("Этот случай уже в дневнике.")
    else:
        await save_episode(callback.message, user_id, text, message_id)


@dp.message(Command("report"))
async def on_report(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    user_id = message.chat.id
    if not remembers(user_id):
        await message.answer(NEED_CONSENT)
        return
    days = config.REPORT_DAYS
    if command.args and command.args.strip().isdigit():
        days = min(max(int(command.args.strip()), 1), 365)
    today = local_now().date()
    since = (today - timedelta(days=days - 1)).isoformat()
    episodes = storage.episodes(user_id, since=since)
    if not episodes:
        await message.answer(f"За последние {days} дн. в дневнике нет записей. Записать случай — /diary.\n"
                             "Сводку за другой срок можно получить так: /report 30")
        return
    report = build_report(storage.profile(user_id), episodes, days, today)
    for part in split_message(report):
        await message.answer(part)
    document = BufferedInputFile(report.encode("utf-8"), filename=f"Сводка для врача {today.isoformat()}.txt")
    await message.answer_document(document, caption="Файл, чтобы переслать или распечатать.")


# --- Начать заново и удалить всё ---

@dp.message(Command("new"))
async def on_new(message: Message, state: FSMContext) -> None:
    await state.clear()
    memory.pop(message.chat.id, None)
    storage.clear_history(message.chat.id)
    extra = " Анкета и дневник остались." if remembers(message.chat.id) else ""
    await message.answer(f"Хорошо, начнём заново.{extra} Что происходит?")


@dp.message(Command("delete"))
async def on_delete(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Удалить всё, что я о вас храню: анкету, дневник и историю разговора? Вернуть будет нельзя.",
                         reply_markup=buttons([("Да, удалить всё", "delete:yes"), ("Отмена", "delete:no")]))


@dp.callback_query(F.data == "delete:yes")
async def on_delete_yes(callback: CallbackQuery, state: FSMContext) -> None:
    storage.delete_user(callback.message.chat.id)
    memory.pop(callback.message.chat.id, None)
    await state.clear()
    await hide_buttons(callback)
    await callback.answer()
    await callback.message.answer("Удалил всё: анкету, дневник и историю разговора. Начать заново — /start.")


@dp.callback_query(F.data == "delete:no")
async def on_delete_no(callback: CallbackQuery) -> None:
    await hide_buttons(callback)
    await callback.answer()
    await callback.message.answer("Хорошо, ничего не удаляю.")


# --- Ответы на анкету и запись в дневник (раньше обычных сообщений) ---

@dp.message(StateFilter(Form.profile), F.text)
async def on_profile_answer(message: Message, state: FSMContext) -> None:
    step = (await state.get_data()).get("step", 0)
    storage.save_profile_field(message.chat.id, QUESTIONS[step][0], message.text)
    await ask_question(message, state, step + 1)


@dp.message(StateFilter(Form.diary), F.text)
async def on_diary_text(message: Message, state: FSMContext) -> None:
    await state.clear()
    await save_episode(message, message.chat.id, message.text)


# --- Обычный разговор ---

@dp.message(F.text)
async def on_text(message: Message) -> None:
    user_id = message.chat.id
    remember = remembers(user_id)
    if remember:
        history = storage.history(user_id, config.HISTORY_TURNS * 2)
        family = family_context(storage.profile(user_id), storage.episodes(user_id, limit=5))
    else:
        history = memory.setdefault(user_id, [])
        family = ""
    try:
        async with ChatActionSender.typing(bot=message.bot, chat_id=message.chat.id):
            reply = await asyncio.to_thread(assistant.answer, message.text, list(history), family)
    except Exception:
        logging.exception("Не удалось ответить")
        await message.answer(error_text())
        return

    keyboard = None
    if remember:
        message_id = storage.add_message(user_id, "user", message.text)
        storage.add_message(user_id, "assistant", reply.text)
        if reply.episode:
            keyboard = buttons([("📓 Записать в дневник", f"diary:{message_id}")])
    else:
        history += [{"role": "user", "content": message.text}, {"role": "assistant", "content": reply.text}]
        del history[:-config.HISTORY_TURNS * 2]
    if config.LOG_DIALOGS:
        log_dialog(user_id, message.text, reply)
    parts = split_message(reply.text)
    for i, part in enumerate(parts):
        await message.answer(part, reply_markup=keyboard if i == len(parts) - 1 else None)


@dp.message()
async def on_other(message: Message) -> None:
    await message.answer("Пока я понимаю только текст. Напишите, пожалуйста, словами.")


async def main() -> None:
    global assistant, storage
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("Не задан TELEGRAM_BOT_TOKEN в файле .env")
    logging.basicConfig(level=logging.INFO)
    assistant = build_assistant()
    storage = Storage()
    bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
    await bot.set_my_commands([BotCommand(command=name, description=description) for name, description in COMMANDS])
    print("Бот запущен. Напишите ему в Telegram. Остановить — Ctrl+C")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
