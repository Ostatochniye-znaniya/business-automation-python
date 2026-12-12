# Остаточные знания — Московский Политех

Планирование проверок остаточных знаний, учёт результатов и подготовка отчётов.

## Запуск

Установите Docker с Compose и скопируйте [`.env.example`](.env.example) в `.env`.

### Автономный стенд

Compose создаст локальную MySQL и загрузит демоданные. На странице входа выберите роль.

```sh
docker compose up --build --wait
```

Приложение будет доступно по адресу <http://localhost:8010/py/login>.

Swagger будет доступен по адресу <http://localhost:8001/docs>.

### Стенд с общей базой

В `.env` укажите строку подключения к общей MySQL в `DATABASE_URL`.

**Из исходников**

```sh
docker compose -f docker-compose.yml -f docker-compose.production.yml \
  up --build --no-deps --wait backend frontend
```

**Из готовых образов**

Укажите в `BACKEND_IMAGE` и `FRONTEND_IMAGE` полные имена образов с тегами.

```sh
docker compose -f docker-compose.yml -f docker-compose.production.yml \
  up --pull always --no-build --no-deps --wait backend frontend
```

## `.env`

<details>
<summary>Режим работы, порты и образы</summary>

| Переменная | Назначение |
| --- | --- |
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
| `DEMO_DATA` | Демоданные и вход по роли. По умолчанию включены только на автономном стенде |

</details>

<details>
<summary>Вход и справочник студентов</summary>

| Переменная | Назначение |
| --- | --- |
| `SHARED_SESSION_SECRET` | Ключ сессии от 32 символов. Обязателен в `production` или при подключении справочника студентов |
| `NEXT_PUBLIC_ADMIN_AUTH_BASE` | Адрес сервиса входа при сборке фронтенда |
| `NEXT_PUBLIC_SERVICE_NAME` | Имя приложения в сервисе входа при сборке фронтенда |
| `SHARED_AUTH_PROFILE_URL` | HTTPS-адрес API для проверки токена и получения профиля |
| `SHARED_STUDENT_DIRECTORY_URL` | HTTPS-адрес справочника студентов для заполнения шаблона отчёта |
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
