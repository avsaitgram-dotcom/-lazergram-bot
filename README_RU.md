# LAZERGRAM — backend MVP

Это **рабочий серверный прототип отдельного мессенджера**, а не готовый APK и не патч exteraGram. Он не создаёт Telegram-аккаунты и не подключается к Telegram MTProto. Виртуальный `+888` — идентификатор внутри LAZERGRAM.

## Что реализовано
- Telegram-бот выдаёт шестизначный одноразовый код для номера `+888...`.
- HTTP API проверяет код (10 минут, одноразовый) и выдаёт токен сессии.
- Регистрация: имя, фамилия, уникальный `@username`, необязательная ссылка на аватар.
- Добавление контакта по username.
- Отправка и получение истории текстовых сообщений через API.
- SQLite для хранения пользователей, кодов, сессий, контактов и сообщений.
- Android Kotlin API-клиент `LazergramApi.kt`.

## Запуск локально
Требуется Python 3.10+; внешние Python-пакеты не нужны.

Linux/macOS/Termux:
```bash
export LAZER_BOT_TOKEN='ТОКЕН_ОТ_BOTFATHER'
python backend/server.py
```

Windows PowerShell:
```powershell
$env:LAZER_BOT_TOKEN='ТОКЕН_ОТ_BOTFATHER'
python backend/server.py
```

Сервер слушает порт `8080` (или переменную `PORT`). Проверка: открой `http://127.0.0.1:8080/health`.

В Telegram открой `@LazergramAuthBot`, отправь `/start`, затем `/number +8881234567`. В LAZERGRAM-клиенте нужно вызвать `POST /verify` с этим номером и кодом. После успешной проверки API вернёт `token`; его нужно использовать в заголовке `Authorization: Bearer TOKEN`.

## API
Все тела запросов — JSON.

- `GET /health` — проверка сервера.
- `POST /request_code` — `{"phone":"+8881234567"}`; проверяет, что бот уже выдавал код.
- `POST /verify` — `{"phone":"+8881234567","code":"123456"}`; возвращает токен сессии.
- `POST /register` — `{"token":"...","first_name":"Имя","last_name":"Фамилия","username":"username","avatar_url":""}`.
- `GET /me` — текущий пользователь.
- `POST /contacts/add` — `{"username":"username"}`.
- `GET /contacts` — контакты.
- `POST /messages/send` — `{"recipient_id":2,"body":"Привет"}`.
- `GET /messages?user_id=2` — история диалога.

Для всех запросов после авторизации, кроме `/register`, нужен заголовок `Authorization: Bearer TOKEN`.

## Важно перед публичным запуском
Это MVP, не production-релиз: добавь HTTPS, ограничение частоты запросов, защиту от перебора кодов, управление сессиями и постоянный диск/внешнюю БД. На Render локальный файл SQLite может быть потерян при пересоздании инстанса, если не подключить persistent disk или PostgreSQL. Не публикуй токен бота.

## Что ещё не сделано
Архив **не содержит интеграцию экранов авторизации в исходник exteraGram, UI чатов, звонки, push-уведомления или готовый APK**. Kotlin-файл — API-клиент, который нужно встроить в Android-приложение. Этот сервер сам по себе не превращает Telegram-клиент в отдельный мессенджер.
