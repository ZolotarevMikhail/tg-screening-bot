# -*- coding: utf-8 -*-
"""MVP-бот скрининга кандидатов (aiogram 3, @Zolmybot).

Сценарий: /start → вакансия из конфига → ответ кандидата →
ИИ-проверка против вакансии (ProxyAPI) → приветствие с вопросами →
ответы одним сообщением → проверка полноты → «напишите Дмитрию».
Карточка админам + запись в SQLite на каждом исходе, кроме отказа
(отказ — только запись в базу). Выкл ИИ или сбой API = «ручная
проверка», без отказа кандидату.

Токен и ключ ProxyAPI — только в .env (см. .env.example).
"""

import asyncio
import logging
import sqlite3
import sys

import ai_check
import candidate_db
import config_loader
from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramNetworkError,
)
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

router = Router()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


class Сценарий(StatesGroup):
    """Шаги диалога: ответ на вакансию → готовность → ответы."""

    ответ_на_вакансию = State()
    вопрос_готовности = State()
    ответы_на_вопросы = State()


class АдминПравка(StatesGroup):
    """Шаги правки конфига из админ-меню."""

    вакансия = State()
    вопросы = State()


КНОПКА_ВАКАНСИЯ = "📋 Сменить вакансию"
КНОПКА_ВОПРОСЫ = "❓ Сменить вопросы"
КНОПКА_ЗАКРЫТЬ = "✖️ Закрыть меню"

МЕНЮ_АДМИНА = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=КНОПКА_ВАКАНСИЯ)],
        [KeyboardButton(text=КНОПКА_ВОПРОСЫ)],
        [KeyboardButton(text=КНОПКА_ЗАКРЫТЬ)],
    ],
    resize_keyboard=True,
)

УБРАТЬ_МЕНЮ = ReplyKeyboardRemove()


async def конфиг_или_сообщение(message: Message):
    """Читает конфиг; при неполадке пишет кандидату и возвращает None."""
    try:
        return config_loader.load_config()
    except ValueError as ошибка:
        logging.error("конфиг: %s", ошибка)
        await message.answer(
            "Сценарий временно недоступен: повреждён конфиг бота."
            " Мы уже чиним, попробуйте позже."
        )
        return None


def собери_карточку(
    имя: str,
    ник: str,
    тг_ид: int,
    исход: str,
    вердикт: str,
    ответ_вакансии: str,
    ответы: dict,
) -> str:
    """Текст карточки кандидата для админов."""
    строки = [
        "Карточка кандидата",
        f"Кандидат: {имя} ({ник}), tg_id {тг_ид}",
        f"Исход: {исход}",
        f"Вердикт: {вердикт}",
        "",
        "Ответ на вакансию:",
        ответ_вакансии,
    ]
    если_есть_ответы = bool(ответы)
    if если_есть_ответы:
        строки.append("")
        строки.append("Ответы на вопросы:")
        for номер in sorted(ответы):
            строки.append(f"{номер}. {ответы[номер]}")
    return "\n".join(строки)


async def разослать_админам(бот, конфиг: dict, карточка: str) -> None:
    """Карточка каждому админу из конфига; пусто — только журнал."""
    админы = конфиг.get("админы") or []
    if not админы:
        logging.info("админов нет — карточка не отправлена")
        return
    for тг_ид in админы:
        try:
            await бот.send_message(тг_ид, карточка)
        except (TelegramAPIError, TelegramNetworkError) as ошибка:
            logging.warning("админ %s: %s", тг_ид, ошибка)


