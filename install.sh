#!/usr/bin/env bash
# Установка бота скрининга кандидатов на Linux-VPS с systemd.
# Запуск из папки бота: sudo ./install.sh
# Повторный запуск безопасен: пересобирает venv и перезапускает сервис.
set -euo pipefail

PAPKA="$(cd "$(dirname "$0")" && pwd)"
IME_SERVISA="screening-bot"
# Сервис работает от обычного пользователя, не от root: ему нужны права
# на запись в эту папку — тут база кандидатов.db и правки конфиг.yaml
# из админ-меню бота.
POLZOVATEL="${SUDO_USER:-root}"

systemd_unit_install() {
    sed -e "s|__ПАПКА__|$PAPKA|g" \
        -e "s|__ПОЛЬЗОВАТЕЛЬ__|$POLZOVATEL|g" \
        "$PAPKA/screening-bot.service.template" \
        > "/etc/systemd/system/$IME_SERVISA.service"
}

if [ "$(id -u)" -ne 0 ]; then
    echo "Запустите с sudo: sudo ./install.sh"
    exit 1
fi

# 1. Python 3.10+
if ! command -v python3 >/dev/null 2>&1; then
    echo "python3 не найден. На Ubuntu/Debian: sudo apt install python3 python3-venv"
    exit 1
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
    echo "Нужен Python 3.10 или новее, сейчас: $(python3 --version)"
    exit 1
fi

# 2. .env с токеном
if [ ! -f "$PAPKA/.env" ]; then
    cp "$PAPKA/.env.example" "$PAPKA/.env"
    echo "Создал .env из .env.example."
fi
# Код читает ключи из этого файла сам (config_loader.env_value),
# поэтому EnvironmentFile в юните не нужен.

# 3. Если сервис уже работал — остановить на время обновления.
если_активен="$(systemctl is-active "$IME_SERVISA" 2>/dev/null || true)"
if [ "$если_активен" = "active" ]; then
    systemctl stop "$IME_SERVISA"
    echo "Остановил старый сервис на время обновления."
fi

# 4. Виртуальное окружение и зависимости
if ! python3 -m venv "$PAPKA/venv" 2>/dev/null; then
    echo "Не удалось создать venv. На Ubuntu/Debian: sudo apt install python3-venv"
    exit 1
fi
"$PAPKA/venv/bin/pip" install --upgrade pip >/dev/null
"$PAPKA/venv/bin/pip" install -r "$PAPKA/requirements.txt"
rm -rf "$PAPKA/__pycache__"

# 5. Юнит и права
systemd_unit_install
chown -R "$POLZOVATEL" "$PAPKA"
systemctl daemon-reload

# 6. Без токена сервис не включаем: он бы перезапускался в цикле.
if ! grep -qE '^BOT_TOKEN=.+' "$PAPKA/.env"; then
    echo "Установлен, но не включён: в $PAPKA/.env нет строки BOT_TOKEN=<токен>."
    echo "Запишите токен от @BotFather и ключ ИИ-сервиса, затем:"
    echo "    sudo systemctl enable --now $IME_SERVISA"
    exit 0
fi

# 7. Включить и запустить
systemctl enable "$IME_SERVISA" >/dev/null
systemctl restart "$IME_SERVISA"

echo "Готово. Статус: systemctl status $IME_SERVISA"
echo "Логи: journalctl -u $IME_SERVISA -f"
echo "Проверка: напишите боту /start — придёт текст вакансии из конфиг.yaml."
