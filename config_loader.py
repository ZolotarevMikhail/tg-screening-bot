# -*- coding: utf-8 -*-
"""Чтение конфиг.yaml, переменных окружения и разбор ответов кандидата.

Чистые функции без Telegram — их проверяет test_karkas.py.
Единая точка правды о структуре конфига и формате ответов опросника.
"""

import json
import os
import re
import shutil

import yaml

CONFIG_FILE = "конфиг.yaml"
ENV_FILE = ".env"

РЕЖИМЫ_ОЦЕНКИ = ("нейросеть", "выкл")
ОБЯЗАТЕЛЬНЫЕ_ТЕКСТЫ = (
    "приветствие",
    "опросник_вступление",
    "инструкция_ответов",
    "да_или_нет",
    "после_нет",
    "ручная",
    "отказ",
    "финал",
    "повтор_ответов",
)

# Метка ответа: номер от 1 до N и разделитель -, ., ) или :
# после начала строки, пробела, запятой или точки с запятой.
ГЕОНИТ_МЕТКИ = re.compile(r"(?:^|(?<=[\s,;]))(\d{1,2})\s*[-.):]\s*")


def load_config(path: str = CONFIG_FILE) -> dict:
    """Читает и проверяет конфиг.yaml; неполадки — ValueError с текстом."""
    if not os.path.exists(path):
        raise ValueError(f"не найден файл «{path}» рядом с ботом")
    with open(path, "r", encoding="utf-8") as конфиг_файл:
        try:
            данные = yaml.safe_load(конфиг_файл)
        except yaml.YAMLError as ошибка:
            raise ValueError(
                f"конфиг.yaml не читается как YAML: {ошибка}"
            ) from ошибка
    validate_config(данные)
    return данные


def validate_config(данные) -> None:
    """Проверяет обязательные секции; при неполадке — ValueError."""
    if not isinstance(данные, dict):
        raise ValueError("конфиг.yaml должен быть набором секций")
    for ключ in ("вакансия", "вопросы", "тексты"):
        if ключ not in данные:
            raise ValueError(f"в конфиге нет секции «{ключ}»")
    if not str(данные["вакансия"]).strip():
        raise ValueError("текст вакансии пуст")
    вопросы = данные["вопросы"]
    if not isinstance(вопросы, list) or not вопросы:
        raise ValueError("секция «вопросы» пуста или не список")
    for позиция, вопрос in enumerate(вопросы, start=1):
        if not isinstance(вопрос, str) or not вопрос.strip():
            raise ValueError(f"вопрос №{позиция} пустой или не строка")
    тексты = данные["тексты"]
    if not isinstance(тексты, dict):
        raise ValueError("секция «тексты» должна быть набором строк")
    for имя in ОБЯЗАТЕЛЬНЫЕ_ТЕКСТЫ:
        значение = тексты.get(имя)
        if not isinstance(значение, str) or not значение.strip():
            raise ValueError(f"в «текстах» нет строки «{имя}»")
    режим = данные.get("режим_оценки", "нейросеть")
    if режим not in РЕЖИМЫ_ОЦЕНКИ:
        raise ValueError(
            f"режим_оценки «{режим}», а можно: «нейросеть» или «выкл»"
        )
    админы = данные.get("админы", [])
    если_ошибка = not isinstance(админы, list) or any(
        not isinstance(админ, int) for админ in админы
    )
    if если_ошибка:
        raise ValueError("«админы» — список чисел tg_id (может быть пуст)")


def env_value(имя: str, путь: str = ENV_FILE) -> str:
    """Значение переменной окружения или строки KEY=... из файла .env."""
    значение = os.environ.get(имя, "")
    if значение.strip():
        return значение.strip()
    if not os.path.exists(путь):
        return ""
    with open(путь, "r", encoding="utf-8") as env_файл:
        for строка in env_файл:
            строка = строка.strip()
            if строка.startswith("#") or "=" not in строка:
                continue
            ключ, _, правое = строка.partition("=")
            if ключ.strip() == имя:
                return правое.strip().strip('"').strip("'")
    return ""


