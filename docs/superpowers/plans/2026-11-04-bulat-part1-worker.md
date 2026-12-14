# Булат, часть 1, план 6 из 8: приложение рабочего — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** у рабочего появляется приложение `/w/` — PWA из той же сборки `web/`. Три режима отметок §7.3:
- личный телефон — вход по QR-бейджу;
- общий планшет участка — вход по бейджу или ПИН;
- ввод мастером за бригаду.

Таймер «начал / пауза / закончил» и количество для сдельщика. Без связи отметки копятся в IndexedDB и уходят без дублей. Экран «Мои часы» показывает часы и сдельную за день и месяц. Режим мастера: бригада, утверждение дня, бейджи и ПИН, планшеты.

Кабина печатает маршрутный лист A4 с QR и бейдж рабочего. Чтение API разведено по ролям (находка A3 плана 5): мастер больше не читает деньги и прибыль. Пункт приёмки §7.8 п. 3 принимается на демо-цехе.

**Architecture:**
- Ядро получает два новых вида токена — `worker` (телефон рабочего, 180 дней) и `tablet` (планшет участка, 365 дней) — и таблицу `worker_credentials`: sha256 бейджа и scrypt ПИН.
- Устройства говорят с отдельными маршрутами `/api/v1/worker/*`. Маршруты кабины отвечают им 403 `role_forbidden`.
- Каждый GET объявляет роли людей, которые его читают (`reader(..., roles=...)`).
- Приложение `/w/*` — ленивый маршрут той же React-сборки. Свой service worker (плагин Vite) держит оболочку и ассеты, API не кэширует. Очередь и таймеры — IndexedDB; отметка — неизменяемая запись с UUID клиента, идемпотентным на сервере.
- QR рисует `qrcode-generator`, читает `jsqr`.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL (pgserver в тестах), Alembic, pytest. Web: React 19, TypeScript strict, Vite 8 (Rolldown), Tailwind 4, react-router, lucide-react, vitest + jsdom. Новые npm-пакеты, версии точные:
- `qrcode-generator@2.0.4` (MIT);
- `jsqr@1.4.0` (Apache-2.0);
- dev `fake-indexeddb@6.2.7` (Apache-2.0).

Новых Python-зависимостей нет.

**Spec:** `docs/superpowers/specs/2026-11-01-bulat-design.md`:
- §4 — рабочий не входит в «большую» систему; мастер утверждает отметки участка за день;
- §7.2 — маршрутный лист заказа на A4 с QR;
- §7.3 — сканирование, «начал / пауза / закончил», количество для сдельщика, несколько рабочих — каждый свой таймер, офлайн без дублей, часы и сдельная за день и месяц, утверждение и автоутверждение, три режима отметок;
- §7.6 — экран части 1 «приложение рабочего»;
- §7.8 п. 3 — приёмка;
- §10 п. 7 — PWA из той же сборки, отдельный маршрут, вход по QR или ПИН, очередь в IndexedDB;
- §11 — минимизация данных работников, лицензии, clean-room;
- §13 — политика конфликтов офлайн-синхронизации оставлена строителю (решение — W4, W8).

Решения владельца 2026-11-04: dials экрана рабочего 2/2/3 — «крупно»; свои отметки мастера всегда идут на утверждение, даже на участке с автоутверждением. Обе строки записаны в «Решения» `DESIGN.md`. Бриф консультанта — `design/briefs/2026-11-04-worker-plan6.md`, применены предложения 1 и 2.

## Место плана в части 1

| План | Что | Статус |
|---|---|---|
| 1 | Ядро: цех, участки, заказы, табель, экономика заказа | принят |
| 2 | Деньги: счета, выписки, правила разнесения, прибыль | принят |
| 3 | Решения и автономия: реестр действий, стадии, токены агентов, MCP | принят |
| 4 | Агент-диспетчер (узкий конвейер) | принят |
| 5 | Веб-кабина | принят 2026-11-04, `main` 1b79602 |
| **6** | **Приложение рабочего (этот)** | в работе, ветка `plan6-worker` |
| 7 | Поставка демо-цеха | впереди |
| 8 | Российские адаптеры: импорт «Клиент-банк», адаптер Эльбы | впереди |

Чего план 6 не делает и кто это сделает:

- **TLS, адрес установки, ограничение частоты входа** — план 7. Без защищённого контекста (HTTPS или `localhost`) браузер не даёт service worker, камеру и `crypto.subtle`. По `http://` в локальной сети:
  - нет офлайн-оболочки: очередь живёт, пока открыта страница, и уходит при следующем открытии;
  - на планшете нет сканера бейджа — работает вход по ПИН;
  - телефон по-прежнему входит по бейджу: QR читает камера телефона, а не приложение.

  Живая приёмка идёт на `127.0.0.1`.
- **Операции внутри участка** — часть 3 (в модели части 1 их нет; рабочий выбирает участок заказа).
- **Экран «Цех»** — часть 3.
- **Background Sync и push-уведомления** — BACKLOG. Очередь уходит при открытой странице: по событию `online`, при возврате на вкладку и раз в 30 с.
- **Сдельная на общем планшете после входа по бейджу** — BACKLOG. Планшет показывает деньги рабочего только после входа по ПИН, его сервер проверяет сам (W5). После входа по бейджу — часы и количество.
- **Смена ПИН рабочим, правка и удаление своих отметок, печать бейджей пачкой, второй язык, тёмная тема** — BACKLOG.

## Global Constraints

- Данные только вымышленные: ИНН, счета и номера документов в тестах и фикстурах начинаются с `00`; имена людей вымышленные.
- LLM ни ядро в этих задачах, ни приложение не вызывают.
- Приложение говорит только с `/api/v1` своего источника: ни CDN, ни внешних шрифтов. Это проверяет `check-dist`.
- **Денег цеха на экране рабочего нет:**
  - цены, НДС, плановые ставки участков, сметы, маржа и прибыль не уходят в ответы `/api/v1/worker/*` (тест `test_worker_routes_no_shop_money`);
  - рабочий видит только свои часы и свою сдельную (`piece_pay` строками);
  - маршрутный лист печатается без денег.
- Деньги приходят строками; на клиенте — только `parseKopecks` → `bigint` → `formatRub`. Часы — строками, на клиенте — `formatHours` без `number`.
- Каждая видимая строка идёт через `t()` из `web/src/i18n/ru.ts`. Кириллица вне `web/src/i18n/**` в `.ts`/`.tsx` под `web/src` запрещена гейтом.
- Цвет живёт только в `web/src/styles/tokens.css`. Манифест и иконки берут цвета из `tokens.css` при сборке, hex в них не пишется руками.
- Статус всегда показан тремя средствами: цвет, иконка lucide и подпись. Это касается и очереди в шапке.
- **Экран рабочего, dials 2/2/3** (`DESIGN.md`, решение владельца 2026-11-04):
  - цель касания любого действия — не ниже `min-h-touch` (56 px);
  - «Пауза» и «Закончил» во всю ширину;
  - таймер — `text-5xl font-mono tabular-nums`;
  - «Мои часы» — отдельная вкладка.

  Анимаций нет: пол `styles/motion.css` прежний.
- Импорт ui-kit покомпонентный. Диалог только через `web/src/components/dialog`, поле — только через `TextInput`. Вендорную копию руками не правят. Новый примитив — строка «кандидат в ui-kit» в `logs/desops.log`. `DESIGN.md` и `design/**` правит только контроллер.
- **Секреты:**
  - бейдж показывается один раз, при выпуске;
  - бейдж не попадает в URL кабины, журнал, логи, `localStorage` и IndexedDB;
  - в ссылке бейджа он стоит только во фрагменте `#b=`, и приложение сразу убирает фрагмент через `history.replaceState`;
  - ПИН хранится только как scrypt в базе;
  - токены рабочего и планшета лежат в `localStorage`, человеческий токен — по-прежнему только в `sessionStorage`.
- Новый код ошибки ядра получает ключ `errors.<code>` в `web/src/i18n/ru.ts` в той же задаче: гейт `errors-gate` собирает коды из `src/bulat/**/*.py`.
- Новые npm-зависимости — точные версии, лицензии MIT или Apache-2.0. SBOM — `uv run bulat sbom --write` в той же задаче. Python-зависимостей нет.
- Clean-room: тексты, экраны и названия функций чужих продуктов не копируются. Термины свои: «маршрутный лист», «бейдж», «планшет участка», «очередь отметок».
- Русский текст о владельце цеха — без рода.
- `git add` поимённо, коммиты делает контроллер; push — только по слову владельца. `npm` — только `npm --prefix web ...` из корня репозитория.
- vitest гоняется по очереди и без параллельной нагрузки (долг плана 5: таймаут 5 с под нагрузкой).
- Проверка — из корня репозитория, полный прогон: `uv run --offline pytest -q` (отсчёт от 736 — ветка `plan6-worker` поверх `main` 1b79602), затем `npm --prefix web test` (отсчёт от 128), `npm --prefix web run typecheck`, `npm --prefix web run build`.

## Review Focus

1. **Часы устройства и забытый таймер.** Часы телефона спешат или отстают; рабочий забыл «Закончил», и таймер идёт ночь; интервал длиннее суток. Ожидание: будущее сервер отклоняет, забытый таймер требует явного времени конца, таймер переживает перезагрузку. Тесты:
   - pytest: `test_entry_in_future_422`;
   - vitest: `forgotten timer requires end time`, `timer survives reload`.
2. **Двойные отметки.** Повтор очереди, две вкладки отправляют разом, два таймера одного рабочего, два запроса на сервере одновременно. Ожидание: одна отметка, пересечение — 409 без записи. Тесты:
   - pytest: `test_replay_same_id_not_overlap`, `test_overlap_concurrent_two_sessions`, `test_offline_phone_marks_arrive_once`;
   - vitest: `concurrent flush returns busy`, `second running timer for same worker refused`.
3. **Потерянные и чужие учётные данные.** Потерянный телефон; очередь одного рабочего уходит токеном другого; перебор ПИН; бейдж в адресной строке или журнале. Тесты:
   - pytest: `test_badge_reissue_revokes_worker_tokens`, `test_pin_lockout_after_five_failures`, `test_pin_hash_redacted_and_pin_not_in_journal`;
   - vitest: `flush sends only own owner items`, `enter page signs in and strips fragment`, `badge issue goes to print without url secret`.
4. **Обновление и офлайн-оболочка.** Новая версия ставится без связи или с недокачанными ассетами; оболочка одной версии с ассетами другой; ответ API попал в кэш. Ожидание: новая версия ставится только целиком и ждёт кнопки «Обновить», `/api` service worker не трогает. Тесты:
   - vitest: `precache lists every asset`, `check-dist flags missing precache`, `sw routes shell assets and passes api`, `sw install is all or nothing`, `update button applies waiting worker`.
5. **Утечка денег и чужих данных.** Мастер читает прибыль (A3); маршруты рабочего отдают цены и ставки; общий планшет показывает чужую сдельную. Тесты:
   - pytest: `test_master_403_on_money_and_profit`, `test_worker_routes_no_shop_money`, `test_summary_tablet_no_pay`;
   - vitest: `route sheet shows qr and sections without money`.

## Решения плана (решения составителя W1–W12; строитель может предложить иначе — через контроллера)

**W1. Токены устройств.**
- `TokenKind.WORKER = "worker"`, `TokenKind.TABLET = "tablet"`, префиксы `bulat_w_` и `bulat_t_`. Колонка `api_tokens.kind` — VARCHAR(16) без enum в PostgreSQL (миграция 0003, `native_enum=False`): новые значения миграция не объявляет.
- `api_tokens` получает `worker_id` (FK `workers`), `section_id` (FK `sections`) и `label` (String(64)). Ограничение `owner` — четыре ветки:

  ```sql
  (kind = 'human'  AND user_id IS NOT NULL AND agent_name IS NULL     AND worker_id IS NULL     AND section_id IS NULL     AND label IS NULL)
  OR (kind = 'agent'  AND user_id IS NULL     AND agent_name IS NOT NULL AND worker_id IS NULL     AND section_id IS NULL     AND label IS NULL)
  OR (kind = 'worker' AND user_id IS NULL     AND agent_name IS NULL     AND worker_id IS NOT NULL AND section_id IS NULL     AND label IS NULL)
  OR (kind = 'tablet' AND user_id IS NULL     AND agent_name IS NULL     AND worker_id IS NULL     AND section_id IS NOT NULL AND label IS NOT NULL)
  ```

- `human_expires` заменяется ограничением `expires`: `kind = 'agent' OR expires_at IS NOT NULL`. Новое ограничение `label_length`: `label IS NULL OR length(label) BETWEEN 1 AND 64`.
- Срок токена: рабочий — 180 дней, планшет — 365 дней. Продления нет: по истечении рабочий снова сканирует бейдж, мастер снова регистрирует планшет.
- `resolve_token`:
  - токен рабочего жив, пока работник не в архиве (`archived_at IS NULL`);
  - токен планшета — пока не отозван и не истёк.
- Токены устройств на маршрутах кабины — 403 `role_forbidden`, на любом `human_action` и любом `reader` без устройства. Агент по-прежнему получает `humans_only`.
- `POST /auth/logout` принимает человека, рабочего и планшет; агенту — 403 `humans_only`, как раньше.
- Автор журнала:
  - рабочий — `worker:<personnel_no>`;
  - планшет — `tablet:<id токена>`. Сервер знает только, что отметку прислал планшет: бейдж сверяется на самом планшете (W3), поэтому автор — устройство, а работник записан в самой отметке.