async def закрыть_сценарий(
    message: Message,
    state: FSMContext,
    конфиг: dict,
    исход: str,
    вердикт: str,
    ответы: dict | None = None,
) -> None:
    """Финал ветки: запись в базу, карточка админам, сброс диалога."""
    данные = await state.get_data()
    юзер = message.from_user
    ник = f"@{юзер.username}" if юзер.username else "—"
    ответ_вакансии = данные.get("ответ_вакансии", "")
    try:
        candidate_db.записать_кандидата(
            тг_ид=юзер.id,
            тг_имя=юзер.full_name,
            юзернейм=юзер.username or "",
            исход=исход,
            ответ_вакансии=ответ_вакансии,
            ответы=ответы,
        )
    except sqlite3.Error as ошибка:
        logging.warning("база: %s", ошибка)
    await state.clear()
    если_отказ = исход == "отказ"
    if если_отказ:
        return
    карточка = собери_карточку(
        имя=юзер.full_name,
        ник=ник,
        тг_ид=юзер.id,
        исход=исход,
        вердикт=вердикт,
        ответ_вакансии=ответ_вакансии,
        ответы=ответы or {},
    )
    await разослать_админам(message.bot, конфиг, карточка)


@router.message(CommandStart())
async def старт(message: Message, state: FSMContext):
    """Кнопка Старт: сброс диалога, вакансия, ждём ответ кандидата."""
    конфиг = await конфиг_или_сообщение(message)
    if конфиг is None:
        return
    await state.set_state(Сценарий.ответ_на_вакансию)
    await message.answer(конфиг["вакансия"].strip())


@router.message(Command("ид"))
async def мой_ид(message: Message):
    """Показывает свой tg_id — чтобы вписать админа в конфиг."""
    await message.answer(f"Ваш tg_id: {message.from_user.id}")


def является_админом(message: Message, конфиг: dict | None) -> bool:
    """Пользователь — админ из конфига (fail-closed при пустом)."""
    юзер = message.from_user
    return юзер is not None and юзер.id in ((конфиг or {}).get("админы") or [])


async def админ_или_сообщение(message: Message) -> dict | None:
    """Конфиг + проверка админа; если не админ — заглушку и None."""
    конфиг = await конфиг_или_сообщение(message)
    if конфиг is None:
        return None
    if not является_админом(message, конфиг):
        await message.answer("Меню только для администраторов.")
        return None
    return конфиг


@router.message(Command("админ"))
async def админ_меню(message: Message, state: FSMContext):
    """Открывает админ-меню правки конфига (только админам)."""
    конфиг = await админ_или_сообщение(message)
    if конфиг is None:
        return
    await state.clear()
    текст = (
        "Админ-меню: правки записываются в конфиг.yaml и подхватываются"
        " сразу — перезапуск не нужен. Перед каждой записью бот делает"
        " копию конфиг.yaml.bak, испорченный конфиг не уйдёт."
    )
    await message.answer(текст, reply_markup=МЕНЮ_АДМИНА)


@router.message(Command("кандидаты"))
async def список_кандидатов(message: Message):
    """Последние 10 записей базы (только админам)."""
    конфиг = await конфиг_или_сообщение(message)
    if конфиг is None:
        return
    if not является_админом(message, конфиг):
        await message.answer("Команда только для администраторов.")
        return
    try:
        записи = candidate_db.последние(10)
    except sqlite3.Error:
        logging.warning("база: недоступна для /кандидаты")
        await message.answer("База кандидатов временно недоступна.")
        return
    если_пусто = not записи
    if если_пусто:
        await message.answer("Записей пока нет.")
        return
    строки = ["Последние кандидаты:"]
    for ид, время, имя, юзернейм, исход in записи:
        ник = f"@{юзернейм}" if юзернейм else "—"
        строки.append(f"{ид}. {имя or '—'} ({ник}) — {исход}, {время}")
    await message.answer("\n".join(строки))


@router.message(F.text == КНОПКА_ВАКАНСИЯ)
async def правка_вакансии(message: Message, state: FSMContext):
    """Шаг 1 правки: просим новый текст вакансии."""
    конфиг = await админ_или_сообщение(message)
    if конфиг is None:
        return
    await state.set_state(АдминПравка.вакансия)
    await message.answer(
        "Пришлите одним сообщением новый текст вакансии — он целиком"
        " заменит текущий (это же текст уходит нейросети на проверку)."
        " Чтобы выйти без правки — «Закрыть меню»."
    )