def границы_секции(текст: str, ключ: str) -> tuple[int, int] | None:
    """Диапазон строк секции ключа: сам ключ + его значение.

    Значение — все подряд строки с начала строки, отступом или пустые
    (комментарии следующей секции в диапазон не попадают).
    """
    строки = текст.splitlines(keepends=True)
    старт = None
    for позиция, строка in enumerate(строки):
        if строка.startswith(f"{ключ}:"):
            старт = позиция
            break
    if старт is None:
        return None
    конец = старт + 1
    while конец < len(строки):
        строка = строки[конец]
        if not строка.strip() or строка.startswith((" ", "\t")):
            конец += 1
        else:
            break
    return старт, конец


def собрать_список_вопросов(текст: str) -> list[str]:
    """Каждая непустая строка — вопрос; нумерация «1.» / «1-» убирается."""
    список = []
    for строка in (текст or "").splitlines():
        чистая = строка.strip()
        if not чистая:
            continue
        чистая = re.sub(r"^\d{1,2}\s*[.)-]\s*", "", чистая).strip()
        if чистая:
            список.append(чистая)
    return список


def _заменить_секцию(путь: str, ключ: str, новые_строки: list) -> None:
    """Меняет секцию в YAML-файле точечной заменой строк.

    Перед записью — копия «.bak»; после — валидация; не прошла —
    откат копии. Комментарии вне секции сохраняются.
    """
    with open(путь, "r", encoding="utf-8") as файл:
        текст = файл.read()
    границы = границы_секции(текст, ключ)
    if границы is None:
        raise ValueError(f"в конфиге нет секции «{ключ}»")
    старт, конец = границы
    строки = текст.splitlines(keepends=True)
    новый = "".join(строки[:старт]) + "".join(новые_строки) + "".join(
        строки[конец:]
    )
    бэкап = f"{путь}.bak"
    shutil.copy2(путь, бэкап)
    with open(путь, "w", encoding="utf-8") as файл:
        файл.write(новый)
    try:
        load_config(путь)
    except ValueError as ошибка:
        with open(бэкап, "r", encoding="utf-8") as резерв:
            старый = резерв.read()
        with open(путь, "w", encoding="utf-8") as файл:
            файл.write(старый)
        raise ValueError(
            f"правка «{ключ}» не прошла проверку ({ошибка}); "
            "конфиг откатан к копии .bak"
        ) from ошибка


def задать_вакансию(текст: str, путь: str = CONFIG_FILE) -> None:
    """Записывает новый текст вакансии в секцию «вакансия»."""
    чистый = str(текст).strip()
    if not чистый:
        raise ValueError("новый текст вакансии пуст")
    блок = ["вакансия: |\n"]
    for строка in чистый.splitlines():
        блок.append(f"  {строка}\n" if строка.strip() else "\n")
    блок.append("\n")
    _заменить_секцию(путь, "вакансия", блок)


def задать_вопросы(вопросы: list, путь: str = CONFIG_FILE) -> None:
    """Записывает список вопросов (требуется минимум два)."""
    if not isinstance(вопросы, list) or len(вопросы) < 2:
        raise ValueError("нужно минимум два вопроса")
    блок = ["вопросы:\n"]
    for вопрос in вопросы:
        блок.append(f"  - {json.dumps(вопрос, ensure_ascii=False)}\n")
    блок.append("\n")
    _заменить_секцию(путь, "вопросы", блок)


def разобрать_ответы(текст: str, всего: int):
    """'1-Михаил, 2-Москва...' → {1: 'Михаил', 2: 'Москва', ...} или None.

    Метки: номер через разделитель -, ., ) или :. Нумерация должна
    идти подряд от 1 до N без пропусков и повторов; пустой ответ
    на вопрос тоже считается сбоем разбора.
    """
    if not isinstance(текст, str) or всего < 1:
        return None
    метки = [
        (int(совпадение.group(1)), совпадение.end(), совпадение.start())
        for совпадение in ГЕОНИТ_МЕТКИ.finditer(текст)
    ]
    если_ошибка = [номер for номер, _, _ in метки] != list(
        range(1, всего + 1)
    )
    if если_ошибка:
        return None
    ответы = {}
    for позиция, (номер, старт_текста, старт_метки) in enumerate(метки):
        если_последняя = позиция + 1 == len(метки)
        конец = (
            len(текст)
            if если_последняя
            else метки[позиция + 1][2]
        )
        часть = текст[старт_текста:конец].strip().strip(",;")
        часть = часть.strip()
        if not часть:
            return None
        ответы[номер] = часть
    return ответы