**W2. Учётные данные рабочего — таблица `worker_credentials`.**
- Колонки:
  - `worker_id` — PK и FK `workers.id`;
  - `badge_hash` — String(64), unique, `redact`;
  - `badge_issued_at`;
  - `pin_hash` — String(255), `redact`;
  - `pin_set_at`;
  - `pin_failures` — SmallInteger, по умолчанию 0;
  - `pin_locked_until`.
- CHECK:
  - `badge_pair` — `(badge_hash IS NULL) = (badge_issued_at IS NULL)`;
  - `pin_pair` — `(pin_hash IS NULL) = (pin_set_at IS NULL)`;
  - `pin_failures_nonneg` — `pin_failures >= 0`.
- Бейдж:
  - секрет — `secrets.token_urlsafe(32)` (43 знака base64url), в базе — `sha256(секрет).hexdigest()`;
  - показывается один раз в ответе выпуска;
  - перевыпуск заменяет хэш и отзывает все неотозванные токены рабочего этого работника.
- ПИН:
  - `^[0-9]{4,6}$`, иначе 422 `invalid_pin`; хранится как `hash_password(pin)`;
  - установка сбрасывает неудачи и блок.
- Проверка ПИН (только токеном планшета):
  - неизвестный табельный номер, архивный работник или ПИН не задан → 403 `pin_rejected` после сверки с `DUMMY_HASH`: по ответу и времени не отличить от неверного ПИН;
  - неверный ПИН → `pin_failures + 1`, 403 `pin_rejected`;
  - пятая неудача ставит `pin_locked_until = now + 15 мин` и обнуляет счётчик, ответ — 429 `pin_locked` с `detail.until` (ISO);
  - пока блок не истёк, любая попытка — 429 без сверки. Состояние блока не секрет: ответ 429 называет его сам, а табельные номера планшет и так знает из `roster` (W3). Сверка под блоком ничего не скрыла бы, но тратила бы хэширование на каждую попытку перебора;
  - верный ПИН обнуляет счётчик.
- Счётчик неудач обязан остаться в базе: маршрут возвращает ответ ошибки `JSONResponse`, а не бросает исключение. Исключение откатывает сессию в `get_session`.
- Мастер выпускает бейдж и задаёт ПИН только работнику своего участка, иначе 403 `section_forbidden`. Владелец — любому работнику. Работника нет или он в архиве → 404 `not_found`.

**W3. Вход и модель доверия.**
- **Телефон.**
  1. Камера телефона читает QR бейджа — ссылку `<origin>/w/enter#b=<секрет>`.
  2. Приложение шлёт `POST /worker/sign-in {badge}` и кладёт токен в `localStorage["bulat.worker"]`.
  3. Затем `history.replaceState(null, "", "/w/")`.

  Неизвестный бейдж → 403 `badge_rejected`.
- **Планшет** — доверенное устройство участка. Регистрирует его мастер своего участка или владелец:
  1. человек входит на самом планшете по `/login?next=/w/tablet/setup`;
  2. `POST /tablets {section_id, label}` → токен в `localStorage["bulat.tablet"]`;
  3. сразу `POST /auth/logout` и стирание человеческого токена.

  Сервер принимает от планшета отметки за любого действующего работника, но только на участок планшета. Бейдж и ПИН — вход рабочего на этом устройстве, а не подпись отметки. Вторая линия — утверждение дня мастером.
  - Вход по бейджу — сканер приложения (`jsqr`) и сверка `sha256` с `badge_hash` из `GET /worker/tablet/roster`. Состав хранится в IndexedDB, поэтому вход работает без связи.
  - Вход по ПИН — `POST /worker/tablet/pin`, только при связи: хэш ПИН из 4–6 цифр на устройство не уходит, его перебрали бы за часы.
  - Рабочий выходит сам или через 60 с без касаний.
- **Мастер** — `/w/master` под своим логином: обычный человеческий токен в `sessionStorage`. Часы бригады идут существующим `POST /time-entries` с `source = "master"`.

**W4. Отметки на сервере.**
- `POST /worker/time-entries`, тело `WorkerTimeEntryInput`:
  - `id` (UUID клиента), `order_id`, `section_id`, `worker_id` (необязателен);
  - либо `started_at` + `ended_at`, либо `work_date` + `quantity`;
  - `hours` и `source` в теле нет: источник ставит сервер.
- Токен рабочего: пустой `worker_id` маршрут заменяет своим (`principal.worker_id`) до вызова сервиса; непустой обязан совпасть со своим, иначе 403 `role_forbidden`. `source = phone`; участок любой — помощь соседнему участку законна (R5 плана 3).
- Токен планшета:
  - `worker_id` обязателен, иначе 422 `missing_worker`;
  - работник действующий, иначе 404 `not_found`;
  - `section_id` равен участку планшета, иначе 403 `section_forbidden`;
  - `source = tablet`.
- Ответ: 201 — новая отметка, 200 — повтор того же UUID с теми же данными, 409 `time_entry_conflict` — тот же UUID с другими данными. Так уже работает `submit_time_entry`.
- Новые проверки в `submit_time_entry` — для всех источников, после проверки повтора:
  - **будущее:** `ended_at` позже `now + 5 мин`, или `work_date` позже даты цеха на `now` → 422 `entry_in_future` с `detail.now`;
  - **пересечение:** интервал того же работника, кроме отклонённых, где `started_at < new.ended_at AND ended_at > new.started_at`, → 409 `time_entry_overlap` с `detail.entry_id`. Касание концами допустимо. Отметки без интервала не сверяются. Проверка и вставка идут под `pg_advisory_xact_lock(<bigint из первых 8 байт worker_id>)`;
  - **своя отметка мастера:** отметка работника, к которому привязан пользователь с ролью `master`, всегда `pending` — даже на участке с `auto_approve`, кто бы её ни подал (решение владельца 2026-11-04). Утверждает её владелец или другой мастер участка: `approve_day` свои по-прежнему пропускает.
- `now` внедряется параметром сервиса `now: datetime | None = None`; в маршрутах — зависимостью `now`, и каждый маршрут отметок передаёт его всегда. Будущее сверяется, только когда `now` передан: системные вызовы без него (посев демо, фабрики и тесты планов 1–5, где отметки датированы позже сегодняшнего дня) работают как раньше. Пересечение и своя отметка мастера `now` не требуют.

**W5. Чтения приложения.**
- **`GET /worker/me`** — читают рабочий, планшет и любой человек:

  ```
  {"kind": "worker"|"tablet"|"human",
   "worker": {"id", "full_name", "personnel_no", "section_id", "scheme"} | null,
   "tablet": {"id", "label", "section_id"} | null,
   "today": "YYYY-MM-DD", "timezone": "Europe/Moscow",
   "sections": [{"id", "name", "position"}]}
  ```

  `today` — дата цеха на `now`. `scheme` — схема оплаты на `today`, без ставки → `null`.
- **`GET /worker/orders`** — активные заказы по номеру. **`GET /worker/orders/{order_id}`** — заказ в любом статусе; нет → 404. Читают устройства и любой человек. Форма:

  ```
  {"id", "number", "title", "mass_t", "status",
   "sections": [{"section_id", "name", "position", "unit", "planned_quantity", "completed"}]}
  ```

  Без `price_net`, `vat_rate`, `planned_rate`, `norm_hours`, смет.
- **`GET /worker/summary?on=&worker_id=`** — только устройства:
  - токен рабочего — свой итог; чужой `worker_id` → 403 `role_forbidden`;
  - планшет — `worker_id` обязателен (422 `missing_worker`), деньги — `null`.

  Форма:

  ```
  {"on", "scheme",
   "day":   {"hours", "hours_pending", "piece_pay", "piece_pay_pending"},
   "month": {"hours", "hours_pending", "piece_pay", "piece_pay_pending"},
   "entries": [{"id", "order_id", "order_number", "section_id", "started_at", "ended_at", "work_date",
                "hours", "quantity", "status", "source"}]}
  ```

  - День — `on`, месяц — с первого числа по `on`.
  - `hours` — утверждённые, `hours_pending` — ждущие; отклонённые в итоги не входят.
  - Сдельная отметки: схема работника на `work_date` — `piece`, количество больше нуля → `effective(PieceRate участка, work_date).rate × quantity`. Иначе ноль. Сумма — `money()`.
  - `entries` — отметки дня во всех статусах, порядок: `started_at` (пустые в конце), `created_at`, `id`.
- **`GET /worker/tablet/roster`** — только планшет. Все действующие работники цеха: сначала участок планшета, затем остальные, внутри — по `personnel_no`. Строка: `{"worker_id", "full_name", "personnel_no", "section_id", "badge_hash", "has_pin", "scheme"}`; `badge_hash` пуст, если бейджа нет; `pin_hash` не отдаётся.
- **`POST /worker/tablet/pin`** → `{"worker": {...как в /worker/me}, "summary": <summary на today с деньгами>}`. ПИН сервер проверил сам, поэтому деньги рабочего здесь показываются.
- **Чтения людей:**
  - `GET /time-entries?section_id=&work_date=` — FLOOR, мастер только свой участок;
  - `GET /tablets` — FLOOR, мастер видит только свой участок;
  - `GET /workers` добавляет в строку `has_badge` и `has_pin`.
- **Изменения людей:** `POST /workers/{id}/badge`, `PUT /workers/{id}/pin`, `POST /tablets`, `POST /tablets/{id}/revoke`.

**W6. Чтение по ролям (A3).**
- `reader(agent_ok: bool, *, roles: frozenset[UserRole], devices: frozenset[TokenKind] = frozenset())`. `roles` — обязательный ключ: каждое место вызова объявляет его явно. Метки: `__bulat_reader__ = agent_ok`, `__bulat_reader_roles__ = roles`, `__bulat_reader_devices__ = devices`.
- Отказы:
  - агенту без `agent_ok` → `humans_only`;
  - человеку вне `roles` → `role_forbidden`;
  - устройству вне `devices` → `role_forbidden`.
- Мастер читает только `/auth/me`, `/workers`, `/tablets`, `/time-entries`, `/worker/me`, `/worker/orders`, `/worker/orders/{order_id}`.
  - Множество `MASTER_READABLE` в `tests/test_read_roles.py` растёт по задачам 2–5.
  - Все прочие чтения кабины — `OFFICE`, включая `/shop`, `/sections` (там `planned_rate`), `/sections/{id}/piece-rates` и `/workers/{id}/pay-rates`.
  - `/auth/me` и `/workers` — `ANY_HUMAN`.
- `device_action(name: str, kinds: frozenset[TokenKind])` — изменяющий маршрут устройств. Метка `__bulat_action__ = name`, поэтому `test_route_completeness` считает его объявленным. Человеку и агенту → 403 `role_forbidden`.
- `POST /worker/sign-in` (публичный) и `POST /worker/tablet/pin` — в `MUTATING_EXEMPT`: их действия журнальные (`worker.sign_in`, `worker.pin_check` в `JOURNAL_ONLY`).

**W7. PWA.**
- Плагин Vite `web/scripts/pwa-plugin.mjs` (`enforce: "post"`, `generateBundle`) выпускает в корень `dist`:
  - `sw.js` — из `web/pwa/sw-template.js` со вставленным `web/pwa/sw-core.js`, списком precache и версией;
  - `manifest.webmanifest`;
  - `icon.svg`, `icon-192.png`, `icon-512.png`.
- Иконка — профиль двутавра на сплошном поле, только прямоугольники:
  - поле — `--color-primary`, знак — `--color-on-primary` из `tokens.css`;
  - сетка 24 × 24: верхняя полка x 6–18, y 6–9; стенка x 10,5–13,5, y 9–15; нижняя полка x 6–18, y 15–18;
  - PNG кодирует сам плагин (`node:zlib`, свой CRC32), без зависимостей.
- Манифест:
  - `name` и `short_name` — из `ru.ts` (`pwa.name`, `pwa.short_name`), `lang: "ru"`;
  - `start_url` и `scope` — `"/w/"`, `display: "standalone"`;
  - `background_color` = `--color-background`, `theme_color` = `--color-primary`.

  В `web/index.html` — `<link rel="manifest" href="/manifest.webmanifest">`, `<link rel="icon" href="/icon.svg">`, `<link rel="apple-touch-icon" href="/icon-192.png">`.
- Service worker:
  - **install** кэширует `"/w/"` и весь precache в `bulat-w-<версия>` одним `addAll`: недокачанная версия не ставится. Precache — каждый файл бандла под `assets/`, путь `"/assets/..."`, сортировка; версия — первые 12 знаков sha256 от JSON списка;
  - **activate** удаляет прочие кэши `bulat-w-*`, затем `clients.claim()`;
  - сообщение `{type: "skip-waiting"}` → `skipWaiting()`;
  - **fetch** (`routeFor`):
    - навигация в пределах `/w/` → сеть с тайм-аутом 4 с; при ошибке, тайм-ауте или не-ok — кэш `"/w/"`;
    - `GET /assets/*` того же источника — сначала кэш, затем сеть;
    - всё прочее — `/api`, чужой источник, не-GET, навигация вне `/w/` — не перехватывается;
    - кэш меняют только install и activate: fetch в кэш не пишет, поэтому адрес с бейджем туда не попадает.
- Регистрация — только из приложения `/w/`, при `isSecureContext`: `register("/sw.js", {scope: "/w/", updateViaCache: "none"})`. Новая версия ждёт кнопки «Обновить» в шапке. После `controllerchange` страница перезагружается один раз.
- Ядро отдаёт корневые файлы с `Cache-Control: no-cache`, остальные пути — по-прежнему `index.html`. Файлы и типы:
  - `sw.js` — `text/javascript; charset=utf-8`;
  - `manifest.webmanifest` — `application/manifest+json`;
  - `icon.svg` — `image/svg+xml`;
  - `icon-192.png`, `icon-512.png` — `image/png`.
