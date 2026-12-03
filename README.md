# Deribit Price Service

Сервис на FastAPI, который каждую минуту получает с Deribit index-цены `btc_usd`
и `eth_usd`, складывает их в PostgreSQL и отдаёт через HTTP API.

Стек: **Python 3.13 (requires-python >=3.12), FastAPI, aiohttp, Celery,
PostgreSQL, SQLAlchemy 2 (async), asyncpg, Alembic, Docker Compose**.

## Возможности

- Периодический сбор цен через **Celery beat + worker** (по умолчанию раз в 60 секунд).
- Асинхронный клиент Deribit на **aiohttp** с таймаутом, повторами и exponential backoff.
- Хранение тикера, цены и UNIX timestamp в PostgreSQL.
- Идемпотентная вставка по `(ticker, timestamp)` — повторные задачи не создают дубли.
- Три обязательных GET-эндпоинта с обязательным query-параметром `ticker`.
- Пагинация, валидация тикера, временного диапазона и границ int64.
- Healthcheck API, PostgreSQL и статусов Celery worker/beat.
- Структурированные логи с `request_id`/`task_id`, длительностями и причинами retry.
- Token-bucket rate limiting API и корректная обработка `Retry-After` от Deribit.
- Миграции Alembic, автоматическое применение при старте контейнера.
- Unit-тесты без внешних зависимостей и опциональные интеграционные тесты PostgreSQL.
- Docker Compose из **двух контейнеров**: приложение и PostgreSQL.
- OpenAPI-документация: `/docs`, `/redoc`, `/openapi.json`.

## Соответствие заданию

| Требование | Где реализовано |
|---|---|
| Клиент Deribit, `btc_usd`/`eth_usd` раз в минуту | `src/app/infrastructure/deribit/client.py`, `src/app/infrastructure/celery/tasks.py` |
| Сохранение тикера, цены и UNIX timestamp | `src/app/infrastructure/db/models.py`, `src/app/infrastructure/db/repository.py` |
| Все данные по валюте | `GET /api/v1/prices?ticker=btc_usd` |
| Последняя цена валюты | `GET /api/v1/prices/latest?ticker=btc_usd` |
| Цена с фильтром по дате | `GET /api/v1/prices/by-date?ticker=btc_usd&from=...&to=...` |
| PostgreSQL | `docker-compose.yml`, SQLAlchemy async + asyncpg, Alembic |
| Celery | `src/app/infrastructure/celery/` |
| Публикация | GitHub: https://github.com/DaniilShomin/Deribit-Price-Service |
| README + Design decisions | этот файл |
| Unit-тесты (опционально) | `tests/unit/` |
| Два контейнера (опционально) | `docker-compose.yml` (`app`, `db`) |
| aiohttp (опционально) | `src/app/infrastructure/deribit/client.py` |

## Архитектура

```
┌──────────────────────────────────────────────────────────────┐
│ app container                                                │
│                                                              │
│  uvicorn ──► FastAPI ──► PriceQueryService                   │
│                              │                               │
│                              ▼                               │
│  celery worker ──► PriceCollectionService ──► Repository      │
│         ▲                    │                    │          │
│         │                    ▼                    ▼          │
│  celery beat        DeribitIndexPriceClient   SQLAlchemy      │
│  (каждые 60 сек)    (aiohttp)                  (asyncpg)      │
└──────────────────────────────────────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────┐
│ db container: PostgreSQL                                     │
└──────────────────────────────────────────────────────────────┘
```

Слои:

- `domain/` — `Ticker`, `PriceTick`, инварианты. Не зависит от FastAPI, БД и Celery.
- `application/` — порты (`PriceRepository`, `IndexPriceProvider`, `Clock`), DTO и
  сервисы (`PriceCollectionService`, `PriceQueryService`). Бизнес-логика не знает,
  откуда берутся цены и где они хранятся.
- `infrastructure/` — адаптеры: aiohttp-клиент Deribit, SQLAlchemy-репозиторий,
  настройки, системные часы, Celery.
- `api/` — FastAPI-роутеры, Pydantic-схемы и DI-провайдеры.
- `main.py` — composition root для API. `collect_prices_once()` — composition root
  для фоновой задачи.

Направление зависимостей: `api/infrastructure → application → domain`. Порты
описаны через `typing.Protocol`, поэтому application-слой не импортирует
конкретные адаптеры.

