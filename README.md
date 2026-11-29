# Остаточные знания — Московский Политех

Система планирования проверок знаний студентов, ведения результатов и подготовки
отчётности. Бэкенд — FastAPI и MySQL, фронтенд — Next.js.

## Быстрый запуск

Скопируйте `.env.example` в `.env`. Укажите одинаковые реквизиты MySQL
в `MYSQL_*` и `DATABASE_URL`. Для запуска через Compose хост базы в URL — `db`.
Для входа под демонстрационным пользователем задайте `DEMO_DATA=true`.

```sh
docker compose up --build -d
```

Приложение будет доступно на <http://localhost:8010/py/login>.

## Локальная разработка

### Фронтенд в Docker

Этот вариант подходит для проверки приложения. После правок интерфейса
пересоберите сервис. Приложение будет доступно на <http://localhost:8010/py/login>.

```sh
docker compose up --build -d frontend
```

### Фронтенд с автообновлением

Для частых правок интерфейса запустите Next.js на хосте. Понадобятся Node.js 22+
и pnpm 11. Бэкенд в примере работает в Docker на порту `8001`.

```sh
docker compose up --wait backend
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend dev
```

Приложение будет доступно на <http://localhost:3000/py/login>.

### Бэкенд вне Docker

Для отладки FastAPI вне Docker нужен Python 3.12+. Укажите `127.0.0.1`
вместо `db` в `DATABASE_URL` и откройте Swagger на `http://localhost:8001/docs`.

```sh
docker compose up --wait db
python -m venv .venv
. .venv/bin/activate
python -m pip install -e './backend[dev]'
alembic -c backend/alembic.ini upgrade head
python -m uvicorn app.main:app --reload --port 8001
```

Для проверок бэкенда используйте `python -m pytest backend/tests` и `ruff check backend`.
Остальные проверки описаны в [workflow CI](.github/workflows/ci.yml).

## Продакшн

Пуш в `main` запускает сборку в GitHub Actions и деплой образов из GHCR по SSH. [Workflow деплоя](.github/workflows/deploy.yml)

| Параметр Actions | Тип | Назначение |
| --- | --- | --- |
| `SERVER_HOST` | Секрет | Адрес сервера |
| `SERVER_USER` | Секрет | SSH-пользователь |
| `SSH_PRIVATE_KEY` | Секрет | Приватный SSH-ключ |
| `SERVER_PROJECT_DIR` | Переменная | Путь к клону. По умолчанию `~/business-automation` у SSH-пользователя |

В каталоге проекта нужен `.env` с `APP_ENV=production`.
На общем домене Nginx направляет `/py` во фронтенд. [Шаблон Nginx](nginx/py-location.conf)

Локальный вход в проде отключён. Университетский SSO пока не подключён (ожидается).

## Документация

- [Требования и рабочие сценарии](docs/requirements.md)
- [Архитектура и границы модулей](docs/architecture.md)
