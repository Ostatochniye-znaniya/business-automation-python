# Остаточные знания — Московский Политех

Планирование проверок остаточных знаний, учёт результатов и подготовка отчётов.

## Запуск

Установите Docker с Compose. При первом запуске скопируйте [`.env.example`](.env.example) в `.env` из корня проекта.

```sh
cp .env.example .env
```

### Автономный стенд

Настройки по умолчанию уже подходят. Compose создаст локальную MySQL и загрузит демоданные. На странице входа выберите сотрудника.

```sh
docker compose up --build --wait
```

Приложение будет доступно по адресу <http://localhost:8010/py/login>.

Swagger будет доступен по адресу <http://localhost:8001/docs>.

### Обновление статусов приказов

При автономном запуске ограничение статусов обновляется контейнером `migrate`.
Для общей MySQL перед запуском новой версии API выполните миграцию с настроенным
подключением к базе и правами `ALTER TABLE`.

```sh
docker compose run --rm --no-deps backend python -m app.db.order_status_migration
```

Загрузка PDF извлекает доступные поля из текстового слоя. Проверьте их перед
сохранением. Для сканов поля заполняются вручную. Исходный PDF сохраняется
вместе с карточкой.

### Стенд с общей базой

В `.env` укажите строку подключения к общей MySQL в `DATABASE_URL` и измените три настройки.

```dotenv
APP_ENV=production
COMPOSE_PROFILES=
DEMO_DATA=false
```

Для входа заполните `AUTH_BASE`, `SERVICE_NAME` и `SHARED_SESSION_SECRET`. Для проверки токена укажите `SHARED_AUTH_PROFILE_URL` или `AUTH_INTROSPECTION_URL`.
В сервисе авторизации зарегистрируйте адрес возврата `https://<ваш-домен>/py/auth-redirect`.

**Из исходников**

```sh
docker compose -f docker-compose.yml up --build --wait
```

**Из готовых образов**

Укажите в `BACKEND_IMAGE` и `FRONTEND_IMAGE` полные имена образов с тегами.

```sh
docker compose -f docker-compose.yml -f docker-compose.production.yml \
  up --pull always --no-build --wait backend frontend
```

## `.env`

<details>
<summary>Режим работы, порты и образы</summary>

| Переменная | Назначение |
| --- | --- |
| `COMPOSE_PROFILES` | `standalone` для локальной MySQL, пустое значение для общей базы |
| `APP_ENV` | `development` для разработки, `production` для рабочего стенда |
| `DATABASE_URL` | Подключение к MySQL в формате `mysql+asyncmy://user:password@host:3306/database` |
| `APP_PORT` | Порт фронтенда на хосте, по умолчанию `8010` |
| `BACKEND_PORT` | Порт API на хосте, по умолчанию `8001` |
| `BACKEND_IMAGE` | Имя образа API с тегом |
| `FRONTEND_IMAGE` | Имя образа фронтенда с тегом |

</details>

<details>
<summary>Локальная MySQL и демоданные</summary>

| Переменная | Назначение |
| --- | --- |
| `MYSQL_DATABASE` | Имя базы из `DATABASE_URL` |
| `MYSQL_USER` | Пользователь из `DATABASE_URL` |
| `MYSQL_PASSWORD` | Пароль пользователя из `DATABASE_URL` |
| `MYSQL_ROOT_PASSWORD` | Пароль администратора MySQL |
| `MYSQL_PORT` | Порт MySQL на хосте, по умолчанию `3306` |
| `DEMO_DATA` | `true` включает демоданные и вход без пароля. Для общей базы укажите `false` |

</details>

<details>
<summary>Вход и справочник студентов</summary>

| Переменная | Назначение |
| --- | --- |
| `SHARED_SESSION_SECRET` | Ключ сессии от 32 символов. Обязателен в `production` или при подключении справочника студентов |
| `AUTH_BASE` | Базовый HTTPS-адрес сервиса входа |
| `SERVICE_NAME` | Имя приложения в сервисе входа |
| `SHARED_AUTH_PROFILE_URL` | HTTPS-адрес API для проверки токена и получения профиля |
| `SHARED_STUDENT_DIRECTORY_URL` | HTTPS-адрес справочника студентов для ведомостей и отчётов при отсутствии локального списка группы |
| `AUTH_INTROSPECTION_URL` | HTTPS-адрес проверки Bearer-токенов, если нет API профиля |
| `AUTH_INTROSPECTION_CLIENT_ID` | Идентификатор клиента для проверки токенов, если его требует провайдер |
| `AUTH_INTROSPECTION_CLIENT_SECRET` | Секрет клиента для проверки токенов, если его требует провайдер |

</details>

<details>
<summary>Хранение файлов в MinIO</summary>

По умолчанию файлы хранятся в Docker-томе `report_files`.

| Переменная | Назначение |
| --- | --- |
| `S3_ENDPOINT` | Адрес MinIO, доступный из контейнера API |
| `S3_BUCKET` | Бакет, по умолчанию `knowledgeapp-documents` |
| `S3_ACCESS_KEY` | Идентификатор ключа доступа |
| `S3_SECRET_KEY` | Секретный ключ |
| `S3_REGION` | Регион, по умолчанию `us-east-1` |

</details>
