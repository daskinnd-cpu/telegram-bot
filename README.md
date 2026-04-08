# Telegram-бот записи к мастеру (маникюр / педикюр)

Стек: **Python 3.12+**, **aiogram 3.x**, **SQLite** (aiosqlite), **APScheduler** (напоминания за 24 ч и ежедневная проверка «пропущенных» задач).

Проект в папке **`belokovs_nail_booking_bot`** (отдельно от старого `belokovs_manicure_bot`).

## Возможности

- Календарь на ~31 день, выбор слота, **одна будущая запись на пользователя** (атомарная транзакция в БД).
- После подтверждения: **предоплата 10–50%** (настраивается в админке), реквизиты, запрос **чека** → пересылка админу.
- Напоминание **за 24 часа** до визита; при отмене — задача удаляется; после перезапуска бота задачи **восстанавливаются из БД** + подстраховка каждые **10 минут**.
- Через **30 дней** после даты визита — мягкое напоминание вернуться (ежедневно в **11:00** по `TIMEZONE`).
- Проверка **подписки на канал** (`getChatMember`), кнопки **Прайс**, **Портфолио**, **Ваши записи**; при активной записи кнопка **«Записаться»** скрыта.
- Админ-панель (только `ADMIN_ID`): рабочие дни, слоты, закрытие дня, отмена записей, расписание на дату, **предоплата и реквизиты**.

## Установка (локально)

**Папка проекта:** `C:\Users\User\Documents\belokovs_nail_booking_bot` (не `C:\Users\User\belokovs_nail_booking_bot`).

### Windows (проще всего)

1. Откройте проводник и перейдите в `Документы\belokovs_nail_booking_bot`.
2. Дважды щёлкните **`setup.bat`** — создастся `venv`, установятся пакеты, появится `.env` из примера.
3. Откройте `.env` в блокноте, укажите `BOT_TOKEN` и `ADMIN_ID`.
4. Запустите **`run.bat`**.

Если `setup.bat` пишет, что Python не найден: установите [Python 3.12+](https://www.python.org/downloads/), при установке включите **«Add python.exe to PATH»**, перезапустите терминал. Если команда `python` всё ещё не находится, обычно работает **`py`** (лаунчер Windows) — `setup.bat` использует `py -3`, если он есть.

### Вручную в PowerShell

```powershell
cd $env:USERPROFILE\Documents\belokovs_nail_booking_bot
py -3 -m venv venv
.\venv\Scripts\Activate.ps1
py -3 -m pip install -r requirements.txt
copy .env.example .env
py -3 bot.py
```

```bash
cd belokovs_nail_booking_bot
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Отредактируйте `.env`: `BOT_TOKEN`, `ADMIN_ID`, `CHANNEL_ID`, `CHANNEL_LINK`, `SCHEDULE_CHANNEL_ID` (лучше отдельный канал под «доску» записей; бот должен быть **администратором** этого канала).

Пример (подставьте свои значения):

```env
BOT_TOKEN=8679483463:AAF5bSfBn4zwz8ItI5JHnP8cMCCxpi45ylE
ADMIN_ID=7915286791
CHANNEL_ID=@belokovs
CHANNEL_LINK=https://t.me/belokovs
SCHEDULE_CHANNEL_ID=@ваш_канал_расписания
TIMEZONE=Europe/Moscow
CALENDAR_DAYS_AHEAD=31
```

Если токен когда-либо попадал в переписку — сгенерируйте новый в [@BotFather](https://t.me/BotFather).

Запуск:

```bash
python bot.py
```

База SQLite создаётся в `data/bot.db`.

## Заливка на сервер (Docker)

На VPS с Docker:

```bash
scp -r belokovs_nail_booking_bot user@server:/opt/
ssh user@server
cd /opt/belokovs_nail_booking_bot
cp .env.example .env && nano .env
docker compose up -d --build
```

Каталог `./data` в `docker-compose.yml` примонтирован в контейнер — база сохраняется при пересоздании контейнера.

Переменные окружения можно задать и без файла: `docker run -e BOT_TOKEN=...` и т.д.

Режим **webhook** (за reverse-proxy / Cloudflare Tunnel): в `.env` задайте `BOT_MODE=webhook`, `WEBHOOK_URL=https://ваш-домен` (без слэша в конце), при необходимости `WEBHOOK_SECRET`.

## Безопасность

Если токен бота когда-либо светился в чате — откройте [@BotFather](https://t.me/BotFather) и **сгенерируйте новый токен**, обновите `.env`.

## Структура проекта

```
belokovs_nail_booking_bot/
├── bot.py                 # Точка входа, polling / webhook, планировщик
├── config.py              # Настройки из .env, прайс HTML, цены услуг
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── README.md
├── data/                  # bot.db (создаётся автоматически)
├── database/
│   └── db.py              # SQLite, транзакция reserve_booking
├── handlers/
│   ├── common.py          # Старт, меню, подписка, отмена, «Ваши записи»
│   ├── user.py            # FSM записи, предоплата, чек
│   └── admin.py           # Админ-панель (FSM)
├── keyboards/
│   └── inline.py
├── middlewares/
│   └── deps.py            # db + scheduler в хендлеры
├── states/
│   └── states.py
└── utils/
    ├── reminders.py       # APScheduler, напоминание −24 ч
    ├── followup.py        # +30 дней после визита
    ├── prepayment.py
    └── timeutil.py
```