## Структура проекта

```
.
├── src/app/
│   ├── api/                  # HTTP-слой
│   │   ├── dependencies.py
│   │   ├── health.py
│   │   ├── middleware.py
│   │   ├── schemas.py
│   │   └── v1/prices.py
│   ├── application/          # сценарии использования и порты
│   │   ├── dto.py
│   │   ├── errors.py
│   │   ├── ports.py
│   │   └── services.py
│   ├── core/                 # конфигурация и логирование
│   ├── domain/               # сущности и enum тикеров
│   ├── infrastructure/       # Deribit, SQLAlchemy, Celery
│   └── main.py               # фабрика FastAPI-приложения
├── migrations/               # Alembic
├── tests/unit/               # unit-тесты
├── docker/                   # entrypoint и supervisord
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
└── uv.lock
```

## Быстрый старт в Docker

Требуется Docker с Compose v2.

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
```

Поднимаются ровно два контейнера:

- `db` — PostgreSQL 17;
- `app` — миграции, uvicorn, Celery worker и Celery beat под Supervisor.

При старте `app` автоматически выполняет `alembic upgrade head`. Первые цены
появятся после срабатывания beat — не позднее чем через 60 секунд (по умолчанию).
Чтобы не ждать, можно отправить задачу вручную:

```bash
docker compose exec app celery -A app.infrastructure.celery:celery_app call prices.collect_index_prices
```

Проверка:

```bash
curl "http://localhost:8000/health"
curl "http://localhost:8000/api/v1/prices?ticker=btc_usd"
curl "http://localhost:8000/api/v1/prices/latest?ticker=btc_usd"
```

Документация: <http://localhost:8000/docs>.

Остановка:

```bash
docker compose down          # сохранить данные PostgreSQL
docker compose down -v       # удалить данные
```

Логи приложения (включая worker и beat):

```bash
docker compose logs -f app
```

### Если порт занят

По умолчанию `8000` (API) и `5432` (PostgreSQL) публикуются только на
`127.0.0.1`. Если они уже заняты, измените `APP_PORT` и `POSTGRES_PORT` в `.env`.
При локальном запуске не забудьте указать новый порт в `APP_DATABASE_URL`.

### Если `latest` возвращает 404 сразу после старта

Это нормально: beat отправляет первую задачу после первого интервала (60 секунд).
Подождите минуту или запустите сбор вручную:

```bash
docker compose exec app celery -A app.infrastructure.celery:celery_app call prices.collect_index_prices
```

## API

Все три обязательных метода — `GET`, у каждого обязательный query-параметр
`ticker`. Допустимые значения: `btc_usd`, `eth_usd`. Неизвестный или
отсутствующий тикер возвращает `422`.

### Получение всех сохранённых данных по валюте

```http
GET /api/v1/prices?ticker=btc_usd&limit=100&offset=0
```

`limit` — от 1 до 1000, по умолчанию 100. `offset` — от 0. Данные отсортированы
по времени по убыванию. В ответе есть `total` — общее число записей по тикеру,
поэтому пагинация не теряет информацию.

Пример ответа:

```json
{
  "items": [
    {"ticker": "btc_usd", "price": 54358.74, "timestamp": 1796316120},
    {"ticker": "btc_usd", "price": 54350.12, "timestamp": 1796316060}
  ],
  "total": 2,
  "limit": 100,
  "offset": 0
}
```

### Получение последней цены валюты

```http
GET /api/v1/prices/latest?ticker=btc_usd
```

Пример ответа:

```json
{"ticker": "btc_usd", "price": 54358.74, "timestamp": 1796316120}
```

Если по тикеру ещё нет данных — `404`. В JSON цена отдаётся числом (`float`),
поэтому значения с более чем 15–16 значащими цифрами могут потерять точность;
в БД и домене цена хранится как `NUMERIC(20, 8)` / `Decimal`.

### Получение цены с фильтром по дате

```http
GET /api/v1/prices/by-date?ticker=btc_usd&from=1796316000&to=1796316120
```

`from` и `to` — **включительные** границы, UNIX timestamp в секундах. Нужно
передать хотя бы одну границу; можно только `from` или только `to`.
Если `from > to` — `422`. Ответ имеет тот же формат, что и у списка.

### Служебные методы

- `GET /health` — проверяет доступность БД, используется Docker healthcheck.
- `GET /` — краткая информация о сервисе (не входит в OpenAPI).

Полная интерактивная документация и схемы — `/docs` и `/openapi.json`.

## Конфигурация

Настройки читаются из переменных окружения с префиксом `APP_` (см.
`.env.example`). Для локального запуска также поддерживается `.env` в корне.

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `APP_DATABASE_URL` | `postgresql+asyncpg://price_service:price_service@localhost:5432/price_service` | DSN PostgreSQL (только asyncpg) |
| `APP_DATABASE_ECHO` | `false` | Логировать SQL-запросы SQLAlchemy |
| `APP_DATABASE_POOL_SIZE` | `5` | Размер пула SQLAlchemy |
| `APP_DATABASE_MAX_OVERFLOW` | `5` | Дополнительные соединения пула |
| `APP_DATABASE_CONNECT_TIMEOUT_SECONDS` | `5` | Таймаут подключения к PostgreSQL |
| `APP_DATABASE_COMMAND_TIMEOUT_SECONDS` | `5` | Таймаут SQL-команды |
| `APP_DERIBIT_BASE_URL` | `https://www.deribit.com/api/v2` | База Deribit API |
| `APP_DERIBIT_TIMEOUT_SECONDS` | `10` | Таймаут HTTP-запроса |
| `APP_DERIBIT_MAX_ATTEMPTS` | `3` | Число попыток запроса |
| `APP_DERIBIT_RETRY_BACKOFF_SECONDS` | `0.5` | База exponential backoff |
| `APP_DERIBIT_MAX_RETRY_AFTER_SECONDS` | `30` | Верхняя граница ожидания по `Retry-After` |
| `APP_API_RATE_LIMIT_ENABLED` | `true` | Включить rate limiting HTTP API |
| `APP_API_RATE_LIMIT_REQUESTS` | `60` | Запросов на окно на один IP |
| `APP_API_RATE_LIMIT_WINDOW_SECONDS` | `60` | Длина окна rate limiting |
| `APP_API_RATE_LIMIT_MAX_KEYS` | `10000` | Максимум ключей (IP) в памяти |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Доверенные IP reverse proxy для `X-Forwarded-For` |
| `APP_COLLECT_INTERVAL_SECONDS` | `60` | Интервал Celery beat |
| `APP_CELERY_BROKER_URL` | `filesystem://` | Брокер Celery |
| `APP_CELERY_DATA_DIR` | `.celery` | Каталог filesystem-брокера |
| `APP_ENVIRONMENT` | `local` | Метка окружения: `local`, `staging`, `production`, `test` |
| `APP_APP_NAME` | `Deribit Price Service` | Название сервиса в OpenAPI |
| `APP_APP_VERSION` | `1.0.0` | Версия сервиса в OpenAPI и `User-Agent` |
| `APP_LOG_LEVEL` | `INFO` | Уровень логирования API, worker и beat |
| `APP_LOG_FORMAT` | `console` | Формат логов: `console` или `json`; в Compose по умолчанию `json` |

