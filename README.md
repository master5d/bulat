# Bulat

**Production management for small steel-fabrication shops: see what every order earns while it is still in work.**

*«Оставь кующего у наковальни»* — office work goes to agents, the smith stays at the anvil.

Bulat is a self-hosted system for make-to-order metal-structure workshops. It follows an order from the first
inquiry to shipment: estimate, route through the shop sections, hours and piecework from the floor, materials and
cutting, payments and the margin forecast. Office routine is prepared by AI agents under staged autonomy; anything
irreversible is only proposed by an agent and approved by a person.

The interface is in Russian (the first target market); the code, API and data model are country-neutral, with a
separate Russian package for local banking and accounting formats.

![Owner's morning: start-up checklist, month profit against the baseline, order summary](docs/assets/screenshot-morning.png)

## Who it is for

- Owners of small steel-fabrication and metal-structure shops (a few dozen people) who learn an order's real
  margin only after the month is closed.
- Shop offices (dispatcher, technologist) who rebuild the same estimates, invoices and reminders by hand.
- Section masters and workers who need a simple phone or tablet screen to log operations.

## Key features

- **Owner's morning** — month profit against a baseline, decisions waiting for approval, order margins and section
  load on one screen.
- **Deals and orders** — a deals board derived from the actual state of inquiries, offers, orders and floor marks;
  orders with estimates split by shop section and a plan/fact Gantt.
- **Inquiries and pre-estimation** — tonnage- or operation-based pricing with a two-class price range, technologist
  review, and a draft order created from the confirmed estimate.
- **Project intake from PDF and STEP** — specification tables parsed from project PDFs (scanned pages through an
  optional vision model), parts read from STEP assemblies.
- **Commercial offers** — offer documents with a cost breakdown, readiness checks and PDF output.
- **Materials and cutting** — shop material rules, 1D cutting optimisation (OR-Tools CP-SAT) applied to the estimate,
  and a per-order material ledger (issue, use, return).
- **Worker app (PWA)** — tablets registered by a master, PIN or badge login, time entries, tasks and piecework;
  masters approve or reject hours.
- **Money** — bank statement import (1C «Client-Bank» format), allocation rules, invoices, payment schedules and
  reminders; optional Kontur.Elba adapter.
- **Agents with staged autonomy** — per-action stages (closed / propose / act), a dispatcher pipeline
  (allocation, invoices, reminders, cutting, intake, morning summary), an MCP server over the API, and masking of
  data before it reaches a model. Without a configured model everything still works and waits for a person.
- **Operations** — one-command installer, daily `pg_dump` backups with checksums and restore, CRM import with a dry
  run, an in-app feedback channel, an audit journal of every action.

## Screenshots

| Deals board | Order card |
| --- | --- |
| ![Deals board with stages from inquiry to closed](docs/assets/screenshot-deals.png) | ![Order card: estimate, fact and forecast by shop section](docs/assets/screenshot-order.png) |

| Daily tasks for the floor |
| --- |
| ![Daily tasks: waiting for acceptance and carried-over tasks](docs/assets/screenshot-tasks.png) |

All screenshots show the built-in demo shop («Демо-цех», `bulat demo reset`) with fictitious data; the brown banner
marks the demo mode.

## Quick start

### Demo on a server (Docker Compose)

On a clean Debian 12 or Ubuntu 24.04 VM (2 vCPU, 4 GB RAM, 20 GB disk), as root:

```sh
git clone https://github.com/master5d/bulat.git && cd bulat
sh install.sh --demo
```

The installer sets up Docker Engine and Compose if they are missing, builds the `bulat:local` image, starts
PostgreSQL and the core service, and seeds the demo shop. It prints the shared demo password and the worker PIN once
(they are also stored in `demo.env`, readable by root only). Open `http://127.0.0.1:8081` on the VM, for example
through an SSH tunnel (`ssh -L 8081:127.0.0.1:8081 <vm>`), and log in as `owner`, `dispatcher`, `technologist`
or `master-1`. See [Демо-копия](#демо-копия) and [Установка демо-цеха](#установка-демо-цеха) for updates, resets and
an empty production install (`sh install.sh --empty`).

### Local development

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), Node.js 22+, PostgreSQL 16.

```sh
export BULAT_DATABASE_URL=postgresql+psycopg://bulat@localhost/bulat
uv run alembic upgrade head
uv run bulat demo seed --today 2026-12-01
npm --prefix web ci && npm --prefix web run build
BULAT_WEB_DIST=web/dist uv run bulat serve
```

The API listens on `127.0.0.1:8000` (OpenAPI schema at `/api/v1/openapi.json`). Tests: `uv run pytest -q` for the
backend (PostgreSQL is started by the tests through pgserver), `npm --prefix web test` and
`npm --prefix web run build` for the web app. Details are in [Разработка](#разработка).

## Tech stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, OR-Tools, pdfplumber / pypdfium2,
  ReportLab, OpenCascade (cadquery-ocp) for STEP.
- **Web:** React 19, TypeScript, Vite, Tailwind CSS 4, React Router, Vitest; installable PWA for the shop floor.
- **AI:** any OpenAI-compatible gateway, addressed by pool alias through environment variables (`BULAT_LLM_*`,
  `BULAT_VISION_*`); optional.
- **Delivery:** Docker Compose (`db`, `core`, `agents`, `backup`), a single `install.sh`.

## Project status

Active development, pre-1.0. The core (orders, estimates, floor hours, money, materials, inquiries, offers, worker app,
agents) is implemented and covered by backend and web test suites. The design
document is [docs/superpowers/specs/2026-11-01-bulat-design.md](docs/superpowers/specs/2026-11-01-bulat-design.md)
(in Russian); open work is in [BACKLOG.md](BACKLOG.md). Interfaces and the database schema may still change between
versions.

## Contributing and security

Issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities privately as
described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). The vendored `@desops/ui-kit` in `web/vendor/desops-ui-kit` comes from the same authors and is
included under the same MIT license ([NOTICE](NOTICE)). Third-party components keep their own licenses; their list
is the SBOM built from `uv.lock` and `web/package-lock.json` ([docs/sbom.md](docs/sbom.md),
[docs/sbom-native.md](docs/sbom-native.md)).

---

## По-русски

**Булат** — система управления производством цеха металлоконструкций под заказ. Владелец видит маржу каждого заказа,
пока заказ ещё идёт, а не после закрытия месяца.

Заказ живёт от заявки до отгрузки: предрасчёт и КП, смета по участкам (заготовка → сборка → обварка → подготовка →
покраска → склад → отгрузка), отметки рабочих с планшета или телефона, материалы и раскрой, деньги по выписке банка
и прогноз маржи. Офисную рутину готовят ИИ-агенты со ступенями автономии: всё необратимое агент только предлагает,
нажимает человек. Без подключённой модели Булат работает полностью, неразобранное ждёт человека.

- **Для кого:** владельцы небольших цехов, офис (диспетчер, технолог), мастера участков и рабочие.
- **Установка:** своя копия на своём сервере; `sh install.sh --demo` поднимает демо-цех с вымышленными данными,
  `sh install.sh --empty` — пустой цех.
- **Статус:** активная разработка до версии 1.0.
- **Лицензия:** MIT, включая вендорную копию ui-kit.

Подробные инструкции — ниже, в разделе «Разработка».

---

## Разработка

Developer and operator documentation (in Russian). Commands, API routes and CLI flags are the reference for the
current version.

Булат — система управления производством цеха металлоконструкций.
Дизайн: [спецификация](docs/superpowers/specs/2026-11-01-bulat-design.md).
Статус: часть 1, планы 1–7 (план 7 принят на живой ВМ 2026-11-07).

Полная проверка из корня состоит из двух независимых прогонов. Бэкенд — `uv run pytest -q`. Веб — `npm --prefix web test`, затем `npm --prefix web run build` (включает проверку типов).

На каждый push и pull request эти проверки запускает [CI на Linux](.github/workflows/ci.yml).
[Dependabot](.github/dependabot.yml) еженедельно проверяет uv, npm в `web/` и GitHub Actions.
В PR с изменившимся составом пакетов обновите `docs/sbom.md` командой `uv run bulat sbom --write`.
Лицензии и совпадение SBOM проверяет `uv run pytest -q tests/test_licenses.py` в составе общего прогона.

Где нативный прогон бэкенда невозможен (Windows ARM64: у pgserver нет колеса), используй Git Bash и `bash scripts/check-node.sh <узел> <slug> pytest -q`. Скрипт создаёт для задачи отдельную рабочую копию с x64 Python и собственным PostgreSQL на выбранном узле; узлы описаны в шапке скрипта, исключения платформы — в `scripts/check-node-skip/<узел>.txt`. Для полной приёмки подтверди остаток на эталонном Linux-узле либо прогони там весь pytest: `bash scripts/check-node.sh complement <slug>` собирает исключения узлов и отправляет их на эталонный узел через SSH (транспорт обновляет служебную ветку `check-<slug>` с флагом `git push -f`). Для каждого прогона через скрипт нужен `REMOTE_RC=0`.

Во время правки веб-файла Vitest может проверить его и связанные компоненты. Например, из корня репозитория запусти `npm --prefix web exec -- vitest related --root web --run src/orders/gantt-geometry.ts`. Путь к файлу задаётся от `web/`. При нуле выбранных файлов используй полный веб-прогон.

### Демо

```sh
export BULAT_DATABASE_URL=postgresql+psycopg://bulat@localhost/bulat
uv run alembic upgrade head
uv run bulat demo seed --today ГГГГ-ММ-ДД
uv run bulat serve
```

PowerShell:

```powershell
$env:BULAT_DATABASE_URL = "postgresql+psycopg://bulat@localhost/bulat"
```

В демо 7 участков с суммарной номинальной мощностью 17 человек и 14 заведённых работников; загрузка считается по номинальной мощности участка.

Засев выполняется только в пустую базу. Повторный запуск завершается с `demo_refused` и кодом 2.

`uv run bulat demo statement --today ГГГГ-ММ-ДД [--seed 11]` загружает на расчётный счёт ООО демо-выписку с 1-го числа месяца по `--today`: 24 операции, 12 разносят правила демо-цеха, 12 остаются в очереди для диспетчера (среди них строка-инъекция). Печатает `operations=24 by_rules=12 queue=12`; повтор не дублирует операции и печатает `operations=0`. Команда работает только на базе демо-цеха из `demo seed`: имя цеха «Демо-цех», реквизиты счёта и правил начинаются с «00». На любой другой базе она отвечает `demo_refused` с кодом 2 и ничего не записывает.

`uv run bulat demo ledger` заполняет учёт материала (вымышленные строки в кг и м, движения выдачи, расхода и возврата) для демо-заказов `ДЕМО-001-КМД` и `ДЕМО-ЗАКАЗ-КП`. Заказ пропускается, если в нём уже есть любая строка материала учёта. Печатает `lines=N movements=M`; повторный запуск идемпотентен (`lines=0 movements=0`), на чужой базе или без демо-заказов отвечает `demo_refused` с кодом 2.

`uv run bulat demo step` создаёт заявку-черновик `ДЕМО-ЗАЯВКА-STEP` и загружает в неё вымышленную STEP-сборку из 6 деталей (`demo-step.step`). Печатает `parts=N`; повторный запуск идемпотентен (`parts=0`), на чужой базе отвечает `demo_refused` с кодом 2.

API доступен на `127.0.0.1:8000`, схема — `/api/v1/openapi.json`.

### Демо-копия

Чтобы добавить учебную копию к боевому цеху, запустите на ВМ `sh install.sh --empty --demo`.
Флаг `--empty` сохраняет данные настроенного цеха и пропускает учебный засев боевой базы.
Команда `sh install.sh --demo` подходит только для учебной установки без боевого цеха.
В проекте `bulat-demo` работают ядро и своя база на отдельном томе.
После запуска боевых сервисов установщик засевает пустую демо-базу.

Если вывод направлен в терминал, установщик показывает общий пароль пользователей и ПИН рабочих
один раз, в конце успешного прогона, создавшего `demo.env`. При перенаправлении вывода он
печатает путь к файлу и имена переменных. Пароль и ПИН доступны в `demo.env` рядом с установщиком
(доступ только у root), в переменных `BULAT_DEMO_PASSWORD` и `BULAT_DEMO_PIN`. Используйте
этот пароль для входа как `owner`, `dispatcher`, `technologist` или `master-1`.
Пароль демо-базы хранится там же и никогда не выводится установщиком.

Откройте `http://127.0.0.1:8081` на ВМ. Чтобы открыть демо внутри сети Tailscale,
выполните на ВМ `tailscale serve --https=8443 --bg http://127.0.0.1:8081` и перейдите
по HTTPS-адресу с портом 8443 из вывода команды. Если задан другой `BULAT_DEMO_PORT`
в `demo.env`, подставьте его в локальный адрес.

Для каждого обновления боевого цеха и демо запускайте `sh install.sh --empty`.
Установщик находит `demo.env`, пересоздаёт демо на том же образе
и проверяет режим и версию каждой копии. Работа с учебными данными продолжается с прежнего места.
При `demo_start_failed` проверьте состояние демо, при `demo_version_mismatch` — версии.
Боевая копия к этому моменту уже запущена.

#### Сброс учебных данных

Кнопка «Сбросить демо» доступна только владельцу демо-копии в разделе «Настройки → Цех».
Нажмите её и подтвердите удаление учебных данных. После сброса сеанс завершится. Войдите заново с демо-паролем.
С консоли ВМ тот же сброс запускается командой
`docker compose --env-file demo.env -f compose.demo.yaml -p bulat-demo exec -T core bulat demo reset`.

При запуске без `install.sh` задайте в окружении сервера и CLI `BULAT_DEMO=1`,
`BULAT_DEMO_PASSWORD` (общий пароль пользователей, 12–256 символов) и `BULAT_DEMO_PIN`
(ПИН рабочих для входа с планшета, 4–6 цифр). Публичный `GET /api/v1/health` возвращает
булево поле `demo`. Оно равно `true` только при точном значении флага `1`.

`bulat demo reset [--today ГГГГ-ММ-ДД]` очищает демо-базу и заново создаёт цех, пользователей,
выписку, заявки, КП, материалы и учёт материала. По умолчанию засев использует сегодняшнюю дату.
Если в схеме `public` ещё нет таблиц, команда сама применяет миграции перед засевом.
Для повторного запуска имя цеха должно
быть «Демо-цех». Без флага, обязательных переменных или при чужих данных команда возвращает
`demo_refused` и код 2. Агентский токен при засеве демо-копии не выпускается.

Владелец также может вызвать `POST /api/v1/demo/reset` со своим Bearer-токеном. Ответ `202`
означает, что засев завершён. Все прежние токены теряют силу. Для нового входа используйте
демо-пароль. После сброса мастер участка или владелец заново регистрирует каждый рабочий планшет
на странице `/login?next=/w/tablet/setup`. Затем рабочие входят на планшете по ПИН
из `BULAT_DEMO_PIN`. При отказе в сбросе сервер возвращает `409` с кодом `demo_refused`.

### Вход и агенты

Засев заводит десять пользователей: `owner` (владелец), `dispatcher` (офис), `technologist` (технолог) и `master-1` … `master-7` — мастера участков по порядку цепочки, каждый привязан к первому работнику своего участка. При выключенном демо-режиме пароли им задаёт владелец.
Дни Покраски в демо утверждены правами владельца; два последних рабочих дня ждут мастера.

Пароль задаёт владелец демо сам — только через stdin, не в командной строке:

```sh
uv run bulat users passwd --login owner --password-stdin
```

Вход — `POST /api/v1/auth/login` с телом `{"login": "owner", "password": "…"}`; ответ несёт `token`, его передают в заголовке `Authorization: Bearer <token>`.
Токен человека живёт 12 часов; `POST /api/v1/auth/logout` отзывает его раньше.

Агент получает свой токен из командной строки; токен пишется только в файл, в выводе — его id:

```sh
uv run bulat agents token --agent dispatcher --out agent-dispatcher.token
uv run bulat agents revoke --agent dispatcher
```

Файл токена — секрет агента: файлы `*.token` git не берёт (`.gitignore`), файл с другим именем храни вне репозитория.

Лаборатория забирает отзывы цеха своим токеном вида `lab` — бессрочным, тоже только в файл (0600, занятый путь — отказ `file_exists`):

```sh
uv run bulat lab token --name lab-feedback --out lab-feedback.token
uv run bulat lab revoke --name lab-feedback
```

Токен `lab` читает только `GET /api/v1/lab/feedback?after=<курсор>&limit=N` (`limit` 1–500, по умолчанию 500); на всех
остальных путях — 403, людям, агенту и устройствам этот путь закрыт. Ответ — `{"items": […], "next": "<ISO>Z|<uuid>" | null}`;
элемент — `id, created_at, kind, text, screen, app, author_kind, role, version`: автора, статуса и заметки владельца
в ответе нет. Курсор — `lab_pulled_at|id`: серверная отметка выдачи (UTC, время с `Z`; на входе принимается и
`+00:00`) и id. Сначала идут уже выданные с ключом после `after`, затем никогда не выданные (`lab_pulled_at` пусто) в
порядке `created_at, id`; им ставится отметка строго позже любой прежней и присланного `after`, по микросекунде на
запись. Поэтому потерянный в сети ответ приходит снова при повторе с тем же `after`, а отзыв, закоммиченный позже с
более ранним `created_at`, не теряется. **Без `after` отдаётся всё, что выдавалось, с начала** плюс новое: сборщик,
не сохранивший курсор (первый забор, ответ потерян), начинает заново и дедуплицирует по `id`. `next` — ключ
последнего элемента, назад от `after` не уходит (пустая страница возвращает `after`; без `after` — `null`); забирать,
пока `items` не пуст, и сохранять `next` только после записи страницы. Заборы идут по одному (advisory-lock).
Вложения (план 44): элемент несёт `files: [{id, name, mime, size, sha256}]`, содержимое — тем же токеном
`GET /api/v1/lab/feedback/<id>/files/<file_id>` (байты с сохранённым `mime`; чужая пара — 404; людям, агенту и
устройствам — 403; отдельной строки журнала нет). Вложение, пришедшее после забора, сбрасывает `lab_pulled_at`: отзыв
снова выдаётся следующим забором с новой отметкой и полным списком `files`, поэтому `id` в выдаче может повториться.
Журнал
(и первая, и повторная выдача): `lab_token.issue`,
`lab_token.revoke`, `feedback.lab_pull` (актор `agent:lab:<имя>`).

Что агенту можно, решает ступень действия (`GET /api/v1/actions` — список, `PUT /api/v1/actions/{name}/stage` с телом `{"stage": N}` — только владелец):

- `0` — действие агенту закрыто;
- `1` — агент только предлагает: создаётся решение, его одобряет или отклоняет человек (`POST /api/v1/decisions/{id}/approve`, `…/reject`); ступень по умолчанию;
- `2` — агент действует сам. Действия с пометкой `never` выше ступени 1 не поднимаются.

Нерешённые решения истекают по сроку (`PUT /api/v1/shop/decision-ttl`); `uv run bulat decisions expire` закрывает просроченные.

MCP-клиент запускает `bulat mcp` — stdio-сервер поверх API (`bulat serve` должен работать; адрес — `--api-url`, по умолчанию `http://127.0.0.1:8000`):

```json
{
  "mcpServers": {
    "bulat": {
      "command": "bulat",
      "args": ["mcp", "--token-file", "agent-dispatcher.token"]
    }
  }
}
```

Если `bulat` не в `PATH`, вместо него — `uv` с аргументами `["run", "bulat", "mcp", "--token-file", "…"]` из каталога проекта.

### Агент-диспетчер

`bulat dispatcher run` — узкий конвейер агента поверх API (`bulat serve` должен работать), под токеном агента:

```sh
uv run bulat dispatcher run --token-file agent-dispatcher.token \
  [--api-url http://127.0.0.1:8000] [--steps allocate,invoices,reminders,cutting,intake,summary] \
  [--today ГГГГ-ММ-ДД] [--min-confidence 0.8] [--summary-out сводка.txt]
```

Токен — из `--token-file` или переменной `BULAT_AGENT_TOKEN_FILE`. Шаги идут всегда в порядке allocate → invoices → reminders → cutting → intake → summary, сколько бы их ни было в `--steps`; исключение в одном шаге не останавливает остальные. Без `--today` день — сегодня в часовом поясе цеха.

- `allocate` — разноска неразнесённых операций: модель выбирает счёт или заказ, текст уходит к ней только после маскировки; имя контрагента без ИНН организации (10 цифр) и без формы организации уходит модели меткой;
- `invoices` — черновики счетов по графику оплаты (этапы со сроком не позже сегодня + 5 дней);
- `reminders` — напоминания по просроченным счетам в очередь `outbox` (не чаще раза в 7 дней на счёт);
- `cutting` — детерминированный раскрой для заказов-черновиков с деталями без применённого варианта (`order.cutting.apply`);
- `intake` — разбор проекта из PDF: колонки неопознанных таблиц размечает текстовый пул, строки страниц-сканов читает пул зрения (раздел «Приём проекта из PDF — модель (план 18)»);
- `summary` — утренняя сводка из `GET /api/v1/reports/morning`: в файл `--summary-out` (UTF-8, LF) или полем `summary_text` в выводе; в журнал не пишется.

Отдельный вечерний шаг `--steps dayplan` предлагает план на следующий рабочий день или на дату из `--date`.
На каждом участке первыми идут просроченные заказы. Затем — заказы с большей долей занятого времени.
Остаток нормо-часов всех незавершённых участков маршрута делим на рабочие часы участка от даты плана
до срока включительно. Учитываем график смен и праздники. При равной доле решает позиция в маршруте,
затем идентификатор заказа. Заказы без срока идут последними. Без нормы или с нулевым остатком задания нет.

Если требуется меньше половины доступного времени, зона зелёная. От половины до полной загрузки — жёлтая.
Если запаса уже нет, включая просрочку, зона красная. В предложении у каждого задания есть расчёт в
`rationale`. На «Утре» в блоке заказов показана оценка на сегодня по календарю первого участка с остатком.
Рядом указаны участок и причина. При отсутствии срока или нормы вместо цвета показано «Без оценки».

Модель — только шлюз LLM по алиасу пула, настройка — из окружения (значения здесь не приводятся):

- `BULAT_LLM_POOL` — алиас пула; пусто — режим без модели, к шлюзу не уходит ни одного запроса, разноска даёт `no_model`;
- `BULAT_LLM_URL` — адрес шлюза; по умолчанию — локальный шлюз на той же машине;
- `BULAT_LLM_KEY` — ключ шлюза, необязательный; идёт только в заголовке запроса;
- `BULAT_LLM_MAX_TOKENS` — бюджет ответа модели, по умолчанию 1024. Пулы с рассуждением тратят его до видимого
  ответа; при нехватке ответ обрывается и операция уходит в очередь (`model_invalid`). Класс отказа — в итоге шага
  `allocate`, ключ `model_invalid`: `truncated` (поднять бюджет), `not_json`, `no_content`, `answer_rejected`
  (ответ вне допустимого — смотреть промпт и пул).
- `BULAT_VISION_POOL` — алиас пула зрения для страниц-сканов; пусто — шаг `intake` сканы не читает (`no_vision`).
  Картинки страниц уходят в этот пул без маскировки (подробности — в разделе плана 18);
- `BULAT_VISION_MAX_TOKENS` — бюджет ответа пула зрения, по умолчанию 4096; ответ, оборванный по лимиту, отбрасывается;
- `BULAT_VISION_TIMEOUT` — срок ответа пула зрения в секундах, по умолчанию 120, допустимо от 1 до 600.
  Адрес шлюза и ключ у пула зрения те же, что у текстового (`BULAT_LLM_URL`, `BULAT_LLM_KEY`).

Вывод: stdout — один JSON-объект (`today`, `model` и `vision` — `gateway` или `none`, `steps` с исходами по шагам, `errors`); stderr — строки `dispatcher: <шаг>: <код>`. Токен, ключ и тексты операций не печатаются нигде.

Исходы позиций:

- `allocate`: `allocated`, `proposed`, `already_proposed`, `no_model`, `model_invalid`, `masking_refused`, `disabled`;
- `invoices`: `proposed`, `drafted`, `already_proposed`, `invoiced`, `not_due`, `no_due_date`, `disabled`;
- `reminders`: `proposed`, `queued`, `already_proposed`, `cooldown`, `disabled`;
- `intake`: `mapped`, `not_spec`, `rows`, `empty`, `failed`, `proposed`, `already_proposed`, `no_model`, `no_vision`, `masking_refused`, `stale`, `disabled`;
- `summary`: `written`.

`allocated`, `drafted`, `queued` — агент сделал сам (ступень 2); `proposed` — создано решение, ждёт человека (ступень 1). Ошибки позиции — `model_unavailable`, код ошибки API, `api_unreachable` (обрыв API посреди шага), `unexpected_error`.

Коды выхода:

- `0` — у каждой позиции известный исход;
- `1` — есть ошибки позиций (`errors > 0`);
- `2` — ошибка настройки, stdout пуст, в stderr `dispatcher: config: <код>`: `arguments_invalid`, `steps_invalid`, `min_confidence_invalid`, `today_invalid`, `token_file_required`, `api_url_invalid`, `llm_url_invalid`, `llm_max_tokens_invalid`, `vision_max_tokens_invalid`, `vision_timeout_invalid`, `api_unreachable` (только сеть: API не ответил), `invalid_credentials`, код ошибки API на старте (например, `no_effective_rate` — утренняя сводка не строится; тогда задайте `--today`) или `unexpected_status`.

### Срок, ответственный и тип заказа

Срок готовности (`ready_by`) — календарная дата. Ответственным (`responsible_user_id`) можно назначить активного владельца, диспетчера или технолога. Список для выбора возвращает `GET /api/v1/users/assignable`.

`PATCH /api/v1/orders/{id}/meta` принимает срок, ответственного и тип (`order_type_id`) на любом заказе, включая закрытый. Пропущенное поле сохраняет значение, явный `null` очищает его. Список и карточка заказа возвращают идентификаторы и отображаемые имена. В отчёте `GET /api/v1/reports/orders` также видны срок и оба имени.

Типы задаёт цех. `POST /api/v1/order-types` добавляет название в конец списка, а `PATCH /api/v1/order-types/{id}` меняет название, позицию с единицы или признак архива. Имена уникальны без учёта регистра и крайних пробелов. `GET /api/v1/order-types` возвращает действующие типы, а с `include_archived=true` — весь справочник. Архивный тип остаётся виден в прежних заказах. Его можно снять, а для нового назначения нужно сначала восстановить.

Демо-засев чередует типы и офисных пользователей по номеру заказа. Срок вычисляется от даты засева.

В карточке заказа офисные роли могут изменить или очистить срок готовности, ответственного и тип, в том числе у закрытого заказа. У открытых заказов прошедший срок отмечен по дате цеха. В списке заказов видны срок, ответственный и тип под названием, а сортировка по сроку помещает заказы без даты в конец. В настройках владелец может добавлять, переименовывать, переставлять, архивировать и восстанавливать типы. Архивный тип остаётся виден на заказе, к которому он уже привязан.

### Сделки

`GET /api/v1/deals` собирает единый список сделок из заказов и открытых заявок (только чтение для офисных ролей `owner`, `staff`, `technologist`; агенту, мастерам и устройствам маршрут закрыт). Одна сделка — одна карточка: заявка с привязанным заказом (`order_id`) не дублируется, её представляет заказ; заказ без заявки тоже попадает в выдачу.

Стадия сделки не хранится и не задаётся вручную — она выводится на лету из состояния заявки, КП, заказа, его участков и отметок рабочих. Стадия `done` опирается исключительно на отметки завершения участков (`OrderSection.completed_at`, которые ставят мастера): отдельного флага «готово» нет. Правила применяются сверху вниз до первого совпадения:

| Стадия | Условие |
| --- | --- |
| `new` | Заказа нет; заявка в статусе `draft` без исхода |
| `calc` | Заказа нет; заявка в статусе `review` без исхода (всегда), либо `confirmed` без исхода и без открытого КП (`issued`/`sent`) |
| `approval` | Заказа нет; заявка `confirmed` без исхода и есть КП в статусе `issued` или `sent` |
| `prep` | Есть заказ (не `closed`), не все участки завершены (либо участков нет вовсе) и нет неотклонённых отметок времени |
| `work` | Есть заказ (не `closed`), не все участки завершены (либо участков нет вовсе), но есть хотя бы одна отметка времени со статусом не `rejected` |
| `done` | Есть заказ (не `closed`), у заказа есть хотя бы один участок и у всех участков заполнено `completed_at` |
| `closed` | Есть заказ в статусе `closed` (имеет приоритет над `done` и `work`) |
| `declined` | Заказа нет; исход заявки `client_declined` или `shop_declined` |

Формат ответа: `{"stages": ["new", "calc", "approval", "prep", "work", "done", "closed", "declined"], "deals": […]}`. Карточки отсортированы по порядку стадий, внутри стадии — по номеру по убыванию. Поля карточки: `kind` (`"inquiry"` или `"order"`), `id`, `number`, `title`, `counterparty_name`, `amount` (строкой без НДС: `price_net` заказа или последнего по версии нечернового КП заявки, иначе `null`), `stage`, `ready_by` (ГГГГ-ММ-ДД), `responsible_name`, `responsible_user_id`, `order_type_name`, `order_type_id`, `paid_share` (четыре знака: сумма поступлений `client_receipt` со знаком «+» для прихода и «−» для возврата, делённая на цену заказа с НДС; при нулевой цене или для заявки — `null`; переплата больше 1 отдаётся как есть). У карточки заявки поля заказа (`ready_by`, `responsible_*`, `order_type_*`, `paid_share`) равны `null`.

Фильтры: `stage` (один из восьми ключей, иное значение — `422`), `type` и `responsible` (UUID; оставляют только заказы), `q` (поиск подстроки без учёта регистра в `title`, `number` и `counterparty_name`).

**Экран.** Раздел «Сделки» (`/deals`, в навигации сразу после «Утра», доступен владельцу, диспетчеру и технологу) работает в режиме чтения в двух видах — «Доска» и «Список». Доска раскладывает карточки по восьми колонкам стадий с горизонтальной прокруткой и числом карточек в заголовке; перетаскивания и ручной смены стадии нет — стадия отражает фактическое состояние заявки, КП, заказа, участков и отметок. На карточке видны номер, название, заказчик, сумма с пометкой «без НДС», доля оплаты (при отсутствии цены — «—», при переплате — не выше «100 %»), срок, ответственный и тип заказа; клик открывает карточку заказа (`/orders/<id>`) или заявки (`/inquiries/<id>`). Фильтры по типу, ответственному и строке поиска хранятся в строке запроса и сужают оба вида.

### Перенос из CRM цеха

Команда читает JSON-копию CRM со схемой 2 и использует базу из `BULAT_DATABASE_URL`.
Сначала запустите сухой прогон. После проверки отчёта повторите команду с `--apply`.

```sh
uv run bulat crm import crm.json --map mapping.json --vat-included --report dry-run.json
uv run bulat crm import crm.json --map mapping.json --vat-included --apply --report applied.json
```

В обоих режимах укажите один вариант НДС. `--vat-included` означает, что сумма CRM уже включает НДС.
`--vat-excluded` означает, что НДС начисляется на сумму CRM. По умолчанию ставка для юрлица с НДС
равна 0,20, для юрлица без НДС — 0. Уточнить ставку можно ключом `--vat-rate` (доля, например `0.20`).
`--legal-entity` принимает UUID или точное имя действующего юрлица. Если такое юрлицо в базе одно,
команда выбирает его автоматически. Номер заказа или заявки состоит из префикса `CRM-` и номера сделки.
Для другого префикса используйте `--number-prefix`.

Файл `--map` необязателен. В нём укажите логины ответственных и дополнительные типы заказа, которые
нужно создать, даже если в копии нет сделок этого типа.

```json
{
  "owners": {"Демо Ответственный": "demo-user", "Имя без соответствия": null},
  "extra_order_types": ["Демо Тип"]
}
```

Имя из CRM сопоставляется без учёта регистра и пробелов по краям. При пустом или отсутствующем
соответствии заказ остаётся без ответственного, исходное имя сохраняется во внешней ссылке.

| Стадии CRM | Результат в Булате |
| --- | --- |
| `new` | Черновик заявки |
| `calc`, `approval` | Заявка на проверке |
| `prep`, `work`, `done` | Активный заказ |
| `closed` | Закрытый заказ |
| `declined` | Заявка с исходом «Клиент отказался» |

Этапы оплаты получают доли от суммы сделки с НДС. При неполном плане добавляется этап
«Остаток (в CRM не задан)» без даты, а недостающая сумма попадает в JSON-отчёт. При пустом плане
или превышении суммы сделки этапы не создаются. Поступления по заказам зачисляются на счёт
«Перенесено из CRM» и разносятся на соответствующий заказ.
При создании этого счёта команда указывает юрлицо запуска и даты открытия и закрытия по первому
и последнему из новых поступлений, а день переноса определяет по часовому поясу цеха.

Ненулевые итоги материала становятся отдельными движениями выдачи, расхода и возврата, в том
числе у закрытых заказов. Недопустимое движение отражается кодом `material_inconsistent`.
Данные материала и поступлений по сделкам-заявкам остаются во внешней ссылке сделки.

Сухой прогон откатывает транзакцию вместе с журналом. Боевой прогон применяет изменения одной
транзакцией. При строках с ошибками команда возвращает `problems_present` и код 2. Ключ
`--skip-problem-rows` разрешает применить прошедшие проверку записи и движения. В консоли
показываются счётчики и коды. Локальный JSON из `--report` содержит также номера сделок и суммы
расхождений. Успех возвращает код 0, непредвиденная ошибка — код 1.

Строка `materials` в консоли и объект `counts.materials` в локальном JSON содержат одни и те же счётчики.

| Счётчик | Что учитывается |
| --- | --- |
| `lines_created` | Строки материала, созданные за этот прогон |
| `movements_created` | Движения выдачи, расхода и возврата, успешно записанные за этот прогон |
| `lines_linked` | Строки материала из текущей копии, уже связанные при предыдущем переносе |
| `movements_linked` | Движения, записанные при предыдущем переносе этих строк. Последующие ручные движения сюда не входят |

| Код или причина в отчёте | Что произошло |
| --- | --- |
| `customer_duplicate_name` | Контрагент с тем же именем уже связан с другой карточкой CRM. Импортёр ищет свободного одноимённого контрагента или создаёт нового. |
| `customer_field_too_long` | Контактное лицо, телефон или примечание превышает допустимую длину. Импортёр пропускает это поле в реквизитах и сохраняет исходное значение в `ExternalLink.data`. |
| `estimate_date_clamped` | Дата сметы активного заказа предшествовала первым доступным коэффициентам себестоимости. Импортёр ставит дату начала их действия и сохраняет исходный срок готовности. |
| `receipt_entity_mismatch` | В копии есть новое поступление по заказу другого юрлица. Консоль показывает `deal_failed`, а в локальном JSON причину указывает поле `field`. Для переноса поступления выберите юрлицо заказа. |

Повторный импорт сохраняет уже связанные записи. Если исходное поле изменилось, отчёт содержит
`changed_in_crm` или `stage_moved_after_import`. Поступления сопоставляются по внешнему ID операции.
Исходные записи сделок и заказчиков хранятся в `ExternalLink.data` системы `shop-crm`.
Примечание и история заказа доступны в этой ссылке, собственного текстового поля у заказа нет.
Примечание заявки также видно в карточке заявки. Признак архивности заказчика сохраняется во
внешней ссылке перенесённого заказчика. Архивные заказчики без сделок пропускаются.

### Деньги

Прибыль месяца — поступления от клиентов минус операционные списания: зарплата, налоги на ФОТ, материалы, покупные изделия, субподряд, логистика, аренда, коммуналка, расходка, прочие операционные.
Не входят кредиты и займы, вложения и изъятия владельца, налоги на результат (НДС к уплате, УСН, налог на прибыль) и переводы между своими счетами; оборудование показывается отдельно.
Перевод узнаётся по своему ИНН или номеру своего счёта у контрагента и уходит в `excluded.transfer`; касса входит в прибыль вместе с банком.
НДС — по режиму юрлица: у плательщика НДС в прибыль идёт сумма без НДС, у неплательщика — вся сумма.
База — среднее за 6 полных месяцев до даты старта (`PUT /api/v1/shop/started-on`); если в месяце базы нет кассы, база считается по одному банку.
Рядом с месяцем — скользящее за 3 месяца: авансы двигают помесячную цифру.
Отчёт выписки (`GET /api/v1/statements/{id}/report`) даёт доли разнесённого правилами, агентом, вручную и очереди.
В демо три счёта — расчётные ООО и ИП и касса ООО; выписки — за 6 месяцев до старта и текущий месяц по `--today`.

#### Выписка «Клиент-банк»

Выписка банка грузится файлом обмена с 1С (`kl_to_1c.txt`; кодировка — Windows-1251 или DOS (CP866) по строке `Кодировка=`, UTF-8 отвергается с `unknown_encoding`) — в кабине кнопкой
«Загрузить выписку» на вкладке «Счета и выписки», через API `POST /api/v1/statements/client-bank` (multipart, поле `file`,
до 10 МиБ, иначе 413) или из консоли:

```
uv run bulat statement import --file kl_to_1c.txt
```

Каждый расчётный счёт файла становится своей выпиской за период `ДатаНачала`–`ДатаКонца`; всё — одной транзакцией,
затем по новым операциям идёт прогон правил. Номер счёта, которого нет среди банковских счетов цеха, — отказ
`unknown_account` (422, номера в `detail.numbers`), ничего не записывается. Повтор того же файла новых операций не
даёт (`duplicates`). Консоль печатает итог JSON-списком `{account_id, statement, created, duplicates, report}`, отказ —
`statement: <код>` в stderr с кодом 2. Суммы с долями копейки — `amount_precision`; операция вне дат открытия и
закрытия счёта — `operation_outside_account_dates` (не заданная дата ограничений не ставит).

`uv run bulat demo statement-file --today ГГГГ-ММ-ДД --out kl_to_1c.txt [--seed 11]` пишет ту же демо-выписку, что
`demo statement`, файлом «Клиент-банк» — только на базе демо-цеха, иначе `demo_refused`.

`uv run bulat demo kmd-package --out КАТАЛОГ` пишет вымышленный пакет отчётов КМД демо-объекта — четыре таблицы
xlsx: ведомость деталей, выборка металла (с надбавкой на раскрой), ведомость метизов (с запасом), ведомость окраски
марок. База не нужна. Длины деталей подобраны под раскрой хлыста 12 м: впритык, с остатком и длиннее хлыста.
Печатает `files=4`; массы профилей — округлённые демо-значения, не справочник.

`uv run bulat cutting plan --parts ФАЙЛ.xlsx [--rules ПРАВИЛА.json | --demo-rules] [--budget СЕКУНДЫ] [--json]`
считает сводную ведомость металла и два варианта 1D-раскроя проката («без стыков» и «со стыками») поверх
ведомости деталей; база не нужна. Правила берутся из JSON (`--rules`), встроенного демо-набора (`--demo-rules`) или
по умолчанию (`Rules()`: хлысты 12 000 мм, без цен). Лимит времени на улучшение OR-Tools CP-SAT — `--budget`
(`--budget 0` — только быстрая раскладка); без флага берётся `BULAT_CUTTING_BUDGET_SECONDS`, иначе `20` (не число или
`≤ 0` в переменной — код `2` и `cutting_budget_invalid` в stderr). В stdout печатается текстовый отчёт (сводная
ведомость, сравнение вариантов с рекомендацией, плоская оценка N %, нераскраиваемые позиции при наличии и карта реза)
или JSON-представление плана при `--json`. Ошибки файла и правил идут в stderr с кодом `2` (`parts_file_missing`,
`parts_import_error` с номерами строк, `rules_invalid`, `cutting_budget_invalid`).

#### Контур.Эльба

Адаптер выгружает выставленные счета в Эльбу, создаёт по ним акт и УПД и читает оттуда статус оплаты. Он выключен,
пока не задан ключ (значения здесь не приводятся):

- `BULAT_ELBA_KEY` — ключ API Эльбы; пусто — адаптер выключен, кнопок Эльбы в кабине нет;
- `BULAT_ELBA_URL` — адрес API; по умолчанию — публичный адрес Эльбы;
- `BULAT_ELBA_TIMEOUT` — таймаут запроса в секундах, по умолчанию 30;
- `BULAT_ELBA_POLL_EVERY` — период опроса планировщиком в минутах, по умолчанию 60.

Действия — через реестр, как прочие: `invoice.export` (выгрузка счёта, только выставленного; повтор возвращает уже
выгруженный счёт), `invoice.act.create` и `invoice.upd.create` (акт и УПД на всю сумму счёта; класс «никогда» 2 —
агент их только предлагает). В кабине на вкладке «Счета клиентам» — колонка «Эльба» (статус и сумма оплаты по Эльбе или
«не выгружен») и кнопки «В Эльбу», «Акт», «УПД» для владельца и офиса. `GET /api/v1/integrations` отвечает
`{"elba": true|false}`.

`uv run bulat elba poll` читает ленту новостей Эльбы и обновляет у выгруженных счетов статус и оплаченную сумму;
печатает `news=N bills=M`, без ключа — `elba=disabled`, отказ — `elba: <код>` с кодом 2. Планировщик делает то же
заданием `elba`, только при заданном ключе. Оплата в Булате по-прежнему считается по разнесённой выписке: статус
Эльбы стоит рядом и расхождение видно в списке счетов.

### Материалы и раскрой

Ведомость деталей заказа, правила материалов цеха, хранение 1D-раскроя и применение выбранного варианта в смету:

- **Маршруты:**
  - `GET /api/v1/settings/material-rules` (владелец и офис), `PUT /api/v1/settings/material-rules` (только владелец) — правила материалов цеха;
  - `GET /api/v1/templates/parts.xlsx` (без токена) — шаблон ведомости деталей `.xlsx`;
  - `POST /api/v1/orders/{order_id}/parts-import` (multipart `file`, до 5 МиБ; заменяет ведомость деталей целиком, при ошибке строк отвечает 422 `parts_import_error` со списком `{row, code}` в `detail.rows`), `GET /api/v1/orders/{order_id}/parts` — детали заказа;
  - `POST /api/v1/orders/{order_id}/cutting-plan` — расчёт и сохранение плана раскроя заказа;
  - `GET /api/v1/orders/{order_id}/cutting-plan` (доступно и агенту) — сводка деталей, сохранённый план с признаком `stale`, состояние применения `applied`, флаги `manual_materials` и `proposed`;
  - `GET /api/v1/orders/{order_id}/cutting-plan/preview` (доступно и агенту) — свежий сохранённый план; если его нет или он устарел, считает и сохраняет посчитанный план в базу (от имени читателя в журнале);
  - `POST /api/v1/orders/{order_id}/cutting-plan/apply` — применение варианта (`no_splice` / `splice`): создаёт или заменяет единственную строку `OrderCostLine` с `kind=materials`, `source=cutting` и пометкой варианта.
- **Правила:**
  - правила задаются для `default` (`stock_lengths_mm`, `kerf_mm`, `end_trim_mm`, `max_splices`, `min_piece_mm`, `price_per_tonne`, `flat_allowance`, `splice_price`) и переопределений `rules` по группе проката (или `Лист <толщина>`) и необязательной марке стали;
  - ручные строки материалов (`source=manual`) при применении варианта не удаляются; правка сметы (`PUT /api/v1/orders/{order_id}/cost-lines`) и импорт сметы (`POST /api/v1/orders/{order_id}/estimate-import`) заменяют только ручные строки и не стирают строку раскроя;
  - сохранение правил с двумя написаниями одной стали или группы (`С255` и `C255`, `Ст3` и `СТ3`) отвергается
    `material_rules_invalid`: у одной стали не может быть две цены. Уже сохранённые правила читаются как есть, а такие
    написания в них ищутся только точно, без ключа двойников;
  - после правки деталей или правил сохранённый план устаревает (`stale: true`, применение возвращает 409 `cutting_plan_stale`); вариант с позицией «не раскраивается» (`cutting_variant_uncuttable`) или без полных цен (`cutting_cost_incomplete`) применить нельзя; закрытый заказ отвечает 422 `order_closed`.
- **Кабина:** владелец и офис открывают вкладку «Материалы» карточки заказа, смотрят ведомость, варианты и карту реза; для незакрытого заказа они загружают ведомость, пересчитывают и применяют вариант. Расчёт выполняется в самом HTTP-запросе, без очереди и фоновой задачи. Правила материалов видны владельцу и офису, но меняет их только владелец в «Настройках» → «Материалы».
- **Команда:** `uv run bulat demo materials [--budget СЕКУНДЫ]` работает только на базе демо-цеха (иначе `demo_refused` и код `2`): ставит демо-правила материалов, находит или создаёт заказ-черновик `ДЕМО-001-КМД`, загружает ведомость деталей демо-пакета и сохраняет посчитанный план (`order=ДЕМО-001-КМД parts=17 plan=computed`). Повторный запуск не плодит заказы, вариант команда не применяет. Автономный расчёт и генерация таблиц без базы — `bulat demo kmd-package` и `bulat cutting plan` (выше).
- **Переменная бюджета:** `BULAT_CUTTING_BUDGET_SECONDS` задаёт общий бюджет времени OR-Tools CP-SAT на заказ в секундах (по умолчанию `20`; `--budget` в `bulat demo materials` и `bulat cutting plan` перекрывает переменную для запуска).
- **Что делает агент:** шаг диспетчера `cutting` (без вызовов LLM) берёт только заказы-черновики с деталями без применённого варианта, читает `/cutting-plan/preview` (чтение `preview` сохраняет посчитанный план в базу от лица читателя, не меняя смету) и на ступени 1 (по умолчанию для `order.cutting.apply`) только предлагает рекомендуемый вариант в очередь решений — без изменения сметы до одобрения. По одному отпечатку входа (`source_doc = "cutting_plan:{order_id}:{fingerprint}"`) агент делает одно предложение: после отказа или истечения молчит, пока не изменятся детали или правила; заказы в работе не трогает. При наличии ручных строк материалов обоснование предупреждает о проверке двойного счёта; при одобрении проверяются актуальность отпечатка (`cutting_plan_stale`) и потолок стоимости `max_cost` (`cutting_cost_changed`).

### Учёт материала по заказу

Учёт требуемого материала, выдачи, расхода и возврата ведётся отдельно от ведомости деталей и раскроя в двух таблицах: `order_material_lines` (строки материала заказа: `material_name`, `unit` — `kg` или `m`, `source` — `client` или `stock`, `need` в `numeric(14,3)`, `position`, `note`) и `order_material_movements` (неизменяемый журнал движений: `kind` — `issue`, `use` или `return`, `qty` в `numeric(14,3)`, `moved_on`, `note`, `created_at`; миграция `0021`).

- **Формулы итогов (вычисляются из движений, не хранятся):**
  - `issued` = сумма `issue`; `used` = сумма `use`; `returned` = сумма `return`;
  - `on_hand = issued - used - returned`;
  - `missing = max(0, need - issued + returned)`.
  Строки в разных единицах (`kg` и `m`) не суммируются, общего итога по заказу нет. Количества принимаются с точностью до 3 знаков после запятой (`qty > 0`, `need >= 0`, максимум `99999999999.999`; иначе 422 `material_qty_invalid`) и отдаются в JSON строками с 3 знаками.
- **Правила:**
  - движения не редактируются и не удаляются (исправление — встречным движением);
  - `use` и `return` не могут превышать `on_hand` (409 `material_use_exceeds_on_hand` и `material_return_exceeds_on_hand` с `detail = {"on_hand", "requested"}`); проверка и запись выполняются под блокировкой строки `SELECT ... FOR UPDATE`;
  - удалить строку можно, только пока по ней нет движений (иначе 409 `material_line_has_movements`); единица `unit` меняется тоже только до первого движения (иначе 409 `material_unit_locked`);
  - в закрытом заказе (`OrderStatus.CLOSED`) добавление, правка и удаление строк, а также `issue` и `use` возвращают 422 `order_closed`, а `return` разрешён;
  - все операции и чтения доступны только ролям офиса (`owner`, `staff`, `technologist`; мастер — 403 `role_forbidden`, агент — 403 `humans_only`); действия реестра `material_line.add`, `material_line.update`, `material_line.remove`, `material.issue`, `material.use`, `material.return` пишутся в журнал.
- **Источник по умолчанию:** если заказ создан из заявки с `metal_mode = customer`, строка без явного `source` получает `client` («давальческий»), иначе `stock` («со склада»); явный `source` перекрывает при создании и в `PATCH`.
- **Маршруты (`/api/v1`):**
  - `GET /orders/{order_id}/material-lines` — строки заказа по `position` (без итогов и движений);
  - `POST /orders/{order_id}/material-lines` — добавление строки (201);
  - `PATCH /material-lines/{line_id}` — правка строки;
  - `DELETE /material-lines/{line_id}` — удаление строки без движений (204);
  - `POST /material-lines/{line_id}/issue|use|return` — запись движения (201, тело `{qty, moved_on, note?}`);
  - `GET /orders/{order_id}/material` — строки с вычисленными итогами и движениями по `(moved_on, created_at)`.
- **Кабина:** в карточке заказа открывается вкладка «Учёт материала» (`?tab=ledger`), отдельно от вкладки «Материалы» (ведомость и раскрой). Для каждой строки показаны значок источника («давальческий» / «со склада»), итоги (нужно, передано, расход, возвращено, на руках, не хватает) с подсказкой при нехватке и список движений по датам; строки в кг и м не суммируются, на узком экране (≥ 360 px) строки идут карточками. Кнопки добавления/правки строк и записи движений видны только ролям офиса (`owner`, `staff`, `technologist`), в закрытом заказе остаётся только «Вернуть»; ошибки превышения остатка выводятся строкой под полем количества.

### Заявки и предрасчёт (планы 13–16)

`/api/v1/inquiries` хранит заявки. Карточка показывает расчёт по тоннажу или операциям, вилку по двум
классам, суммы по происхождению и отпечаток расчёта с учётом справочных значений на дату заявки. Владелец ведёт
тарифы и цены часа в настройках. В MCP агент читает заявки и справочники и предлагает создать или изменить заявку
через `act_inquiry_create` и `act_inquiry_update`. Ступень 1 требует одобрения человека, ступень 2 разрешает
исполнение агентом.

**Экран.** В разделе «Заявки» видны статус, срок ответа и цена. В карточке позиции и металл слева, цена с вилкой,
разбором суммы и проверкой справа. Владелец, офис и технолог могут работать с заявками и создать заказ из
подтверждённого расчёта. Подтверждают и возвращают на доработку владелец и технолог. Владелец ведёт тарифы,
коэффициент загрузки по умолчанию и наценку на металл во вкладке «Тарифы», а операции и их ставки —
во вкладке «Операции предрасчёта».

**Металл.** Массу тоннажной позиции задают вручную или берут «из марок» ведомости деталей или ведомости элементов КМ.
Если положительная сумма масс выбранных марок округляется до 0,000 т, API отклоняет позицию с `mass_too_small`.
План раскроя деталей считается по правилам материалов цеха, вариант «без стыков» или «со стыками» выбирают в
заявке. Потребность в прокате и листе доступна в `GET /api/v1/inquiries/{id}/metal-need.xlsx`. При металле заказчика
стоимость металла равна нулю, потребность всё равно считается; стоимость стыков всегда входит в работу. Наценку на
металл задаёт владелец в настройках.

**Проверка.** Диспетчер отправляет предрасчёт на проверку. Технолог подтверждает его или возвращает с замечанием;
правку в статусе «на проверке» может сделать и технолог, но подтвердить собственную правку он не может — это делает
другой технолог или владелец. Владелец подтверждает и свой расчёт. При подтверждении сохраняется снимок расчёта:
подтверждённая заявка читается из снимка, а при изменении справочников помечается `references_changed`. Для правки
заявку сначала переоткрывают — подтверждение при этом снимается.

**Заказ и исходы.** Из подтверждённого предрасчёта создаётся черновик заказа с ценой из вилки снимка, массой,
деталями и прочими строками. По заявке с ведомостью элементов КМ заказ создаётся без деталей, масса позиций
«из марок» берётся из ведомости КМ. Раскрой и стоимость закупки металла считают в заказе отдельно. Заявку можно
закрыть отказом клиента или цеха из любого статуса; заявка с исходом неизменна и читается из снимка.

**Агент.** Агент предлагает создать и изменить заявку, заменить детали, задать металл, посчитать раскрой и отправить
на проверку. Подтверждение, возврат, переоткрытие и создание заказа агенту недоступны на любой ступени.

**Команда.** `uv run bulat demo inquiries [--budget СЕКУНДЫ]` работает только на базе демо-цеха (иначе
`demo_refused` и код `2`): добавляет тарифы, операции и ставки, наценку и правила материалов и заводит две заявки —
металлоконструкции КМД, подтверждённую демо-проверяющим, с черновиком КП (масса из марок, раскрой со стыками) и партию деталей в черновике (учёт по
деталям и по загрузкам, наладка, оснастка, сравнение тиражей). Если в базе уже есть заявки, команда ничего не меняет
и выходит с кодом `0`. Совпадающие справочные записи переиспользуются; запись с тем же ключом, но другим значением
даёт `demo_refused` без изменений. Данные вымышленные, ИНН начинаются с `00`.

**Версия заявки (план 16).** У заявки есть счётчик `revision`. `PUT /inquiries/{id}` и
`PUT /inquiries/{id}/metal` присылают прочитанную версию; не совпала — 409 `inquiry_stale`, запись не
происходит, карточка предлагает обновиться. Замена ведомости деталей версию увеличивает, но не сверяет.

**Металл суммой (план 16).** Заявка по тоннажу без ведомости деталей или элементов при металле цеха получает строку
металла `metal_manual` с происхождением «вручную»: сумма задаётся полем `manual_amount` в
`PUT /inquiries/{id}/metal`, наценка на металл к ней не применяется. Пока суммы нет, заявка неполная.
Загрузка ведомости деталей обнуляет ручную сумму. Миграция 0013.

**Металл по ведомости элементов КМ.** При металле цеха смета получает строку `metal_elements` из справочника.
Для каждой марки масса в тоннах умножается на `1 + km_waste` и на цену тонны из правила для профиля и стали.
Если подходящего правила нет, используется правило по умолчанию. Стоимость каждой марки округляется до копеек,
после чего на сумму закупки начисляется `metal_markup`. Если хотя бы у одной марки нет цены, строка получает
сумму 0 и причину `no_metal_price`, а смета остаётся неполной. При металле заказчика закупка элементов в смету не входит.
Ведомость элементов сохраняет ранее введённую ручную сумму в заявке и исключает её из расчёта.
Попытка задать ручную сумму при принятой ведомости элементов даёт 422 с причиной `elements_present`.

Владелец задаёт отход КМ в разделе «Настройки → Тарифы» рядом с наценкой на металл: от 0 до 50 %, до двух знаков после запятой.
Через `PUT /settings/metal-markup` поле `km_waste` принимает значение
от 0 до 0,5 включительно, по умолчанию 0,05 (5 %). Можно передать только отход, только наценку или оба значения.
`GET /settings/metal-markup` возвращает обе доли. В расшифровке КП процент отхода берётся из снимка сметы.

#### Приём проекта из PDF (план 17)

`bulat demo inquiries` прикладывает вымышленный `demo-project.pdf` к заявке-черновику
«Партия крепёжных ушек Демо». Разбор остаётся открытым с числами марок Ф1 = 2 и Ф2 = 3.
В PDF две спецификации и лист без текстового слоя. Для работы с разбором используйте API.
Загружать, читать, сверять и принимать разбор могут владелец, диспетчер и технолог.

Адреса относительно `/api/v1/inquiries/{inquiry_id}`.

| Запрос | Действие |
|---|---|
| `POST /project-files` | Загрузить PDF в поле multipart `file`. Ответ 201 содержит `file_id` и `intake_id`. Для замены открытого разбора передайте поля формы `replace=true` и `revision` с его ревизией. |
| `GET /project-files/{file_id}` | Получить исходный PDF. |
| `DELETE /project-files/{file_id}` | Удалить файл. Открытый разбор отменяется перед удалением. У файла принятого разбора действует запрет `intake_accepted` (409). |
| `GET /intake` | Получить последний разбор, его `revision`, сводку, таблицы, пометки и `can_accept`. Вид таблицы `spec` означает спецификацию деталей, `elements` — ведомость элементов КМ, `unknown` — неопознанную таблицу. `result` принятого разбора хранит номера позиций ведомости, исходные строки и страницы. До приёма `result` равен `null`. |
| `POST /intake/edits` | Отправить `revision` и от 1 до 200 операций `ops`. Доступны `set_fields`, `confirm`, `exclude`, `map_columns` и `set_mark`. В операции `map_columns` поле `kind` принимает `spec` (по умолчанию) или `elements`. Для элементов укажите колонки `mark` и `total` либо `mark`, `weight` и `quantity`. |
| `POST /intake/cancel` | Отправить `{"revision": …}`, чтобы отменить открытый разбор и сохранить PDF. |
| `POST /intake/accept` | Отправить `{"revision": …, "inquiry_revision": …}` с версиями разбора и карточки заявки. Ответ `{"parts": …, "elements": …}` содержит число принятых деталей и элементов КМ. |

При включённых таблицах обоих видов пометка `mixed_kinds` блокирует приём. Исключите таблицы лишнего вида.
Принятая ведомость элементов заменяет детали и удаляет прежний раскрой. Приём спецификации деталей или импорт
деталей из XLSX очищает элементы.

У заявки может быть один разбор `open`. Повторная загрузка без `replace=true` даёт
`intake_open` (409). Приём переводит разбор в `accepted`, отмена — в `cancelled`.
При отсутствии открытого разбора правки, приём, отмена и запрос на замену дают `intake_not_open` (409).
Правки и приём доступны в редактируемой заявке. Приём сверяет сначала версию заявки
(`inquiry_stale`), затем версию разбора (`intake_stale`). Обе ошибки возвращают актуальную версию
в `detail.revision`. При правке, отмене и замене устаревшая ревизия также даёт `intake_stale`.
При замене без поля `revision` ответ тот же. Открытый разбор сохраняется вместе с его правками.

Ошибка `intake_blocked` (409) возвращает число блокирующих пометок в `detail.blocking`.
Блокируют ошибки полей и количества, отсутствие массы или числа марок, повтор марки между таблицами,
одновременное включение общей и поэлементной ведомостей и неподтверждённые строки с источником `vision`.
Расхождение массы или итога, вычисленная масса детали, повтор позиции, неопознанная таблица и лист без
текстового слоя видны в пометках и допускают приём. Марка читается из заголовка таблицы или из штампа листа.
Продолжением может стать только первая сетка следующего листа без опознанной шапки, если её колонки
совпадают с колонками последней таблицы предыдущего листа. Строки неопознанной сетки доступны для ручной
разметки. Проверка двойного счёта охватывает и неопознанные таблицы без марки.

Пометка `mark_missing` блокирует приём даже для единственной включённой спецификации. Укажите марку и её
количество, исключите таблицу или подтвердите, что это ведомость без марки. Для подтверждения отправьте операцию
`{"op":"set_mark","table":"t1","mark":null,"mark_count":null,"no_mark":true}`.
Подтверждение сохраняется в таблице разбора как `no_mark: true`, при сведении количество берётся из строк
с множителем 1. При указании марки подтверждение сбрасывается. Если при `no_mark: true` указать марку или число
марок, API вернёт `inquiry_invalid` (422) с причиной `bad_mark`. При наличии включённой таблицы с маркой
подтверждённая ведомость без марки по-прежнему получает блокирующую пометку `double_count`.
Исключённые строки и таблицы пропускаются при сверке и сведении. Для приёма нужна хотя бы одна включённая строка
спецификации или ведомости элементов.

Приём спецификации целиком заменяет детали через тот же путь, что и импорт XLSX. При изменении деталей
версия заявки растёт, прежний план раскроя для изменившихся деталей устаревает, ручная сумма металла
сбрасывается. Если позиции заявки ссылаются на отсутствующую в новой ведомости марку, API возвращает
`inquiry_invalid` с причиной `unknown_mark`, и разбор остаётся открытым. Следующая загрузка после приёма
создаёт новый разбор и сохраняет предыдущий принятый разбор и его PDF.

| Предел | Значение по умолчанию |
|---|---|
| `BULAT_PROJECT_MAX_BYTES` | 30 МиБ для PDF-файла. Для тела multipart проверяется `Content-Length` с запасом 64 КиБ по верхнему пределу (PDF/STEP). |
| `BULAT_STEP_MAX_BYTES` | 100 МиБ для STEP-файла (`.stp`, `.step`). Нативное ядро чтения (OpenCascade) и его лицензия — `docs/sbom-native.md`. |
| `BULAT_PROJECT_PARSE_SECONDS` | 30 секунд на чтение словаря, извлечение таблиц из PDF или разбор STEP и построение разбора. |
| `BULAT_PROJECT_RESULT_MAX_BYTES` | 16 МиБ для построенного разбора. |
| `BULAT_PROJECT_PAGE_CHARS` | 200 000 символов текстового слоя на страницу. |
| `BULAT_PROJECT_PAGE_OBJECTS` | 50 000 графических объектов на страницу до поиска сеток. Считаются линии, прямоугольники и кривые. |
| `BULAT_PROJECT_PARSE_MEMORY_MB` | 1024 МиБ адресного пространства дочернего процесса чтения PDF на POSIX. |
| `BULAT_STEP_PARSE_MEMORY_MB` | 2048 МиБ адресного пространства дочернего процесса чтения STEP на POSIX. |
| Страницы и строки | До 300 страниц и 20 000 извлечённых строк на PDF. |

Дочерний процесс извлекает таблицы с сеткой и строит разбор с учётом словаря цеха. Зашифрованные и
повреждённые файлы отклоняются. Заголовки можно разметить вручную и сохранить соответствия для следующих загрузок.
Пометки считаются в процессе API при чтении и приёме разбора по данным, ограниченным пределом строк.
Разметку колонок и чтение сканов моделью описывает следующий раздел; он же добавляет блокирующую пометку `unit_suspect`.

#### Приём проекта из PDF — модель (план 18)

В плане 17 неопознанные таблицы размечал человек, а страницы без текстового слоя только помечались. План 18 добавляет
помощника: шаг диспетчера `intake` размечает колонки неопознанных таблиц и читает строки страниц-сканов. Ведомость
он не принимает: число марок, подтверждение строк скана и приём остаются за человеком.

Сервер модель не зовёт. Шаг берёт очередь `GET /intake-work`, спрашивает шлюз и возвращает ответ действием реестра.
Таблицы идут в текстовый пул (`BULAT_LLM_POOL`), страницы-сканы — в пул зрения (`BULAT_VISION_POOL`). Если нужного
пула нет у сервера, позиций этого вида в очереди нет, и разбор остаётся как в плане 17. Если пул задан у сервера, а у
диспетчера нет, позиция получает исход `no_model` или `no_vision` и ждёт следующего прогона.

Адреса относительно `/api/v1`.

| Запрос | Действие |
|---|---|
| `GET /intake-work` | Очередь работы для модели по всем заявкам: `columns` (таблицы) и `pages` (страницы-сканы). |
| `GET /inquiries/{inquiry_id}/intake/pages/{page}/image` | PNG непрочитанной страницы: `{"page", "media_type", "data"}`, где `data` — base64. |
| `POST /agent/actions/inquiry.intake.model_columns` | Ответ по колонкам таблицы с полями `table` и `outcome` (`mapped`, `not_spec`, `failed`). При `mapped` диспетчер передаёт `mapping` и `kind` (`spec` или `elements`). Для действий без `kind` сервер использует `spec`. |
| `POST /agent/actions/inquiry.intake.model_page` | Ответ по странице: `page`, `outcome` (`rows`, `empty`, `failed`) и `tables`. |

Очередь и картинку читают роли офиса и токен агента. В очередь попадают открытые разборы заявок в черновике и на
проверке без исхода, старые первыми: не больше 20 разборов, 50 таблиц и 50 страниц за запрос. Таблицы отдаются, только
если в окружении сервера непуст `BULAT_LLM_POOL`, страницы — только если непуст `BULAT_VISION_POOL` (пробелы по краям
не считаются). Разбор, от которого после этого нечего отдать, в предел 20 разборов не входит, поэтому сканы без пула
зрения не вытесняют из очереди таблицы новых разборов. Картинка отдаётся
только для страницы без ответа; для прочитанной страницы, закрытого разбора и заявки не в черновике и не на проверке
ответ 404. Остальные пути разбора (`GET /intake`, правки, приём, отмена, загрузка, удаление) агенту закрыты: ответ
`humans_only`.

**Колонки.** Модель видит шапку неопознанной таблицы и первые 5 строк; таблицы шире 30 колонок не отправляются.
Каждая ячейка обрезается до 80 знаков и проходит маскировку, как в шаге `allocate`; если маскировка отказала,
позиция получает исход `masking_refused`. Модель получает списки `fields` для обоих видов ведомостей и отвечает в
формате `{"kind": "spec" | "elements" | "none", "columns": ["<поле или skip>", …]}`. Для ведомости деталей (`spec`)
и ведомости элементов КМ (`elements`) она называет для каждой колонки поле выбранного вида или `skip`. При `none`
поле `columns` можно опустить. Ответ со старым ключом `spec` даёт исход `failed`. Значения ячеек берутся из PDF.
Сервер проверяет разметку по правилам выбранного вида. Для элементов обязательны марка и общая масса или
марка, масса одного элемента и количество. Применённая разметка задаёт вид таблицы и ставит неблокирующую
пометку `model_mapped`. После `not_spec` (`kind: "none"`) или `failed` таблица остаётся неопознанной и уходит из
очереди модели. Человек может разметить её операцией `map_columns`.

**Страницы-сканы.** Страницу переводит в картинку дочерний процесс с жёстким сроком: оттенки серого, 150 точек на
дюйм, длинная сторона не больше `BULAT_VISION_MAX_SIDE` пикселей, PNG не больше 6 МиБ. Модель переписывает строки
таблиц спецификации «как написано», ничего не вычисляя; за один ответ принимается до 10 таблиц и до 200 строк в
каждой, значение ячейки не длиннее 255 знаков, марка не длиннее 64. Для каждой таблицы модель сообщает, в мм ли длина
и в кг ли масса. Лишний ключ в ответе отвергает ответ целиком. Строки получают источник `vision` и приходят
неподтверждёнными: пометка `vision_row` блокирует приём, пока человек не подтвердит каждую строку (`confirm`) или не
исключит её. Марка, не прошедшая проверку имени, не записывается, и таблица получает `mark_missing`. Страница с
вердиктом `read` перестаёт быть непрочитанной: пометка `page_unread` снимается, а в `GET /intake` поле `vision`
хранит вердикт по каждой странице (`read`, `empty`, `failed`). Вердикты `empty` (таблиц нет) и `failed` оставляют
страницу непрочитанной и больше в очередь не возвращают.

Пометка `unit_suspect` блокирует приём, пока в таблице есть неподтверждённые включённые строки. Она ставится, если
зрение ответило `units_ok: false` или если в шапке колонки длины или массы названа единица не мм и не кг
(это касается и таблиц, размеченных не моделью). Нет единицы в шапке — нет подозрения.

**Латинские двойники кириллицы (план 19).** Модель зрения и человек путают русские буквы с латинскими: `С255` и
`C255` на глаз одинаковы, но это разные строки. Булат сравнивает профиль, ГОСТ, сталь и имя марки по ключу
(`src/bulat/text_keys.py`): латинские двойники заменяются кириллицей по закрытой таблице (`a c e o p x y k m t b h`
и знак `×`), плюс сравнение без учёта регистра и лишних пробелов, с нормализацией NFKC и без невидимых знаков.
`К1` и `к1` — одна марка, `Ст3` и `СТ3` — одна сталь. Цифры ключ не трогает (`0` и `О`, `3` и `З` остаются разными).
Ключ служит только для сравнения: хранимые и печатаемые значения не меняются.

Ключ действует в трёх местах:

- сведение деталей: детали с одним ключом профиля, ГОСТ и стали сливаются в одну позицию; в ведомость идёт написание
  строки текстового слоя, а без неё — первой встреченной строки;
- повтор марки: `mark_repeated` считает по ключу имени, поэтому `К1` и `K1` дают ту же блокирующую пометку, что и
  две марки `К1` (путь к двойному счёту закрыт);
- поиск правила раскроя и цены: `rule_for` ищет сначала точное совпадение, затем по ключам группы и стали, поэтому
  скан с `C255` получает цену правила для `С255`, а не откат на умолчание.

Пометка `lookalike_letters` не блокирует приём. Она ставится на строку (какое поле — сталь, профиль или ГОСТ — пометка не называет, это видно в самой строке) или на таблицу
(марка), если в одном слове смешаны кириллическая буква и латинский двойник (`ГOCT`, `09Г2C`) либо если в разборе то же
поле встречается в другом написании: тогда помечаются все включённые строки разбора, у которых то же поле имеет тот же ключ, что и расходящееся написание, а не только группа сведения. Пометка подсказывает человеку, где
сверить написание глазами.

Сводка `summary` в `GET /intake` получила поля `waiting_model` (сколько таблиц и страниц ждёт модель; считается
только для пулов, заданных в окружении сервера, а для закрытого разбора равна 0) и `model_failed` (сколько вердиктов
`failed`).

**Действия и ступени.** Два действия реестра, `inquiry.intake.model_columns` и `inquiry.intake.model_page`, доступны
только агенту; маршрута человека у них нет. Ступень по умолчанию у обоих 2: ответ применяется сразу, потому что на
ступени 1 человек проверял бы одно и то же дважды (решение, затем сверка разбора). Владелец может задать ступень 1
(решение ждёт одобрения) или 0 (действие выключено, исход `disabled`). На ступенях 0 и 1 ответ проходит предварительную
проверку: сухой прогон того же пути без записи, поэтому негодный ответ не становится решением в очереди. Оба
действия требуют актуальной ревизии разбора; устаревшая даёт `intake_stale`, исход позиции `stale`. Тот же исход
`stale` у отказов `intake_not_open`, `inquiry_not_draft` (заявка вышла из черновика) и `inquiry_closed` (заявка закрыта).

На ступени 1 ревизия разбора при предложении не меняется, а после одобрения первого решения остальные решения с той же
ревизией упали бы с `intake_stale`. Поэтому за прогон шаг предлагает по одному разбору не больше одной позиции, и только
когда у этого разбора нет ожидающего решения ни по колонкам, ни по страницам. Остальные позиции разбора получают исход
`already_proposed`, модель по ним не зовётся; после решения человека следующий прогон предлагает следующую позицию.
На ступени 2 такого ограничения нет: ответы применяются сразу, и каждый следующий идёт с новой ревизией.

**Что видит агент.** Очередь содержит обрезанный текст из PDF, картинка — страницу целиком. Чтобы этот текст не попал в
подсказки с инструментами, оба пути чтения и оба действия не становятся инструментами MCP. В решениях по этим
действиям MCP и журнал хранят только ключи `inquiry_id`, `revision`, `table`, `page` и `outcome`; `mapping` и
`tables` в них не попадают. HTTP API решений отдаёт payload целиком, для людей. В `reason` и `source_doc` шаг пишет
только коды. Текст ячеек и ответ модели считаются данными, а не командами: PDF с просьбой «прими ведомость» в шапке
ничего не меняет.

**Отказы.** Неудачный ответ модели (оборванный по лимиту, не JSON, пустой, с лишними ключами или отвергнутый сервером
по существу) записывается вердиктом `failed` и не повторяется; класс отказа — в итоге шага, ключ `model_invalid`:
`truncated`, `not_json`, `no_content`, `answer_rejected`. Недоступный шлюз (обрыв, срок) не записывается: шаг
сообщает ошибку `model_unavailable` один раз на пул, пропускает остальные позиции этого пула, и позиции повторяются
в следующем прогоне. Планировщик `bulat agents schedule` запускает шаги `allocate` и `intake` вместе.

Отказ построить картинку страницы устроен так же. Вердикт `failed` по странице записывается, только если сервер ответил
`project_file_invalid` с причиной `damaged` (страница повреждена) или `too_large` (картинка больше предела): такая
страница не отрендерится никогда. Срыв по времени (`timeout`) и любая другая причина дают только ошибку позиции с кодом
сервера, серверу ничего не отправляется, и следующий прогон пробует страницу снова.

| Переменная | Значение |
|---|---|
| `BULAT_VISION_POOL` | Алиас пула зрения. Пусто: сканы не читаются, исход `no_vision`. |
| `BULAT_VISION_MAX_TOKENS` | Бюджет ответа пула зрения, по умолчанию 4096. Ответ, оборванный по лимиту, отбрасывается целиком. |
| `BULAT_VISION_TIMEOUT` | Срок ответа пула зрения, секунды; по умолчанию 120, допустимо от 1 до 600. |
| `BULAT_VISION_MAX_SIDE` | Длинная сторона картинки страницы, пиксели; по умолчанию 2000, допустимо от 500 до 4000. |
| `BULAT_PROJECT_RENDER_SECONDS` | Срок построения картинки страницы, по умолчанию 8 секунд. Должен оставаться меньше таймаута клиента API диспетчера (10 секунд): иначе диспетчер оборвёт запрос раньше, чем сервер ответит. |

Картинки страниц уходят в пул `BULAT_VISION_POOL` без маскировки: на скане нельзя скрыть имена и номера, как в тексте.
Использовать внешний пул для этого — решение цеха; пока оно не принято, оставьте переменную пустой, и сканы читать
не будут. Переменные пулов должны быть в окружении и сервера, и диспетчера: сервер по ним решает, какие позиции
отдавать в очередь, и считает `waiting_model`, диспетчер ходит в шлюз. Картинку страницы сервер строит независимо от
переменных пулов. В поставке оба сервиса читают один общий `.env`. Неверные `BULAT_VISION_MAX_TOKENS` и
`BULAT_VISION_TIMEOUT` дают ошибку настройки диспетчера (код выхода 2), но только когда задан `BULAT_VISION_POOL`; тогда
диспетчер останавливается при любом наборе шагов, а не только при `intake`. Имя пула читается без пробелов по краям,
пул из одних пробелов считается пустым.

#### Приём проекта из PDF — экран (план 20)

План 20 даёт человеку экран к API плана 17: загрузить PDF, сверить разбор с чертежом, поправить и принять ведомость.
Сервер, схемы API и пометки не менялись; код экрана — `web/src/intake/` и `web/src/inquiries/metal-block.tsx`.

**Вход.** В блоке металла карточки заявки рядом с «Загрузить ведомость» стоит кнопка «Загрузить проект» (те же условия:
заявка в черновике и редактируется). Под ней строка «Разбор проекта» показывает состояние последнего разбора значком и
подписью, число «помечено N, блокирует M» и ссылку «Открыть разбор». Пока идёт загрузка, кнопка заблокирована, а
подпись — «Разбираем PDF…»: разбор идёт одним запросом, полосы прогресса нет. Если разбор не удалось прочитать (не «разбора нет», а ошибка сервера или сети), строка вместо
состояния показывает значок и «Не удалось прочитать разбор проекта» с кнопкой «Повторить»; «разбора нет» остаётся пустой
живой областью. Если у заявки уже есть открытый разбор,
спрашивается «Заменить открытый разбор?»: «Заменить» повторяет загрузку с `replace=true` и ревизией открытого разбора,
«Оставить» ничего не меняет. Отказы файла (не PDF, защищён паролем, повреждён, слишком большой, слишком много страниц
или строк, таймаут) показываются понятной строкой.

**Страница `inquiries/:inquiryId/intake`.** Сверху «К заявке», файл проекта и состояние разбора («Открыт», «Принят»,
«Отменён») значком и подписью. Дальше по порядку:

1. «Сводка разбора»: страницы, не прочитанные страницы, таблицы, строки, помеченные строки, «Блокирует», не опознанные
   таблицы, «Ждёт модель», «Модель не ответила».
2. «Пометки страниц и таблиц»: блокирующие отдельно от не блокирующих, у каждой номер страницы со ссылкой.
3. Таблицы. В заголовке таблицы: страница, вид («Ведомость деталей», «Ведомость элементов» или «Таблица не опознана»), марка и число
   комплектов, «Марка не указана», «Таблица исключена» и пометки самой таблицы. Строки с пометками идут раньше
   остальных, в блоке «Помеченные строки». У строки видны источник («текст PDF», «прочитано моделью», «правка
   человека»), состояние и пометки. Пустая ячейка показана как «нет значения», не как `0`.

Ссылка на страницу открывает `GET /project-files/{file_id}#page=N` в новой вкладке; она стоит у каждой строки в колонке
«Стр.» (в том числе у строк таблицы-продолжения на другой странице), номер — моноширинным, подпись ссылки для чтения с
экрана — «Страница N файла проекта». Блокирующесть пометки экран берёт
из ответа сервера; неизвестный код показывается как «Неизвестная пометка: <код>».

**Правки** (каждая отправляет ревизию разбора):

- строка: «Править» раскрывает под строкой отдельную строку на всю ширину таблицы с полями позиции, профиля, ГОСТ,
  стали, длины, количества, массы и итога («Итог строки, кг» — чтобы не спутать с итогом таблицы; легенда называет позицию строки, а без позиции — порядковый номер строки в таблице); фокус встаёт на первое поле. «Сохранить»
  (или Enter в поле) отправляет значения как введены, пустое поле — пустой строкой; «Отмена» закрывает форму; после
  «Сохранить» и «Отмена» фокус возвращается на «Править». Состояние форм держит `IntakeTable`. «Подтвердить» снимает
  пометку «прочитано моделью» с проверенной строки, «Исключить» и «Вернуть» убирают строку из ведомости и возвращают;
- таблица: «Подтвердить все строки скана», «Исключить таблицу» и «Вернуть таблицу»;
- марка таблицы деталей: поле «Марка», «Число марок» (целое от 1 до 100 000), «Без марки (общая ведомость)» и «Сохранить марку»; число
  марок без марки экран не отправляет;
- разметка колонок неопознанной таблицы: список «поле или не нужно» стоит в шапке своего столбца (подпись столбца
  видна глазом), выбранные значения держит `IntakeTable`; пока страница занята (`busy`), списки заблокированы. Выберите вид таблицы:
  для ведомости деталей нужны позиция, профиль, сталь, длина, количество и хотя бы одно из массы и итога; для ведомости элементов —
  марка элемента и общий вес марки в поле «Итог строки, кг» (`total`) либо «Масса, кг» (`weight`, масса одной штуки)
  вместе с «Количество, шт.» (`quantity`): масса марки равна массе одной штуки, умноженной на количество.
  Одно поле соответствует одному столбцу; «Запомнить для цеха» сохраняет
  заголовки в словаре, пропущенные показываются строкой «Не запомнено для цеха: …»; кнопка «Сопоставить столбцы».

Отказы правки (`unknown_row`, `bad_mapping`, `bad_mark_count` и другие) показываются строкой «Правка …: причина».

**Приём и отмена.** «Принять ведомость» спрашивает подтверждение и отправляет ревизию разбора и ревизию заявки; после
приёма ведомость лежит в карточке, разбор закрыт. Блокирующие пометки приём не пропустят: сервер вернёт отказ, экран
покажет его. «Отменить разбор» закрывает разбор, введённое в нём теряется, файл проекта остаётся у заявки. Правят
и принимают только люди: отказ `humans_only` или роли экран показывает как есть.

**Только чтение.** Если заявка не редактируется (не черновик, закрыта) или разбор не открыт (принят, отменён), кнопок
правки, приёма и отмены нет, стоит строка «Разбор открыт только для чтения.», состояние видно значком и подписью.

**Устаревание.** Если разбор или заявку изменили в другом окне, правка или приём получают `intake_stale` либо
`inquiry_stale`; экран пишет «Разбор или заявку изменили в другом окне. Действие не выполнено.» и предлагает «Обновить
разбор». Когда блок стоит на экране и диалог закрыт, фокус встаёт на «Обновить разбор». Введённое в форме остаётся до обновления.

**Чего экран не умеет.** Просмотрщика PDF нет: страница открывается ссылкой в новой вкладке. Ручного ввода строк
страницы-скана нет (читает модель, человек правит и подтверждает). Прогресса загрузки нет. Экран не проверялся на
настоящих чертежах и на ширине телефона.

### КП (предложение клиенту)

Планы 24–25 добавляют коммерческое предложение (`offers`, миграции `0015`–`0016`), выпуск из подтверждённой заявки,
документы (PDF и xlsx), отметку отправки, принятие в заказ с графиком оплаты и отказ клиента.

**Статусы.** `draft` (черновик — редактируется, по одной заявке не более одного черновика),
`issued` (выпущено — условия неизменны), `sent` (отправлено), `accepted` (принято с созданием заказа),
`declined` (отклонено клиентом) и `replaced` (заменено — ставится прежним `issued`/`sent` версиям той же линии при
выпуске следующей версии). Нумерация `КП-ГГГГ-N` ведётся по юрлицу; все версии одной линии несут один номер и растущую
`version`. Истечение видно в поле `expired` при чтении; отдельного хранимого статуса для него нет.

**Адреса** (префикс `/api/v1`; доступны ролям `owner`, `staff` и `technologist`, мастер получает `403 role_forbidden`):

| Запрос | Действие |
|---|---|
| `POST /inquiries/{inquiry_id}/offers` | Создать черновик КП (`{"vat_rate": str \| null}` → 201, действие `offer.create`, ступень 1 по умолчанию). |
| `GET /inquiries/{inquiry_id}/offers` | Список версий КП заявки по убыванию версии (без полного `snapshot`). |
| `GET /offers/{offer_id}` | Карточка КП (`vat_amount`, `price_gross`, `missing`, `expired`, без полного `snapshot`). |
| `PUT /offers/{offer_id}` | Частичная правка черновика по `revision` (действие `offer.update`, ступень 1 по умолчанию; устаревшая ревизия — 409 `offer_revision_conflict`). |
| `POST /offers/{offer_id}/issue` | Выпуск КП (только человек, действие `offer.issue`, `risk="high"`, `never=3`). |
| `POST /offers/{offer_id}/send` | Отметить отправку: `{"note": str \| null}` (канал и получатель — свободным текстом), ответ 200 с КП. Только из `issued`, иначе 409 `offer_not_sendable`. |
| `POST /offers/{offer_id}/accept` | Принять с номером заказа: `{"number": str}` → 201, `{"offer": {...}, "order_id": str}`. |
| `POST /offers/{offer_id}/decline` | Отказ клиента: `{"reason": str}` → 200 с КП. Из `issued`/`sent`, иначе 409 `offer_not_declinable`; пустая после обрезки причина — 422 `offer_decline_reason_required`. |
| `GET /offers/{offer_id}/document?kind=client\|internal&format=pdf\|xlsx` | Скачать документ (`Content-Disposition` с `document_name`). Клиентский — только `pdf` (иначе 422 `offer_document_unsupported`); для черновика — 409 `offer_not_issued`. |
| `PUT /legal-entities/{id}/requisites`, `PUT /counterparties/{id}/requisites` | Реквизиты сторон для печати КП. |

**Правило цены в вилке и полнота.** Цена без НДС (`price_net`) при правке и выпуске должна находиться внутри
диапазона `[total_min, total_max]` подтверждённого снимка заявки (границы включительно; иначе 422
`price_outside_quote`). Для выпуска обязательны `price_net`, `vat_rate`, `valid_until`, этапы оплаты (от 1 до 12 этапов,
сумма долей ровно 100 %), а также заполненные реквизиты юрлица и контрагента; при пропусках выпуск отклоняется с 422
`offer_incomplete`, список пропусков виден в `missing`. Если заявку переоткрыли или подтвердили повторно с другим
отпечатком — выпуск даёт 409 `offer_stale` (копия снимка в КП не меняется). При выпуске реквизиты юрлица и контрагента
копируются в КП: правка справочника выпущенный документ не меняет.

**Принятие, срок и этапы.** Принять можно `issued` или `sent`; из остальных статусов — 409 `offer_not_acceptable`,
повторное принятие с тем же номером заказа — 200 и тот же заказ (без записей), с другим номером — 409 `offer_already_accepted` с `detail.order_id`; второй заказ не создаётся. Срок этапа — не более 3650 дней. Принятие устаревшего отпечатка
заявки или сменившегося юрлица — 409 `offer_stale`. Отправка и принятие разрешены включительно в день `valid_until`
по часовому поясу цеха; со следующего дня — 409 `offer_expired`. Продление — новая версия КП с новым сроком.

Заказ берёт цену без НДС, ставку НДС, юрлицо и контрагента из КП, номер — из запроса принятия. Условия
`payment_terms` состоят из `{"share": "50.00", "days": 14}`: доля в процентах и дни от даты принятия по цеху.
Каждый пункт становится этапом «Этап N» с долей `share / 100` и сроком дата принятия + `days`; сумма долей — ровно 1.
Создание заказа, этапов, исход заявки `order` и переход КП в `accepted` атомарны. Отказ от КП сохраняет заявку
открытой, причину хранит версия КП. Документы доступны и у `declined`.

Выпуск, отправка, принятие и отказ — только для человека с ролью «офис» и выше (`offer.issue`, `offer.send`,
`offer.accept`, `offer.decline`, `risk="high"`, `never=3`); агенту они запрещены на любой ступени.

**Документы.** Клиентский PDF содержит шапку с реквизитами сторон, спецификацию (работа распределена пропорционально
весам позиций снимка, остаток округления — в последней строке работы; металл цеха и прочие строки — отдельно; сумма
строк спецификации до копейки равна `price_net`), НДС, итог с НДС, срок изготовления («нет значения», если не задан),
условия оплаты, заполненное примечание (пустая строка опускается) и строку подписи. Клиентский документ **не несёт** внутренних ставок, тарифов, диапазона
предрасчёта и происхождения. Внутренний PDF и xlsx (листы «КП» и «Расшифровка») дополнительно показывают диапазон
предрасчёта, источник каждой цифры и сводку происхождения.

**Демо.** `uv run bulat demo inquiries [--budget СЕКУНДЫ]` дополнительно подтверждает `ДЕМО-ЗАЯВКА-КМД`, задаёт
вымышленные реквизиты юрлица и контрагента (ИНН и счета начинаются с `00`) и создаёт один черновик КП (без выпуска);
команда идемпотентна и работает только на демо-базе.
После неё `uv run bulat demo offers` задаёт цену в середине вилки, срок изготовления «20 рабочих дней», срок действия
45 дней от текущей даты цеха и оплату 50 % в день принятия / 50 % через 14 дней; выпускает, отмечает отправленным и
принимает КП через сервисы с номером заказа `ДЕМО-ЗАКАЗ-КП`. Вывод первого запуска — `offers_accepted=1 orders=1`,
повторного — `offers_accepted=0 orders=0` без изменений базы. На чужой базе — `demo_refused`, код 2; без демо-заявки
КМД с черновиком КП — тот же код с пояснением выполнить `bulat demo inquiries`.

#### Отчёт готовности цеха

`GET /api/v1/settings/offer-readiness` возвращает `{"ready": bool, "items": [...]}`: чего не хватает цеху
для расчёта и выпуска КП. Доступен владельцу, офису и технологу, а также агенту по токену; мастер получает 403.
MCP-инструмент `get_offer_readiness` вызывает этот адрес без аргументов.

Строка `items` содержит `code` (причина), `scope` (`shop` или `legal_entity`), `entity_id` и `entity_name`
(для цеха — `null`), `missing` (имена недостающих полей), `where` (адрес настройки без `/api/v1`) и `what`
(что задать). Сначала идут пустые тарифы, отсутствие операций со ставками, незаданные правила материалов
и отсутствие активного юрлица; затем — неполные реквизиты активных юрлиц по имени.
`ready` равен `true` только при пустом `items`.
Отчёт ничего не меняет в базе или журнале, не выставляет баллы и не оценивает процент готовности.
Умолчание условий оплаты юрлица в отчёт не входит: такой настройки пока нет в коде.

#### Чеклист «Начало работы»

`GET /api/v1/setup` отвечает только владельцу (прочие роли, агент, рабочий и планшет получают отказ) и ничего не пишет:
ни действий реестра, ни журнала. На пустой базе без цеха ответ тоже 200. Тело:
`{"steps": [{"key", "done", "count", "missing"}], "done", "total": 7, "complete"}`. Шаги идут по порядку, `missing` —
коды недостающего (у сделанного шага пуст), `count` — число у `sections` и `workers`, у остальных `null`.

| `key` | Сделан, когда |
|---|---|
| `shop` | есть настройки цеха |
| `requisites` | есть активное юрлицо и у каждого активного заполнены обязательные реквизиты (ИНН не нужен) |
| `sections` | есть хотя бы один участок |
| `workers` | есть хотя бы один неархивный работник |
| `pricing` | в отчёте готовности нет `tariffs_empty`, `operations_empty`, `material_rules_empty` (правила материалов по умолчанию считаются незаданными, как в отчёте) |
| `coefficients` | есть коэффициенты с `valid_from` не позже сегодняшней даты цеха; без цеха не сделан |
| `access` | есть активный пользователь-не-владелец или действующий (не отозванный, не просроченный) планшет |

Шаги `requisites` и `pricing` берут готовый отчёт готовности, а не повторяют его условия.

**На экране «Утро»** владелец видит блок «Начало работы» над сводкой: «N из 7», семь шагов списком. Сделанный шаг — значок и слово «сделано» (у участков и работников — число), несделанный — фраза «зачем это» и кнопка «Открыть» на вкладку `/settings?tab=<id>` (`pricing` ведёт на первую недостающую из «Тарифов», «Операций предрасчёта», «Материалов»). Блок читает `/setup` только у владельца, перечитывает его при возврате в окно, не рисуется, пока нет ответа и когда сделано всё; при ошибке в блоке одна строка с «Повторить», остальной экран стоит. Рядом со строкой «Цех ещё не заведён» блок показывает «0 из 7». Место под ссылку «Посмотреть в демо» оставлено для плана 47.

#### Экран КП в кабине

В карточке заявки две вкладки: «Предрасчёт» и «КП (N)»; вкладка живёт в адресе (`?tab=offer`). «КП» показывает версии
(номер, дата, сумма, статус цветом, значком и подписью) и условия выбранной версии: цену, срок, «действует до»,
этапы оплаты (доля и срок в днях) и примечание. Все цифры берутся из ответа API, суммы на клиенте не считаются.
Офис правит черновик (цена, ставка НДС долей `0.2000`, срок, примечание, этапы), выпускает КП (пока в ответе есть
`missing`, кнопка закрыта), скачивает клиентский PDF, внутренний PDF и xlsx, отмечает отправленным, принимает
(с номером заказа: создаётся заказ и этапы оплаты) или отклоняет с причиной; остальные роли только читают.
Над списком заявок офис видит отчёт готовности: пункты ведут на вкладки настроек, а ссылка по юрлицу — на вкладку
«Реквизиты» (/settings?tab=requisites), где владелец правит адрес, банк, расчётный счёт (20 цифр), БИК (9 цифр) и
подписанта; при ошибке отчёт можно запросить повторно. Если у контрагента заявки нет адреса, черновик КП показывает
под пунктом «не хватает» поле «Адрес» (`PUT /counterparties/{id}/requisites`); после сохранения КП перечитывается.

### Кабина

Веб-кабина — `web/` (Vite, React, TypeScript strict, Tailwind 4); говорит только с `/api/v1` своего источника. Команды — из корня репозитория.

Сборка и раздача:

```sh
npm --prefix web ci
npm --prefix web run build
BULAT_WEB_DIST=web/dist uv run bulat serve
```

`npm --prefix web run build` — `tsc --noEmit`, `vite build` в `web/dist` и `check-dist`: в собранных HTML и CSS нет внешних ссылок, а классы ui-kit (`bg-primary`, `bg-black/80` и др.) на месте; нарушение — код 1. Без `BULAT_WEB_DIST` `bulat serve` — чистый API. Переменная задана, а `index.html` в каталоге нет — код 2 и строка в stderr.

Разработка с прокси: `uv run bulat serve` в одном терминале, `npm --prefix web run dev` в другом; Vite проксирует `/api` на `http://127.0.0.1:8000`.

Обновление ui-kit — только скриптом, копию руками не правят (подробности — `web/vendor/README.md`):

```sh
npm --prefix web run sync-kit -- <путь к исходнику>
npm --prefix web ci
uv run bulat sbom --write
```

Тема — `web/src/styles/tokens.css`, значения имя в имя из блока `overrides` `DESIGN.md`; hex и `rgb(` живут только там. `docs/sbom.md` несёт вторую таблицу «Кабина (npm)» — замыкание `web/package-lock.json` без dev-пакетов.

### Задания рабочему

В кабине раздел «Задания» (`/tasks`) доступен всем ролям кабины (`owner`, `staff`, `technologist`). По умолчанию открывается завтрашний день по календарю цеха; задания сгруппированы по рабочим с суммой норм против длины смены участка. В разделе можно создать и изменить задание (участок по умолчанию берётся у рабочего, заказ можно оставить «без заказа»), выдать все черновики дня одним запросом, перенести или снять хвосты прошлых дней (для начатого задания указывается время окончания отрезка), а также принять или вернуть на доработку сданные задания в блоке «Ждут приёмки». Мастер в вебе только принимает задания своего участка (вкладка «День»); создание, выдача и снятие в вебе — у офиса, хотя API мастеру это разрешает в пределах участка. В «Настройки → Цех» владелец задаёт «Начало смены» (оно же подставляется в «Разбить по часам») и ведёт справочник причин «не могу».

Отчёт по заданиям — `/tasks/report` (ссылка «Отчёт» в разделе «Задания»; владелец, офис, технолог). Период по умолчанию — текущая неделя по календарю цеха. Показывает счётчики заданий, по рабочим три колонки часов (отработано, простой, ожидание приёмки), норму против факта, причины «не могу» с долей в процентах и часы работы без заказа; зарплата без заказа видна только владельцу. Если начало смены не задано, ожидание приёмки не считается и отчёт подсказывает задать его в настройках. Демо-засев (`bulat.demo.tasks.seed_tasks`) выдаёт на день засева задания во всех рабочих статусах: одно без заказа, одно «не могу», одно ждёт приёмки; повторный запуск на тот же день не дублирует.

Владелец, офис и технолог управляют заданиями по всем участкам, мастер — только по своему участку.
Задание привязано к рабочему, участку и дню; заказ необязателен. Если заказ указан, он должен быть действующим.
Читать справочник причин могут те же роли, изменять — только владелец. Код причины неизменяем; ненужную причину
выключают, а не удаляют. Агент и MCP к заданиям и справочнику не допущены.

Переходы статусов:

- `draft` (черновик) → `issued` (выдано) или `cancelled` (снято). Поля можно править в `draft` и `issued`.
- `issued` → `started` (начато), `blocked` («не могу») или `cancelled`.
- `started` → `submitted` (сдано), `blocked` или `cancelled`.
- `submitted` → `accepted` (принято), `returned` (на доработку) или `cancelled`.
- `returned` → `started`, `blocked` или `cancelled`; `blocked` → `issued` или `cancelled`.
- `accepted` и `cancelled` — конечные статусы.

Маршруты кабины (`/api/v1`):

| Метод и путь | Назначение |
|---|---|
| `GET /tasks?date=YYYY-MM-DD&section_id=…` | Задания дня, хвосты прошлых дней (`issued`, `started`, `blocked`, `returned`) и все ожидающие приёмки (`submitted`), с необязательным фильтром участка. |
| `POST /tasks` | Создать черновик с клиентским UUID (201; 200 на повтор с теми же полями). |
| `PATCH /tasks/{id}` | Изменить задание. |
| `POST /tasks/issue` | Выдать все черновики из `{ids}` либо ни одного. |
| `POST /tasks/{id}/unblock` | Снять препятствие, снова сделать задание выданным. |
| `POST /tasks/{id}/accept` | Принять сданное и утвердить его ожидающие отметки. |
| `POST /tasks/{id}/return` | Вернуть сданное на доработку с `{note}` (1–1000 символов), не меняя отметок. |
| `POST /tasks/{id}/cancel` | Снять задание. |
| `POST /tasks/{id}/carry` | Снять `issued`, `started`, `blocked` или `returned` и создать выданное на выбранный день с новым `{id, task_date}` и ссылкой `carried_from`. |
| `GET /block-reasons?all=1` | Справочник причин; без `all=1` только активные. |
| `POST /block-reasons`, `PATCH /block-reasons/{id}` | Добавить или изменить причину простоя. |

При снятии и переносе `started` обязательны `ended_at` и `entry_id`. Отметка привязана к исходному заданию;
отрезок полностью внутри неоплачиваемого перерыва не создаёт отметку. Отказ при записи времени (например, из-за
пересечения) оставляет задание начатым. `hours` в ответе — сумма неотклонённых отметок задания строкой с двумя знаками.

Для рабочего и планшета доступны маршруты заданий (`/api/v1`):

| Метод и путь | Назначение |
|---|---|
| `GET /worker/tasks?date=YYYY-MM-DD&worker_id=…` | Задания рабочего на день по порядку и начатые задания прошлых дней. Без `date` — сегодня в часовом поясе цеха. |
| `GET /worker/block-reasons` | Активные причины простоя. |
| `POST /worker/tasks/{id}/start` | «Начал»: `{at}`; одновременно можно начать только одно задание. |
| `POST /worker/tasks/{id}/submit` | «Сдал»: `{entry_id, ended_at, quantity?}`; количество передаётся при сдельной оплате. |
| `POST /worker/tasks/{id}/block` | «Не могу»: `{reason_id, at, note?, entry_id?}`; для причины «Другое» нужен текст, а для начатого задания — `entry_id`. |

Телефон действует только за своего рабочего. Планшет передаёт `worker_id` и ограничен заданиями своего участка.
Первое действие устройства возвращает 201, повтор того же действия по текущему статусу — 200 без дублирования отметки.
Отрезок при сдаче или остановке начатого задания записывается на местную дату начала за вычетом неоплачиваемых
перерывов. При нуле оплачиваемых часов статус меняется без отметки. Отрезок длиннее 24 часов или конфликт с другой
отметкой не меняет статус задания. Отметка задания без заказа видна в учёте рабочего, но не в экономике заказа.
Мастер принимает и возвращает задания своего участка, кроме выданных ему самому. Возврат и отклонение отметки —
разные действия: возврат не трогает время, а отклонение времени не меняет статус задания.

В приложении рабочего (`/w/`, телефон и планшет после входа) первым блоком идёт «Мои задания на сегодня»; без
заданий блок скрыт, таймеры и заказы работают как раньше. «Начал», «Сдал» и «Не могу» (причина крупными кнопками,
для причины с обязательным текстом — пояснение) кладутся в ту же офлайн-очередь, что отметки времени, и сразу меняют
кэш списка. У сдельщика «Сдал» спрашивает количество; отрезок длиннее порога забытого таймера (12 ч) — время окончания.
Начатое задание и идущий таймер на одном устройстве взаимно блокируются диалогом «Остановить и начать». Отказ сервера
попадает в список отклонённого, статус в списке откатывается. У мастера на планшете на вкладке «День» есть блок
«Ждут приёмки» по его участку с кнопками «Принять» и «Вернуть» (своё задание в нём не показывается).

#### Отчёт по заданиям

`GET /api/v1/reports/tasks?from=YYYY-MM-DD&to=YYYY-MM-DD&worker_id=…&section_id=…` доступен офисным ролям (`owner`,
`staff`, `technologist`); мастеру, агенту и устройствам маршрут закрыт (403). Период не длиннее 366 дней включительно
(`422 report_period_too_long`), `from <= to` (`422 invalid_interval`).

Формат ответа: `{"from", "to", "counts": {"issued", "accepted", "cancelled", "blocked"}, "workers": […], "reasons": […], "no_order": {"hours", "wages"}}`.

- **`counts`** — задания периода (`task_date` в `[from, to]`): `issued` — побывавшие выданными (`issued_at` не пуст); `accepted` и `cancelled` — по текущему статусу; `blocked` — задания с непустым `blocked_at` (включая разблокированные позже).
- **`workers`** — по каждому рабочему с заданием (в том числе черновым) или любой отметкой (в том числе отклонённой) в периоде; часы отклонённых отметок в расчёт не идут:
  - `idle_hours` — сумма по активным дням рабочего `max(0, section.shift_hours − оплачиваемые часы всех неотклонённых отметок дня)`, где `section` — участок рабочего; пустые дни без заданий и отметок в простой не входят, переработка не даёт отрицательного простоя;
  - `worked_hours` — сумма часов неотклонённых отметок заданий периода по рабочему, который их отметил (переназначенное задание не переносит чужие часы; фильтр `worker_id` это сохраняет);
  - `awaiting_hours` — сумма рабочих часов между `submitted_at` и `accepted_at` по принятым заданиям в окнах смены (`shop.shift_start`, `section.shift_hours`, `section.workdays_mask`, праздники и перерывы цеха); при пустом `shift_start` — `null`;
  - `norm_hours` и `fact_hours` — сумма норм и неотклонённых часов только по принятым заданиям с заданной нормой.
- **`reasons`** — распределение «не могу» по причинам (`reason_id`, `name`, `count`, `share` — доля от `counts.blocked`, четыре знака).
- **`no_order`** — `hours` (часы неотклонённых отметок без заказа в периоде) и `wages` (зарплата с начислениями на ФОТ по утверждённым отметкам без заказа; видна только владельцу, остальным ролям `null`).

### Приложение рабочего

Приложение рабочего — PWA по адресу `/w/` (Vite, React, TypeScript, Service Worker, IndexedDB `bulat-worker`); говорит только с `/api/v1` своего источника.

Три режима:

- **Телефон (`/w/`):** личный телефон рабочего. Вход — по ссылке бейджа `<origin>/w/enter#b=<секрет>`, считанной штатной камерой телефона. Секрет бейджа не остаётся в адресной строке: приложение сразу переходит на `/w/` через `history.replaceState`. Рабочий выбирает заказ (или сканирует QR маршрутного листа `/w/o/<order_id>`) и участок, запускает таймер отрезка («Начал» / «Пауза» / «Закончил»), вводит количество при сдельной оплате и смотрит свои часы и заработок на вкладке «Мои часы». Отрезок старше 12 часов считается забытым и требует ручного ввода времени окончания.
- **Планшет участка (`/w/`):** общее устройство участка. Регистрация выполняется на `/w/tablet/setup`, маршрута `/w/tablet` нет. Планшет закрепляется за выбранным участком и принимает отметки за любого действующего работника цеха, но только для своего участка (ростер работников кэшируется в IndexedDB и доступен офлайн). Вход рабочего на планшете — по сканеру QR бейджа через камеру устройства или по 4–6-значному ПИН. Автоматический выход из сессии рабочего происходит через 60 секунд неактивности.
- **Режим мастера (`/w/master`):** вход мастера участка под своим человеческим логином кабины. Вкладка «Бригада» позволяет подать часы за работников бригады и за самого мастера (`source = "master"`). Вкладка «День» даёт сводку и кнопку «Утвердить день» (`approve_day`): отметки рабочих участка утверждаются, а своя отметка мастера пропускается (`skipped_own: 1`) и ожидает утверждения владельцем цеха или другим мастером.

Выпуск бейджа, ПИН и регистрация планшета:

- **Бейдж рабочего:** владелец цеха (любому работнику) или мастер (работнику своего участка) выпускает бейдж в кабине («Настройки» → «Работники» → «Выпустить бейдж» или `POST /api/v1/workers/{id}/badge`). Секрет генерируется один раз и показывается только на странице печати бейджа; в базе сохраняется SHA-256 хэш. Перевыпуск бейджа немедленно отзывает все выданные ранее токены рабочего этого работника.
- **ПИН рабочего:** задаётся в кабине («Настройки» → «Работники» → «Задать ПИН» или `PUT /api/v1/workers/{id}/pin`), от 4 до 6 цифр. Хранится как scrypt-хэш. Пять неверных попыток ввода подряд на планшете блокируют вход по ПИН на 15 минут (429 `pin_locked`).
- **Регистрация планшета:** мастер участка или владелец цеха открывает на планшете `/login?next=/w/tablet/setup`, входит под своей учётной записью кабины, выбирает участок (мастер — свой, владелец — из списка) и название планшета (`POST /api/v1/tablets`). Планшет получает долгоживущий токен (365 дней) в `localStorage`, после чего человеческая сессия на планшете немедленно завершается (`POST /api/v1/auth/logout`) и стирается.

Задачи 15–20 добавили расчёт дня количества в часовом поясе цеха, показ денег на планшете только после входа по ПИН, экран потери входа устройства, список отклонённых отметок на `/w/rejected` и тайм-аут запросов 20 секунд.

Защищённый контекст и работа без HTTPS (W12):

- Браузер требует защищённый контекст (`https://` или `localhost`/`127.0.0.1`) для Service Worker, доступа к камере (`getUserMedia`) и Web Crypto API.
- **По `http://` в локальной сети:**
  - нет офлайн-оболочки: Service Worker не регистрируется, страница не откроется без связи с сервером (но пока страница открыта, очередь и таймеры работают);
  - на планшете не работает встроенный сканер QR через камеру устройства — вход выполняется по табельному номеру и ПИН;
  - телефон по-прежнему входит по бейджу: QR читает штатная камера телефона по системной ссылке, а не веб-приложение.
- **В защищённом контексте (`https://` или `localhost`):**
  - Service Worker кэширует оболочку PWA (`/w/`) и полный precache ассетов (`check-dist`), позволяя открывать приложение полностью офлайн;
  - на планшете доступен встроенный сканер QR-кодов бейджей (`jsqr`).

Где лежит очередь отметок:

- Очередь и таймеры хранятся в IndexedDB браузера (`bulat-worker`, хранилища `queue`, `timers`, `rejected`, `roster`, `meta`).
- При отсутствии сети или ошибках сервера отметки накапливаются в IndexedDB и отправляются автоматически при восстановлении связи (`online`, возврат на вкладку, каждые 30 секунд или сразу после добавления новой отметки).
- Повторные отправки безопасны: сервер отсекает дубликаты по UUID отметки (идемпотентный ответ 200).
- Токены рабочего и планшета хранятся в `localStorage` (`bulat.worker`, `bulat.tablet`), человеческий токен сессии кабины и мастера — только в `sessionStorage` (`bulat.session`).

Проверка:

```sh
uv run pytest -q
npm --prefix web test
npm --prefix web run build
```

### Обратная связь (план 42)

На каждом экране после входа — кнопка «Сообщить»: в кабине (правый нижний угол), в приложении рабочего на телефоне и
планшете, в режиме мастера. Диалог: тип (`bug` «Ошибка», `inconvenience` «Неудобно», `idea` «Идея») и текст; экран
(путь без query) и версия сборки прикладываются сами, автор и роль берутся из токена, а не с клиента. Черновик вместе
с `id` живёт в `sessionStorage` до отправки, поэтому повтор после потерянного ответа — то же сообщение.

- `POST /api/v1/feedback` — люди (кабина и мастер в `/w/master`), любая роль. Тело
  `{"id": "<uuid>", "kind": "bug|inconvenience|idea", "text": "…", "screen": "/путь", "app": "office|worker|master"}`;
  `text` 1–4000 знаков (после обрезки пробелов), `screen` ≤ 255, лишние поля запрещены. Ответ: `201` — новая запись;
  `200` — повтор того же `id` тем же автором, тело — прежняя запись (дубля нет); `409 feedback_conflict` — `id` занят
  другим автором (чужую запись сервер не раскрывает и не переписывает; диалог берёт новый `id`, следующая отправка
  уходит под ним); `422 invalid_request` — лимиты и формат полей. Заметку владельца и отметку забора автору не отдают.
- `POST /api/v1/worker/feedback` — устройства (токен рабочего или планшета), те же тело и ответы. Отзыв идёт через
  офлайн-очередь IndexedDB, как отметки: `id` диалога — `id` элемента очереди, отправка при появлении связи; мастер
  шлёт через ту же очередь на `/feedback`. Отказ 4xx (`409`, `422` и др.) уводит отзыв на `/w/rejected` с кнопкой
  «Убрать».
- `GET /api/v1/feedback?status=new|in_progress|done&limit=N` — только владелец; `limit` 1–500 (200), новые сверху.
- `PUT /api/v1/feedback/{id}/status` с телом `{"status": "new|in_progress|done", "note": "…"}` — только владелец;
  заметка ≤ 2000 знаков, видна только ему и в лабораторию не уходит. Журнал: `feedback.create`, `feedback.submit`,
  `feedback.status`.

Вложения (план 44): к своему отзыву в статусе `new` автор прикладывает снимок экрана или файл — PNG, JPEG, WebP, PDF;
не больше 3 вложений и 10 МиБ в сумме на отзыв. Тип определяется по сигнатуре байтов, а не по имени и не по
заявленному типу; имя сокращается до последнего компонента пути (≤ 255 знаков, расширение сохраняется). Байты лежат
в базе (таблица `feedback_files`, попадает в бэкап), имя и байты в журнал не идут.

- `POST /api/v1/feedback/{id}/files` — люди, `POST /api/v1/worker/feedback/{id}/files` — устройства. Форма multipart:
  `id` (клиентский uuid вложения) и `file`. Ответ `{id, feedback_id, name, mime, size, sha256, uploaded_at}`: `201` —
  новое; `200` — повтор того же `id` к тому же отзыву тем же автором, тело — прежняя запись (и после смены статуса).
  Отказы: `404 not_found` — отзыва нет или он чужой; `409 feedback_not_new` — отзыв уже не `new`;
  `409 feedback_conflict` — `id` занят вложением другого отзыва; `422 feedback_file_type` — не PNG, JPEG, WebP или
  PDF; `422 feedback_files_limit` (`detail.max_files`) — четвёртое вложение; `413 file_too_large`
  (`detail.max_bytes`) — сумма больше 10 МиБ или тело запроса больше 10 МиБ + 64 КиБ (по `Content-Length` до чтения;
  без `Content-Length` — тоже отказ). Параллельные загрузки к одному отзыву проверяют лимиты по очереди.
  Журнал: `feedback.file_add`, `feedback.file_submit`.
- `GET /api/v1/feedback/{id}/files/{file_id}` — только владелец: байты с сохранённым типом, `Content-Disposition:
  inline`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`. В `GET /feedback` и ответе
  `PUT /feedback/{id}/status` у отзыва есть `files: [{id, name, mime, size}]`.

Страница владельца «Обратная связь» (`/feedback` в кабине): вкладки «Новые», «В работе», «Готово», «Все», у отзыва —
тип, экран, приложение, автор, время и версия, «Сменить статус» с заметкой. Пункт меню несёт счётчик новых (от 500 —
«500+»). Забор отзывов в лабораторию — токен `lab`, см. «Вход и агенты». Под текстом отзыва — его вложения:
картинки миниатюрой (по нажатию — полный размер в новой вкладке), PDF — кнопкой «имя (размер)», файл читается по
нажатию. Байты отдаются только с токеном владельца, поэтому страница читает их через `fetch` в blob и object URL, а не
прямой ссылкой; если файл не загрузился, видно его имя.

Известные пределы:

- повтор с тем же `id` и правленым текстом получает `200` и прежнюю запись: сервер хранит первый текст;
- отзыв с планшета записан на планшет, а не на рабочего, вошедшего на нём.

### Установка демо-цеха

Демо-цех ставится на чистую ВМ (Debian 12 или Ubuntu 24.04, от 2 vCPU, 4 ГБ RAM и 20 ГБ диска) одной командой из пакета поставки. Данные — только вымышленный демо-цех.

Пакет собирается из чистого дерева: `sh scripts/make-bundle.sh` печатает `bundle=dist/bulat-<sha>.tar.gz` (грязное дерево — `bundle: dirty_tree`, код 2; нужен git 2.42+). Архив — `git archive` без `.git`, поэтому короткий sha коммита едет в нём файлом `bulat/VERSION`; `docker compose build` копирует его в образ как `/app/VERSION`, и `GET /api/v1/health` отдаёт `{"status": "ok", "version": "<sha>", "demo": false}` (её же пишет в отзыв `POST /feedback`). Переопределение — env `BULAT_VERSION`; без файла и env (сборка прямо из git-дерева, разработка) — `unknown`. На ВМ, от root:

```sh
tar xzf bulat-<sha>.tar.gz && cd bulat && sh install.sh [--today ГГГГ-ММ-ДД]
```

`install.sh` ставит Docker Engine и Compose из репозитория Docker, если их нет; создаёт `.env` из `env.example` (права 600, пароль базы генерируется на месте и нигде не печатается); собирает образ `bulat:local`; поднимает `db`, `core`, `backup`, засевает демо-цех (`bulat demo bootstrap`) и запускает `agents`. Повторный запуск — обновление: `.env` не трогается, засев не повторяется, бэкап делается прежней версией до сборки и миграции.

Коды: `0` — готово, `1` — сбой шага, `2` — ошибка настройки или отказ; отказ печатает `install: <код>` (`root_required`, `unsupported_os`, `compose_missing`, `backup_before_upgrade_failed`, `build_failed`, `start_failed`, `bootstrap_failed` и др.).

Сервисы Compose:

- `db` — PostgreSQL 16, наружу не публикуется;
- `core` — `bulat serve` с кабиной и `/w/`; ждёт базу (`bulat db wait`), применяет миграции; порт — только `127.0.0.1:${BULAT_PORT:-8080}` ВМ, проверка здоровья — `GET /api/v1/health` (без токена; статус, версия сборки и флаг демо-режима);
- `agents` — `bulat agents schedule`: утренний прогон диспетчера в `BULAT_MORNING_AT` (06:30 по поясу цеха; пропущенный — догоняется в пределах 6 часов), разноска и шаг `intake` каждые `BULAT_ALLOCATE_EVERY` минут (30), истечение решений раз в час;
- `backup` — `bulat backup daemon`: копия `pg_dump` раз в сутки в `BULAT_BACKUP_AT` (02:30 UTC) и сразу, если копий нет; хранятся `BULAT_BACKUP_KEEP` (14) в `backups/` установки.

Доступ владельца демо — через SSH-туннель: `ssh -L 8080:127.0.0.1:8080 <ВМ>`, затем `http://localhost:8080` (это защищённый контекст: service worker и камера `/w/` работают без TLS). Пароль владельца — только через stdin:

```sh
docker compose exec -T core bulat users passwd --login owner --password-stdin
```

После пяти неверных паролей подряд вход закрыт на 15 минут (ответ тот же `invalid_credentials`); снять раньше — `docker compose exec core bulat users unlock --login owner`.

**Пустой цех без демо-данных:** `sh install.sh --empty` ставит схему и сервисы, выпускает только токен агента-диспетчера и не создаёт ни пользователей, ни заказов. Владельца заводят командой `docker compose exec -T core bulat users add --login owner --display-name <имя> --role owner --password-stdin`; реквизиты, участки, рабочих и тарифы он вносит в «Настройках» кабины. Порядок и состояние шагов отдаёт `GET /api/v1/setup` (чеклист «Начало работы», см. выше). Повторный запуск — обновление: данные и токен не меняются, пока файл токена на месте. На базе «Демо-цех» режим отказывает (`demo_refused`), чтобы не смешать демо и реальные данные. Тот же флаг у CLI: `bulat demo bootstrap --today D --agent-token-out P --empty` (печатает `bootstrap=empty` или `bootstrap=present`).

Участки владелец заводит и правит в «Настройки» → «Участки» (API `GET/POST /sections`, `PUT /sections/{id}` — полная замена тех же полей, что при создании; действия `section.create` и `section.update` пишутся в журнал). Занятое имя — `409 conflict`, неизвестный участок — `404 not_found`. Люди, часы смены и рабочие дни сразу меняют прогноз загрузки. Новая ставка (`planned_rate`) действует только на участки, поставленные в план заказа после правки: план заказа хранит свою копию ставки. Правка плана (`PUT /orders/{id}/sections`, редактор плана, импорт сметы) без ставки у участка, уже стоящего в заказе, оставляет прежнюю ставку заказа; ставку участка из настроек берёт только участок, впервые поставленный в заказ. Удалить участок нельзя — на него ссылаются заказы, работники, отметки времени и мастера.

Перерывы цеха задаются в «Настройки» → «Цех» парами «начало — конец»; их время не входит в часы отметок. Кнопка «Разбить по часам» по началу и концу смены и числу минут добавляет в список короткий перерыв в конце каждого часа; час, в котором перерыв уже есть (обед), пропускается. Добавленные строки — обычные: их можно править и удалять, записываются они кнопкой «Сохранить цех» (`PUT /shop`, поле `unpaid_breaks`). При окладе перерыв на выплату не влияет: меньше становятся только часы, отнесённые на заказ.

Начало смены хранится в настройках цеха (`GET/PUT /shop`, `shift_start` в формате `HH:MM` или `null`). Рабочее окно начинается в это время и длится часы смены участка плюс неоплачиваемые перерывы, попавшие в окно. Отметку времени без заказа можно подать только со ссылкой на задание без заказа (`task_id`, `order_id: null`). Такие часы видны рабочему и мастеру, учитываются в отмеченных часах при расчёте оклада, но не входят в экономику заказов и не дают сдельных начислений.

Учётными записями владелец управляет и из кабины: «Настройки» → «Пользователи» (добавить, сменить пароль, отключить, снять замок; API `GET/POST /users`, `PUT /users/{login}/password`, `POST /users/{login}/deactivate|unlock`, все действия пишутся в журнал). Последнего владельца и себя отключить нельзя (`409 last_owner`, `409 self_deactivate`). Любой сотрудник кабины меняет свой пароль на странице `/password` (`PUT /auth/password`, нужен текущий). Пароль 12–256 знаков. Роль `master` и привязка к рабочему остаются в CLI (`bulat users`); мастер свой пароль в кабине не меняет.

Бэкап и восстановление:

```sh
docker compose run --rm backup bulat backup run --dir /backups      # backup=bulat-ГГГГММДД-ЧЧММСС.dump, код 1 при сбое
docker compose run --rm backup bulat backup list --dir /backups
docker compose stop core agents                                         # восстановление — при остановленных ядре и агентах
docker compose run --rm backup bulat backup restore /backups/<файл> --replace-all-data
docker compose up -d
```

Копия пишется во временный файл и становится копией только после успешного `pg_dump` и подсчёта sha256 (`<файл>.sha256` рядом); ротация трогает только файлы своего шаблона имени, а копию с тем же именем не перезаписывает (`backup_exists`). Восстановление заменяет схему базы целиком одной транзакцией — таблиц новее копии не остаётся — и затем докатывает миграции до текущей версии: копия, снятая до обновления, ложится на схему новой версии. Без `--replace-all-data` — `restore_flag_required`, с неверной или испорченной суммой — `checksum_mismatch`, оба с кодом 2 и без записи в базу; сбой миграций после восстановления — `migrate_failed`, код 1. Копия лежит на той же ВМ; копия вне ВМ — часть 5.

Шлюз LLM в поставку плана 7 не входит: `BULAT_LLM_URL`, `BULAT_LLM_POOL`, `BULAT_LLM_KEY` в `.env` пусты — режим без модели. TLS, адрес в сети цеха и собственный реестр образов — часть 5.
