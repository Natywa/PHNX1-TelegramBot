
# PHNX1 Telegram Bot — Render.com Deploy

## Быстрый деплой (без установки Python у себя)
1) Создайте аккаунт на https://render.com (бесплатно).
2) Залейте эту папку в GitHub как репозиторий (кнопка «Add file → Upload files»).
3) На Render: New → Blueprint → укажите ссылку на ваш GitHub репозиторий.
4) Render покажет переменные окружения:
   - TELEGRAM_TOKEN: вставьте токен из @BotFather
   - ADMINS: ваш Telegram ID (узнаем после /start, можно пока оставить пустым)
5) Нажмите «Deploy». Через 1–2 минуты worker запустится.
6) Откройте своего бота в Telegram и отправьте /start.

## Импорт CSV (как админ)
Отправляйте боту CSV-файл с подписью (caption) командой, например:
/import guides
Поддерживаемые: guides, arrivals, reservations, pickups, departures, catalog.