@router.message(F.text == КНОПКА_ВОПРОСЫ)
async def правка_вопросов(message: Message, state: FSMContext):
    """Шаг 1 правки: просим вопросы списком."""
    конфиг = await админ_или_сообщение(message)
    if конфиг is None:
        return
    await state.set_state(АдминПравка.вопросы)
    await message.answer(
        "Пришлите вопросы одним сообщением, каждый с новой строки"
        " (нумерация «1.» допустима — бот её уберёт). Список целиком"
        " заменит текущий; минимум два вопроса. Чтобы выйти без правки"
        " — «Закрыть меню»."
    )


@router.message(F.text == КНОПКА_ЗАКРЫТЬ)
async def закрыть_меню(message: Message, state: FSMContext):
    """Убирает клавиатуру и снимает состояние правки."""
    конфиг = await админ_или_сообщение(message)
    if конфиг is None:
        return
    await state.clear()
    await message.answer(
        "Меню закрыто. Напоминание: /админ — открыть снова.",
        reply_markup=УБРАТЬ_МЕНЮ,
    )


@router.message(АдминПравка.вакансия, F.text)
async def сохранить_вакансию(message: Message, state: FSMContext):
    """Шаг 2 правки: запись нового текста вакансии в конфиг."""
    конфиг = await админ_или_сообщение(message)
    if конфиг is None:
        return
    try:
        config_loader.задать_вакансию(message.text.strip())
    except ValueError as ошибка:
        logging.warning("правка вакансии: %s", ошибка)
        await message.answer(
            f"Не сохранил: {ошибка}. Пришлите текст ещё раз"
            " или «Закрыть меню»."
        )
        return
    await state.clear()
    await message.answer(
        "Вакансия обновлена: новый по /start уходит кандидатам и"
        " нейросети при проверке ответа."
    )


@router.message(АдминПравка.вакансия)
async def вакансия_админ_не_текстом(message: Message):
    """Вложение вместо текста вакансии."""
    await message.answer("Пришлите, пожалуйста, текстом одним сообщением.")


@router.message(АдминПравка.вопросы, F.text)
async def сохранить_вопросы(message: Message, state: FSMContext):
    """Шаг 2 правки: запись нового списка вопросов в конфиг."""
    конфиг = await админ_или_сообщение(message)
    if конфиг is None:
        return
    список = config_loader.собрать_список_вопросов(message.text)
    если_мало = len(список) < 2
    if если_мало:
        await message.answer(
            "Получился один вопрос или пусто — нужно минимум два,"
            " каждый с новой строки. Пришлите ещё раз или «Закрыть меню»."
        )
        return
    try:
        config_loader.задать_вопросы(список)
    except ValueError as ошибка:
        logging.warning("правка вопросов: %s", ошибка)
        await message.answer(
            f"Не сохранил: {ошибка}. Пришлите список ещё раз"
            " или «Закрыть меню»."
        )
        return
    await state.clear()
    await message.answer(
        f"Вопросы обновлены: их теперь {len(список)}. Кандидатам они"
        " уходят одним сообщением с номерами; приветствие править не"
        " нужно — число вопросов бот подставит сам."
    )


@router.message(АдминПравка.вопросы)
async def вопросы_не_текстом(message: Message):
    """Вложение вместо списка вопросов."""
    await message.answer(
        "Пришлите, пожалуйста, текстом, по вопросу на строку."
    )


@router.message(Сценарий.ответ_на_вакансию, F.text)
async def ответ_на_вакансию(message: Message, state: FSMContext):
    """Ответ кандидата на вакансию: ИИ-проверка или ручная ветка."""
    конфиг = await конфиг_или_сообщение(message)
    if конфиг is None:
        return
    текст = message.text.strip()
    await state.update_data(ответ_вакансии=текст)
    вердикт = None
    если_нейросеть = конфиг.get("режим_оценки", "нейросеть") == "нейросеть"
    if если_нейросеть:
        вердикт = await ai_check.оценить_ответ(
            конфиг["вакансия"].strip(), текст
        )
    if вердикт is None:
        await закрыть_сценарий(
            message,
            state,
            конфиг,
            исход="ручная",
            вердикт="ИИ выключен или недоступен",
        )
        await message.answer(конфиг["тексты"]["ручная"].strip())
        return
    количество = len(конфиг["вопросы"])
    если_подошёл = вердикт["подходит"]
    if если_подошёл:
        await state.set_state(Сценарий.вопрос_готовности)
        await message.answer(
            конфиг["тексты"]["приветствие"]
            .replace("{N}", str(количество))
            .strip()
        )
        return
    await закрыть_сценарий(
        message,
        state,
        конфиг,
        исход="отказ",
        вердикт=f"отказ ИИ: {вердикт.get('причина', '')}",
    )
    await message.answer(конфиг["тексты"]["отказ"].strip())