В Docker Compose `APP_DATABASE_URL` собирается из `POSTGRES_*` и указывает на
хост `db`; переменные PostgreSQL задаются в `.env`.

## Безопасность и ограничения

Это учебный сервис, а не production-инсталляция:

- API и PostgreSQL публикуются только на `127.0.0.1` (`APP_PORT`,
  `POSTGRES_PORT`), но пароли в `.env.example` и fallback-значения Compose
  предназначены только для локального запуска. Для любого общего стенда задайте
  стойкий `POSTGRES_PASSWORD` и уберите публикацию портов.
- В DSN пароль подставляется без URL-кодирования; используйте URL-безопасный
  пароль или задайте `APP_DATABASE_URL` целиком.
- У API нет аутентификации и авторизации. Rate limiting реализован в памяти
  процесса и не заменяет защиту на reverse proxy; при нескольких uvicorn
  workers/репликах лимит будет отдельным для каждого процесса. `/health`
  лимитируется как обычный endpoint, а `/docs`, `/redoc`, `/openapi.json` и
  `/docs/oauth2-redirect` — нет. Внутренний Docker healthcheck идёт с
  `127.0.0.1`; внешняя проба через тот же IP, что и API, делит с ним бюджет и
  после исчерпания может получить `429`. Для внешнего мониторинга используйте
  отдельный бюджет/reverse proxy. За прокси задайте `FORWARDED_ALLOW_IPS` с IP
  доверенного прокси: иначе все клиенты будут делить один бакет, а `*` позволит
  подделывать `X-Forwarded-For`. Не публикуйте сервис в интернет без reverse
  proxy и защиты.