- Новый заголовок на всех ответах: `Permissions-Policy: camera=(self), microphone=(), geolocation=()`. CSP не меняется: `worker-src` и `manifest-src` берут `'self'` из `script-src` и `default-src`.
- `check-dist` дополнительно проверяет:
  - есть `sw.js` и `manifest.webmanifest`;
  - каждый файл `dist/assets/**` есть в precache: `precache_missing:<путь>`.

**W8. Очередь и таймеры (IndexedDB `bulat-worker`, версия 1).**
- Хранилища:
  - `queue` — ключ `id`, индекс `createdAt`;
  - `timers` — ключ `key`;
  - `rejected` — ключ `id`;
  - `roster` — ключ `worker_id`;
  - `meta` — ключ `key`.
- Запись очереди неизменяема: `{id, channel, owner, path, body, createdAt, attempts, nextAt}`.
  - `channel`: `worker` | `tablet` | `master`.
  - `owner` — кто вправе её отправить: `worker:<worker id>`, `tablet:<tablet id>`, `human:<login>`.
  - `path`: `/worker/time-entries` или `/time-entries`.
  - Тот же `id` повторно не ставится.
- Отправка — по одной, FIFO по `createdAt`, только записи текущего `owner` и канала. Ответы:
  - 201/200 → запись удаляется;
  - 401 → стоп `unauthorized`, записи остаются, попытка не считается;
  - 403/404/409/422 и прочие 4xx, кроме 401 и 429, → запись уходит в `rejected` с кодом и не держит следующие;
  - сеть (статус 0), 429 и 5xx → `attempts + 1`, `nextAt = now + BACKOFF_MS[min(attempts − 1, 3)]`, `BACKOFF_MS = [30000, 60000, 120000, 300000]`, стоп `backoff`.

  Голова очереди в отступе держит остальных. Второй вызов, пока идёт первый, → `busy`. Между вкладками дубли гасит идемпотентность сервера.
- Поводы отправки: монтирование, `online`, `visibilitychange` в видимое, каждые 30 с, событие окна `bulat-queue` после `enqueue`.
- Таймер — `{key, channel, owner, workerId, orderId, sectionId, segments: [{start, end|null}]}`, время — мс эпохи по часам устройства.
  - **«Пауза»** закрывает отрезок и в той же транзакции IndexedDB (`timers` + `queue`) ставит отметку-интервал.
  - **«Закончил»** закрывает отрезок так же. У сдельщика добавляется отметка количества `{work_date: today из /worker/me, quantity}` — в той же транзакции; таймер удаляется.
  - У одного работника одновременно идёт не больше одного отрезка: «Начал» на другом заказе недоступен с подсказкой, на каком заказе таймер идёт.
  - Отрезок старше 12 ч — «забыт»: «Закончил» требует явного времени конца между началом и `now`.
- `newId()` — UUID v4 из `crypto.getRandomValues`: `crypto.randomUUID` в незащищённом контексте нет.

**W9. QR.**
- `qrMatrix(text)` — `qrcode-generator`, тип 0 (подбор), уровень коррекции `M`.
- `QrCode` — SVG, `role="img"`, `aria-label`, `data-qr-text`, тихая зона 4 модуля, `fill="currentColor"`, `shape-rendering="crispEdges"`.
- Чтение — `jsqr` (`inversionAttempts: "dontInvert"`). `QrScanner` берёт `getUserMedia({video: {facingMode: "environment"}})` и опрашивает кадр каждые 250 мс. Без камеры или вне защищённого контекста — `camera_unavailable`, отказ в доступе — `camera_denied`.
- Ссылки:
  - `badgeLink(origin, secret)` → `<origin>/w/enter#b=<secret>`;
  - `orderLink(origin, orderId)` → `<origin>/w/o/<orderId>`;
  - `parseWorkerLink(text, origin)` принимает только тот же источник: путь `/w/o/<uuid>` или `/w/enter` с фрагментом `#b=[A-Za-z0-9_-]{43}`.
- Под QR печатается адрес, зашитый в ссылку (`location.origin` кабины): владелец видит, что телефон откроет.

**W10. Хранилища токенов.** Человеческий токен — только `sessionStorage["bulat.session"]`, как раньше. Токены рабочего и планшета — только `localStorage["bulat.worker"]` и `localStorage["bulat.tablet"]`. Общий сетевой путь — `apiRequest` в `web/src/api/client.ts`. `apiFetch` — человеческая обёртка над ним с прежним поведением; `workerFetch` — обёртка устройств: 401 стирает только свой токен.

**W11. Кабина.**
- Маршрутный лист — `/orders/:orderId/route-sheet` под оболочкой кабины, печать A4 (`@page { size: A4; margin: 12mm }`, навигация скрыта в `@media print`).
  - Содержимое: номер, название, масса; участки по порядку — название, плановые даты, нормо-часы, плановое количество и единица.
  - QR `orderLink` — в правом верхнем углу, под ним адрес.
  - Денег и контрагента нет.
- Печать бейджа получает секрет через состояние роутера (`navigate(path, {state})`), не через URL. Без состояния страница говорит «бейдж уже показан».
- «Настройки» → «Работники»: статусы бейджа и ПИН словами, выпуск бейджа, задание ПИН. Новая вкладка «Планшеты»: список и отключение.
- Заглушка мастера в кабине получает ссылку «Открыть режим мастера» → `/w/master`.
- `actorText`: `worker:<n>` → «рабочий <n>», `tablet:<id>` → «планшет участка».
- QR-модули и приложение `/w/` грузятся лениво (`React.lazy`): входной чанк кабины не получает `qrcode-generator` и `jsqr`.

**W12. Вне плана 6** — список в «Месте плана»: TLS, Background Sync, смена ПИН рабочим, push, экран «Цех», операции, сдельная на планшете после входа по бейджу.

## Карта файлов

| Файл | Задачи | Что |
|---|---|---|
| `src/bulat/domain.py` | 1 | `TokenKind.WORKER`, `TokenKind.TABLET` |
| `src/bulat/security.py` | 1 | префиксы `bulat_w_`, `bulat_t_`; `new_badge_secret` |
| `src/bulat/db/models.py` | 1 | `WorkerCredential`; колонки и ограничения `ApiToken` |
| `migrations/versions/0005_worker_auth.py` | 1 | таблица, колонки, ограничения, downgrade |
| `src/bulat/journal.py` | 1 | виды автора `worker`, `tablet` |
| `src/bulat/services/users.py` | 1 | сроки, `resolve_token`, `token_actor` |
| `src/bulat/api/deps.py` | 1, 2, 5 | `Principal.worker`; отказ устройствам; `reader(..., roles, devices)`; `device_action` |
| `src/bulat/api/routers/auth.py` | 1 | выход для токенов устройств |
| `src/bulat/api/routers/*.py` | 2 | `roles` у каждого чтения |
| `src/bulat/errors.py` | 3, 4 | `BadgeRejected`, `PinRejected`, `PinLocked`, `InvalidPin`, `InvalidLabel`; `EntryInFuture`, `TimeEntryOverlap` |
| `src/bulat/autonomy/registry.py` | 3 | +4 действия, +2 `JOURNAL_ONLY` |
| `src/bulat/services/worker_auth.py` | 3 | бейдж, ПИН, вход, планшеты |
| `src/bulat/services/time_entries.py` | 4 | будущее, пересечение, своя отметка мастера, `list_day_entries` |
| `src/bulat/services/worker_app.py` | 5 | `worker_me`, `worker_orders`, `worker_summary`, `tablet_roster` |
| `src/bulat/api/routers/worker.py` | 3, 5 | `/worker/*` |
| `src/bulat/api/routers/settings.py`, `time_entries.py` | 3, 4 | бейдж, ПИН, планшеты, флаги в `/workers`; `GET /time-entries` |
| `src/bulat/api/schemas.py`, `serialize.py`, `app.py` | 3, 5 | тела, `tablet_payload`, подключение роутеров |
| `src/bulat/api/web.py` | 6 | корневые файлы PWA, `Permissions-Policy` |
| `tests/factories.py` | 1 | `make_worker_token`, `make_tablet_token` |
| `tests/test_worker_tokens.py`, `tests/test_migrations.py` | 1 | токены устройств, миграция |
| `tests/test_read_roles.py` | 2–5 | A3, `MASTER_READABLE` |
| `tests/test_worker_auth.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py` | 3 | вход и учётные данные; реестр 40; сценарии |
| `tests/test_time_entries_rules.py`, `tests/test_time_entries.py` | 4 | правила отметок |
| `tests/test_worker_api.py` | 5 | API приложения |
| `tests/test_web_serving.py` | 6 | раздача PWA |
| `tests/test_web_fixtures.py` | 3, 9–11 | фикстуры новых чтений |
| `tests/test_worker_flow.py`, `README.md` | 13 | §7.8 п. 3; раздел «Приложение рабочего» |
| `web/scripts/pwa-plugin.mjs`, `web/pwa/sw-template.js`, `web/pwa/sw-core.js` | 6 | PWA |
| `web/scripts/check-dist.mjs`, `web/vite.config.ts`, `web/index.html` | 6 | precache; плагин; ссылки манифеста |
| `web/package.json`, `web/package-lock.json`, `docs/sbom.md` | 7, 8 | `fake-indexeddb`; `qrcode-generator`, `jsqr` |
| `web/src/worker/db.ts`, `queue.ts`, `timers.ts`, `new-id.ts` | 7 | очередь и таймеры |
| `web/src/qr/*` | 8 | `qrMatrix`, `QrCode`, `decodeQr`, `QrScanner`, ссылки, `badgeHash` |
| `web/src/api/client.ts` | 9 | `apiRequest` |
| `web/src/worker/device-session.ts`, `worker-client.ts`, `use-flush.ts`, `sw-register.ts`, `queue-status.tsx`, `worker-shell.tsx`, `worker-app.tsx`, `worker-me.tsx`, `enter-page.tsx`, `tablet-setup.tsx`, `tablet-login.tsx` | 9 | оболочка `/w/` |
| `web/src/worker/timer-page.tsx`, `home-page.tsx`, `hours-page.tsx` | 10 | таймер и «Мои часы» |
| `web/src/credentials/*`, `web/src/worker/master/*` | 11 | бейджи, ПИН, планшеты; режим мастера |
| `web/src/auth/require-role.tsx`, `web/src/app/routes.tsx` | 9, 11, 12 | роль `master`; `/w/*`; маршрутный лист |
| `web/src/orders/route-sheet.tsx`, `web/src/styles/print.css`, `web/src/settings/*`, `web/src/lib/actor.ts` | 12 | кабина |
| `web/src/lib/format.ts` | 10 | `formatHours`, `formatDuration` |
| `web/src/i18n/ru.ts` | 3–12 | строки и коды ошибок |
| `logs/desops.log` | 6–12 | строки задач; кандидаты в ui-kit |

Счёт тестов pytest: 736 → 747 → 752 → 768 → 777 → 788 → 792 (Task 6) → 792 (7, 8) → 796 → 799 → 802 → 802 (12) → 806.
Счёт тестов vitest: 128 (Task 1–5) → 135 → 149 → 155 → 164 → 175 → 183 → 189 → 189 (13).

### Task 1: Токены устройств и учётные данные рабочего в модели (W1, W2)

**Files:**
- Modify: `src/bulat/domain.py`, `src/bulat/security.py`, `src/bulat/db/models.py`, `src/bulat/journal.py`, `src/bulat/services/users.py`, `src/bulat/api/deps.py`, `src/bulat/api/routers/auth.py`, `tests/factories.py`, `tests/test_migrations.py`
- Create: `migrations/versions/0005_worker_auth.py`, `tests/test_worker_tokens.py`

**Interfaces:**
- Consumes: `new_token`, `token_hash`, `ApiToken`, `Worker`, `acting`, `get_principal`, `human_action`, `reader`.
- Produces:
  - `TokenKind.WORKER = "worker"`, `TokenKind.TABLET = "tablet"`; `_TOKEN_PREFIX` — `bulat_w_`, `bulat_t_`.
  - `new_badge_secret() -> str` — `secrets.token_urlsafe(32)`.
  - Модель `WorkerCredential` (таблица `worker_credentials`), колонки и CHECK — W2. `badge_hash` и `pin_hash` с `info={"journal": "redact"}`.
  - `ApiToken`:
    - колонки `worker_id`, `section_id`, `label`;
    - ограничения `owner` (четыре ветки W1), `agent_name_format` (прежнее), `expires`, `label_length`. Ограничения `human_expires` больше нет.
  - Миграция `0005` (`down_revision = "0004"`):
    - создаёт таблицу;
    - добавляет колонки;
    - снимает `ck_api_tokens_owner` и `ck_api_tokens_human_expires` и ставит новые.

    Downgrade обратен: строки токенов устройств удаляются до возврата старых ограничений.
  - `Actor.kind: Literal["human", "agent", "system", "worker", "tablet"]`; `parse_actor` принимает пять видов.
  - В `services/users.py`:
    - `WORKER_TOKEN_TTL = timedelta(days=180)`, `TABLET_TOKEN_TTL = timedelta(days=365)`;
    - `resolve_token` — правила W1;
    - `token_actor(s, token) -> Actor` — публичная замена `_token_actor`, четыре вида, планшет — `tablet:<token.id>`.
  - В `deps.py`:
    - `Principal(kind, token, user, agent_name, worker: Worker | None = None)`; `actor()` — четыре вида, как `token_actor`;
    - `get_principal` строит принципала любого вида;
    - `human_action` и `reader` отвечают устройствам `RoleForbidden`.
  - `POST /auth/logout` принимает `HUMAN`, `WORKER` и `TABLET`.
  - Фабрики:
    - `make_worker_token(s, worker) -> str` — строка токена напрямую, срок 180 дней, `acting(Actor("worker", worker.personnel_no), action="worker.sign_in")`;
    - `make_tablet_token(s, section, label="Планшет участка") -> str`, срок 365 дней.