@router.message(Сценарий.ответ_на_вакансию)
async def вакансия_не_текстом(message: Message):
    """Вложение вместо текста — просим ответить текстом."""
    await message.answer("Напишите, пожалуйста, ответ текстом.")


@router.message(Сценарий.вопрос_готовности, F.text)
async def готовность(message: Message, state: FSMContext):
    """Кандидат согласился на вопросы («да») или отложил («нет»)."""
    конфиг = await конфиг_или_сообщение(message)
    if конфиг is None:
        return
    ответ = message.text.strip().lower()
    if ответ.startswith("да"):
        await задать_опрос(message, state, конфиг)
        return
    если_нет = ответ.startswith("нет")
    if если_нет:
        await state.clear()
        await message.answer(конфиг["тексты"]["после_нет"].strip())
        return
    await message.answer(конфиг["тексты"]["да_или_нет"].strip())


@router.message(Сценарий.вопрос_готовности)
async def готовность_не_текстом(message: Message):
    """Вложение вместо да/нет."""
    await message.answer("Ответьте одним словом: да или нет.")


async def задать_опрос(
    message: Message, state: FSMContext, конфиг: dict
) -> None:
    """Отправляет все вопросы одним сообщением с номерами."""
    await state.set_state(Сценарий.ответы_на_вопросы)
    блоки = [конфиг["тексты"]["опросник_вступление"].strip()]
    блоки.extend(
        f"{номер}. {вопрос}"
        for номер, вопрос in enumerate(конфиг["вопросы"], start=1)
    )
    блоки.append(конфиг["тексты"]["инструкция_ответов"].strip())
    await message.answer("\n\n".join(блоки))


@router.message(Сценарий.ответы_на_вопросы, F.text)
async def ответы_на_вопросы(message: Message, state: FSMContext):
    """Ответы: разбор по номерам, полнота, финал и карточка админам."""
    конфиг = await конфиг_или_сообщение(message)
    if конфиг is None:
        return
    количество = len(конфиг["вопросы"])
    разбор = config_loader.разобрать_ответы(message.text, количество)
    if разбор is None:
        await message.answer(
            конфиг["тексты"]["повтор_ответов"].strip()
        )
        return
    await закрыть_сценарий(
        message,
        state,
        конфиг,
        исход="подошёл",
        вердикт="все вопросы отвечены",
        ответы=разбор,
    )
    await message.answer(конфиг["тексты"]["финал"].strip())


@router.message(Сценарий.ответы_на_вопросы)
async def ответы_не_текстом(message: Message):
    """Вложение вместо ответов — напоминаем формат."""
    await message.answer("Ответьте текстом: 1-…, 2-…, 3-… .")


async def main() -> None:
    """Точка входа: токен, база, диспетчер, long polling Telegram."""
    токен = config_loader.env_value("BOT_TOKEN")
    if not токен:
        sys.exit(
            "Нет токена: запишите BOT_TOKEN=... в файл .env рядом с "
            "bot.py (образец — .env.example)."
        )
    try:
        candidate_db.init_db()
    except sqlite3.Error as ошибка:
        logging.warning("база кандидатов: %s", ошибка)
    диспетчер = Dispatcher()
    диспетчер.include_router(router)
    while True:
        бот = Bot(token=токен)
        try:
            await диспетчер.start_polling(бот)
        except TelegramNetworkError as ошибка:
            logging.error("сеть: %s — переподключение через 15 с", ошибка)
            await asyncio.sleep(15)


if __name__ == "__main__":
    asyncio.run(main())
