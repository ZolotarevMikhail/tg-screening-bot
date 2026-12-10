# -*- coding: utf-8 -*-
"""ИИ-проверка ответа кандидата против текста вакансии.

ProxyAPI (OpenAI-совместимый формат). Сбой сети, лимитов или
неожиданного ответа модели → None: бот трактует это как «ручная
проверка» и никогда не отказывает кандидату по технической причине.
Промпт каждый раз собирается заново из актуального текста вакансии
из конфига — правка вакансии без кода сразу меняет оценку.
"""

import asyncio
import json
import logging
import ssl

import aiohttp

from config_loader import env_value

try:  # venv-питон не видит системные CA macOS — ловушка 08.12
    import certifi

    SSL_КОНТЕКСТ = ssl.create_default_context(cafile=certifi.where())
except ImportError:  # обычный питон macOS CA смотрит сам
    SSL_КОНТЕКСТ = ssl.create_default_context()

URL_ПО_УМОЛЧАНИЮ = "https://api.proxyapi.ru/openai/v1/chat/completions"
МОДЕЛЬ_ПО_УМОЛЧАНИЮ = "gpt-4o-mini"
ТАЙМАУТ_СЕК = 30

# Правило «не выдумывай требований» и «пропуск деталей — минус» —
# по поведению живого разбора (анализ Крисс 08.12 в плане задачи).
СИСТЕМНЫЙ_ПРОМПТ = (
    "Ты — помощник менеджера по подбору персонала. Тебе дают текст"
    " вакансии и отклик кандидата на неё. Это ПЕРВЫЙ этап отбора:"
    " оценивайте только профессиональный опыт и навыки кандидата —"
    " насколько они релевантны задачам из текста вакансии."
    " Условия работы (ставка, часы в неделю, формат удалёнки или"
    " графика) кандидаты на этом этапе НЕ пишут — им их предложат"
    " позже, на собеседовании. Отсутствие в отклике ставки, желаемого"
    " времени и обсуждения условий НЕ минус и НЕ повод для отказа."
    " Не выдумывай требований, которых в вакансии нет. Отказ — только"
    " если опыта явно мало для задач вакансии или кандидат описывает"
    " чужой для неё профиль. Ответь строго JSON без пояснений:"
    ' {"подходит": true|false, "причина": "коротко по-русски"}.'
)


async def оценить_ответ(вакансия: str, ответ: str):
    """Вернёт {'подходит': bool, 'причина': str} или None при сбое."""
    ключ = env_value("PROXYAPI_KEY")
    if not ключ or not вакансия.strip() or not ответ.strip():
        return None
    адрес = env_value("PROXYAPI_URL") or URL_ПО_УМОЛЧАНИЮ
    модель = env_value("PROXYAPI_MODEL") or МОДЕЛЬ_ПО_УМОЛЧАНИЮ
    тело = {
        "model": модель,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": СИСТЕМНЫЙ_ПРОМПТ},
            {
                "role": "user",
                "content": (
                    f"Вакансия:\n{вакансия}\n\n"
                    f"Ответ кандидата на неё:\n{ответ}"
                ),
            },
        ],
    }
    заголовки = {
        "Authorization": f"Bearer {ключ}",
        "Content-Type": "application/json",
    }
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=ТАЙМАУТ_СЕК),
            connector=aiohttp.TCPConnector(ssl=SSL_КОНТЕКСТ),
        ) as сессия:
            async with сессия.post(
                адрес, json=тело, headers=заголовки
            ) as ответ_сети:
                if ответ_сети.status != 200:
                    logging.warning(
                        "ProxyAPI: статус %s", ответ_сети.status
                    )
                    return None
                данные = await ответ_сети.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as ошибка:
        logging.warning("ProxyAPI недоступен: %s", ошибка)
        return None
    try:
        текст = данные["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        logging.warning("ProxyAPI: неожиданное тело ответа")
        return None
    return разобрать_вердикт(текст)


def разобрать_вердикт(текст: str):
    """Вынимает {'подходит': bool, 'причина': str} из ответа модели."""
    if not isinstance(текст, str):
        return None
    старт = текст.find("{")
    конец = текст.rfind("}")
    if старт < 0 or конец <= старт:
        return None
    try:
        данные = json.loads(текст[старт: конец + 1])
    except ValueError:
        return None
    если_верно = isinstance(данные, dict) and isinstance(
        данные.get("подходит"), bool
    )
    if not если_верно:
        return None
    причина = данные.get("причина", "")
    return {
        "подходит": данные["подходит"],
        "причина": причина if isinstance(причина, str) else "",
    }