- [ ] **Step 1: Падающие тесты.**
  - `tests/test_worker_tokens.py`:
    - `test_new_token_prefixes` — `new_token(TokenKind.WORKER)` начинается с `bulat_w_`, `TABLET` — с `bulat_t_`; длина = префикс + 43.
    - `test_worker_token_resolves_until_archived` — токен разрешается в `ApiToken` вида `WORKER`; после `worker.archived_at = now` — `None`.
    - `test_worker_token_expiry` — `expires_at == created_at + timedelta(days=180)`; `resolve_token(..., now=expires_at)` → `None`.
    - `test_tablet_token_resolves` — вид `TABLET`, `section_id`, `label`; после `revoked_at = now` — `None`.
    - `test_parse_actor_device_kinds` — `parse_actor("worker:T-7") == Actor("worker", "T-7")`, `parse_actor("tablet:x").kind == "tablet"`; `parse_actor("robot:x")` бросает `ValueError`.
    - `test_logout_device_tokens_journal` — `POST /api/v1/auth/logout` токеном рабочего → 204, у записи журнала `auth.logout` автор `worker:<personnel_no>`. Токеном планшета → 204, автор `tablet:<id токена>`. Агентом → `(403, {"error": "humans_only"})`.
    - `test_device_tokens_403_on_cockpit` — токенами рабочего и планшета: `GET /orders`, `GET /workers`, `GET /auth/me`, `POST /orders` с `{}`, `POST /time-entries` с `{}` → у каждого `(403, {"error": "role_forbidden"})`.
    - `test_credentials_redacted_in_journal` — вставка `WorkerCredential` с `badge_hash="ab" * 32` и `pin_hash` под `acting` → в `after` записи журнала оба поля `"<redacted>"`, `pin_failures == 0`.
  - `tests/test_migrations.py`:
    - `test_worker_auth_downgrade_roundtrip` — база `bulat_mig5`:
      1. `upgrade head`, затем `downgrade 0004` → таблицы `worker_credentials` нет, у `api_tokens` нет колонки `worker_id`;
      2. снова `upgrade head` → таблица есть.
    - `test_device_token_constraints` — отклоняются:
      - `WORKER` без `worker_id`;
      - `WORKER` с `user_id`;
      - `WORKER` без `expires_at`;
      - `TABLET` без `label`;
      - `TABLET` без `section_id`;
      - `TABLET` с `label=""`;
      - `AGENT` с `section_id`.

      Принимаются правильные `WORKER` и `TABLET`.
    - `test_worker_credential_constraints` — отклоняются:
      - `badge_hash` без `badge_issued_at`;
      - `pin_hash` без `pin_set_at`;
      - `pin_failures=-1`;
      - второй работник с тем же `badge_hash`.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_worker_tokens.py tests/test_migrations.py -q` → FAIL.
- [ ] **Step 3: Реализация** — модули из Interfaces. Миграция пишется руками, не автогенерацией. Сверка — существующие `test_models_match_migrations` и `test_check_constraint_names_match_models`.
- [ ] **Step 4: Полный прогон** — `uv run --offline pytest -q` → Expected: 747 passed.
- [ ] **Step 5: Коммит (контроллер)** — все файлы из **Files**; сообщение `feat(core): токены рабочего и планшета, учётные данные рабочего, миграция 0005 (W1, W2)`.

### Task 2: Чтение по ролям — мастер не читает деньги (W6, A3)

**Files:**
- Modify: `src/bulat/api/deps.py`, `src/bulat/api/routers/actions.py`, `auth.py`, `decisions.py`, `money.py`, `orders.py`, `outbox.py`, `reports.py`, `settings.py`
- Create: `tests/test_read_roles.py`

**Interfaces:**
- Consumes: `OFFICE`, `ANY_HUMAN`, `FLOOR` (`bulat.autonomy.registry`).
- Produces:
  - `reader(agent_ok: bool, *, roles: frozenset[UserRole], devices: frozenset[TokenKind] = frozenset()) -> Callable[..., Principal]` — W6, три метки. `roles` обязателен.
  - Роли чтений: `/auth/me` и `/workers` — `ANY_HUMAN`, все прочие нынешние GET — `OFFICE`. Модульные `HUMAN_READ` и `AGENT_READ` становятся `Depends(reader(False, roles=OFFICE))` и `Depends(reader(True, roles=OFFICE))`; `/auth/me` и `/workers` объявляют роли на месте.
  - `tests/test_read_roles.py`:
    - `MASTER_READABLE = {"/auth/me", "/workers"}` — пути без префикса; задачи 3–5 его дополняют;
    - помощник `_get_routes(app)` — тот же обход `iter_route_contexts`, что в `test_route_completeness`.

- [ ] **Step 1: Падающие тесты** (`tests/test_read_roles.py`):
  - `test_every_get_declares_roles` — у каждого GET вне `GET_EXEMPT` ровно одна метка `__bulat_reader_roles__`, это `frozenset` и подмножество `set(UserRole)`.
  - `test_master_readable_exact` — `{путь GET, где UserRole.MASTER в roles} == MASTER_READABLE`.
  - `test_master_403_on_money_and_profit` — мастер участка: `/reports/morning`, `/money/profit`, `/operations`, `/accounts`, `/invoices`, `/orders`, `/orders/{id}/economics`, `/reports/orders`, `/sections`, `/shop`, `/workers/{id}/pay-rates`, `/sections/{id}/piece-rates` → у каждого `(403, {"error": "role_forbidden"})`.
  - `test_master_reads_floor_lists` — мастер: `/auth/me` и `/workers` → 200.
  - `test_staff_reads_money` — staff: `/reports/morning`, `/money/profit`, `/orders` → 200.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_read_roles.py -q` → FAIL.
- [ ] **Step 3: Реализация** — подпись `reader` и роли у каждого места вызова. Кабине поправки не нужны: её читают owner и staff.
- [ ] **Step 4: Полный прогон** — `uv run --offline pytest -q` → Expected: 752 passed (`test_route_completeness`, `test_mcp`, `test_agent_reads_only_agent_readable` зелёные без правки).
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(api): чтение по ролям — мастер не читает деньги и прибыль (W6, A3 плана 5)`.

### Task 3: Бейдж, ПИН, планшеты и вход рабочего (W2, W3)

**Files:**
- Create: `src/bulat/services/worker_auth.py`, `src/bulat/api/routers/worker.py`, `tests/test_worker_auth.py`
- Modify: `src/bulat/errors.py`, `src/bulat/autonomy/registry.py`, `src/bulat/api/app.py`, `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`, `src/bulat/api/routers/settings.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py`, `tests/test_read_roles.py`, `web/src/i18n/ru.ts`, `web/src/test/fixtures/workers.json`

**Interfaces:**
- Consumes: Task 1 (`TokenKind.WORKER`/`TABLET`, `WorkerCredential`, `new_badge_secret`, сроки, `token_actor`), Task 2 (`reader`), `StaffScope`, `scope_of`, `hash_password`, `verify_password`, `DUMMY_HASH`, `now` (deps).
- Produces:
  - Ошибки:
    - `BadgeRejected` (403 `badge_rejected`);
    - `PinRejected` (403 `pin_rejected`);
    - `PinLocked` (429 `pin_locked`, `detail={"until": iso}`);
    - `InvalidPin` (422 `invalid_pin`);
    - `InvalidLabel` (422 `invalid_label`).

    Ключи `errors.<code>` — в `ru.ts`.
  - Реестр:
    - новые действия `worker.badge.issue` («Бейдж рабочего», high), `worker.pin.set` («ПИН рабочего», high), `tablet.enroll` («Планшет участка», high), `tablet.revoke` («Отключение планшета», low). Все — `FLOOR`, `agent=False`, `never=None`;
    - `JOURNAL_ONLY` + `worker.sign_in`, `worker.pin_check`.
  - `tests/test_registry.py`:
    - `len(ACTIONS) == 40`, `len(JOURNAL_ONLY) == 12`;
    - высокий риск = `NEVER_SIX | {"invoice.issue", "invoice.cancel", "worker.badge.issue", "worker.pin.set", "tablet.enroll"}`;
    - `MUTATING_EXEMPT` + `/api/v1/worker/sign-in`, `/api/v1/worker/tablet/pin`;
    - `/actions` отдаёт 40 строк.
  - `services/worker_auth.py`:
    - `PIN_MAX_FAILURES = 5`, `PIN_LOCK = timedelta(minutes=15)`;
    - `issue_badge(s, actor, *, scope: StaffScope, worker_id: UUID, now: datetime) -> tuple[str, WorkerCredential]`;
    - `set_pin(s, actor, *, scope, worker_id, pin: str, now) -> WorkerCredential`;
    - `sign_in_badge(s, badge: str, *, now) -> tuple[str, ApiToken, Worker]` — журнал `worker.sign_in`, автор `worker:<personnel_no>`;
    - `@dataclass(frozen=True) class PinCheck: worker: Worker | None; locked_until: datetime | None`;
    - `check_pin(s, tablet: ApiToken, *, personnel_no: str, pin: str, now) -> PinCheck` — правила W2, изменения счётчика под `acting(token_actor(...), action="worker.pin_check")`;
    - `enroll_tablet(s, actor, *, scope, section_id, label, now) -> tuple[str, ApiToken]` — `label.strip()` длиной 1–64, иначе `InvalidLabel`;
    - `revoke_tablet(s, actor, *, scope, tablet_id, now) -> ApiToken` — не планшет → `NotFound`; повтор — без изменений;
    - `list_tablets(s, *, scope) -> list[ApiToken]` — мастер видит свой участок, порядок `created_at, id`;
    - `credential_flags(s, worker_ids) -> dict[UUID, tuple[bool, bool]]` — `has_badge`, `has_pin`.
  - Маршруты:
    - `POST /worker/sign-in` — `public_router`, без `authed`, тело `SignInInput{badge}` → 201 `{"token", "expires_at", "worker": {"id", "full_name", "personnel_no", "section_id"}}`;
    - `POST /worker/tablet/pin` — `router` с `authed`, тело `PinCheckInput{personnel_no, pin}`, только планшет (иначе `role_forbidden`) → 200 `{"worker": {...}}`. Задача 5 добавит `summary`. Отказ — `JSONResponse` 403 или 429 (W2);
    - `POST /workers/{worker_id}/badge` (`human_action("worker.badge.issue")`) → 201 `{"worker_id", "badge", "issued_at"}`;
    - `PUT /workers/{worker_id}/pin` (`worker.pin.set`), тело `PinInput{pin}` → 200 `{"worker_id", "pin_set_at"}`;
    - `POST /tablets` (`tablet.enroll`), тело `TabletInput{section_id, label}` → 201 `{"token", "tablet": tablet_payload}`;
    - `POST /tablets/{tablet_id}/revoke` (`tablet.revoke`) → 200 `tablet_payload`;
    - `GET /tablets` (`reader(False, roles=FLOOR)`) → `[tablet_payload]`;
    - `tablet_payload(token) -> {"id", "label", "section_id", "created_at", "expires_at", "revoked_at"}`.
  - `GET /workers` — строка `entity(worker)` плюс `has_badge`, `has_pin`. Фикстура кабины `workers.json` получает оба ключа (`test_web_fixture_shape[workers.json]`).
  - `MASTER_READABLE` + `/tablets`.
  - `tests/test_journal_completeness.py` — сценарии `worker.badge.issue`, `worker.pin.set`, `tablet.enroll`, `tablet.revoke`. Клиент мастера получает участок сценария; планшет для отзыва заводится через `enroll_tablet`.

- [ ] **Step 1: Падающие тесты** (`tests/test_worker_auth.py`; время — через `client.app.dependency_overrides[now]`):
  - `test_badge_issue_once_and_sign_in`:
    - владелец выпускает бейдж → 201, `len(body["badge"]) == 43`;
    - `credential.badge_hash == sha256(badge)`;
    - `POST /worker/sign-in {badge}` → 201, токен начинается с `bulat_w_`, `expires_at` = `now + 180 дней`;
    - строки `badge` нет ни в одном `before`/`after` журнала и в `caplog.text` за весь тест.
  - `test_badge_reissue_revokes_worker_tokens` — вход старым бейджем → токен A; перевыпуск → у A стоит `revoked_at`, вход старым бейджем → `(403, {"error": "badge_rejected"})`, новым → 201.
  - `test_sign_in_unknown_or_archived_badge_403` — случайная строка 43 знака → `badge_rejected`; верный бейдж архивного работника → `badge_rejected`.
  - `test_pin_format_422` — `"123"`, `"1234567"`, `"12a4"`, `""` → `(422, {"error": "invalid_pin"})`.
  - `test_pin_check_ok_and_rejected` — ПИН `"4826"`. Планшет с верным ПИН → 200, `body["worker"]["id"]`. Неверный ПИН, неизвестный табельный номер и работник без ПИН → `(403, {"error": "pin_rejected"})`, тела трёх ответов равны. `monkeypatch` подменяет `verify_password` в модуле сервиса счётчиком: каждый из трёх отказов — ровно одна сверка; у неизвестного табельного и работника без ПИН — с `DUMMY_HASH`, у неверного ПИН — с хэшем работника.
  - `test_pin_lockout_after_five_failures`:
    - при `now = T` четыре неверных → 403;
    - пятый неверный → `(429, {"error": "pin_locked", "detail": {"until": (T + 15 мин) ISO}})`;
    - верный при `T` → 429;
    - верный при `T + 15 мин + 1 с` → 200, `pin_failures == 0`.
  - `test_pin_check_only_for_tablets` — токен рабочего и человек → `(403, {"error": "role_forbidden"})`.
  - `test_master_badge_pin_only_own_section` — мастер участка A, работник участка B → `section_forbidden` на бейдж и ПИН; свой работник → 201 и 200.
  - `test_tablet_enroll_and_revoke`:
    - мастер регистрирует планшет своего участка → 201, токен с `bulat_t_`;
    - чужой участок → `section_forbidden`, метка `"  "` → `invalid_label`;
    - `GET /tablets` мастера — только свой участок;
    - отзыв → `revoked_at` стоит, `POST /worker/tablet/pin` этим токеном → 401.
  - `test_workers_list_has_credential_flags` — `has_badge` и `has_pin` до выпуска `false`, после — `true`.
  - `test_staff_cannot_issue_credentials` — staff на бейдж, ПИН и `POST /tablets` → `role_forbidden`.
  - `test_pin_hash_redacted_and_pin_not_in_journal` — у записи `worker.pin.set` `pin_hash == "<redacted>"`; `"4826"` нет в JSON журнала.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_worker_auth.py tests/test_registry.py tests/test_journal_completeness.py -q` → Expected: FAIL.