- Filesystem-брокер Celery не подходит для нескольких хостов и не переживает
  удаление контейнера; это осознанный компромисс ради двух контейнеров.
- Healthcheck проверяет API, БД и статусы worker/beat, но не проверяет свежесть
  последнего тика. Для production нужен алерт на возраст данных.
- Нет retention-политики: таблица растёт примерно на 2 строки в минуту.
- Интеграционные тесты PostgreSQL опциональны и запускаются только с
  `TEST_DATABASE_URL`; обязательный `make test` их пропускает.
- Docker не перезапускает контейнер, ставший `unhealthy`; после исчерпания
  `startretries` Supervisor оставляет процесс в FATAL. Нужен внешний autoheal
  или оркестратор.

## Локальная разработка

Нужны Python 3.12+ и [uv](https://docs.astral.sh/uv/). PostgreSQL можно поднять
только контейнером `db`:

```bash
cp .env.example .env
docker compose up -d db

uv sync
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload --no-access-log
```

`APP_DATABASE_URL` из `.env.example` указывает на `localhost:5432`, поэтому API
на хосте видит БД из контейнера.

Celery worker и beat запускаются отдельными процессами из корня репозитория,
чтобы использовать общий каталог `.celery`:

```bash
# терминал 1
make worker   # создаёт .celery/control, запускает worker с --concurrency=1

# терминал 2
make beat
```

Ручной запуск одной задачи:

```bash
uv run celery -A app.infrastructure.celery:celery_app call prices.collect_index_prices
```

Миграции:

```bash
uv run alembic upgrade head
uv run alembic downgrade -1
uv run alembic revision --autogenerate -m "describe change"
```

## Тесты и проверки

```bash
uv sync
make test          # unit-тесты; integration без TEST_DATABASE_URL пропускаются
make coverage      # 140 unit; с TEST_DATABASE_URL — 145 тестов и 97% покрытия
uv run ruff check .
uv run ruff format --check .
```

`make test` запускает **140 unit-тестов** без PostgreSQL и сети:

- сервис сбора: успешный сбор, частичный сбой, полный сбой, `retryable`, инварианты;
- сервис чтения: фильтры, пагинация, границы периода;
- aiohttp-клиент: успешный ответ, retry, 408/425/429/503 `Retry-After`, cap, фактическое число попыток, невалидные ответы (поднимается локальный aiohttp TestServer);
- FastAPI: обязательность `ticker`, формат ответов, пагинация, 404, 422, 500 + `X-Request-ID`, 429, rate-limit и security headers;
- Celery: расписание, регистрация задачи, retry только упавших тикеров, `retry_after`, отсутствие retry для неретраибельных ошибок, OSError/БД;
- rate limiting: burst, refill, независимые ключи, переполнение таблицы и reclaim;
- логирование: JSON/console formatters, contextvars, санитизация Unicode-пути.

Опциональные **интеграционные тесты** проверяют SQL-репозиторий, миграции
Alembic (дедупликация, удаление отрицательных timestamp, CHECK-констрейнт),
lifespan FastAPI и `/health` на реальном PostgreSQL. Нужна отдельная
одноразовая база — тесты делают `downgrade base` / `upgrade head` и очищают
таблицу:

```bash
POSTGRES_PORT=55432 docker compose up -d db
docker compose exec -T db createdb -U price_service price_service_test
TEST_DATABASE_URL='postgresql+asyncpg://price_service:price_service@127.0.0.1:55432/price_service_test' \
  make test-integration
```

Покрытие воспроизводится командой `make coverage` (`pytest-cov` в dev-группе).
Без интеграционной БД — 94% и `repository.py` 65%; с ней — **97%** и
`repository.py` 98%.

## Design decisions

### 1. Слои и dependency inversion

Код разделён на `domain`, `application`, `infrastructure`, `api`. Application-
сервисы зависят от `Protocol`-портов, а не от SQLAlchemy, aiohttp или FastAPI.
Это позволяет тестировать бизнес-логику на in-memory-двойниках и менять
адаптеры без переписывания сценариев.

### 2. Отсутствие глобального изменяемого состояния

Нет модульных `engine`, `session`, `settings`, `service` или клиентов. Движок и
фабрика сессий создаются в `lifespan` FastAPI и живут в `app.state`; на каждый
запрос создаётся сессия. Фоновая задача создаёт и закрывает ресурсы в рамках
одного запуска (`collect_prices_once`). Настройки передаются конструкторами.
Логирование — process-wide инфраструктурная настройка root logger, а не
разделяемое бизнес-состояние.

Единственное исключение — объект `celery_app`: его требует CLI Celery
(`-A app.infrastructure.celery:celery_app`). Это framework-entrypoint, а не
разделяемое бизнес-состояние.

### 3. aiohttp-клиент и надёжность

Один `aiohttp.ClientSession` переиспользуется для BTC и ETH в рамках запуска,
запросы идут конкурентно через `asyncio.gather`. У клиента есть таймаут,
ограниченное число попыток и exponential backoff. HTTP-ошибки, таймауты,
невалидный JSON и некорректная структура ответа превращаются в
`DeribitClientError`; наружу не протекают «сырые» исключения aiohttp.

Цена парсится в `Decimal` через `Decimal(str(raw))`, чтобы не потерять точность
из-за двоичной плавающей точки. И клиент, и домен отвергают `NaN`, `Infinity` и
неположительные значения; timestamp проверяется на целочисленность и диапазон
signed 64-bit.

При `408`, `425`, `429` и `5xx` (включая `503`) клиент читает `Retry-After`
(секунды или HTTP-date) и ждёт `max(backoff, retry_after)`, но не дольше
`APP_DERIBIT_MAX_RETRY_AFTER_SECONDS`. Это не даёт одному ограниченному запросу
заблокировать worker на часы. Прочие `4xx` не повторяются: клиент сразу
возвращает `DeribitClientError` с `retryable=False`. Максимальный `retry_after`
и флаг `retryable` передаются через `CollectionResult`/`PriceCollectionError` в
Celery; `countdown` задачи берётся как `max(backoff, retry_after)` с тем же
минутным cap. Если все ошибки неретраибельные, задача пишет `ERROR` и не
запускает Celery-retry — следующий beat всё равно начнёт новый сбор через
минуту. Счётчик в тексте ошибки показывает фактическое число HTTP-попыток.

### 4. Частичный сбой сбора

BTC и ETH запрашиваются независимо. Если один запрос упал, успешная цена
сохраняется, после чего задача завершается `PriceCollectionError` и Celery
повторяет её с backoff (1/2/4 секунды, до 3 повторов). При повторе в задачу
передаются **только упавшие тикеры и timestamp исходного запуска**: успешный
тикер не запрашивается заново и не получает лишний сэмпл с новым временем.
Идемпотентная вставка `(ticker, timestamp)` дополнительно страхует от дублей,
если сбой произошёл после записи части батча. Если недоступен весь Deribit,
повторяется тот же набор; после исчерпания попыток следующий beat начнёт новый
сбор через минуту.

Если провайдер вернул неретраибельный `4xx`, Celery-retry не запускается:
задача логирует `Collection failed permanently` / `Collection partially failed
permanently` на уровне `ERROR`. При смешанной ошибке (один тикер — постоянная
ошибка, другой — временная) флаг остаётся `retryable=True`, потому что повтор
может восстановить хотя бы часть данных; постоянный тикер просто снова попадёт
в `failed`.

### 5. PostgreSQL, схема и индексы

Таблица `price_ticks`:

| Колонка | Тип | Комментарий |
|---|---|---|
| `id` | `BIGSERIAL` | PK |
| `ticker` | `VARCHAR(16)` + CHECK | `btc_usd` / `eth_usd` |
| `price` | `NUMERIC(20, 8)` | точное хранение цены |
| `timestamp` | `BIGINT` | UNIX seconds, UTC |

Уникальное ограничение `(ticker, timestamp)` одновременно служит индексом для
истории и `latest` и защищает от дублей при at-least-once доставке задач.
Вставка выполняется через `INSERT ... ON CONFLICT (ticker, timestamp) DO NOTHING`.
Для `latest` дополнительно используется сортировка по `id`, чтобы порядок был
детерминированным даже при неожиданных данных с одинаковым timestamp.
CHECK-констрейнты запрещают неположительную цену и отрицательный timestamp.

Миграции применяются Alembic, а не `create_all`; это позволяет развивать схему
контролируемо. На старте контейнера выполняется `alembic upgrade head`.

### 6. API-контракт

- Все обязательные методы — `GET`.
- `ticker` — обязательный query-параметр, типизированный enum. Ошибки
  валидации отдаёт FastAPI в стандартном формате `422`.
- Список и диапазон пагинируются (`limit`/`offset`), чтобы «получить все»
  не превращалось в выгрузку всей таблицы. `total` показывает реальное число
  записей.
- `from`/`to` — UNIX timestamps, как и поле в БД; границы включительные. Хотя бы
  одна граница обязательна, иначе эндпоинт дублировал бы обычный список.
- `latest` возвращает `404`, если данных нет, — это честнее пустого `200`.
- Порядок — всегда от новых к старым.
- API ограничен token bucket по IP клиента: по умолчанию 60 запросов на 60 секунд.
  Ответы содержат `X-RateLimit-Limit`, `X-RateLimit-Remaining`,
  `X-RateLimit-Reset`; при превышении — `429` и `Retry-After`. `X-RateLimit-Reset`
  означает время до полного восстановления бакета, а `Retry-After` — время до
  следующего токена. `/docs`, `/docs/oauth2-redirect`, `/redoc` и `/openapi.json`
  исключены из лимита; `/health` лимитируется, но пишет access-лог на `DEBUG`.
  Таблица ключей ограничена `APP_API_RATE_LIMIT_MAX_KEYS`; при переполнении
  сначала удаляются истёкшие бакеты, а если все активны — новые ключи получают
  `429`, а не вытесняют чужой бакет. Лимитер работает в памяти процесса: для
  нескольких uvicorn workers/реплик нужен Redis или reverse proxy.

### 7. Celery и два контейнера

Beat ставит задачу раз в `APP_COLLECT_INTERVAL_SECONDS` (60), worker выполняет
её. В качестве брокера выбран встроенный **filesystem**-транспорт Kombu: beat и
worker работают в одном app-контейнере и обмениваются файлами в `/var/lib/celery`.
Это позволяет выполнить необязательное требование «два контейнера» без Redis или
RabbitMQ и не добавлять третью инфраструктуру.

Ограничения решения: брокер не подходит для нескольких хостов/воркеров, очередь
не переживает удаление контейнера, а API, worker и beat делят один контейнер
(хуже для независимого масштабирования). Для production нужно вынести worker и
beat в отдельные сервисы, добавить Redis-сервис и Python-зависимость `redis`,
после чего изменить `APP_CELERY_BROKER_URL` и состав `docker-compose.yml`.
Архитектура это позволяет. Это осознанный trade-off ради требований тестового
задания, а не «лучшая практика на все случаи». Локальные `make worker` и
`make beat` создают `.celery/control` и запускают worker с `--concurrency=1`,
чтобы несколько prefork-процессов не делили один filesystem-брокер.

При остановке контейнера Supervisor останавливает процессы в порядке
beat → worker → api (через `priority`), а не все одновременно. Это даёт beat
перестать ставить новые задачи и worker — корректно завершить текущую.
`worker stopwaitsecs=100` покрывает худший путь задачи при дефолтах
(3 × 10s timeout + 2 × 30s `Retry-After` = 90s); `stop_grace_period: 150s`
в Compose покрывает последовательную остановку (15 + 100 + 15 секунд) с запасом.
Если увеличиваете `APP_DERIBIT_TIMEOUT_SECONDS` или
`APP_DERIBIT_MAX_RETRY_AFTER_SECONDS`, увеличьте и эти лимиты. Дополнительно
включены `task_acks_late`, `worker_prefetch_multiplier=1` и ограничение числа
задач на дочерний процесс.

Важное ограничение filesystem-брокера: Kombu удаляет файл сообщения до
выполнения задачи, поэтому `task_acks_late` восстанавливает незавершённые задачи
только при штатной остановке (virtual QoS). При жёстком падении процесса
(SIGKILL/OOM) задача может потеряться — at-least-once в этом сценарии не
гарантируется. Для crash-safe доставки нужен Redis или RabbitMQ; это ещё одна
причина вынести брокер из файловой системы в production.

### 8. Логирование

Приложение пишет в stdout через один обработчик. `APP_LOG_FORMAT=json`
включает JSON-строки (в Compose это значение по умолчанию), `console` — читаемый
формат для локального запуска. Celery worker и beat используют тот же
`configure_logging` через сигнал `setup_logging`, поэтому прикладные логи API,
worker и beat пишут в одном формате. Штатные access-логи uvicorn отключены,
чтобы не дублировать записи middleware. Служебные строки entrypoint, Alembic,
supervisor и startup-логи uvicorn остаются в их собственном plain-text формате.

Каждый HTTP-запрос получает `X-Request-ID`: валидный клиентский заголовок
возвращается в ответе, отсутствующий или небезопасный заменяется UUID.
Middleware логирует method, path, status и `duration_ms`; идентификатор
автоматически попадает во все записи через `contextvars`. При необработанном
исключении клиент получает JSON `500` с тем же `X-Request-ID`; все
непечатаемые Unicode-символы в пути заменяются перед записью в лог. Access-лог
`/health` пишется на `DEBUG`, чтобы healthcheck не засорял INFO.

Celery-задача привязывает `task_id` и логирует старт, номер попытки, набор
тикеров, исходный timestamp, `saved`/`failed`, `retry_after`, `error`/`error_type`
и `duration_ms`. При retry в логах видно, что повторяются только упавшие тикеры.
Deribit-клиент логирует успешные попытки на `DEBUG` и повторы на `WARNING` с
длительностью; репозиторий — сколько строк фактически вставлено, тоже на
`DEBUG`. Метрик пока нет: для production следующий шаг — `/metrics`, алерт на
возраст последнего тика и tracing.

### 9. Контейнеризация

Dockerfile многоступенчатый: зависимости ставятся через `uv sync --frozen` в
builder, в runtime копируется только venv с установленным wheel. Контейнер
запускается от непривилегированного пользователя `app`, с `no-new-privileges` и
`cap_drop: ALL`; логи Compose ротируются. Миграции выполняются в entrypoint до
старта процессов: `timeout 60` и до 5 попыток с паузой 5 секунд, чтобы зависший
`alembic upgrade` не оставил контейнер в неопределённом состоянии. Supervisor
перезапускает uvicorn, worker и beat при падении. Healthcheck проверяет
доступность БД через API (внутренний timeout 12 секунд, внешний 15 секунд — с
запасом относительно таймаутов БД) и статусы worker/beat через `supervisorctl`;
если фоновые процессы ушли в FATAL, контейнер не останется «здоровым».

Ограничение: Docker сам не перезапускает контейнер, который стал `unhealthy`;
после `startretries` Supervisor оставляет процесс в FATAL. Для production нужен
внешний supervisor/autoheal или оркестратор, который реагирует на health status.

### 10. Тесты

140 unit-тестов используют стабы и in-memory-репозиторий, поэтому быстрые и не
зависят от окружения. aiohttp-клиент проверяется против локального
aiohttp-сервера, API — через ASGI-transport без реального сетевого порта.
Отдельно покрыты `/health` (200/503), границы int64, нефинитные цены и
отсутствие retry для неретраибельных ошибок. SQL-слой, миграции и lifespan
дополнительно проверяются интеграционными тестами на реальном PostgreSQL
(`TEST_DATABASE_URL`); они не входят в обязательный прогон и пропускаются без
переменной окружения. Celery-задача по-прежнему дополнительно проверяется
e2e-запуском Docker Compose.

### 11. Что можно улучшить дальше

- CI с обязательным прогоном unit- и интеграционных тестов (testcontainers).
- Redis/RabbitMQ, отдельные deployment-ы для API/worker/beat, метрики и tracing.
- Проверка свежести последнего тика в healthcheck и retention-политика.
- Circuit breaker и single-flight защита для Deribit.
- Распределённый rate limiting (Redis/ reverse proxy) и кэширование `latest`.

## Публикация репозитория

Код опубликован в GitHub:

- репозиторий: <https://github.com/DaniilShomin/Deribit-Price-Service>
- ветка: `main`
- remote: `git@github.com:DaniilShomin/Deribit-Price-Service.git`

В задании указан GitLab, но владелец проекта предоставил GitHub-remote;
использован он. Для зеркала в GitLab достаточно добавить второй remote:

```bash
git remote add gitlab git@gitlab.com:<namespace>/deribit-price-service.git
git push -u gitlab main
```

## Лицензия

Учебный проект; лицензия не задана.