- [ ] **Step 3: Реализация** — модули из Interfaces. `app.include_router(worker.public_router, prefix="/api/v1")` без `authed`, `worker.router` — с `authed`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `uv run --offline pytest -q` → Expected: 768 passed; `npm --prefix web test` → Expected: 128 passed (`errors-gate` видит новые коды).
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(api): бейдж и ПИН рабочего, регистрация планшета, вход по бейджу (W2, W3)`.

### Task 4: Правила отметок — будущее, пересечение, своя отметка мастера (W4)

**Files:**
- Modify: `src/bulat/services/time_entries.py`, `src/bulat/errors.py`, `src/bulat/api/routers/time_entries.py`, `src/bulat/demo/seed.py`, `tests/test_time_entries.py`, `tests/test_read_roles.py`, `web/src/i18n/ru.ts`
- Create: `tests/test_time_entries_rules.py`

**Interfaces:**
- Consumes: `submit_time_entry`, `approve_day`, `StaffScope`, `get_shop`, `work_date` (`timeclock`), `User`.
- Produces:
  - `EntryInFuture` (422 `entry_in_future`, `detail={"now": iso}`), `TimeEntryOverlap` (409 `time_entry_overlap`, `detail={"entry_id": str}`); ключи в `ru.ts`.
  - `FUTURE_SLACK = timedelta(minutes=5)`.
  - `submit_time_entry(s, actor, data, *, scope=None, now: datetime | None = None) -> tuple[TimeEntry, bool]`. Порядок:
    1. участок мастера (правило плана 3, держит `tests/test_time_entries.py::test_master_other_section_forbidden`);
    2. нормализация;
    3. повтор UUID;
    4. будущее;
    5. блокировка и пересечение;
    6. своя отметка мастера;
    7. вставка.
  - `is_master_worker(s, worker_id: UUID) -> bool` — есть активный пользователь `role == master` с этим `worker_id`.
  - `list_day_entries(s, *, scope, section_id: UUID, work_date: date) -> list[TimeEntry]` — мастер только свой участок (`SectionForbidden`); порядок `created_at, id`.
  - `GET /time-entries?section_id=&work_date=` (`reader(False, roles=FLOOR)`) → `[entity(entry)]`. `MASTER_READABLE` + `/time-entries`.
  - Старый тест, если он закрепляет автоутверждение своей отметки мастера, меняется: решение владельца 2026-11-04 закрывает вопрос плана 3.
  - Посев демо заводит мастеров до отметок, поэтому отметки работников, к которым привязан мастер, на участках с `auto_approve` станут `pending`. Посев утверждает их правами владельца: `approve_day(..., scope=scope_of(owner))` за каждый такой участок и день. Инвариант `tests/test_demo_seed.py` не меняется: `pending` только у Покраски в два последних рабочих дня, у утверждённых `approved_by is None`, автор журнала утверждений — `system:demo-seed`.
  - Часы интервала по-прежнему считает `paid_hours` с обедом цеха: держит `tests/test_time_entries.py::test_interval_entry` (09:00–17:00 → 7 ч).

- [ ] **Step 1: Падающие тесты** (`tests/test_time_entries_rules.py`; цех `Europe/Moscow`; `now` = 2026-11-04T18:00Z, если не сказано иначе: все интервалы тестов раньше него):
  - `test_overlap_same_worker_409` — 08:00–12:00Z, затем 11:00–13:00Z → `(409, {"error": "time_entry_overlap", "detail": {"entry_id": <id первой>}})`; в базе одна отметка.
  - `test_touching_intervals_ok` — 08:00–12:00Z и 12:00–13:00Z → обе 201.
  - `test_overlap_ignores_rejected_and_other_workers` — первая отклонена → пересекающая принята; у другого работника пересекающая принята.
  - `test_replay_same_id_not_overlap` — тот же UUID и тело дважды → 201, затем 200, а не 409.
  - `test_entry_in_future_422` — при `now` = 2026-11-04T10:00Z:
    - `ended_at` 10:06Z → `(422, {"error": "entry_in_future", "detail": {"now": "2026-11-04T10:00:00+00:00"}})`;
    - `ended_at` 10:04Z → 201;
    - отметка количества с `work_date` 2026-11-05 → 422.
  - `test_master_own_entry_pending_on_auto_approve` — участок с `auto_approve`, мастер привязан к работнику W:
    - своя отметка мастера → `pending`;
    - его отметка за V → `approved`;
    - отметка владельца за W → `pending`;
    - `submit_time_entry(..., scope=None)` за W → `pending`.
  - `test_owner_approves_master_own` — `approve_day` владельца → отметка W `approved`.
  - `test_master_scope_on_time_entries_routes` — `GET /time-entries`: мастер видит свой участок (200 и строки дня), чужой → `section_forbidden`, staff → `role_forbidden`. `POST /time-entries` мастера: на чужой участок → `(403, {"error": "section_forbidden"})`, отметки нет; на свой → 201.
  - `test_overlap_concurrent_two_sessions` — отдельная база `bulat_overlap` (как миграционные тесты), две сессии:
    1. A вставляет 08:00–12:00Z и держит транзакцию;
    2. поток B подаёт 10:00–11:00Z и ждёт блокировки;
    3. A фиксирует;
    4. B получает `TimeEntryOverlap`.

    Отметок в базе одна. Таймаут потока — 10 с.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_time_entries_rules.py -q` → Expected: FAIL.
- [ ] **Step 3: Реализация** — правила W4. Ключ блокировки: `int.from_bytes(worker_id.bytes[:8], "big", signed=True)`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `uv run --offline pytest -q` → Expected: 777 passed; `npm --prefix web test` → Expected: 128 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(core): отметки — будущее и пересечения отклоняются, своя отметка мастера всегда на утверждение (W4)`.

### Task 5: API приложения рабочего (W4, W5)

**Files:**
- Create: `src/bulat/services/worker_app.py`, `tests/test_worker_api.py`
- Modify: `src/bulat/api/routers/worker.py`, `src/bulat/api/schemas.py`, `src/bulat/api/deps.py`, `tests/test_read_roles.py`, `web/src/i18n/ru.ts` (`errors.missing_worker`)

**Interfaces:**
- Consumes: Task 3 (`check_pin`, `PinCheck`, маршрут ПИН), Task 4 (`submit_time_entry(..., now)`), `effective`, `money`, `fixed`, `work_date`.
- Produces:
  - `device_action(name: str, kinds: frozenset[TokenKind]) -> Callable[..., Principal]` — W6; `DEVICES = frozenset({TokenKind.WORKER, TokenKind.TABLET})` в `deps.py`.
  - `WorkerTimeEntryInput(APIModel)` — W4.
  - `POST /worker/time-entries` (`device_action("time_entry.submit", DEVICES)`) — правила W4, журнал от `principal.actor()`. Маршрут собирает `TimeEntryInput` сервиса: `worker_id` — по W4 (у рабочего пустой = свой), `source` — по виду токена.
  - `worker_app.py`:
    - `shop_today(s, now) -> date`;
    - `worker_me(s, principal, *, now) -> dict`;
    - `worker_orders(s, *, order_id: UUID | None = None) -> list[dict]` — без `order_id`: активные заказы по номеру; с ним: один заказ в любом статусе или `NotFound`;
    - `worker_summary(s, worker_id, on: date, *, include_pay: bool) -> dict`;
    - `tablet_roster(s, section_id) -> list[dict]`.

    Формы и правила — W5.
  - Маршруты и роли:
    - `GET /worker/me` — `reader(False, roles=ANY_HUMAN, devices=DEVICES)`;
    - `GET /worker/orders` и `GET /worker/orders/{order_id}` — те же роли;
    - `GET /worker/summary` — `reader(False, roles=frozenset(), devices=DEVICES)`;
    - `GET /worker/tablet/roster` — `reader(False, roles=frozenset(), devices=frozenset({TokenKind.TABLET}))`.
  - Ответ `POST /worker/tablet/pin` — `{"worker", "summary"}`: `summary` = `worker_summary(..., shop_today, include_pay=True)`.
  - `MASTER_READABLE` + `/worker/me`, `/worker/orders`, `/worker/orders/{order_id}`.

- [ ] **Step 1: Падающие тесты** (`tests/test_worker_api.py`; `now` — `dependency_overrides[now]` = 2026-11-04T18:00Z, если не сказано иначе; отметки — 2026-11-04):
  - `test_phone_submit_own_and_replay` — токен рабочего:
    - интервал без `worker_id` → 201, `worker_id` отметки — свой, `source == "phone"`, у журнала `time_entry.submit` автор `worker:<personnel_no>`;
    - повтор того же тела → 200;
    - другой интервал со своим `worker_id` → 201;
    - `worker_id` другого работника → `(403, {"error": "role_forbidden"})`.
  - `test_tablet_submit_rules` — планшет участка «Сборка»:
    - без `worker_id` → `(422, {"error": "missing_worker"})`;
    - `section_id` «Резки» → `section_forbidden`;
    - верная отметка → 201, `source == "tablet"`, автор журнала `tablet:<id токена>`.
  - `test_device_submit_keeps_core_rules` — через `/worker/time-entries`: пересечение → 409 `time_entry_overlap`; будущее → 422 `entry_in_future`; интервал телефона 11:00–15:00 по Москве через обед цеха 12:00–13:00 → `hours == "3.00"`.
  - `test_worker_orders_active_only_and_status` — черновой и закрытый заказы нет в `/worker/orders`; `/worker/orders/{закрытый}` → `status == "closed"`; участки по `position`, `completed` — булево.
  - `test_worker_routes_no_shop_money` — рекурсивный обход ключей ответов `/worker/me`, `/worker/orders`, `/worker/orders/{id}`, `/worker/tablet/roster`: пересечение с `{"price_net", "vat_rate", "planned_rate", "norm_hours", "rate", "amount", "margin", "profit", "estimate", "fact", "forecast", "pin_hash"}` пусто.
  - `test_summary_hours_and_piece_pay`:
    - сдельщик на «Сборке», расценка 1200 за т;
    - утверждено 1,5 т и интервал 4 ч, ждёт 0,5 т и 2 ч, отклонено 3 т;
    - день: `{"hours": "4.00", "hours_pending": "2.00", "piece_pay": "1800.00", "piece_pay_pending": "600.00"}`;
    - месяц включает утверждённую отметку 2 ноября;
    - в `entries` есть отклонённая со `status == "rejected"`.
  - `test_summary_tablet_no_pay` — планшет с `worker_id` → `piece_pay is None` и `piece_pay_pending is None` в дне и месяце; токен рабочего с чужим `worker_id` → `role_forbidden`.
  - `test_summary_humans_forbidden` — владелец → `(403, {"error": "role_forbidden"})`.
  - `test_roster_shape_and_order` — сначала участок планшета, архивного нет; `badge_hash` равен хэшу учётки или `None`; `has_pin` — булево.
  - `test_worker_me_kinds` — при `now` = 2026-11-03T21:30Z `today == "2026-11-04"`:
    - рабочий — `kind == "worker"` и `worker.scheme`;
    - планшет — `tablet.label`;
    - мастер — `kind == "human"`, `worker is None`;
    - в `sections` нет `planned_rate`.
  - `test_pin_response_has_summary_with_pay` — вход по ПИН сдельщика с утверждённой отметкой → `summary.day.piece_pay` — строка денег.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_worker_api.py -q` → Expected: FAIL.
- [ ] **Step 3: Реализация** — модули из Interfaces.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `uv run --offline pytest -q` → Expected: 788 passed; `npm --prefix web test` → Expected: 128 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(api): API приложения рабочего — отметки устройств, заказы без денег, итоги рабочего, состав планшета (W4, W5)`.

### Task 6: PWA — service worker, манифест, иконки, раздача (W7)

**Files:**
- Create: `web/scripts/pwa-plugin.mjs`, `web/pwa/sw-template.js`, `web/pwa/sw-core.js`, `web/scripts/pwa-plugin.test.ts`
- Modify: `web/vite.config.ts`, `web/index.html`, `web/scripts/check-dist.mjs`, `web/scripts/check-dist.test.ts`, `web/src/i18n/ru.ts`, `src/bulat/api/web.py`, `tests/test_web_serving.py`, `logs/desops.log`

**Interfaces:**
- Consumes: `ru` (`web/src/i18n/ru.ts`, ключи `pwa.name`, `pwa.short_name`), `web/src/styles/tokens.css`, `mount_web`, `SECURITY_HEADERS`.
- Produces:
  - `pwa-plugin.mjs`:
    - `readTokens(css: string) -> Record<string, string>` — имя `--color-*` → значение;
    - `buildManifest(tokens, {name, shortName}) -> object`;
    - `precacheList(fileNames: string[]) -> string[]`;
    - `swVersion(precache) -> string`;
    - `renderSw(template, core, precache) -> string`;
    - `encodePng(width, height, rgb: Uint8Array) -> Buffer`;
    - `iconRgb(size, colors) -> Uint8Array`;
    - `iconSvg(colors) -> string`;
    - `bulatPwa({name, shortName, tokensCss}) -> Plugin`.
  - `sw-core.js` — чистые функции; шаблон только вешает их на события `self`, плагин вставляет файл в шаблон, срезая `export`:
    - `routeFor(url: URL, method: string, mode: string, origin: string): "shell" | "asset" | "pass"`;
    - `installVersion(caches: CacheStorage, version: string, urls: string[]): Promise<void>` — `open("bulat-w-" + version)`, затем один `addAll(urls)`; без `put`;
    - `activateVersion(caches: CacheStorage, version: string, claim: () => Promise<void>): Promise<void>` — удаляет кэши `bulat-w-*`, кроме своего, чужие префиксы не трогает, затем `claim()`;
    - `onSwMessage(data: unknown, skipWaiting: () => Promise<void>): void` — `skipWaiting` только на `{type: "skip-waiting"}`.
  - `check-dist.mjs`: `checkDist(files, {assets: string[], sw: string | null, manifest: boolean})` — прежние находки плюс `missing_file:sw.js`, `missing_file:manifest.webmanifest`, `precache_missing:<путь>`.
  - `web.py`:
    - `ROOT_FILES = {"sw.js": "text/javascript; charset=utf-8", "manifest.webmanifest": "application/manifest+json", "icon.svg": "image/svg+xml", "icon-192.png": "image/png", "icon-512.png": "image/png"}` — с `no-cache`; нет файла в сборке → `index.html`, как прочие пути;
    - `SECURITY_HEADERS["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"`.

- [ ] **Step 1: Падающие тесты.**
  - vitest (`pwa-plugin.test.ts`, `// @vitest-environment node`):
    - `manifest scope and colors from tokens` — по реальному `src/styles/tokens.css`: `start_url === "/w/"`, `scope === "/w/"`, `display === "standalone"`, `lang === "ru"`; `background_color` и `theme_color` равны `--color-background` и `--color-primary`.
    - `precache lists every asset` — бандл `{assets/b.css, assets/a.js, index.html}` → `["/assets/a.js", "/assets/b.css"]`. `renderSw` содержит этот JSON. Версия — 12 hex-знаков, меняется при смене списка.
    - `png icons decode` — для 192 и 512:
      - сигнатура PNG, IHDR даёт ширину и высоту;
      - inflate IDAT даёт `height × (1 + width × 3)` байт;
      - пиксель в центре полки равен `--color-on-primary`, угол — `--color-primary`.
    - `sw routes shell assets and passes api` — `routeFor`:
      - навигация `/w/` и `/w/o/<id>` → `shell`;
      - `GET /assets/x.js` → `asset`;
      - `/api/v1/worker/me`, навигация `/orders`, чужой источник и `POST /assets/x.js` → `pass`.
    - `sw install is all or nothing` — фальшивый `CacheStorage`:
      - `addAll` отклонён → `installVersion` отклонён, `put` не вызывался;
      - `activateVersion(caches, "v2", claim)` при кэшах `bulat-w-v1`, `bulat-w-v2`, `other` удаляет только `bulat-w-v1`, затем вызывает `claim`;
      - `onSwMessage` зовёт `skipWaiting` только на `{type: "skip-waiting"}`;
      - в выводе `renderSw` ровно одно вхождение `self.skipWaiting` — в обработчике `message` — и ни одного `.put(`.
  - vitest (`check-dist.test.ts`):
    - `check-dist flags missing precache` — ассет вне precache → `precache_missing:assets/x.js`;
    - `check-dist requires sw and manifest` — без них → обе находки `missing_file:`.
  - pytest (`tests/test_web_serving.py`):
    - `test_root_pwa_files_served` — каждый файл `ROOT_FILES` из сборки → 200, `no-cache`, тип из таблицы.
    - `test_root_unknown_file_gets_index` — `GET /robots.txt` → `index.html`.
    - `test_w_route_gets_index` — `GET /w/o/<uuid>` → `index.html`, `no-cache`.
    - `test_permissions_policy_header` — на `/api/v1/...`, `index.html` и ответе 500 заголовок равен строке из Interfaces. Существующие тесты заголовков проверяют его тоже.
- [ ] **Step 2: Прогон падающих** — каждая команда отдельно: `npm --prefix web test`, `uv run --offline pytest tests/test_web_serving.py -q` → Expected: FAIL.
- [ ] **Step 3: Реализация** — модули из Interfaces и W7; плагин подключается в `vite.config.ts` последним. Строка `logs/desops.log`: `<дата прогона> plan6-task6: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `npm --prefix web test` → Expected: 135 passed; typecheck и build — exit 0 (в `dist` есть `sw.js`, `manifest.webmanifest`, три иконки; `check-dist` чист); `uv run --offline pytest -q` → Expected: 792 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files** поимённо; сообщение `feat(web): PWA приложения рабочего — service worker, манифест, иконки, раздача ядром (W7)`.

### Task 7: Очередь отметок и таймеры в IndexedDB (W8)

**Files:**
- Create: `web/src/worker/db.ts`, `web/src/worker/queue.ts`, `web/src/worker/timers.ts`, `web/src/worker/new-id.ts`, `web/src/worker/queue.test.ts`, `web/src/worker/timers.test.ts`, `web/src/worker/new-id.test.ts`
- Modify: `web/package.json`, `web/package-lock.json` (dev `fake-indexeddb@6.2.7`), `docs/sbom.md`, `logs/desops.log`

**Interfaces:**
- Consumes: нет.
- Produces:
  - `db.ts`: `DB_NAME = "bulat-worker"`, `DB_VERSION = 1`, `openWorkerDb(): Promise<IDBDatabase>` — хранилища W8.
  - `queue.ts`:
    - `type Channel = "worker" | "tablet" | "master"`;
    - `interface QueueItem {id; channel; owner; path: "/worker/time-entries" | "/time-entries"; body: Record<string, unknown>; createdAt: number; attempts: number; nextAt: number}`;
    - `interface RejectedItem extends QueueItem {status: number; code: string; rejectedAt: number}`;
    - `type Sender = (item: QueueItem) => Promise<{status: number; code: string | null}>` — статус 0 — сеть;
    - `enqueue(item: Pick<QueueItem, "id" | "channel" | "owner" | "path" | "body">, now: number): Promise<void>` — после записи шлёт событие окна `QUEUE_EVENT = "bulat-queue"`;
    - `flush({owner, channel, send, now}): Promise<{sent: number; rejected: number; stopped: "done" | "unauthorized" | "backoff" | "busy"}>`;
    - `pending(owner?: string): Promise<QueueItem[]>`, `rejectedItems(owner?: string): Promise<RejectedItem[]>`, `dismissRejected(id): Promise<void>`;
    - `BACKOFF_MS`.
  - `timers.ts`:
    - `interface TimerSegment {start: number; end: number | null}`;
    - `interface Timer {key; channel: "worker" | "tablet"; owner; workerId; orderId; sectionId; segments: TimerSegment[]}` — канал задаёт канал отметок таймера, путь всегда `/worker/time-entries`;
    - `FORGOTTEN_MS = 12 * 3_600_000`;
    - `timerKey(owner, workerId, orderId, sectionId)`;
    - `startTimer({owner, workerId, orderId, sectionId, channel}, now): Promise<Timer>` — бросает `Error("timer_running_elsewhere")`;
    - `pauseTimer(key, now, end?: number)`, `resumeTimer(key, now)`;
    - `finishTimer(key, now, opts: {end?: number; quantity?: string; workDate?: string})` — `invalid_end`, `invalid_quantity` (`/^\d+(\.\d{1,3})?$/` и больше нуля);
    - `runningTimer(owner, workerId): Promise<Timer | null>`, `timersOf(owner, workerId?): Promise<Timer[]>`;
    - `isForgotten(timer, now): boolean`, `elapsedMs(timer, now): number`.

    Отметка из таймера — тело `/worker/time-entries`: `{id: newId(), order_id, section_id, worker_id, started_at, ended_at}` (ISO UTC) или `{id, order_id, section_id, worker_id, work_date, quantity}`. Ставится в одной транзакции с изменением таймера.
  - `newId(): string` — W8.

- [ ] **Step 1: Падающие тесты** (`import "fake-indexeddb/auto"`; перед каждым тестом — новый `IDBFactory`):
  - `queue.test.ts`:
    - `fifo and delete on 201 and 200` — три записи уходят по `createdAt`, очередь пуста.
    - `401 stops and keeps items` — `stopped === "unauthorized"`, записей 3, `attempts === 0`.
    - `409 and 422 go to rejected and do not block` — вторая 409 → в `rejected` с `code`, третья ушла.
    - `network error backs off 30 60 120 300` — четыре подряд сетевые ошибки → `nextAt − now` равно 30000, 60000, 120000, 300000, пятая — снова 300000. До `nextAt` `flush` ничего не шлёт.
    - `flush sends only own owner items` — записи `worker:A` и `worker:B`; `flush({owner: "worker:B"})` шлёт только B.
    - `enqueue same id is noop` — второй `enqueue` с тем же `id` не меняет `body`.
    - `concurrent flush returns busy` — второй вызов во время первого → `busy`, отправитель вызван по разу на запись.
    - `queue survives reopen` — после закрытия и нового `openWorkerDb()` записи на месте.
  - `timers.test.ts`:
    - `pause enqueues closed segment atomically` — после паузы в таймере закрыт отрезок, в очереди одна отметка с теми же `started_at` и `ended_at`.
    - `second running timer for same worker refused` — второй `startTimer` того же работника на другом заказе → `timer_running_elsewhere`; другой работник — можно.
    - `finish piece enqueues interval and quantity` — `finishTimer(key, t, {quantity: "1.5", workDate: "2026-11-04"})` → две отметки, таймера нет; `"1,5"` → `invalid_quantity`.
    - `forgotten timer requires end time` — отрезок старше 12 ч → `isForgotten`; `end` меньше начала → `invalid_end`; верный `end` → отметка с ним.
    - `elapsed sums segments` — 1 ч + 30 мин + идущие 10 мин → 6 000 000.
  - `new-id.test.ts`: `newId without randomUUID is v4` — без `crypto.randomUUID` 1000 значений уникальны и соответствуют `/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` → Expected: FAIL.
- [ ] **Step 3: Реализация** — порядок:
  1. `npm --prefix web install --save-dev --save-exact fake-indexeddb@6.2.7 --package-lock-only --ignore-scripts`;
  2. `npm --prefix web install --ignore-scripts`;
  3. модули из Interfaces;
  4. `uv run bulat sbom --write`;
  5. строка `logs/desops.log`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `npm --prefix web test` → Expected: 149 passed; typecheck и build — exit 0; `uv run --offline pytest -q` → Expected: 792 passed (`test_sbom_is_current`, `test_npm_licenses_allowed`, `test_lock_has_linux_bindings` зелёные).
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(web): очередь отметок и таймеры рабочего в IndexedDB (W8)`.

### Task 8: QR — рисование, чтение, ссылки (W9)

**Files:**
- Create: `web/src/qr/qr-matrix.ts`, `web/src/qr/qr-code.tsx`, `web/src/qr/qr-decode.ts`, `web/src/qr/qr-scanner.tsx`, `web/src/qr/links.ts`, `web/src/qr/badge-hash.ts`, `web/src/qr/qr.test.tsx`, `web/src/qr/links.test.ts`
- Modify: `web/package.json`, `web/package-lock.json` (`qrcode-generator@2.0.4`, `jsqr@1.4.0`), `docs/sbom.md`, `web/src/i18n/ru.ts`, `logs/desops.log`

**Interfaces:**
- Consumes: нет.
- Produces:
  - `qrMatrix(text: string): boolean[][]`;
  - `QrCode({text, label, className?})` — W9;
  - `decodeQr(image: ImageData): string | null`;
  - `QrScanner({onResult: (text: string) => void, onError: (code: "camera_unavailable" | "camera_denied") => void})` — останавливает дорожки при размонтировании, `onResult` — один раз;
  - `badgeLink(origin, secret)`, `orderLink(origin, orderId)`;
  - `type WorkerLink = {kind: "badge"; secret: string} | {kind: "order"; orderId: string}`, `parseWorkerLink(text, origin): WorkerLink | null`;
  - `badgeHash(secret): Promise<string>` — hex sha256; без `crypto.subtle` → `Error("insecure_context")`.

  `QrCode` — кандидат в ui-kit (строка в `logs/desops.log`).

- [ ] **Step 1: Падающие тесты.**
  - `qr.test.tsx`:
    - `qr round trip through jsqr` — матрица `orderLink("http://127.0.0.1:8000", <uuid>)` → `ImageData` (модуль 4 px, тихая зона 4 модуля, тёмный 0, светлый 255) → `decodeQr` даёт тот же текст.
    - `qr svg has role img label and quiet zone` — `role="img"`, `aria-label` из пропа, `data-qr-text` равен тексту, ширина `viewBox` = число модулей + 8.
    - `scanner reports camera_unavailable without mediaDevices` — `navigator.mediaDevices` нет → `onError("camera_unavailable")`.
  - `links.test.ts`:
    - `parseWorkerLink badge and order` — верные ссылки → оба вида; uuid с ошибкой и секрет в 42 знака → `null`.
    - `parseWorkerLink accepts own origin only` — чужой источник, `javascript:` и `/w/enter?b=` (запрос вместо фрагмента) → `null`.
    - `badgeHash matches python sha256` — `badgeHash("abc") === "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` → Expected: FAIL.
- [ ] **Step 3: Реализация** — порядок:
  1. `npm --prefix web install --save-exact qrcode-generator@2.0.4 jsqr@1.4.0 --package-lock-only --ignore-scripts`;
  2. установка;
  3. модули;
  4. SBOM;
  5. строки `logs/desops.log`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `npm --prefix web test` → Expected: 155 passed; typecheck и build — exit 0; `uv run --offline pytest -q` → Expected: 792 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(web): QR — рисование, чтение камерой, ссылки бейджа и заказа (W9)`.

### Task 9: Оболочка `/w/` — устройства, клиент, шапка очереди, вход (W3, W7, W10)

**Files:**
- Create: `web/src/worker/device-session.ts`, `worker-client.ts`, `use-flush.ts`, `sw-register.ts`, `queue-status.tsx`, `worker-shell.tsx`, `worker-app.tsx`, `worker-me.tsx`, `enter-page.tsx`, `tablet-setup.tsx`, `tablet-login.tsx`; тесты `device-session.test.ts`, `shell.test.tsx`, `enter.test.tsx`, `tablet.test.tsx` (все — в `web/src/worker/`)
- Create: `web/src/test/fixtures/worker-me.json`, `worker-sign-in.json`, `tablet-roster.json`, `tablet-pin.json`
- Modify: `web/src/api/client.ts`, `web/src/app/routes.tsx`, `web/src/auth/require-role.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes: Task 5 (маршруты `/worker/*`), Task 6 (`/sw.js`), Task 7 (`flush`, `pending`, `rejectedItems`, `QUEUE_EVENT`, хранилище `roster`), Task 8 (`QrScanner`, `parseWorkerLink`, `badgeHash`), `RequireRole`, `LoginPage`, `useAuth`.
- Produces:
  - `type RequestAuth = {token: string | null; onUnauthorized: () => void}`, `apiRequest<T>(path, init, auth): Promise<T>`. `apiFetch` и `errorText` ведут себя как раньше, их тесты не меняются.
  - `device-session.ts`: `type DeviceKind = "worker" | "tablet"`, `WORKER_KEY = "bulat.worker"`, `TABLET_KEY = "bulat.tablet"`, `getDeviceToken(kind)`, `setDeviceToken(kind, token)`, `clearDeviceToken(kind)` — только `localStorage`.
  - `worker-client.ts`:
    - `workerFetch<T>(kind, path, init?)`;
    - `setDeviceUnauthorizedHandler(fn: (kind: DeviceKind) => void)`;
    - `makeSender(channel: Channel): Sender` — `worker`/`tablet` → `workerFetch` POST `item.path`; `master` → `apiFetch`. `ApiError` → `{status, code}`, `network_error` → `{status: 0, code: null}`.
  - `useFlush(owner: string | null, channel: Channel): {pending: number; rejected: number; online: boolean; sending: boolean}` — поводы W8.
  - `registerWorkerSw(onUpdate: (apply: () => void) => void): void` — W7.
  - `QueueStatusBadge({status})` — три состояния: всё отправлено, ждёт N, отклонено N. Каждое — цвет статуса, иконка lucide, подпись через `tp`. Кандидат в ui-kit.
  - `WorkerShell({title, nav, status, onUpdate, children})` — шапка с названием, статусом очереди и кнопкой «Обновить», когда ждёт новая версия; нижняя навигация вкладок, цели `min-h-touch`.
  - `WorkerMeProvider` / `useWorkerMe(): {me, error, reload}` — один запрос `/worker/me`; `today` кладётся в хранилище `meta`, чтобы отметка количества без связи знала дату цеха.
  - `WorkerApp` (default export; `React.lazy` в `routes.tsx` на `/w/*`, вне `RequireRole` и `AppShell`). Маршруты:
    - `/w/` — по токену: телефон → домашний экран (Task 10), планшет → вход киоска, иначе экран «как войти» со ссылками на `/login?next=/w/tablet/setup` и `/login?next=/w/master`;
    - `/w/enter`;
    - `/w/o/:orderId` и `/w/hours` — заглушки `Block` до Task 10;
    - `/w/tablet/setup` — под `RequireRole(["owner", "master"])`;
    - `/w/master/*` — заглушка до Task 11.
  - `type Role = "owner" | "staff" | "master"`; `RequireRole({roles: Role[], children})`. Заглушка мастера — только когда `master` нет в `roles`; прежние места вызова (`["owner", "staff"]`, `["owner"]`) и их тесты не меняются.
  - `TabletLogin`:
    - кнопка «Сканировать бейдж» — только при `isSecureContext`; форма ПИН — всегда (`inputMode="numeric"`, `autoComplete="off"`);
    - бейдж сверяется по `roster` в IndexedDB, состав обновляется с `/worker/tablet/roster` при связи;
    - сессия рабочего — в памяти;
    - выход через 60 с без `pointerdown`/`keydown`.
  - `tests/test_web_fixtures.py` — `FIXTURE_ROUTES` для четырёх новых фикстур (токены устройств из фабрик Task 1).

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape[worker-me.json]`, `[worker-sign-in.json]`, `[tablet-roster.json]`, `[tablet-pin.json]`.
  - vitest:
    - `device-session.test.ts`:
      - `device tokens live in localStorage only` — `sessionStorage` заранее держит `bulat.session = "h"`; после `setDeviceToken("worker", "w")` ключи `localStorage` — ровно `["bulat.worker"]`, в `sessionStorage` по-прежнему только `bulat.session`;
      - `worker 401 clears worker token only` — `workerFetch("worker", ...)` с 401 стирает `bulat.worker`; `bulat.tablet` и `bulat.session` на месте, обработчик вызван с `"worker"`.
    - `enter.test.tsx`:
      - `enter page signs in and strips fragment` — `/w/enter#b=<43 знака>` → тело `{badge}`; токен в `localStorage`; `history.replaceState` вызван с `(null, "", "/w/")`; после входа в `location.href` нет `#b=`, путь `/w/`; секрета нет ни в значениях `localStorage` и `sessionStorage`, ни в записях сторов IndexedDB `bulat-worker`;
      - `enter page shows badge_rejected` — 403 → текст `t("errors.badge_rejected")`.
    - `shell.test.tsx`:
      - `header shows queue counts with icon and label` — ждут 2, отклонена 1, всё отправлено → три подписи через `t`/`tp`, у каждой `svg[aria-hidden]`;
      - `update button applies waiting worker` — `registerWorkerSw` вызвал `onUpdate(apply)` → кнопка «Обновить» → `apply` вызван один раз.
    - `tablet.test.tsx`:
      - `tablet setup enrolls and logs human out` — мастер → `POST /tablets {label, section_id: свой}` → `bulat.tablet` в `localStorage`, вызван `POST /auth/logout`, `bulat.session` стёрт, в `localStorage` его нет;
      - `tablet pin login and auto logout after 60 s` — ПИН → экран рабочего; через 60 с фальшивого времени — снова вход;
      - `tablet badge scan offline uses roster hash` — состав в IndexedDB; результат сканера — ссылка бейджа; `badgeHash` совпал → экран рабочего; ни одного вызова `fetch`; секрета бейджа нет ни в одной записи сторов IndexedDB.
- [ ] **Step 2: Прогон падающих** — каждая команда отдельно: `npm --prefix web test`, `uv run --offline pytest tests/test_web_fixtures.py -q` → Expected: FAIL.
- [ ] **Step 3: Реализация** — модули из Interfaces; строки `ru.ts`. В отчёте задачи — размер входного чанка кабины до и после: QR-библиотек в нём нет.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `npm --prefix web test` → Expected: 164 passed; typecheck и build — exit 0; `uv run --offline pytest -q` → Expected: 796 passed; lint-design и lint-contract командами контроллера.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(web): оболочка приложения рабочего — вход по бейджу, планшет участка, статус очереди (W3, W10)`.

### Task 10: Таймер и «Мои часы» (W8, dials 2/2/3)

**Files:**
- Create: `web/src/worker/home-page.tsx`, `timer-page.tsx`, `hours-page.tsx`; тесты `timer.test.tsx`, `hours.test.tsx` (все — в `web/src/worker/`)
- Create: `web/src/test/fixtures/worker-orders.json`, `worker-order.json`, `worker-summary.json`
- Modify: `web/src/lib/format.ts`, `web/src/lib/format.test.ts`, `web/src/worker/worker-app.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes: Task 7 (таймеры, очередь), Task 9 (`useWorkerMe`, `WorkerShell`, `workerFetch`, сессия киоска), `StatusBadge`, `ConfirmDialog`, `DialogContent`, `TextInput`, `formatRub`, `parseKopecks`.
- Produces:
  - `formatHours(value: string): string`:
    - `"7.50"` → `"7,5 ч"`, `"8.00"` → `"8 ч"`, `"0.25"` → `"0,25 ч"`;
    - разбор строки, без `number`; нули дроби срезаются; целая часть — через `Intl.NumberFormat("ru-RU")`.
  - `formatDuration(ms: number): string` — `3_909_000` → `"1:05:09"`.
  - `HomePage({channel, owner, workerId})` — таймеры рабочего (идущий сверху), подсказка сканировать QR маршрутного листа, список активных заказов → `/w/o/:orderId`.
  - `TimerPage({channel, owner, workerId, scheme})`:
    - выбор участка заказа — по умолчанию участок рабочего, если он есть в заказе;
    - кнопки «Начал» / «Пауза» / «Продолжить» / «Закончил» — `min-h-touch w-full`;
    - таймер — `text-5xl font-mono tabular-nums`;
    - заказ закрыт или черновик — объяснение словами, кнопки «Начал» нет;
    - сдельщик на «Закончил» получает диалог количества с единицей участка;
    - забытый таймер — баннер и обязательное поле времени конца.
  - `HoursPage({channel, owner, workerId})`:
    - вкладки «День» и «Месяц»;
    - утверждённые и ждущие часы; сдельная — только если `piece_pay !== null` и (`scheme === "piece"` или сумма за месяц больше нуля);
    - на планшете без денег — подсказка `t("worker.hours.pay_by_pin")`;
    - строки отметок со `StatusBadge` (утверждена, ждёт, отклонена);
    - неотправленные отметки из очереди — строкой «в очереди».
  - Маршруты `/w/`, `/w/o/:orderId`, `/w/hours` заменяют заглушки Task 9 на телефоне и в сессии киоска.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape[worker-orders.json]`, `[worker-order.json]`, `[worker-summary.json]`.
  - vitest:
    - `format.test.ts`: `formatHours trims zeros` (три примера из Interfaces); `formatDuration h mm ss`.
    - `timer.test.tsx`:
      - `start pause finish enqueues intervals` — фальшивое время: «Начал», через 1 ч «Пауза» → в очереди интервал на 1 ч; «Продолжить», через 30 мин «Закончил» → второй интервал; таймера нет.
      - `piece finish asks quantity and enqueues it` — схема `piece` → диалог; `"1.5"` → в очереди количество с `work_date` = `today` из `/worker/me`; `"1,2.3"` → ошибка у поля.
      - `second timer start disabled while one runs` — на другом заказе «Начал» недоступен, подсказка называет номер заказа с идущим таймером.
      - `forgotten timer banner requires end time` — через 13 ч баннер; «Закончил» без времени не ставит отметку; со временем — ставит с этим концом.
      - `timer survives reload` — размонтирование и новый монтаж → время продолжает идти от того же начала.
      - `buttons are touch size` — у «Начал», «Пауза», «Закончил» есть класс `min-h-touch`.
    - `hours.test.tsx`:
      - `hours page shows pending and pay with status words` — фикстура итогов → `"4 ч"`, ждущие `"2 ч"`, сдельная `"1 800,00 ₽"`; у статусов иконка и подпись.
      - `hours page hides pay when null` — итоги планшета → строки денег нет, есть подсказка.
      - `queued marks shown in hours list` — запись в очереди → строка «в очереди».
- [ ] **Step 2: Прогон падающих** — каждая команда отдельно: `npm --prefix web test`, `uv run --offline pytest tests/test_web_fixtures.py -q` → Expected: FAIL.
- [ ] **Step 3: Реализация** — экраны из Interfaces, строки `ru.ts`, строка `logs/desops.log`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `npm --prefix web test` → Expected: 175 passed; typecheck и build — exit 0; `uv run --offline pytest -q` → Expected: 799 passed; lint-design и lint-contract.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(web): таймер отметок и «Мои часы» рабочего (W8, dials 2/2/3)`.

### Task 11: Режим мастера — бригада, день, бейджи и ПИН, планшеты (W3, W11)

**Files:**
- Create: `web/src/credentials/issue-badge.tsx`, `pin-dialog.tsx`, `badge-print.tsx`, `tablets-list.tsx` (в `web/src/credentials/`)
- Create: `web/src/worker/master/master-app.tsx`, `brigade-entry.tsx`, `day-approval.tsx`, `master.test.tsx` (в `web/src/worker/master/`)
- Create: `web/src/test/fixtures/time-entries.json`, `tablets.json`, `badge.json`
- Modify: `web/src/auth/require-role.tsx` (ссылка на заглушке), `web/src/auth/auth.test.tsx`, `web/src/worker/worker-app.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes: Task 3 (бейдж, ПИН, планшеты), Task 4 (`GET /time-entries`, `skipped_own`), Task 7 (`enqueue` с каналом `master`), Task 8 (`QrCode`, `badgeLink`), Task 9 (`useFlush`, `WorkerShell`), `ConfirmDialog`, `TextArea`, `Select`.
- Produces:
  - Заглушка мастера в `RequireRole` (тип `Role[]` — Task 9) получает кнопку-ссылку `t("auth.master_open")` → `/w/master`.
  - `IssueBadgeButton({worker})`:
    - `ConfirmDialog` предупреждает: старый бейдж перестанет работать, телефоны рабочего выйдут;
    - затем `POST /workers/{id}/badge` и `navigate(<путь печати>, {state: {secret, worker, origin}})`.

    Путь печати: `/w/master/badge` в приложении, `/settings/badge` в кабине (Task 12).
  - `BadgePrintPage` — QR `badgeLink(origin, secret)`, имя, табельный номер, адрес, кнопка `window.print()`. Без состояния — `t("credentials.badge_shown")`.
  - `PinDialog({worker, onDone})` — `^[0-9]{4,6}$` на клиенте, ошибка у поля, `PUT /workers/{id}/pin`.
  - `TabletsList({sectionId | null})` — метка, дата регистрации, срок, статус словами; «Отключить» — через `ConfirmDialog`.
  - `MasterApp` (`/w/master/*` под `RequireRole(["owner", "master"])`):
    - вкладки «Бригада», «День», «Бейджи и ПИН», «Планшеты»;
    - участок мастера — из `/auth/me`; у владельца — выбор участка;
    - очередь канала `master`, `owner` = `human:<login>`.
  - `BrigadeEntry` — работник, активный заказ, часы (`/^\d{1,2}(\.\d{1,2})?$/`, не больше 24) или количество, дата (по умолчанию `today`). Ставит `{id: newId(), worker_id, order_id, section_id, source: "master", work_date, hours | quantity}` в `/time-entries`.
  - `DayApproval`:
    - список дня;
    - «Утвердить день» через `ConfirmDialog` → итог `t("master.approved", {approved, skipped})`;
    - отказ отметке — с обязательной причиной.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape[time-entries.json]`, `[tablets.json]`, `[badge.json]`.
  - vitest (`master.test.tsx`; `auth.test.tsx` — один новый):
    - `master route admits master and owner` — мастер и владелец видят вкладки; staff — текст `t("errors.role_forbidden")`.
    - `brigade entry enqueues master channel with source master` — запись очереди с `path === "/time-entries"`, `body.source === "master"`, `body.hours === "8"`; отправка идёт с `Authorization` человеческого токена.
    - `approve day shows skipped own` — ответ `{approved: 3, skipped_own: 1}` → текст с обоими числами.
    - `reject requires reason` — пустая причина не отправляется, с причиной → тело `{reason}`.
    - `badge issue goes to print without url secret` — после выпуска печать показывает QR с `data-qr-text`, содержащим секрет; в `location.href` секрета нет; повторный заход без состояния → `t("credentials.badge_shown")`.
    - `pin dialog validates 4-6 digits` — `"12"` → ошибка у поля; `"4826"` → `PUT` с `{pin: "4826"}`.
    - `tablet revoke confirm` — подтверждение → `POST /tablets/{id}/revoke`, статус строки — отключён.
    - `auth.test.tsx`: `master stub links to master mode` — мастер на `/` видит заглушку и ссылку на `/w/master`. Прежний `master sees stub and logout` зелёный без правки.
- [ ] **Step 2: Прогон падающих** — каждая команда отдельно: `npm --prefix web test`, `uv run --offline pytest tests/test_web_fixtures.py -q` → Expected: FAIL.
- [ ] **Step 3: Реализация** — модули из Interfaces, строки `ru.ts`, строка `logs/desops.log`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `npm --prefix web test` → Expected: 183 passed; typecheck и build — exit 0; `uv run --offline pytest -q` → Expected: 802 passed; lint-design и lint-contract.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(web): режим мастера — часы бригады, утверждение дня, бейджи и ПИН, планшеты (W3, W11)`.

### Task 12: Кабина — маршрутный лист A4, бейджи и планшеты в настройках, автор «рабочий» (W11)

**Files:**
- Create: `web/src/orders/route-sheet.tsx`, `web/src/orders/route-sheet.test.tsx`, `web/src/styles/print.css`, `web/src/settings/tablets-tab.tsx`, `web/src/settings/credentials.test.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/main.tsx`, `web/src/orders/order-card.tsx`, `web/src/settings/workers-tab.tsx`, `web/src/settings/settings-page.tsx`, `web/src/lib/actor.ts`, `web/src/i18n/ru.ts`, `logs/desops.log`

**Interfaces:**
- Consumes: Task 8 (`QrCode`, `orderLink`), Task 11 (`IssueBadgeButton`, `PinDialog`, `BadgePrintPage`, `TabletsList`), `GET /orders/{id}`, `GET /orders/{id}/sections`, `GET /sections`.
- Produces:
  - `RouteSheet` на `/orders/:orderId/route-sheet` (`React.lazy`, под `RequireRole(["owner", "staff"])` и `AppShell`). Содержимое — W11. Кнопка печати — `window.print()`.
  - `print.css` (импорт в `main.tsx`): `@page { size: A4; margin: 12mm; }`; в `@media print` скрыты навигация, шапка и кнопки — классы `print:hidden` либо правила по `data-print="hide"`; без hex.
  - В карточке заказа — ссылка «Маршрутный лист».
  - `/settings/badge` → `BadgePrintPage`.
  - «Настройки»:
    - во вкладке «Работники» — столбцы бейджа и ПИН словами, действия Task 11;
    - новая вкладка «Планшеты» — `TabletsList` по всем участкам.
  - `actorText` — W11.

- [ ] **Step 1: Падающие тесты** (vitest):
  - `route-sheet.test.tsx`:
    - `route sheet shows qr and sections without money` — фикстуры `order.json` и `order-sections.json`:
      - номер, название и участки по `position` есть;
      - нет знака `₽` и строки цены из фикстуры;
      - `svg[role="img"]` с `aria-label`.
    - `route sheet qr encodes order link of current origin` — `data-qr-text === orderLink(location.origin, id)`; адрес напечатан под QR.
    - `print css sets A4` — текст `print.css` содержит `size: A4`.
  - `credentials.test.tsx`:
    - `workers tab shows badge and pin status with actions` — флаги из `workers.json` словами; «Выпустить бейдж» → печать `/settings/badge` с QR.
    - `settings tablets tab lists and revokes` — строки из `tablets.json`; отключение через подтверждение.
    - `actorText worker and tablet` — `actorText("worker:T-7") === t("actor.worker", {name: "T-7"})`, `actorText("tablet:<uuid>") === t("actor.tablet")`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` → Expected: FAIL.
- [ ] **Step 3: Реализация** — модули из Interfaces, строки `ru.ts`, строка `logs/desops.log`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `npm --prefix web test` → Expected: 189 passed; typecheck и build — exit 0; `uv run --offline pytest -q` → Expected: 802 passed; lint-design и lint-contract.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files**; сообщение `feat(web): маршрутный лист A4 с QR, бейджи и планшеты в настройках кабины (W11)`.

### Task 13: Сквозной поток §7.8 п. 3 и README

**Files:**
- Create: `tests/test_worker_flow.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: Task 3–5 (маршруты), фабрики Task 1.
- Produces: раздел README «Приложение рабочего». Содержание:
  - `/w/`, три режима;
  - выпуск бейджа и ПИН, регистрация планшета;
  - что работает без HTTPS и что требует защищённого контекста (W12);
  - где лежит очередь.

- [ ] **Step 1: Тесты** (`tests/test_worker_flow.py`; данные через фабрики и API; `now` — `dependency_overrides[now]` = 2026-11-04T18:00Z, отметки — 2026-11-04):
  - `test_offline_phone_marks_arrive_once`:
    - три отметки с UUID клиента от токена рабочего: первая отправка — 201 у каждой, повтор всех трёх — 200 у каждой;
    - в базе ровно три;
    - четвёртая — с UUID первой и другим концом → `(409, {"error": "time_entry_conflict"})`.
  - `test_tablet_marks_for_two_workers_arrive_once` — планшет, два работника, повторы вперемешку → по одной отметке на UUID, автор журнала — `tablet:<id>`.
  - `test_master_marks_whole_brigade`:
    - мастер (привязан к работнику) подаёт часы за четырёх работников и за себя с `source = "master"` на участке без автоутверждения;
    - `approve_day` мастера → `{"approved": 4, "skipped_own": 1}`;
    - затем `approve_day` владельца → своя отметка мастера утверждена.
  - `test_flow_summary_after_approval` — итог рабочего после утверждения: часы и сдельная — в `hours` и `piece_pay`, `hours_pending == "0.00"`.
- [ ] **Step 2: Прогон** — `uv run --offline pytest tests/test_worker_flow.py -q` → Expected: 4 passed. Тесты закрепляют поведение задач 3–5, поэтому сразу зелёные. Красный тест здесь — дефект ранней задачи: исполнитель называет его в отчёте, контроллер решает.
- [ ] **Step 3: README** — раздел из Interfaces.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно: `uv run --offline pytest -q` → Expected: 806 passed; `npm --prefix web test` → Expected: 189 passed.
- [ ] **Step 5: Коммит (контроллер)** — `tests/test_worker_flow.py README.md`; сообщение `test(flow): отметки с телефона, планшета и от мастера доходят один раз (§7.8 п. 3); README — приложение рабочего`.

## Проверка плана целиком

Автоматическая (из корня, каждая команда отдельно, exit-код проверяется у каждой):

```bash
uv run --offline pytest -q
npm --prefix web test
npm --prefix web run typecheck
npm --prefix web run build
uv run bulat sbom --write
git diff --exit-code docs/sbom.md
```

Expected: pytest 806 passed; vitest 189 passed; typecheck и build (включая `check-dist`) — exit 0; `git diff --exit-code docs/sbom.md` — exit 0. lint-design командой контроллера — без находок уровня ошибки; в `logs/desops.log` есть строки `plan6-task6` … `plan6-task12`.

Приёмка на демо-цехе (§7.8 п. 3; данные вымышленные, ИНН демо с 00). Браузер — изолированный контекст chrome-devtools с эмуляцией телефона; ширину улики брать из `innerWidth`.

1. `uv run bulat demo seed --today 2026-11-04` — exit 0.
2. Пароли подаются через stdin, не в argv:
   - `uv run bulat users add --login owner-demo --display-name "Владелец демо" --role owner --password-stdin`;
   - `uv run bulat users passwd --login master-1 --password-stdin`.
3. `npm --prefix web run build` — exit 0. `BULAT_WEB_DIST=web/dist uv run bulat serve` — сервер на `127.0.0.1:8000`.
4. **Кабина.**
   - Вход `owner-demo` → «Настройки» → «Работники» → «Выпустить бейдж» у рабочего демо → печать с QR и адресом `http://127.0.0.1:8000`.
   - Секрета нет в адресной строке.
   - Карточка заказа → «Маршрутный лист» → предпросмотр печати A4 без денег; QR — ссылка `/w/o/<id>`.
5. **Телефон** (новый изолированный контекст, эмуляция мобильного):
   1. Ссылка бейджа из `data-qr-text` печати → `/w/`, фрагмента в адресе нет.
   2. `/w/o/<id>` → «Начал».
   3. Сеть выключена (эмуляция офлайн) → «Пауза» → шапка «ждёт отправки: 1».
   4. Перезагрузка без сети — оболочка из service worker, таймеры и очередь на месте.
   5. Сеть включена → «всё отправлено». В базе одна отметка этого UUID.
   6. Повторная отправка той же записи (devtools) → 200, отметок по-прежнему одна.
6. **Планшет** (третий контекст):
   1. `/login?next=/w/tablet/setup` под `master-1` → регистрация → человеческий токен стёрт.
   2. Владелец задаёт рабочему ПИН в кабине.
   3. Вход по ПИН → отметка → офлайн → ещё отметка → онлайн → обе дошли один раз.
   4. Через 60 с без касаний — снова экран входа.
7. **Мастер.** `/w/master` под `master-1`:
   1. «Бригада» — часы за трёх рабочих.
   2. «День» → «Утвердить день» — итог с числом утверждённых и пропущенных своих.
8. **A3.** Токеном `master-1` `GET /api/v1/reports/morning` и `GET /api/v1/money/profit` → 403 `role_forbidden`. Токеном рабочего `GET /api/v1/orders` → 403 `role_forbidden`.
9. **Заголовки.** На `GET /w/` есть `Permissions-Policy` из Task 6. `GET /sw.js` — `text/javascript`, `no-cache`. `GET /manifest.webmanifest` — `application/manifest+json`.

Сервер останавливается по PID процесса, запущенного в шаге 3.
