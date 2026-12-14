# Булат, часть 1, план 5 из 8: веб-кабина — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** у владельца и офиса цеха появляется веб-кабина Булата. Пять экранов: «Утро», заказы (список, карточка с графиком участков и полосами денег, создание и правка), решения, деньги, настройки. Кабина собирается в `web/dist`, её раздаёт `bulat serve`. Сервер получает чтения, которых кабине не хватало: сводку заказов `/reports/orders`, ленту заказа `/orders/{order_id}/feed`, справочные списки, `GET /shop`. Закрывается старый долг: `workdays` списком, порядок строк, `started_on` в будущем. Часть 1 принимается на демо-цехе по §7.8 п. 1–2.

**Architecture:** каталог `web/` — отдельное приложение Vite + React + TypeScript (strict) со своим `package.json` и `package-lock.json`. С ядром его связывает только HTTP `/api/v1` с человеческим токеном. Кабина не считает деньги, прогнозы и загрузку. Два места, где клиенту всё же нужна арифметика (хвост перерасхода и доля полосы), считают в целых копейках через строковый разборщик. Примитивы — вендорная копия `@desops/ui-kit` в `web/vendor/desops-ui-kit`, подключается зависимостью `file:`. Тема — `web/src/styles/tokens.css`: `@theme` с `--color-*: initial` и всеми `overrides` из `DESIGN.md`. Ядро раздаёт сборку из `create_app(..., web_dist=...)` через Starlette-маршрут вне `APIRoute`, с заголовком `Content-Security-Policy`. Путь к сборке — `BULAT_WEB_DIST`. Новые чтения — `HUMAN_READ`, в `AGENT_READABLE` и MCP не входят.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL (pgserver в тестах), pytest. Кабина: Node ≥ 22, Vite, React 19, TypeScript strict, Tailwind 4 (плагин Vite), react-router, lucide-react (ISC), vitest + @testing-library/react + jsdom. Версии точные, без `^` и `~`. Лицензии npm: MIT, Apache-2.0, BSD, ISC, 0BSD. Новых Python-зависимостей нет. SBOM получает вторую таблицу «Кабина (npm)».

**Spec:** `docs/superpowers/specs/2026-11-01-bulat-design.md`:
- §7.6 — экраны части 1: «Утро», «Заказы», «Решения», «Деньги» и «Настройки» делает этот план, приложение рабочего — план 6 (строка плана 6 в `BACKLOG.md`);
- §7.8 п. 1–2 — приёмка на экране;
- §8 — экраны «Утро», карточка заказа, решения, деньги;
- §9 — формулы загрузки, экономики, прибыли: считает сервер;
- §10 п. 6 — React, TS, Vite, `@desops/ui-kit`, свой SVG графика, только своя статика;
- §11 — лицензии, clean-room;
- §13 — выбор SVG и экраны, кроме «Утра» и карточки, оставлены строителю.

Обязательные решения брифа контроллера D1–D18 перенесены ниже, в «Решения плана».

## Место плана в части 1

| План | Что | Статус |
|---|---|---|
| 1 | Ядро: цех, участки, заказы, табель, экономика заказа | принят |
| 2 | Деньги: счета, выписки, правила разнесения, прибыль | принят |
| 3 | Решения и автономия: реестр действий, стадии, токены агентов, MCP | принят 2026-11-02, `main` 0a960b2 |
| 4 | Агент-диспетчер (узкий конвейер) | принят 2026-11-03, `main` 487b9cd |
| **5** | **Веб-кабина (этот)** | в работе, ветка `plan5-cockpit` |
| 6 | Приложение рабочего | впереди |
| 7 | Поставка демо-цеха | впереди |
| 8 | Российские адаптеры: импорт «Клиент-банк», адаптер Эльбы | впереди |

Чего план 5 не делает и кто это сделает:

- **Приложение рабочего, PWA, режим мастера** — план 6. Мастер в кабине видит одну строку «Кабина мастера — в приложении рабочего» и кнопку выхода.
- **Экран «Цех»** (расписание участков) — часть 3.
- **Docker, TLS, CORS, ограничение частоты запросов** — план 7. Кабина и API живут на одном источнике, поэтому CORS не нужен.
- **Импорт файла «Клиент-банк» и Эльба** — план 8. Кабина выписки не загружает: она читает уже импортированные.
- **Второй язык, тёмная тема, деление операции на несколько строк, экран журнала правил, управление пользователями** — BACKLOG. Пользователи остаются в CLI `bulat users`.
- **Журнал кассы** — BACKLOG. У кассы нет API ручной операции (касса — вид счёта, операции приходят импортом выписки). Формы в кабине нет; контроллер заводит пункт.
- **Правка шапки заказа, участка и работника** — BACKLOG. В реестре нет действий `order.update`, `section.update`, `worker.update`. Новое действие меняет `len(ACTIONS) == 36` и классы автономии; это решение не плана кабины.
- **Анимации, плотность и прочие крутилки `DESIGN.md`** — после того как владелец назовёт dials, а контроллер внесёт их в `DESIGN.md`. Ни одна задача от их значений не зависит (D3).

## Global Constraints

- Данные только вымышленные: ИНН, счета и номера документов демо, тестов и фикстур кабины начинаются с `00`; имена людей вымышленные.
- LLM кабина не вызывает. В `web/` нет адресов внешних сервисов, ключей и имён моделей.
- Кабина говорит только с `/api/v1` своего источника. Ни CDN, ни внешних шрифтов, ни внешних `@import`: это проверяет `check-dist` при каждой сборке.
- Деньги приходят строками. На клиенте их не переводят в `number`: только `parseKopecks` → `bigint` → `formatRub`. Формул экономики, прогноза и загрузки на клиенте нет.
- Каждая видимая строка идёт через `t()` из `web/src/i18n/ru.ts`. Кириллица вне `web/src/i18n/**` в `.ts`/`.tsx` запрещена гейтом.
- Цвет живёт только в `tokens.css`: hex и `rgb(` в других файлах `web/src` запрещены гейтом. Статус всегда показан тремя средствами: цвет, иконка lucide и подпись.
- Импорт примитивов — только покомпонентный (`@desops/ui-kit/components/button`), из корня пакета нельзя (гейт).
- Вендорную копию руками не правят: её меняет только `sync-desops-kit`. Недостающий примитив пишется в `web/src/components/` и получает строку в `logs/desops.log` «кандидат в ui-kit: <имя>».
- Новые GET — `HUMAN_READ`, в `AGENT_READABLE` не входят. `test_route_completeness` и `test_mcp` остаются зелёными без правки списков.
- Тексты, экраны и названия функций чужих продуктов не копируются (clean-room). Термины кабины свои: «график участков», «полоса денег», «перерасход».
- Русский текст о владельце цеха — без рода.
- `git add` поимённо, коммиты делает контроллер; push — только по слову владельца. `npm install` в задачах — только `npm --prefix web ...` из корня репозитория; из корня диска и чужих каталогов не запускать.
- Проверка — из корня репозитория, полный прогон: `uv run --offline pytest -q` (отсчёт от 627 — ветка `plan5-cockpit`, коммит d1c0602 поверх `main` 487b9cd) и `npm --prefix web test` (отсчёт от 0).

## Review Focus

1. **Деньги на клиенте.** Копейки теряются через `number`, у строк разный масштаб, хвост перерасхода считается неверно, `null` превращается в ноль. Тесты:
   - `parse-kopecks.test.ts`: `parses -0.01`, `parses 1234567.89`, `parses 0`, `rejects 1.234`;
   - `gantt-geometry.test.ts`: `money overspend tail capped at half`, `money label uses exact kopecks`, `fact null gives no_fact`, `estimate zero gives no_estimate`;
   - `economics.test.tsx`: `null fact renders факта нет`.
2. **Раздача и заголовки.** Внешний ресурс в сборке, потерянный CSP, `index.html` вместо JSON на неизвестном `/api/`, выход из каталога сборки, сломанный `bulat serve` при плохом `BULAT_WEB_DIST`. Тесты:
   - `test_csp_exact`, `test_security_headers_on_api_and_index`, `test_unknown_api_json_404`, `test_assets_path_traversal_404`, `test_serve_bad_web_dist_exit_2`;
   - `check-dist.test.ts`: `flags external script`, `flags url(http) in css`, `flags missing material class`.
3. **Сессия, роли, ошибки.** Токен переживает 401 или уходит в `localStorage`; мастер видит кабину владельца; 403 и неизвестный код показываются сырыми. Тесты:
   - `client.test.ts`: `401 clears token and calls handler`, `error body parsed into ApiError`;
   - `session.test.ts`: `token lives in sessionStorage only`;
   - `auth.test.tsx`: `master sees stub and logout`, `401 returns to previous route after login`;
   - `errors-gate.test.ts`: `every server error code has a key`, `unknown code shows generic text with code`.
4. **Порядок и отбор строк.** Ответ зависит от порядка вставки; лента заказа тащит чужие решения или теряет удалённые строки; признак «уходит в минус» в списке расходится с плиткой «Утра». Тесты: `test_sections_load_reverse_insertion_same`, `test_morning_load_reverse_insertion_same`, `test_orders_report_going_negative_matches_morning`, `test_feed_excludes_other_order`, `test_feed_journal_children_incl_deleted`, `test_feed_pending_first_then_newest`.
5. **Цепочка поставки и дрейф контрактов.** GPL в замыкании lock'а, неизвестная лицензия считается разрешённой, в lock'е нет linux-x64 сборок, копия ui-kit заменена наполовину, токены разошлись с `DESIGN.md`, фикстуры кабины разошлись с API. Тесты:
   - pytest: `test_is_denied` (новые SPDX-случаи), `test_unknown_license_needs_override`, `test_npm_licenses_allowed`, `test_lock_has_linux_bindings`, `test_web_fixture_shape`;
   - vitest: `sync aborts without replacing on missing file`, `tokens match DESIGN.md overrides both ways`, `imports are per component`.

## Решения плана (бриф D1–D18 и решения составителя; строитель может предложить иначе — через контроллера)

**D1. Приложение `web/`.**
- Состав: Vite + React + TS strict. `web/package.json` и `web/package-lock.json` коммитятся. Сборка — в `web/dist`: её покрывает существующее правило `dist/` в `.gitignore`. Строка `node_modules/` добавляется в `.gitignore` (Task 6).
- Связь с ядром — только HTTP `/api/v1` с человеческим токеном.
- Деньги, прогноз и загрузку клиент не считает. Хвост перерасхода и доля полосы считаются в целых копейках (`bigint`) через строковый разборщик.
- Версии точные, `engines.node` равен `">=22"`. Лицензии — MIT, Apache-2.0, BSD, ISC, 0BSD.

**D2. Вендорная копия ui-kit.**
- Копия лежит в `web/vendor/desops-ui-kit/`, зависимость — `"@desops/ui-kit": "file:./vendor/desops-ui-kit"`.
- Копирует скрипт `web/scripts/sync-desops-kit.mjs <src>`:
  - берёт `components`, `hooks`, `lib`, `index.ts`, `globals.css`, `tailwind-theme.ts`, `tailwind.config.ts`, `package.json`;
  - пропускает `node_modules`, lock'и и тесты;
  - пишет во временный каталог рядом и заменяет копию одним переименованием, только когда пришли все файлы списка.
- Происхождение копии — `web/vendor/README.md`: коммит репо лаборатории `7d4f9f000` от 2026-10-28.
- Импорт покомпонентный, из корня пакета нельзя. Не используются: DataTable, MaterialThemeProvider, ThemeProvider, ThemeToggle.
- Используются: Button, Card (+Header/Title/Content), Input, Label, Dialog (+части), Alert (+части), `cn`.
- `resolve.dedupe: ["react", "react-dom"]` нужен, потому что ссылка `file:` ставит `node_modules` внутрь `vendor`.
- Недостающие примитивы — `web/src/components/` с записью в `logs/desops.log`.

**D3. Тема.**
- Tailwind 4 подключается плагином Vite.
- `web/src/styles/tokens.css`:
  - `@import "tailwindcss"`;
  - `@source` на `web/src` и `web/vendor/desops-ui-kit/components`;
  - `@theme` с `--color-*: initial` и всеми `overrides` из `DESIGN.md`. Шкала `seq` — 100/200/300/450/600, как в `DESIGN.md`.
- Тест дрейфа: множества имён и значений `tokens.css` и `overrides` совпадают в обе стороны.
- hex и `rgb(` живут только в `tokens.css`.
- Шрифты:
  - текст — системный стек `"Segoe UI", system-ui, -apple-system, sans-serif`;
  - числа — `ui-monospace, "Cascadia Mono", Consolas, monospace` с `tabular-nums`.
- Статус показывается цветом, иконкой lucide-react и подписью. Анимаций нет, пока не выставлены dials; задачи от dials не зависят.

**D4. Раздача сборки.**
- Сигнатура — `create_app(session_factory=None, web_dist: Path | None = None)`.
- `/assets/**` отдаётся с `Cache-Control: public, max-age=31536000, immutable`.
- Любой другой GET вне `/api/` и `/assets/` получает `index.html` с `Cache-Control: no-cache`.
- Неизвестный путь `/api/...` → JSON 404 `{"error": "not_found"}`.
- Без `web_dist` приложение — чистый API, поведение прежнее.
- Заголовки на всех ответах: `Content-Security-Policy` (строка — в Task 4), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- `bulat serve` читает `BULAT_WEB_DIST`. Переменная задана, а `index.html` в каталоге нет → exit 2 и строка в stderr.
- Проверка собранного вывода: нет внешних `src`/`href`, нет `url(http…)` и внешнего `@import`.
- Разработка — `npm --prefix web run dev`, прокси `/api` на `127.0.0.1:8000`.

**D5. Вход и роли.**
- Вход — `POST /api/v1/auth/login`. Токен лежит в `sessionStorage` под ключом `bulat.session` и уходит в заголовке `Authorization: Bearer`.
- Любой 401 → токен стирается, переход на `/login` с возвратом на прежний маршрут.
- Выход — `POST /auth/logout`, затем стирание токена.
- Роль берётся из `GET /auth/me`. owner и staff видят кабину. master видит «Кабина мастера — в приложении рабочего» и кнопку выхода.
- 403 показывается текстом по коду ошибки.

**D6. i18n и форматы.**
- `web/src/i18n/ru.ts` — плоские ключи, тип ключа выводится из объекта, `t(key, params?)` с подстановкой `{name}`.
- Множественное число — суффиксы `_one/_few/_many/_other` через `Intl.PluralRules('ru')`. Библиотеки i18n нет.
- Числа — `Intl.NumberFormat('ru-RU')`, даты — `Intl.DateTimeFormat`. Плитки и графики показывают рубли без копеек, таблицы — с копейками.
- Гейты vitest:
  - кириллица вне i18n запрещена;
  - у каждого кода ошибки сервера есть ключ `errors.<code>`;
  - неизвестный код получает общий текст с кодом.

**D7. Маршруты и данные.**
- react-router, маршруты: `/login`, `/`, `/orders`, `/orders/new`, `/orders/:orderId`, `/orders/:orderId/edit`, `/decisions`, `/money`, `/settings`.
- Свой клиент API: `ApiError(status, code, detail)` и один обработчик 401.
- Свой хук `useApi` отдаёт `loading/error/data/reload`. TanStack не берётся.
- Каждый блок грузится и падает сам по себе и имеет пустое состояние словами.
- Дата цеха — поле `on` ответа `/reports/morning`.

**D8. «Утро».**
- Источники: `/money/profit`, `/reports/morning`, `/reports/orders`, `/sections/load?from=&to=` и `/sections` для недельной тепловой карты.
- Очередь решений: одобрить с необязательной заметкой; отклонить — с заметкой не короче 1 знака.
- Тепловая карта — ступени `seq-100…600`. Загрузка > 100 % — `status-critical` с иконкой и подписью «перегруз». Есть переключатель на таблицу.
- `unallocated` — строка со ссылкой в «Деньги». Если базы нет, профит показывает исход `no_model` словами, а не нулём.
- `no_effective_rate` — текст блока со ссылкой в «Настройки».

**D9. Заказы.**
- Список строится из `/reports/orders` одним запросом; фильтр по статусу и по `going_negative` — на клиенте по полям строки.
- Карточка собирается из `GET /orders/{id}`, `/economics`, `/feed`.
- `SectionGantt` — чистые функции раскладки `ganttTimeline` и `ganttMoney` (`web/src/orders/gantt-geometry.ts`) плюс отдельный рисовальщик. Тело — в Task 10.
- Экономика показывает смету, факт и прогноз; метод — в подсказке; `null` → «факта нет».
- В ленте первыми идут ожидающие решения.

**D10. Новые чтения `HUMAN_READ`.**
1. `GET /reports/orders?on=` — общий предикат `going_negative` с плиткой «Утра». При ошибке экономики заказа: `economics_error: <code>`, суммы `null`.
2. `GET /orders/{order_id}/feed?limit=50` — правило отбора в Task 3.
3. Недостающие списки (Task 2):
   - `/legal-entities`, `/counterparties`;
   - `/accounts/{account_id}/statements`;
   - `/sections/{section_id}/piece-rates`, `/workers/{worker_id}/pay-rates`;
   - `/orders/{order_id}/sections`, `/orders/{order_id}/cost-lines`;
   - `/shop` (Task 1).

**D11. Решения.**
- Экран читает `/decisions?status=` и `/decisions/{id}`.
- 409 → решение перечитывается, показывается его текущий статус.

**D12. Старый долг (Task 1).**
- `GET /sections` отдаёт `workdays` списком 0–6 вместо `workdays_mask`.
- ORDER BY в `sections_load` и во всех списках, которые читает кабина; тест обратной вставки.
- `PUT /shop/started-on` с датой в будущем → 422 `started_on_in_future`.
- Экран журнала правил — BACKLOG.
- Формулировку `no_model` в спеке правит контроллер.

**D13. Создание и правка заказа.**
- Создание — `POST /orders`.
- Правка — `PUT` участков, строк затрат и этапов оплаты; импорт сметы и ссылка на шаблон; смена статуса.
- Ошибки показываются у поля или у формы.
- Счёт по этапу — кнопкой (`POST /orders/{id}/invoices`).

**D14. Деньги и Настройки.**
- **Деньги:**
  - счета и выписки с отчётом выписки, включая `proposed` и `agent_approved`;
  - операции с фильтром «не разнесены» и ручной разноской одной строкой (деление — BACKLOG); снятие разноски;
  - счета клиентам: выставить, напомнить, отменить (отмена — с подтверждением);
  - правила: список, деактивация, вверх/вниз, прогон;
  - касса — по наличию API.
- **Настройки:**
  - цех: часовой пояс, дата старта, срок решений;
  - участки с рабочими днями и расценками; работники со ставками; история коэффициентов; праздники;
  - стадии автономии, «никогда» — под замком;
  - пользователи — только CLI.

**D15. SBOM и лицензии.**
- `bulat sbom` дописывает в `docs/sbom.md` вторую таблицу «Кабина (npm)». В неё идёт замыкание lock'а без `dev: true`, колонки — имя, версия, лицензия. `test_licenses` проверяет обе таблицы.
- `is_denied` разбирает SPDX:
  - `AND` — запрещена любая часть → запрещено;
  - `OR` — разрешена любая часть → разрешено;
  - `WITH` — решает базовая лицензия;
  - скобки поддерживаются.
- Пустая строка, `UNLICENSED` и `SEE LICENSE IN` → `None` (неизвестно, fail-closed). Пропуск — только записью: в `OVERRIDES` (имя → лицензия, сверенная по репозиторию пакета; так словарь устроен с плана 1) или, для собственного кода без поля `license`, в `OWN_CODE` (имя → причина).
- ui-kit получает запись `OWN_CODE` «собственный код лаборатории, вендорная копия; лицензию поставки выбирает владелец до плана 7».
- lock несёт нативные сборки linux-x64. Lock строится командой `npm install --package-lock-only --ignore-scripts`. Тест: где есть win32-сборка, есть и linux-x64.

**D16. Тесты.**
- Python — pytest, с временным dist и поддельным `index.html`.
- Кабина — vitest, @testing-library/react, jsdom, заглушка `fetch`; фикстуры — `web/src/test/fixtures/`.
- Скрипты: `dev`, `build`, `typecheck`, `test`, `sync-kit`.
- Проверка UI-задачи:
  - `npm --prefix web test`;
  - `npm --prefix web run typecheck`;
  - `npm --prefix web run build`;
  - `uv run --offline pytest -q`;
  - lint-design и lint-contract (команды даёт контроллер).
- Команды — bash, по одной на строку, из корня репозитория.

**D17. Доки и журнал.**
- Исполнитель правит `README.md` (раздел «Кабина») и строку проверки в `AGENTS.md` в той же задаче, что вводит тесты кабины (Task 6).
- Каждая UI-задача пишет в `logs/desops.log` строку `YYYY-MM-DD <задача>: engine=manual audit=<ok|findings:N> contract=<ok|draft>`.
- BACKLOG, спеку, статус и dials `DESIGN.md` правит только контроллер.

**D18. Вне плана.** Приложение рабочего, PWA, режим мастера — план 6. «Цех» — часть 3. Docker, TLS, CORS, ограничение частоты — план 7. «Клиент-банк», Эльба — план 8. Второй язык, тёмная тема, деление операции, экран журнала, пользователи — BACKLOG.

Решения составителя там, где бриф молчит или расходится с кодом:

- **Решение составителя.** Поймать SPA-маршрут проще всего через `app.add_route` (Starlette `Route`), а не через `APIRoute`. `test_route_completeness` перебирает только `APIRoute` и требует у каждого GET ровно одного читателя. Фикстура `client` строит приложение без `web_dist`, так что список маршрутов тестов не меняется. Тест `test_route_completeness_with_web_dist` закрепляет это и на приложении со сборкой.
- **Решение составителя (расхождение с брифом D4).** Проверку собранного вывода делает не pytest, а `web/scripts/check-dist.mjs` в конце скрипта `build`. Причина: сборка появляется только после `npm run build`, а pytest сборку не запускает. Пропуск теста при отсутствии `dist` был бы тихим провалом (правило 9 лаборатории). Чистые функции проверки покрыты vitest на строках-образцах. Тот же скрипт ловит ловушку брифа: классы Material (`bg-primary`, `text-on-primary`, `bg-surface-variant`, `bg-error/10`, `bg-black/80`) обязаны быть в собранном CSS, иначе компоненты прозрачны.
- **Решение составителя (расширение D6).** Гейт кириллицы смотрит и в `.ts`, а не только в `.tsx`: хуки и `lib` тоже рождают видимый текст (подписи статусов, сообщения ошибок).
- **Решение составителя (расхождение с брифом D9).** «Ожидающие первыми» сортирует сервер в `/orders/{order_id}/feed`, кабина порядок сохраняет. Иначе `limit=50` мог бы отрезать ожидающее решение, пришедшее раньше пятидесяти записей журнала.
- **Решение составителя.** Журнал в ленте отбирается по `order_id` в `after` или `before`, а не по идентификаторам живых строк. Тогда в ленту попадают и строки, удалённые заменой (участки, затраты, этапы, снятая разноска).
- **Решение составителя.** Добавляется `GET /shop`: настройкам нужно читать цех, а маршрута не было. Отдаёт `name`, `timezone`, `country`, `currency`, `unpaid_breaks`, `started_on`, `decision_ttl_days`.
- **Решение составителя.** `/reports/morning` на `no_effective_rate` по-прежнему отвечает 422 целиком: агентское чтение плана 4 не меняется. Блок «Утра» показывает текст и ссылку. `/reports/orders` ошибку экономики держит построчно (D10), иначе один заказ без ставки гасил бы весь список.
- **Решение составителя.** Дата цеха — `ShopDateProvider` в оболочке: один запрос `/reports/morning` на сессию, поле `on`. Если сводка упала, оболочка всё равно отдаёт дату: тогда `on` берётся из `/money/profit` (`as_of`). Без даты экраны, которым она нужна, показывают ошибку блока.
- **Решение составителя.** Диалог ui-kit несёт английскую скрытую подпись «Close». Копию не правим (её перезапишет `sync-desops-kit`). В `logs/desops.log` пишется «кандидат в ui-kit: подпись закрытия диалога пропом». Гейт кириллицы и i18n смотрит только `web/src`.
- **Решение составителя.** `globals.css` и `tailwind.config.ts` вендорной копии копируются ради происхождения, но не подключаются: тема Tailwind 4 живёт в `@theme` файла `tokens.css`.
- **Решение составителя.** Фикстуры кабины сверяются с живым API: `tests/test_web_fixtures.py` строит ответ маршрута на тестовой БД и сравнивает дерево ключей с JSON фикстуры. Каждая UI-задача добавляет свои фикстуры в `FIXTURE_ROUTES`. Иначе vitest зеленел бы на выдуманной форме ответа.
- **Решение составителя.** Список категорий разноски в кабине (`web/src/money/categories.ts`) сверяется с перечислением сервера тестом `test_web_categories_match_enum`.
- **Решение составителя.** Владелец разноски — человек: кабина шлёт одну строку на всю сумму операции, сумму берёт из ответа `/operations` строкой без пересчёта.
- **Решение составителя.** Свои примитивы: `tabs`, `status-badge`, `table`, `tooltip` (`web/src/components/`). Имя `table`, а не `data-table`: имя ui-kit не занимаем.

Решения контроллера на ревью плана, раунд 0:

- **Решение контроллера.** Строка `/reports/orders` несёт `id`, как в D10. Статус и `going_negative` списка заказов фильтрует кабина; параметра `status` у маршрута нет. Довод: заказов в цехе десятки, отчёт и так считает все строки. Если неверно: маршрут получает параметр, экран меняет один запрос.
- **Решение контроллера.** `OVERRIDES` сохраняет смысл из кода (имя → сверенная лицензия), собственный код лаборатории пропускает `OWN_CODE` (имя → причина). Если неверно: запись переезжает из словаря в словарь.
- **Решение контроллера.** Геометрия `SectionGantt` не зовёт `t()`, хвост перерасхода отдаётся числом `overKopecks`. Довод: гейт кириллицы в `.ts` вне i18n.
- **Решение контроллера.** `127.0.0.1:8000` — адрес самого Булата по умолчанию (`bulat serve`, README), не адрес лаборатории. Запись происхождения вендорной копии (имя источника и коммит) — данные поставки, как строка доктрины в `DESIGN.md`. Обе остаются.

## Карта файлов

| Файл | Задачи | Что |
|---|---|---|
| `src/bulat/errors.py` | 1 | `StartedOnInFuture` (422 `started_on_in_future`) |
| `src/bulat/services/settings.py` | 1 | проверка даты старта по дате цеха |
| `src/bulat/services/reports.py` | 1, 3 | ORDER BY в `sections_load`; `going_negative`, `orders_report` |
| `src/bulat/services/summary.py` | 3 | плитка через общий `going_negative` |
| `src/bulat/services/feed.py` | 3 | `order_feed` — правило отбора ленты |
| `src/bulat/api/serialize.py` | 1 | `section_payload` с `workdays`; `shop_payload` |
| `src/bulat/api/routers/settings.py` | 1, 2 | `GET /shop`, `/legal-entities`, `/counterparties`, `/sections/{id}/piece-rates`, `/workers/{id}/pay-rates` |
| `src/bulat/api/routers/money.py` | 2 | `GET /accounts/{account_id}/statements` |
| `src/bulat/api/routers/orders.py` | 2, 3 | `GET /orders/{id}/sections`, `/cost-lines`, `/feed` |
| `src/bulat/api/routers/reports.py` | 3 | `GET /reports/orders` |
| `src/bulat/api/web.py` | 4 | раздача сборки, заголовки, CSP |
| `src/bulat/api/app.py` | 4 | `create_app(..., web_dist=None)` |
| `src/bulat/cli.py` | 4, 5 | `BULAT_WEB_DIST` в `serve`; `sbom --write` с таблицей npm |
| `src/bulat/sbom.py` | 5 | разбор SPDX в `is_denied`, `npm_distributions`, `render_sbom` с двумя таблицами |
| `tests/test_api_debt.py` | 1 | долг D12 и `GET /shop` |
| `tests/test_api_lists.py` | 2 | справочные списки |
| `tests/test_orders_report.py`, `tests/test_order_feed.py` | 3 | сводка заказов, лента |
| `tests/test_web_serving.py` | 4 | раздача, заголовки, `serve` |
| `tests/test_licenses.py` | 5, 6 | SPDX, `OVERRIDES`, npm |
| `tests/test_web_package.py` | 6 | lock, версии, engines |
| `tests/test_web_fixtures.py` | 7–13 | форма фикстур против живого API; категории |
| `docs/sbom.md` | 6 | две таблицы (`uv run bulat sbom --write`) |
| `.gitignore`, `README.md`, `AGENTS.md` | 6 | `node_modules/`; раздел «Кабина»; строка проверки |
| `logs/desops.log` | 6–13 | строка задачи; кандидаты в ui-kit |
| `web/package.json`, `web/package-lock.json`, `web/vite.config.ts`, `web/tsconfig.json`, `web/index.html` | 6 | приложение, `dedupe`, прокси разработки |
| `web/scripts/sync-desops-kit.mjs`, `web/scripts/check-dist.mjs` | 6 | вендор; проверка сборки |
| `web/vendor/desops-ui-kit/**`, `web/vendor/README.md` | 6 | копия ui-kit и её происхождение |
| `web/src/styles/tokens.css` | 6 | тема |
| `web/src/test/setup.ts`, `web/src/test/gates/*.test.ts` | 6, 7 | гейты: токены, импорт, цвет, кириллица, коды ошибок |
| `web/src/i18n/ru.ts`, `web/src/i18n/t.ts` | 7–13 | строки; `t`, `tp` |
| `web/src/lib/format.ts` | 7 | `parseKopecks`, `formatRub`, `formatDate`, `formatPercent` |
| `web/src/api/client.ts`, `web/src/api/use-api.ts` | 7 | клиент, `ApiError`, `useApi` |
| `web/src/auth/*` | 7 | сессия, вход, `RequireRole` |
| `web/src/app/*` | 7 | маршруты, оболочка, `ShopDateProvider` |
| `web/src/components/*` | 7–9 | `tabs`, `status-badge`, `table`, `tooltip`, `block` |
| `web/src/morning/*`, `web/src/decisions/*` | 8 | «Утро», решения |
| `web/src/orders/*` | 9–11 | список, карточка, экономика, лента, формы |
| `web/src/orders/gantt-geometry.ts`, `web/src/orders/section-gantt.tsx` | 10 | раскладка (`ganttTimeline`, `ganttMoney`) и рисовальщик `SectionGantt` |
| `web/src/money/*` | 12 | «Деньги» |
| `web/src/settings/*` | 13 | «Настройки» |

Счёт тестов pytest: 627 → 635 → 644 → 658 → 668 → 684 → 688 → 690 → 695 → 699 → 700 → 704 → 711 → 718.
Счёт тестов vitest: 0 (Task 1–5) → 8 → 27 → 41 → 53 → 67 → 77 → 91 → 102.

### Task 1: Старый долг API и `GET /shop` (D12, D14)

**Files:**
- Modify: `src/bulat/errors.py`, `src/bulat/services/settings.py`, `src/bulat/services/reports.py`, `src/bulat/api/serialize.py`, `src/bulat/api/routers/settings.py`
- Modify: `tests/test_api.py`, если там проверяется `workdays_mask` в ответе маршрута (ответ сервиса и модель не меняются)
- Test: `tests/test_api_debt.py` (новый)

**Interfaces:**
- Consumes: `mask_to_workdays(mask) -> set[int]` (`bulat.workcal`), `get_shop(s)`, `_local_date(value, timezone)` (`services/reports.py`).
- Produces:
  - `class StartedOnInFuture(BulatError)`: `code = "started_on_in_future"`, `http_status = 422`.
  - `set_started_on(s, actor, started_on, *, now: datetime | None = None) -> ShopSettings`:
    - дата цеха = `now` (по умолчанию текущее UTC) в часовом поясе цеха;
    - `started_on` позже даты цеха → `StartedOnInFuture(detail={"today": <ISO>})`, журнал не пишется.
  - `section_payload(section) -> dict` — `entity(section)` без `workdays_mask` и с `"workdays": sorted(mask_to_workdays(mask))`. Его отдают `GET /sections` и `POST /sections`.
  - `shop_payload(shop) -> dict` — `{"name", "timezone", "country", "currency", "unpaid_breaks", "started_on", "decision_ttl_days"}`.
  - `GET /shop` (`HUMAN_READ`) → `shop_payload`. Цеха нет → 404 `not_found`.
  - `sections_load` выбирает участки с `ORDER BY Section.position, Section.id`. Ключи словаря и JSON `/sections/load` идут в порядке цеха. Участок без часов, как и раньше, — строка нулей.

- [ ] **Step 1: Падающие тесты** — `tests/test_api_debt.py`, данные через фабрики:
  - `test_get_sections_workdays_list` — участок с `workdays={0, 1, 2, 3, 4, 5}`: `body[0]["workdays"] == [0, 1, 2, 3, 4, 5]`.
  - `test_get_sections_no_mask_field` — `"workdays_mask" not in body[0]`. Ответ `POST /sections` тоже без маски и содержит `"workdays": [0, 1, 2, 3, 4]`.
  - `test_sections_load_reverse_insertion_same` — участки «Резка» (position 1), «Сборка» (2), «Покраска» (3) создаются в обратном порядке. Ключи `/sections/load?from=2026-11-02&to=2026-11-06` идут как `[резка.id, сборка.id, покраска.id]`.
  - `test_morning_load_reverse_insertion_same` — тот же набор: `[row["section"] for row in morning["load"]] == ["Резка", "Сборка", "Покраска"]`. В строке загрузки сводки — имя участка, `section_id` там нет: сводку читает агент.
  - `test_started_on_future_422`:
    - цех в `Europe/Moscow`, часы сервиса подменены monkeypatch'ем на `now` = 2026-11-03T21:30Z (в цехе уже 4 ноября);
    - `PUT /shop/started-on {"started_on": "2026-11-05"}` → `(422, {"error": "started_on_in_future", "detail": {"today": "2026-11-04"}})`.
  - `test_started_on_today_ok` — при том же `now` дата `"2026-11-04"` → 200, журнал `shop.started_on` записан.
  - `test_get_shop_fields` — `make_shop`: `set(body) == {"name", "timezone", "country", "currency", "unpaid_breaks", "started_on", "decision_ttl_days"}`, `body["decision_ttl_days"] == 30`.
  - `test_get_shop_agent_403` — `agent_client().get("/api/v1/shop")` → `(403, {"error": "humans_only"})`.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_api_debt.py -q` → FAIL.
- [ ] **Step 3: Реализация** — ошибка, проверка даты, два помощника сериализации, маршрут, ORDER BY.
  - Остальные списки, которые читает кабина, уже упорядочены; правка не нужна. Контроллер сверил это 2026-11-03 поиском `order_by` по роутерам и сервисам:
    - `/accounts` — `name`; `/orders` — `number`; `/sections` — `position`;
    - `/holidays` — `day`; `/coefficients` — `valid_from`; `/workers` — `personnel_no`;
    - `/allocation-rules` — `position, id`; `/operations` — `day, created_at, id`; `/invoices` — `issued_on`, номер, `id`;
    - `/decisions` — `created_at DESC, id`; `/orders/{order_id}/payment-stages` — `position`.
- [ ] **Step 4: Полный прогон** — `uv run --offline pytest -q` → Expected: 635 passed.
- [ ] **Step 5: Коммит (контроллер)** — `src/bulat/errors.py src/bulat/services/settings.py src/bulat/services/reports.py src/bulat/api/serialize.py src/bulat/api/routers/settings.py tests/test_api_debt.py` и поправленные старые тесты; сообщение `fix(api): workdays списком, порядок участков в загрузке, started_on_in_future, GET /shop (D12)`.

### Task 2: Справочные списки для кабины (D10 п. 3)

**Files:**
- Modify: `src/bulat/api/routers/settings.py`, `src/bulat/api/routers/money.py`, `src/bulat/api/routers/orders.py`
- Test: `tests/test_api_lists.py` (новый)

**Interfaces:**
- Consumes: модели `LegalEntity`, `Counterparty`, `MoneyStatement`, `PieceRate`, `PayRate`, `OrderSection`, `OrderCostLine`; `entity(obj)`.
- Produces — все маршруты `HUMAN_READ`; если родителя нет → 404 `not_found`:

| Маршрут | Ответ | Порядок |
|---|---|---|
| `GET /legal-entities` | `list[entity(LegalEntity)]` | `name, id` |
| `GET /counterparties` | `list[entity(Counterparty)]` | `name, id` |
| `GET /accounts/{account_id}/statements` | `list[{"id", "account_id", "period_start", "period_end", "source_doc", "created_at"}]` | `period_start DESC, created_at DESC, id` |
| `GET /sections/{section_id}/piece-rates` | `list[{"id", "valid_from", "unit", "rate"}]` | `valid_from DESC` |
| `GET /workers/{worker_id}/pay-rates` | `list[{"id", "valid_from", "scheme", "amount"}]` | `valid_from DESC` |
| `GET /orders/{order_id}/sections` | `list[{"section_id", "position", "norm_hours", "planned_rate", "planned_quantity", "unit", "planned_start", "planned_end", "completed_at"}]` | `position` |
| `GET /orders/{order_id}/cost-lines` | `list[{"id", "kind", "amount", "note"}]` | `kind, amount, id` |

  Форма `/orders/{order_id}/sections` и `/cost-lines` совпадает с телом соответствующего `PUT`, плюс поля только для чтения (`completed_at`, `id`, `note`). Форма правки отправляет прочитанное назад без переименований, сняв поля только для чтения: модели ввода `PUT` запрещают лишние поля (`extra="forbid"`).

- [ ] **Step 1: Падающие тесты** — `tests/test_api_lists.py`:
  - `test_list_legal_entities` — два юрлица, «ООО Альфа-Демо» и «ИП Демо», ИНН с `00`: `[r["name"] for r in body] == ["ИП Демо", "ООО Альфа-Демо"]`.
  - `test_list_counterparties` — то же для контрагентов; поле `tax_id` присутствует.
  - `test_list_statements_by_account` — две выписки счёта (ноябрь и октябрь) и одна выписка чужого счёта: `len(body) == 2`, `body[0]["period_start"] == "2026-11-01"`.
  - `test_list_piece_rates` — две расценки: `[r["valid_from"] for r in body] == ["2026-11-01", "2026-10-01"]`.
  - `test_list_pay_rates` — то же для ставок, `body[0]["scheme"] == "hourly"`.
  - `test_list_order_sections` — `make_worked_example`: позиции в ответе равны `sorted(...)` самих себя. `PUT /orders/{id}/sections` с прочитанным телом без полей только для чтения → 200, повторное чтение даёт тот же ответ.
  - `test_list_order_cost_lines` — две строки `materials` и одна `logistics`: `[r["kind"] for r in body] == ["logistics", "materials", "materials"]`.
  - `test_lists_unknown_parent_404` — случайный UUID в каждом из пяти маршрутов с родителем → `(404, {"error": "not_found"})`.
  - `test_new_lists_human_only` — агент на каждом из семи путей получает `(403, {"error": "humans_only"})`. `test_route_completeness` зелёный без правки списков.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_api_lists.py -q` → FAIL (маршрутов нет, 404).
- [ ] **Step 3: Реализация** — семь маршрутов, запросы с ORDER BY из таблицы.
- [ ] **Step 4: Полный прогон** — `uv run --offline pytest -q` → Expected: 644 passed.
- [ ] **Step 5: Коммит (контроллер)** — `src/bulat/api/routers/settings.py src/bulat/api/routers/money.py src/bulat/api/routers/orders.py tests/test_api_lists.py`; сообщение `feat(api): справочные списки для кабины (D10)`.

### Task 3: Сводка заказов `/reports/orders` и лента `/orders/{order_id}/feed` (D10 п. 1–2)

**Files:**
- Modify: `src/bulat/services/reports.py`, `src/bulat/services/summary.py`, `src/bulat/api/routers/reports.py`, `src/bulat/api/routers/orders.py`
- Create: `src/bulat/services/feed.py`
- Test: `tests/test_orders_report.py`, `tests/test_order_feed.py` (новые)

**Interfaces:**
- Consumes: `order_economics_on(s, order_id, on) -> OrderEconomics`, `BulatError.code`, `ACTIONS[name].title`; модели `Decision`, `JournalEntry`, `Invoice`, `PaymentStage`, `MoneyAllocation`, `Outbox`.
- Produces:
  - `going_negative(order: Order, economics: OrderEconomics) -> bool`:
    - значение — `order.status == OrderStatus.ACTIVE and economics.margin_forecast < 0`;
    - `morning_summary` считает плитку через этот предикат: плитка = число `True` по активным заказам;
    - поведение плитки не меняется.
  - `orders_report(s, on: date) -> list[dict]` и маршрут `GET /reports/orders?on=` (`HUMAN_READ`; без `on` — дата цеха, как у `/economics`).
    - Строка: `{"id", "number", "title", "status", "client", "price_net", "estimate_total", "fact_total", "forecast_total", "margin_estimate", "margin_forecast", "going_negative", "sections": [{"section_id", "name", "state", "overspent"}], "economics_error"}`.
    - `client` — имя контрагента.
    - `overspent` — `fact is not None and fact.total > estimate.total`.
    - `economics_error` — обычно `None`. При `BulatError` из экономики:
      - в поле пишется её `code`;
      - суммы, `margin_*` и `sections[*].state` — `None`; `overspent` и `going_negative` — `False`;
      - `sections` берутся из плана заказа по `position`.
    - Порядок: сначала `active`, потом `draft`, потом `closed`, внутри группы — по `number`.
    - Параметров отбора, кроме `on`, нет: статус и `going_negative` фильтрует кабина (D9).
  - `order_feed(s, order_id: UUID, *, limit: int) -> list[dict]` и маршрут `GET /orders/{order_id}/feed?limit=50` (`HUMAN_READ`).
    - `limit` от 1 до 200, иначе 422 `invalid_request`; нет заказа → 404.
    - Элемент: `{"kind": "decision" | "journal", "at", "actor", "action", "title", "status", "decision_id", "entity", "entity_id"}`. `before` и `after` не отдаются.
    - `title` — `ACTIONS[action].title`, если действие есть в реестре, иначе имя действия.
    - У решения: `at = created_at`, `actor = proposed_by`, `entity` и `entity_id` — `None`.
    - У записи журнала `status` и `decision_id` — `None`.

  **Правило отбора ленты** (одно место — `services/feed.py`):

  ```text
  inv  = id счетов заказа (Invoice.order_id = :order)
  stg  = id этапов заказа
  ops  = id операций, у которых есть строка разнесения с order_id = :order или invoice_id ∈ inv
  outb = id строк outbox с invoice_id ∈ inv

  решения: payload->>'order_id' = :order
        OR payload->>'invoice_id' ∈ inv
        OR payload->>'payment_stage_id' ∈ stg
        OR payload->>'operation_id' ∈ ops

  журнал:  action NOT LIKE 'decision.%'      -- решение уже в ленте своим элементом
     AND ( (entity = 'orders' AND entity_id = :order)
        OR (entity IN ('order_sections', 'order_cost_lines', 'payment_stages', 'order_costs',
                       'invoices', 'money_allocations')
            AND (after->>'order_id' = :order OR before->>'order_id' = :order))
        OR (entity IN ('money_allocations', 'outbox')
            AND (after->>'invoice_id' ∈ inv OR before->>'invoice_id' ∈ inv))
        OR (entity = 'outbox' AND entity_id ∈ outb) )

  порядок: сначала решения со status = 'pending' (created_at DESC, id);
           затем всё остальное слиянием по at DESC, затем kind, затем id;
  limit применяется к итоговому списку.
  ```

  Строитель тестом проверяет, что журнал пишет `order_id` и `invoice_id` в `before`/`after` строкой UUID. Если формат другой, сравнение переводится на `::text` в выражении; журнал не правится.

- [ ] **Step 1: Падающие тесты.**
  - `tests/test_orders_report.py`:
    - `test_orders_report_fields` — `make_worked_example`: `set(body[0])` равно 14 ключам строки выше; `set(body[0]["sections"][0]) == {"section_id", "name", "state", "overspent"}`.
    - `test_orders_report_order` — заказы `T-3` closed, `T-1` draft, `T-2` active, `T-4` active: `[r["number"] for r in body] == ["T-2", "T-4", "T-1", "T-3"]`.
    - `test_orders_report_going_negative_matches_morning` — два активных заказа, у одного прогноз маржи ниже нуля. `sum(r["going_negative"] for r in body)` равна значению плитки в `/reports/morning` и равна 1. Ключ плитки строитель берёт из ответа сводки.
    - `test_orders_report_economics_error` — участок без ставки:
      - строка содержит `{"economics_error": "no_effective_rate", "fact_total": None, "going_negative": False}`;
      - остальные строки целы, ответ 200.
    - `test_orders_report_sections_overspent` — факт участка 1 300,00 при смете 1 000,00 → `overspent is True`. Участок без табеля → `overspent is False`, `state == "not_started"`.
    - `test_orders_report_client_name` — `body[0]["client"] == "ООО Покупатель-Демо"`.
    - `test_orders_report_human_only` — агент → `(403, {"error": "humans_only"})`.
  - `tests/test_order_feed.py`:
    - `test_feed_decision_by_order_id` — решение агента `invoice.create` с `payload.order_id` заказа даёт один элемент: `kind == "decision"`, `status == "pending"`, `title == ACTIONS["invoice.create"].title`.
    - `test_feed_decision_by_invoice_and_operation` — в ленту попадают:
      - решение `invoice.issue` по счёту заказа;
      - решение `operation.allocate` по операции, разнесённой на заказ.
    - `test_feed_journal_children_incl_deleted` — после двух `PUT /orders/{id}/sections` в ленте есть запись журнала `order_sections` об удалении (только `before`).
    - `test_feed_excludes_other_order` — решения и журнал второго заказа в ленту первого не попадают: `{i["decision_id"] for i in feed if i["kind"] == "decision"} == {d1}`.
    - `test_feed_pending_first_then_newest` — `pending` от 2026-11-01 идёт раньше журнала от 2026-11-03; остальное — по убыванию `at`.
    - `test_feed_limit_bounds` — `limit=0` и `limit=201` → 422 `invalid_request`; `limit=1` → один элемент.
    - `test_feed_no_before_after` — у каждого элемента `set(item) == {"kind", "at", "actor", "action", "title", "status", "decision_id", "entity", "entity_id"}`.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_orders_report.py tests/test_order_feed.py -q` → FAIL.
- [ ] **Step 3: Реализация** — предикат, сводка, лента, два маршрута; `morning_summary` переходит на `going_negative`.
- [ ] **Step 4: Полный прогон** — `uv run --offline pytest -q` → Expected: 658 passed.
- [ ] **Step 5: Коммит (контроллер)** — `src/bulat/services/reports.py src/bulat/services/summary.py src/bulat/services/feed.py src/bulat/api/routers/reports.py src/bulat/api/routers/orders.py tests/test_orders_report.py tests/test_order_feed.py`; сообщение `feat(reports): сводка заказов и лента заказа для кабины (D10)`.

### Task 4: Раздача кабины ядром и `BULAT_WEB_DIST` (D4)

**Files:**
- Create: `src/bulat/api/web.py`
- Modify: `src/bulat/api/app.py`, `src/bulat/cli.py`
- Test: `tests/test_web_serving.py` (новый)

**Interfaces:**
- Consumes: `create_app(session_factory=None)`, обработчик `HTTPException` (404 → `{"error": "not_found"}`).
- Produces:
  - `create_app(session_factory=None, web_dist: Path | None = None) -> FastAPI`.
  - `CSP: str` в `bulat.api.web` — ровно:

    ```text
    default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'
    ```

    `'unsafe-inline'` в `style-src` нужен атрибутам `style` (ширины полос графика). Скриптов inline нет.
  - `SecurityHeadersMiddleware` ставит на **каждый** ответ, включая API и ошибки: `Content-Security-Policy: <CSP>`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`. Работает и без `web_dist`.
  - `mount_web(app, web_dist: Path) -> None`:
    - Starlette `Route("/{path:path}", methods=["GET", "HEAD"])` через `app.add_route`, после всех роутеров API. Это не `APIRoute`, поэтому `test_route_completeness` его не видит.
    - Путь начинается с `api/` → JSON 404 `{"error": "not_found"}`.
    - Путь начинается с `assets/` → файл из `web_dist / "assets"` с `Cache-Control: public, max-age=31536000, immutable`. Разрешённый путь вне `web_dist/assets` (`..`, абсолютный, обратный слэш) или отсутствующий файл → 404 `{"error": "not_found"}`.
    - Любой другой путь → `web_dist / "index.html"` с `Cache-Control: no-cache`.
  - `check_web_dist(path: Path) -> str | None` — `None`, если `path / "index.html"` — файл; иначе текст ошибки `BULAT_WEB_DIST: no index.html in <path>`.
  - `bulat serve`:
    - читает `BULAT_WEB_DIST`;
    - задан и `check_web_dist` вернул ошибку → строка в stderr и exit 2 до старта uvicorn;
    - задан и в порядке → `create_app(web_dist=Path(value))`;
    - не задан → `create_app()`, как раньше.

- [ ] **Step 1: Падающие тесты** — `tests/test_web_serving.py`. Фикстура `web_client(tmp_path, session)` создаёт `dist/index.html` (`<!doctype html><div id="root"></div>`) и `dist/assets/app-1a2b.js` и строит `create_app(lambda: session, web_dist=tmp_path / "dist")`.
  - `test_api_only_without_dist` — фикстура `client`: `GET /orders/1` (не API) → 404, тело `{"error": "not_found"}`; маршрутов `Route` с `{path:path}` в приложении нет.
  - `test_index_fallback_no_cache` — `GET /orders/123` → 200, `"id=\"root\"" in r.text`, `r.headers["cache-control"] == "no-cache"`.
  - `test_assets_immutable` — `GET /assets/app-1a2b.js` → 200, `r.headers["cache-control"] == "public, max-age=31536000, immutable"`.
  - `test_unknown_api_json_404` — `GET /api/v1/nope` → `(404, {"error": "not_found"})`, `content-type` начинается с `application/json`.
  - `test_assets_path_traversal_404` — `GET /assets/..%2Findex.html`, `GET /assets/%2e%2e/%2e%2e/pyproject.toml` и `GET /assets/..%5cindex.html` → 404 JSON `not_found`. Контроллер замерил: `TestClient` передаёт эти пути серверу без нормализации (`path_params["path"]` — `assets/../index.html`, `assets/../../pyproject.toml`, `assets/..\index.html`). Голое `/assets/../index.html` клиент схлопывает сам, поэтому тест его не берёт.
  - `test_csp_exact` — `r.headers["content-security-policy"] == CSP`, и `CSP` побайтно равен строке из Interfaces.
  - `test_security_headers_on_api_and_index` — у `GET /api/v1/auth/me` без токена (401), у `/` и у `/assets/...` есть все три заголовка: `x-content-type-options == "nosniff"`, `referrer-policy == "no-referrer"`.
  - `test_route_completeness_with_web_dist` — на `web_client` отбор `iter_route_contexts(...)` по `APIRoute` даёт те же пути, что на `client`.
  - `test_serve_bad_web_dist_exit_2` — `BULAT_DATABASE_URL` задан, `BULAT_WEB_DIST` — пустой `tmp_path`, `uvicorn.run` подменён. `main(["serve"]) == 2`; в stderr строка с `BULAT_WEB_DIST`; `uvicorn.run` не вызван.
  - `test_serve_web_dist_passes_to_app` — каталог с `index.html`, `uvicorn.run` подменён и пишет приложение: у него есть маршрут `{path:path}`.
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_web_serving.py -q` → FAIL.
- [ ] **Step 3: Реализация** — `web.py` (CSP, middleware, `mount_web`, `check_web_dist`), подключение в `create_app`, ветка `serve`. Разрешение пути — `(assets / rel).resolve()` и проверка `is_relative_to(assets.resolve())`.
- [ ] **Step 4: Полный прогон** — `uv run --offline pytest -q` → Expected: 668 passed.
- [ ] **Step 5: Коммит (контроллер)** — `src/bulat/api/web.py src/bulat/api/app.py src/bulat/cli.py tests/test_web_serving.py`; сообщение `feat(api): раздача кабины, заголовки безопасности и BULAT_WEB_DIST (D4)`.

### Task 5: SPDX в `is_denied` и чтение lock'а npm (D15)

**Files:**
- Modify: `src/bulat/sbom.py`, `src/bulat/cli.py` (`sbom --write` берёт lock, если он есть по пути `web/package-lock.json` от корня репозитория; путь — аргумент `--npm-lock`, по умолчанию этот)
- Modify: `tests/test_licenses.py`
- Test: фикстура lock'а в `tests/data/npm-lock-sample.json` (новая)

**Interfaces:**
- Consumes: `DistInfo(name, version, license)`, `runtime_distributions()`.
- Produces:
  - `is_denied(license: str) -> bool | None`. Разбор (тело — только здесь):

    ```python
    OPERATORS = ("AND", "OR", "WITH")          # только заглавные: "or later" и "with" в классификаторах — прежний путь

    def is_denied(license: str) -> bool | None:
        text = license.strip()
        if not text or text == "UNLICENSED" or text.startswith("SEE LICENSE IN"):
            return None                         # неизвестно — fail-closed, пропуск только через OVERRIDES
        tokens = re.findall(r"\(|\)|[^\s()]+", text)
        if not ({"(", ")"} & set(tokens) or set(OPERATORS) & set(tokens)):
            return _legacy(text)                # прежняя классификация одной строки, без изменений
        try:
            value, rest = _or(tokens)
        except _Malformed:
            return None
        return None if rest else value

    # грамматика: or := and ("OR" and)* ; and := with ("AND" with)* ; with := atom ("WITH" ID)? ; atom := ID | "(" or ")"
    # OR:   любая часть False → False; иначе любая None → None; иначе True
    # AND:  любая часть True → True;  иначе любая None → None; иначе False
    # WITH: значение базовой лицензии, исключение не смягчает и не ужесточает
    # ID:   _legacy(id); "UNLICENSED" и пустой ID → None
    ```

    `_legacy` — нынешнее тело функции, вынесенное как есть: пустая строка → `None`; LGPL / Lesser / Library → `False`; AGPL / Affero / GPL / «General Public License» → `True`; прочее → `False`.
  - `npm_distributions(lock_path: Path) -> list[DistInfo]`:
    - читает `packages` lock'а v3;
    - пропускает корень `""`, записи с `"dev": true` и ссылки `"link": true`;
    - каталожные записи `file:` (`vendor/desops-ui-kit`) берёт по полю `name`;
    - имя — поле `name` или хвост ключа после последнего `node_modules/`;
    - лицензия — поле `license` (строка) или `""`;
    - дубли по `(name, version)` схлопываются, сортировка по `name`, затем `version`.
  - `render_sbom(dists: list[DistInfo], npm: list[DistInfo] | None = None) -> str` — прежняя таблица и, если `npm` передан, раздел `## Кабина (npm)` с колонками «Пакет | Версия | Лицензия».
  - `OVERRIDES: dict[str, str]` в `tests/test_licenses.py` не меняет смысла: имя → лицензия, сверенная по репозиторию пакета (URL — в комментарии). `test_runtime_licenses_allowed` не меняется.
  - `OWN_CODE: dict[str, str]` там же — имя → причина пропуска собственного кода без поля `license`.
  - `NPM_ALLOWED = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD"}` и `_allowed(d: DistInfo) -> bool` там же:
    - `True`, если `d.name in OWN_CODE`;
    - иначе `lic = OVERRIDES.get(d.name, d.license)`: `True`, если `is_denied(lic) is False` и хотя бы один SPDX-идентификатор `lic` входит в `NPM_ALLOWED`;
    - иначе `False`.
    Task 6 берёт их готовыми.

- [ ] **Step 1: Падающие тесты** — `tests/test_licenses.py`:
  - Новые случаи `test_is_denied` (параметры `(license, expected)`):
    - `("MIT AND Apache-2.0", False)`, `("MIT AND GPL-3.0-only", True)`, `("MIT OR GPL-3.0-only", False)`;
    - `("GPL-2.0-only OR AGPL-3.0-only", True)`, `("GPL-2.0-only WITH Classpath-exception-2.0", True)`, `("Apache-2.0 WITH LLVM-exception", False)`;
    - `("(MIT OR Apache-2.0) AND BSD-3-Clause", False)`, `("UNLICENSED", None)`, `("SEE LICENSE IN LICENSE.md", None)`;
    - `("(MIT", None)`, `("LGPL-3.0-or-later", False)`, `("0BSD", False)`.
  - Прежние случаи (классификаторы, `"GNU General Public License v3 or later with GCC Runtime Library Exception"` → `True`, `""` → `None`) не меняются.
  - `test_npm_distributions_skips_dev_and_links` — на `tests/data/npm-lock-sample.json`: `[d.name for d in dists] == ["@desops/ui-kit", "react", "react-dom"]`. `vite` (`dev: true`) и ссылка `node_modules/@desops/ui-kit` в список не входят.
  - `test_npm_distributions_license_empty` — запись без `license` даёт `DistInfo(..., license="")`, `is_denied("") is None`.
  - `test_render_sbom_two_tables` — `"## Кабина (npm)" in text`; строка `| react | 19.0.0 | MIT |` есть; без `npm` раздела нет.
  - `test_unknown_license_needs_override` — для `DistInfo("x", "1.0.0", "UNLICENSED")` помощник `_allowed(d)` (его же берёт `test_npm_licenses_allowed` Task 6) даёт `False` без записи и `True` с `OVERRIDES["x"] = "MIT"` (monkeypatch словаря).
- [ ] **Step 2: Прогон падающих** — `uv run --offline pytest tests/test_licenses.py -q` → FAIL (новые случаи и функции).
- [ ] **Step 3: Реализация** — разборщик, `npm_distributions`, второй раздел `render_sbom`, флаг `--npm-lock` в CLI. `test_sbom_is_current` пока сравнивает только первую таблицу: lock'а ещё нет, `docs/sbom.md` не меняется. Без lock'а `sbom --write` пишет одну таблицу.
- [ ] **Step 4: Полный прогон** — `uv run --offline pytest -q` → Expected: 684 passed.
- [ ] **Step 5: Коммит (контроллер)** — `src/bulat/sbom.py src/bulat/cli.py tests/test_licenses.py tests/data/npm-lock-sample.json`; сообщение `feat(sbom): разбор SPDX в is_denied и чтение lock'а npm (D15)`.

### Task 6: Каркас `web/`, вендорная копия ui-kit, тема и SBOM npm (D1, D2, D3, D15, D16, D17)

**Files:**
- Create: `web/package.json`, `web/package-lock.json`, `web/vite.config.ts`, `web/tsconfig.json`, `web/index.html`, `web/src/main.tsx` (монтирует пустой корень; экраны — с Task 7), `web/src/styles/tokens.css`, `web/src/test/setup.ts`
- Create: `web/scripts/sync-desops-kit.mjs`, `web/scripts/check-dist.mjs`, `web/vendor/desops-ui-kit/**` (результат первого прогона скрипта), `web/vendor/README.md`
- Create: `web/src/test/gates/tokens.test.ts`, `web/src/test/gates/imports.test.ts`, `web/src/test/gates/color.test.ts`, `web/scripts/sync-desops-kit.test.ts`, `web/scripts/check-dist.test.ts`
- Create: `tests/test_web_package.py`
- Modify: `tests/test_licenses.py` (`OVERRIDES`, `test_npm_licenses_allowed`, `test_sbom_is_current` с двумя таблицами), `docs/sbom.md`, `.gitignore`, `README.md`, `AGENTS.md`, `logs/desops.log`

**Interfaces:**
- Consumes: `npm_distributions`, `render_sbom`, `is_denied`, `_allowed`, `NPM_ALLOWED`, `OWN_CODE` (Task 5); исходник ui-kit (путь даёт контроллер аргументом скрипта); `DESIGN.md` (блок `overrides`).
- Produces:
  - `web/package.json`:
    - `"private": true`, `"type": "module"`, `"engines": {"node": ">=22"}`;
    - `dependencies` — `react`, `react-dom`, `react-router`, `lucide-react`, `"@desops/ui-kit": "file:./vendor/desops-ui-kit"`;
    - `devDependencies` — `vite`, `@vitejs/plugin-react`, `typescript`, `tailwindcss`, `@tailwindcss/vite`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/user-event`, `@types/react`, `@types/react-dom`, `@types/node`;
    - все версии точные; `react`, `react-dom` и `lucide-react` — внутри диапазонов `package.json` вендорной копии, чтобы в сборке была одна копия каждого;
    - зависимости ui-kit (в том числе MUI и emotion) ставятся вместе с копией и честно попадают в SBOM, хотя кабина их не импортирует; в сборку их не пускает гейт импорта;
    - скрипты:
      - `"dev": "vite"`;
      - `"build": "tsc --noEmit && vite build && node scripts/check-dist.mjs dist"`;
      - `"typecheck": "tsc --noEmit"`;
      - `"test": "vitest run"`;
      - `"sync-kit": "node scripts/sync-desops-kit.mjs"`.
  - `web/vite.config.ts`:
    - плагины `react()` и `tailwindcss()`;
    - `resolve.dedupe: ["react", "react-dom"]`;
    - `server.proxy: {"/api": "http://127.0.0.1:8000"}`;
    - `build.outDir: "dist"`, `build.assetsDir: "assets"`;
    - `test: {environment: "jsdom", setupFiles: ["src/test/setup.ts"]}`.
  - `web/tsconfig.json` — `"strict": true`, `"noUncheckedIndexedAccess": true`, `"jsx": "react-jsx"`.
  - `syncKit(src: string, dest: string): Promise<{copied: string[]}>` — экспорт из `sync-desops-kit.mjs`:
    - список `KIT_ENTRIES = ["components", "hooks", "lib", "index.ts", "globals.css", "tailwind-theme.ts", "tailwind.config.ts", "package.json"]`;
    - пропуск `node_modules`, `package-lock.json`, `*.test.*`, `__tests__`;
    - копия в `dest + ".tmp-<pid>"`; если какого-то элемента списка нет в `src` — ошибка `kit_entry_missing:<имя>`, временный каталог удаляется, `dest` не тронут;
    - иначе `dest` переименовывается в `.old`, временный — в `dest`, `.old` удаляется.
    - CLI: `node scripts/sync-desops-kit.mjs <src>` → `dest = vendor/desops-ui-kit`, код выхода 1 при ошибке.
  - `checkDist(files: {path: string, text: string}[]): string[]` — экспорт из `check-dist.mjs`, список нарушений:
    - в `.html` атрибут `src=`/`href=` со значением, начинающимся с `http:`, `https:` или `//` → `external_ref:<файл>:<значение>`;
    - в `.css` `url(` с `http`/`//` и `@import` с `http`/`//` → `external_ref:...`;
    - в собранном CSS нет одного из классов `REQUIRED_CLASSES = [".bg-primary", ".text-on-primary", ".bg-surface-variant", ".text-on-surface", ".bg-error\\/10", ".bg-black\\/80", ".bg-background", ".text-text-primary"]` → `missing_class:<класс>`;
    - CLI печатает нарушения и выходит с 1, если список не пуст.
  - `web/src/styles/tokens.css`:

    ```css
    @import "tailwindcss";
    @source "../";
    @source "../../vendor/desops-ui-kit/components";
    @theme {
      --color-*: initial;
      /* все overrides из DESIGN.md, имя в имя, значение в значение; --color-black входит в overrides */
      --font-sans: "Segoe UI", system-ui, -apple-system, sans-serif;
      --font-mono: ui-monospace, "Cascadia Mono", Consolas, monospace;
    }
    ```

    `transparent`, `current` и `inherit` в Tailwind 4 — статические значения, не тема, и `initial` их не снимает. `white` снят, кабина его не использует; гейт цвета ловит hex.
  - `web/vendor/README.md` — источник (репо лаборатории, коммит `7d4f9f000`, 2026-10-28), команда обновления `npm --prefix web run sync-kit -- <путь к исходнику>`, перечень используемых и неиспользуемых компонентов (D2).
  - `OWN_CODE["@desops/ui-kit"] = "собственный код лаборатории, вендорная копия; лицензию поставки выбирает владелец до плана 7"`.
  - `.gitignore` получает строку `node_modules/`.
  - `README.md` получает раздел «Кабина»: сборка, `BULAT_WEB_DIST`, разработка с прокси, обновление ui-kit, проверка.
  - `AGENTS.md`: строка проверки становится такой — `uv run pytest -q`, затем `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build`.

- [ ] **Step 1: Падающие тесты.**
  - `tests/test_web_package.py`:
    - `test_lock_has_linux_bindings` — для каждого ключа `packages`, содержащего `win32-x64`, есть ключ, где `win32-x64-msvc` заменено на `linux-x64-gnu` или `win32-x64` на `linux-x64`.
    - `test_web_package_exact_versions` — ни одна версия `dependencies`/`devDependencies`, кроме `file:`, не начинается с `^`, `~`, `>`, `<`, `*` и не равна `latest`.
    - `test_web_engines_node` — `package["engines"] == {"node": ">=22"}`.
  - `tests/test_licenses.py`: `test_npm_licenses_allowed` — каждый `npm_distributions(web/package-lock.json)` проходит `_allowed`; в списке есть `@desops/ui-kit`; в `OVERRIDES` и `OWN_CODE` нет ключей, которых нет ни в одном из двух замыканий (Python и npm).
  - vitest:
    - `sync-desops-kit.test.ts`: `sync copies kit entries and skips tests` (в `dest` есть `components/button.tsx`, нет `components/button.test.tsx`, нет `node_modules`); `sync aborts without replacing on missing file` (в `src` нет `lib`: ошибка `kit_entry_missing:lib`, старый `dest/marker.txt` на месте, временных каталогов нет).
    - `tokens.test.ts`: `tokens match DESIGN.md overrides both ways` — множества пар `(имя, значение)` из `@theme` (кроме `--font-*` и строки `--color-*: initial`) и из блока `overrides` `DESIGN.md` равны.
    - `imports.test.ts`: `imports are per component` — ни один файл `web/src` не содержит `from "@desops/ui-kit"` (корень); `from "@desops/ui-kit/components/data-table"`, `material-theme-provider`, `theme-provider`, `theme-toggle` тоже запрещены.
    - `color.test.ts`: `hex and rgb only in tokens.css` — регулярка `/#[0-9a-fA-F]{3,8}\b|rgba?\(/` не находится в `web/src/**/*.{ts,tsx,css}`, кроме `styles/tokens.css`.
    - `check-dist.test.ts`: `flags external script` (`<script src="https://x/y.js">` → `["external_ref:index.html:https://x/y.js", ...]`); `flags url(http) in css` (`a{background:url(http://x/a.png)}` даёт нарушение, `url(data:...)` — нет); `flags missing material class` (CSS без `.bg-primary` → `missing_class:.bg-primary`).
- [ ] **Step 2: Прогон падающих** — каждая команда отдельно:

  ```bash
  uv run --offline pytest tests/test_web_package.py tests/test_licenses.py -q
  npm --prefix web test
  ```

  Expected: FAIL (нет файлов). Первый `npm --prefix web test` возможен только после Step 3 (установка); Step 2 для vitest — прогон сразу после установки, до кода скриптов и токенов.
- [ ] **Step 3: Реализация.**
  1. Положить `package.json`, затем `npm --prefix web install --package-lock-only --ignore-scripts`: lock получит нативные сборки всех платформ, включая linux-x64.
  2. `npm --prefix web ci`.
  3. `npm --prefix web run sync-kit -- <путь от контроллера>` — копия ui-kit, `vendor/README.md`.
  4. `tokens.css`, `check-dist.mjs`, гейты.
  5. `uv run bulat sbom --write` — `docs/sbom.md` с двумя таблицами.
  6. `.gitignore`, `README.md`, `AGENTS.md`.
  7. Строка `logs/desops.log`: `<дата прогона> plan5-task6: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно, из корня:

  ```bash
  npm --prefix web test
  npm --prefix web run typecheck
  npm --prefix web run build
  uv run --offline pytest -q
  ```

  Затем lint-design и lint-contract командами контроллера. Expected: vitest 8 passed; typecheck и build — exit 0, `check-dist` без нарушений; pytest 688 passed; lint-design без находок.
- [ ] **Step 5: Коммит (контроллер)** — `web/package.json web/package-lock.json web/vite.config.ts web/tsconfig.json web/index.html web/src/main.tsx web/src/styles/tokens.css web/src/test/setup.ts web/src/test/gates/tokens.test.ts web/src/test/gates/imports.test.ts web/src/test/gates/color.test.ts web/scripts/sync-desops-kit.mjs web/scripts/sync-desops-kit.test.ts web/scripts/check-dist.mjs web/scripts/check-dist.test.ts web/vendor/README.md` + каталог `web/vendor/desops-ui-kit` поимённо по списку `git status` + `tests/test_web_package.py tests/test_licenses.py docs/sbom.md .gitignore README.md AGENTS.md logs/desops.log`; сообщение `feat(web): каркас кабины, вендорный ui-kit, тема и SBOM npm (D1–D3, D15)`.

### Task 7: Оболочка: i18n, деньги строкой, клиент API, вход, маршруты (D5, D6, D7)

**Files:**
- Create: `web/src/i18n/ru.ts`, `web/src/i18n/t.ts`, `web/src/lib/format.ts`, `web/src/api/client.ts`, `web/src/api/use-api.ts`, `web/src/auth/session.ts`, `web/src/auth/auth-context.tsx`, `web/src/auth/login-page.tsx`, `web/src/auth/require-role.tsx`, `web/src/app/routes.tsx`, `web/src/app/app-shell.tsx`, `web/src/app/shop-date.tsx`, `web/src/components/block.tsx`
- Create: `web/src/test/fixtures/auth-me.json`, `web/src/test/fixtures/login.json`, `web/src/test/fetch-stub.ts`
- Create: `web/src/i18n/t.test.ts`, `web/src/lib/format.test.ts`, `web/src/lib/parse-kopecks.test.ts`, `web/src/api/client.test.ts`, `web/src/auth/session.test.ts`, `web/src/auth/auth.test.tsx`, `web/src/test/gates/cyrillic.test.ts`, `web/src/test/gates/errors-gate.test.ts`
- Create: `tests/test_web_fixtures.py`
- Modify: `web/src/main.tsx`, `logs/desops.log`

**Interfaces:**
- Consumes: `POST /auth/login` → `{token, expires_at, user: {id, login, display_name, role, section_id, worker_id}}`; `POST /auth/logout` → 204; `GET /auth/me` → `{kind, login, agent_name, role, section_id, worker_id}`; `/reports/morning` (`on`), `/money/profit` (`as_of`).
- Produces:
  - `ru` — `export const ru = {...} as const`, плоские ключи (`"nav.morning"`, `"errors.not_found"`, `"orders.count_one"` …). `type MessageKey = keyof typeof ru`.
  - `t(key: MessageKey, params?: Record<string, string | number>): string` — подстановка `{name}`; параметра нет → `{name}` остаётся в тексте (видно на экране и в тесте).
  - `tp(base: string, count: number, params?): string` — ключ `` `${base}_${new Intl.PluralRules("ru").select(count)}` ``, параметр `{count}` подставляется сам.
  - `parseKopecks(value: string): bigint`:

    ```ts
    const MONEY = /^(-)?(\d+)(?:\.(\d+))?$/;
    // "1234567.89" → 123456789n; "-0.01" → -1n; "0" → 0n; "1000.5" → 100050n; "12.3400" → 1234n
    // дробная часть длиннее 2 знаков допускается, только если хвост — нули; иначе Error("money_scale")
    // не строка или не по регулярке → Error("money_format"); number на вход не принимается типом
    ```
  - `formatRub(kopecks: bigint, opts: {kopecks: boolean}): string` — группы целой части через `Intl.NumberFormat("ru-RU")` (по `bigint`), `,kk` при `kopecks: true`; знак «−» (U+2212) для отрицательных; суффикс `" ₽"`. Без копеек — округление половины от нуля в целых копейках.
  - `formatDate(iso: string): string` — `"2026-11-04"` → `Date.UTC(...)` → `Intl.DateTimeFormat("ru-RU", {timeZone: "UTC", day: "numeric", month: "long"})`; часовой пояс браузера не участвует.
  - `formatPercent(ratio: string): string` — `"0.8500"` → `"85 %"`, через целые десятитысячные.
  - `class ApiError extends Error { status: number; code: string; detail: unknown }`.
  - `apiFetch<T>(path: string, init?: RequestInit & {json?: unknown}): Promise<T>`:
    - база `/api/v1`, заголовок `Authorization: Bearer <token>` при наличии токена, `json` → тело и `Content-Type`;
    - 204 → `undefined`;
    - не 2xx → тело `{"error", "detail"?}` → `ApiError(status, error, detail)`; не JSON → `ApiError(status, "http_<status>", null)`;
    - 401 → `clearToken()`, вызов обработчика из `setUnauthorizedHandler(fn: () => void)`, затем бросок.
  - `useApi<T>(path: string | null): {loading: boolean; error: ApiError | null; data: T | null; reload: () => void}` — `path === null` — ничего не грузит; гонка устаревшего ответа отбрасывается.
  - `session.ts`: `TOKEN_KEY = "bulat.session"`, `getToken(): string | null`, `setToken(token: string): void`, `clearToken(): void` — только `sessionStorage`.
  - `AuthProvider` / `useAuth(): {me: Me | null; login(login, password): Promise<void>; logout(): Promise<void>}`.
  - `LoginPage` — форма Input+Label+Button ui-kit; ошибка — `t("errors." + code)` через `errorText`.
  - `RequireRole({roles: ("owner" | "staff")[], children})` — нет токена → `/login?next=<путь>`; роль `master` → заглушка `t("auth.master_stub")` и кнопка выхода; иная роль вне списка (staff на маршруте только для owner) → `t("errors.role_forbidden")`.
  - `errorText(error: ApiError): string` — `t("errors.<code>")`, если ключ есть; иначе `t("errors.unknown", {code})`.
  - `Block({title, state: {loading, error, data}, empty: (data) => boolean, emptyText, children})` — единая обёртка блока: загрузка, ошибка словами и кнопка повтора, пустое состояние словами.
  - `ShopDateProvider` / `useShopDate(): {on: string | null; error: ApiError | null}` — один запрос `/reports/morning` на сессию; при ошибке — `as_of` из `/money/profit`.
  - Маршруты (react-router): `/login`, `/`, `/orders`, `/orders/new`, `/orders/:orderId`, `/orders/:orderId/edit`, `/decisions`, `/money`, `/settings`; все, кроме `/login`, под `RequireRole(["owner", "staff"])` и `AppShell` (навигация из пяти пунктов, логин пользователя `me.login`, выход; `display_name` в `/auth/me` нет). Экраны Task 8–13 пока — заглушки `Block` с пустым состоянием.
  - `tests/test_web_fixtures.py`:
    - `FIXTURE_ROUTES: dict[str, Callable[[Session, TestClient], str]]` — имя файла фикстуры → функция, готовящая данные и возвращающая путь GET (или `"POST /api/v1/auth/login"` для входа);
    - `shape(value)` — рекурсивное дерево ключей: словарь → `{ключ: shape}`, список → `[shape(первый)]` или `[]`, прочее → тип `str | int | float | bool | None` (числа-строки — `str`);
    - `test_web_fixture_shape[<файл>]` — `shape(json фикстуры) == shape(ответ API)`; пустой список в любой стороне — провал (фикстура и подготовка обязаны быть непустыми).

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape[auth-me.json]`, `test_web_fixture_shape[login.json]`.
  - vitest:
    - `t.test.ts`: `plural one few many` (`tp("orders.count", 1) == "1 заказ"`, `2` → `"2 заказа"`, `5` → `"5 заказов"`, `21` → `"21 заказ"`); `plural other for fractions` (`tp("orders.count", 1.5)` берёт ключ `_other`); `t substitutes params` (`t("errors.unknown", {code: "x_y"})` содержит `"x_y"`); `missing param left visible` (`t("errors.unknown")` содержит `"{code}"`).
    - `parse-kopecks.test.ts`: `parses -0.01` (`-1n`), `parses 1234567.89` (`123456789n`), `parses 0` (`0n`), `rejects 1.234` (бросает `money_scale`; `"12.3400"` → `1234n`).
    - `format.test.ts`: `formatRub table with kopecks` — `formatRub(123456789n, {kopecks: true}) === "1 234 567,89 ₽"`, `formatRub(-1n, {kopecks: true}) === "−0,01 ₽"`, `formatRub(123456789n, {kopecks: false}) === "1 234 568 ₽"` (все пробелы в ожиданиях — U+00A0: так группирует `ru-RU`, так же ставится пробел перед `₽`); `formatDate ignores browser timezone` — при `process.env.TZ = "America/Los_Angeles"` `formatDate("2026-11-04") === "4 ноября"`.
    - `client.test.ts`: `401 clears token and calls handler` (токен стёрт, обработчик вызван один раз, брошен `ApiError` со `status === 401`); `error body parsed into ApiError` (`{"error": "role_forbidden"}` с 403 → `code === "role_forbidden"`; тело HTML с 502 → `code === "http_502"`).
    - `session.test.ts`: `token lives in sessionStorage only` — после `setToken("x")` `sessionStorage.getItem("bulat.session") === "x"`, `localStorage.length === 0`, `document.cookie === ""`.
    - `auth.test.tsx`: `master sees stub and logout` (`/auth/me` с ролью `master` → текст `t("auth.master_stub")` и кнопка выхода; навигации нет); `401 returns to previous route after login` (на `/money` ответ 401 → `/login?next=%2Fmoney`; после входа — `/money`); `403 shown as text by code` (блок с ответом 403 `role_forbidden` показывает `t("errors.role_forbidden")`, а не код).
    - `cyrillic.test.ts`: `no cyrillic outside i18n` — правило гейта:

      ```ts
      // файлы: web/src/**/*.{ts,tsx}, кроме web/src/i18n/** , web/src/test/** и *.test.{ts,tsx}
      // из текста удаляются комментарии /* ... */ и // ... до конца строки (вне строковых литералов)
      // любая буква /[Ѐ-ӿ]/ в остатке → нарушение "<файл>:<строка>"
      // ожидание: список нарушений пуст
      ```
    - `errors-gate.test.ts`: `every server error code has a key` — коды собираются из исходников ядра (`../src/bulat/**/*.py`, регулярки `code = "([a-z_]+)"`, `code="([a-z_]+)"`, `{"error": "([a-z_]+)"`); для каждого есть ключ `errors.<code>` в `ru`. `unknown code shows generic text with code` — `errorText(new ApiError(418, "teapot_x", null))` содержит `"teapot_x"`.
- [ ] **Step 2: Прогон падающих** — каждая команда отдельно:

  ```bash
  npm --prefix web test
  uv run --offline pytest tests/test_web_fixtures.py -q
  ```

  Expected: FAIL (модулей нет).
- [ ] **Step 3: Реализация** — модули из Interfaces; строки `ru.ts` для навигации, входа, ошибок всех кодов ядра, общих состояний блока; строка `logs/desops.log` `<дата прогона> plan5-task7: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`.
- [ ] **Step 4: Полный прогон** — каждая команда отдельно, из корня:

  ```bash
  npm --prefix web test
  npm --prefix web run typecheck
  npm --prefix web run build
  uv run --offline pytest -q
  ```

  Затем lint-design и lint-contract командами контроллера. Expected: vitest 27 passed; typecheck и build — exit 0; pytest 690 passed; lint-design без находок.
- [ ] **Step 5: Коммит (контроллер)** — все файлы из **Files** поимённо + `logs/desops.log`; сообщение `feat(web): оболочка кабины — i18n, деньги строкой, клиент API, вход и маршруты (D5–D7)`.

### Task 8: «Утро» и экран решений (D8, D11)

**Files:**
- Create: `web/src/morning/morning-page.tsx`, `web/src/morning/profit-block.tsx`, `web/src/morning/tiles-block.tsx`, `web/src/morning/load-heatmap.tsx`, `web/src/morning/load-bucket.ts`, `web/src/decisions/decision-actions.tsx`, `web/src/decisions/decisions-page.tsx`, `web/src/components/status-badge.tsx`, `web/src/components/tabs.tsx`, `web/src/components/table.tsx`
- Create: `web/src/test/fixtures/morning.json`, `money-profit.json`, `decisions.json`, `sections.json`, `sections-load.json`
- Create: `web/src/morning/morning.test.tsx`, `web/src/morning/heatmap.test.tsx`, `web/src/decisions/decisions.test.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes:
  - `GET /reports/morning` → `{on, profit: {method, period: {start, end}, operating_profit, base_per_month, base_status}, tiles: {in_work, going_negative, pending_decisions, owed, owed_overdue}, unallocated: {count, in, out}, pending, overdue, load}`;
  - `GET /money/profit` (`rolling.per_month`, `comparable`);
  - `GET /sections` (`id`, `name`, `position`);
  - `GET /sections/load?from=&to=` → `{section_id: [{day, planned_hours, capacity_hours, load, overloaded}]}`;
  - `GET /decisions?status=`, `GET /decisions/{id}`, `POST /decisions/{id}/approve {note?}`, `POST /decisions/{id}/reject {note}`.
- Produces:
  - `StatusBadge({tone: "good" | "warning" | "serious" | "critical" | "neutral", label: string})` — иконка lucide по тону (`CircleCheck`, `TriangleAlert`, `OctagonAlert`, `CircleX`, `Info`), класс `text-status-<tone>`, подпись текстом; иконка `aria-hidden`.
  - `Tabs({items: {id, label}[], value, onChange})`, `Table({columns: {key, label, numeric?}[], rows})` — числовые колонки `font-mono tabular-nums` и выравнивание вправо.
  - `ProfitBlock` — прибыль месяца рублями без копеек, рядом метод (`t("profit.method.<method>")`) и период (`formatDate(start)–formatDate(end)`). Если `base_status === "none"`, вместо базы текст `t("profit.base_none")`, а не ноль.
  - `TilesBlock` — пять плиток из `tiles`; плитка «уходят в минус» ведёт на `/orders?filter=going_negative`.
  - Строка `unallocated`: `tp("morning.unallocated", count)` со ссылкой `/money?tab=operations&status=unallocated`. Это остаток, который не разнесли ни правила, ни агент (в том числе исход `no_model` диспетчера); строка видна, только если `count > 0`.
  - Ошибка `no_effective_rate` в любом блоке → текст `t("errors.no_effective_rate")` и ссылка `/settings?tab=sections`.
  - `loadBucket(load: string | null): {kind: "none"} | {kind: "seq", step: 100 | 200 | 300 | 450 | 600} | {kind: "critical"}`:

    ```ts
    // load — доля строкой ("0.8500"), сравнение в целых десятитысячных (parse как parseKopecks с масштабом 4)
    // null → none (нет смены); 0 → none
    // (0, 0.25] → 100; (0.25, 0.5] → 200; (0.5, 0.75] → 300; (0.75, 0.9] → 450; (0.9, 1] → 600; > 1 → critical
    ```
  - `LoadHeatmap({on})` — неделя `from = on`, `to = on + 6`. Строки — участки в порядке `/sections`; участок без ключа в `/sections/load` — строка нулей. Ячейка `seq` — класс `bg-seq-<step>`. `critical` — `bg-status-critical`, иконка `OctagonAlert` и подпись `t("load.overloaded")` («перегруз»). Переключатель «карта / таблица»; таблица показывает `formatPercent(load)`.
  - `DecisionActions({decision, onDone})`:
    - «Одобрить» — диалог с необязательной заметкой;
    - «Отклонить» — диалог с обязательной заметкой (1–500 знаков, кнопка неактивна при пустой);
    - ответ 409 → `GET /decisions/{id}`, текст `t("decisions.already", {status: t("decisions.status.<status>")})`, вызов `onDone`.
  - Очередь в «Утре» — `pending` из сводки (≤ 5) через `DecisionActions` и ссылка «все решения» на `/decisions`.
  - `DecisionsPage` — фильтр `Tabs` по статусу (`pending` по умолчанию, все пять статусов и «все»), список по ответу сервера, карточка решения: действие (`title` из `/actions`), кто предложил, причина, документ-источник, срок, итог.
  - `FIXTURE_ROUTES` получает `morning.json`, `money-profit.json`, `decisions.json`, `sections.json`, `sections-load.json`.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape` для пяти новых фикстур.
  - `morning.test.tsx`:
    - `profit shows method and period` — рядом с суммой видны `t("profit.method.<method>")` и `"1 ноября–30 ноября"`;
    - `profit no_model shown in words` — `base_status: "none"` → текст `t("profit.base_none")`, строки `"0 ₽"` в блоке нет;
    - `tiles from morning` — пять плиток со значениями фикстуры;
    - `unallocated links to money` — ссылка с `href === "/money?tab=operations&status=unallocated"` и текстом `tp("morning.unallocated", 12)`;
    - `no_effective_rate links to settings` — `/reports/morning` отвечает 422 `no_effective_rate`: блок показывает текст и ссылку `/settings?tab=sections`;
    - `blocks fail independently` — `/sections/load` отвечает 500, а прибыль и плитки видны.
  - `heatmap.test.tsx`:
    - `load buckets` — `loadBucket(null)` → `none`, `"0.2500"` → 100, `"0.2501"` → 200, `"0.9000"` → 450, `"1.0000"` → 600, `"1.0001"` → `critical`;
    - `overload is critical with icon and label` — ячейка с `"1.2000"` содержит класс `bg-status-critical`, svg иконки и текст «перегруз»;
    - `table view toggle` — после переключения видна `table` со значением `"120 %"`;
    - `section without hours is zero row` — участок без ключа в `/sections/load` показан строкой из семи ячеек `none`.
  - `decisions.test.tsx`:
    - `approve with optional note` — POST с телом `{}` без заметки, `{"note": "ок"}` с заметкой;
    - `reject requires note` — кнопка неактивна при пустой заметке; POST с телом `{"note": "нет"}`;
    - `409 rereads and shows status` — после 409 идёт GET решения, виден текст с `t("decisions.status.approved")`;
    - `status filter` — вкладка `rejected` запрашивает `/api/v1/decisions?status=rejected`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` и `uv run --offline pytest tests/test_web_fixtures.py -q` → FAIL.
- [ ] **Step 3: Реализация** — компоненты из Interfaces, строки `ru.ts`. Строки `logs/desops.log`:
  - `<дата прогона> plan5-task8: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`;
  - «кандидат в ui-kit: tabs», «кандидат в ui-kit: status-badge», «кандидат в ui-kit: table», «кандидат в ui-kit: подпись закрытия диалога пропом».
- [ ] **Step 4: Полный прогон** — каждая команда отдельно, из корня:

  ```bash
  npm --prefix web test
  npm --prefix web run typecheck
  npm --prefix web run build
  uv run --offline pytest -q
  ```

  Затем lint-design и lint-contract командами контроллера. Expected: vitest 41 passed; typecheck и build — exit 0; pytest 695 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files** поимённо; сообщение `feat(web): экран «Утро» и решения (D8, D11)`.

### Task 9: Заказы — список, карточка, экономика, лента (D9)

**Files:**
- Create: `web/src/orders/orders-page.tsx`, `web/src/orders/order-card.tsx`, `web/src/orders/economics-block.tsx`, `web/src/orders/feed-block.tsx`, `web/src/components/tooltip.tsx`
- Create: `web/src/test/fixtures/reports-orders.json`, `order.json`, `economics.json`, `feed.json`
- Create: `web/src/orders/orders.test.tsx`, `web/src/orders/economics.test.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes:
  - `GET /reports/orders` (Task 3) — строки `{id, number, title, status, client, price_net, estimate_total, fact_total, forecast_total, margin_estimate, margin_forecast, going_negative, sections, economics_error}`; параметров отбора нет;
  - `GET /orders/{id}`;
  - `GET /orders/{id}/economics?on=` — `sections[{section_id, state, readiness, method, estimate|fact|forecast: {wages, charges, overhead, total} | null}]`, итоги `estimate_total`, `fact_total`, `forecast_total`, `margin_*`;
  - `GET /orders/{order_id}/feed` (Task 3) — уже упорядоченная сервером лента: сначала ожидающие решения, затем журнал по убыванию времени.
- Produces:
  - `OrdersPage` — один запрос `/reports/orders`. `Tabs` по статусу (`active` по умолчанию, `draft`, `closed`, «все») и фильтр `going_negative` из query-строки отбирают строки на клиенте по полям `status` и `going_negative`. `Table` с числовыми колонками; строка ведёт на `/orders/<id>`; строка с `economics_error` показывает `errorText` вместо сумм; кнопка «новый заказ» ведёт на `/orders/new`.
  - `Tooltip({content, children})` — по фокусу и наведению, `role="tooltip"`, связь `aria-describedby`; закрывается Escape.
  - `EconomicsBlock({orderId, on})` — таблица участков в порядке `/sections`:
    - колонки «смета / факт / прогноз», суммы `formatRub`;
    - `fact === null` → текст `t("economics.no_fact")` = «факта нет», ни нуля, ни прочерка;
    - метод прогноза — в `Tooltip` у значения прогноза (`t("forecast.method.<method>")`);
    - готовность `formatPercent(readiness)`, состояние участка — `StatusBadge`;
    - итог заказа и маржа прогноза; отрицательная маржа — `StatusBadge tone="critical"` с подписью «в минус».
  - `FeedBlock({orderId})` — рендер ровно в порядке ответа сервера, без клиентской сортировки. Решение `pending` — через `DecisionActions` (Task 8), запись журнала — время, кто, действие, итог.
  - `OrderCard` — шапка (номер, название, контрагент, статус, цена без НДС), вкладки «экономика / участки / лента / счета». Вкладку «участки» наполнит Task 10, «счета» — Task 12; до них вкладка показывает `t("common.later")`.
  - `FIXTURE_ROUTES` получает `reports-orders.json`, `order.json`, `economics.json`, `feed.json`.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape` для четырёх фикстур.
  - `orders.test.tsx`:
    - `list filter by status` — вкладка `closed` показывает только строки со `status: "closed"`; запрос к `/api/v1/reports/orders` один и без параметра `status`;
    - `going negative filter from query` — `/orders?filter=going_negative` показывает только строки с `going_negative: true`;
    - `row opens card` — клик по строке ведёт на `/orders/<id>` (поле `id` строки);
    - `economics error row shows text` — строка с `economics_error: "no_effective_rate"` показывает `t("errors.no_effective_rate")` вместо сумм, строки `"0 ₽"` в ней нет;
    - `card tabs` — четыре вкладки, по умолчанию «экономика».
  - `economics.test.tsx`:
    - `null fact renders факта нет` — у участка с `fact: null` в ячейке факта ровно текст «факта нет», строки `"0,00 ₽"` в ячейке нет;
    - `method shown in tooltip` — фокус на значении прогноза открывает `role="tooltip"` с `t("forecast.method.readiness")`;
    - `readiness as percent` — `"0.4000"` показан как `"40 %"`;
    - `negative margin badge` — `margin_forecast` < 0 → бейдж с классом `text-status-critical` и текстом «в минус»;
    - `feed order preserved` — порядок элементов в DOM совпадает с порядком `feed.json`, даже когда время у элементов идёт вразнобой;
    - `pending in feed has actions` — у элемента-решения есть кнопки «Одобрить» и «Отклонить»;
    - `tooltip closes on escape`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` и `uv run --offline pytest tests/test_web_fixtures.py -q` → FAIL.
- [ ] **Step 3: Реализация** — компоненты из Interfaces, строки `ru.ts`. Строки `logs/desops.log`: `<дата прогона> plan5-task9: engine=manual audit=<итог lint-design> contract=<итог lint-contract>` и «кандидат в ui-kit: tooltip».
- [ ] **Step 4: Полный прогон** — четыре команды Task 8 Step 4, lint-design и lint-contract. Expected: vitest 53 passed; typecheck и build — exit 0; pytest 699 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files** поимённо; сообщение `feat(web): заказы — список, экономика с «факта нет», лента (D9)`.

### Task 10: SectionGantt — участки заказа во времени и деньгах (D9)

**Files:**
- Create: `web/src/orders/section-gantt.tsx`, `web/src/orders/gantt-geometry.ts`, `web/src/orders/gantt-geometry.test.ts`, `web/src/orders/section-gantt.test.tsx`
- Create: `web/src/test/fixtures/order-sections.json`
- Modify: `web/src/orders/order-card.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes: `GET /orders/{id}/sections` (`section_id`, `planned_start`, `planned_end`, `norm_hours`; Task 2), `GET /sections` (порядок `position`), `EconomicsBlock`-данные `economics.sections` (`readiness`, `estimate.total`, `fact.total`), `useShopDate()` для «сегодня».
- Produces (`gantt-geometry.ts` — без React и без `t()`):
  - `type GanttInput = {sectionId: string; plannedStart: string | null; plannedEnd: string | null; readiness: string | null}`;
  - `type GanttRow = {sectionId: string; kind: "bar"; left: number; width: number; readinessWidth: number} | {sectionId: string; kind: "no_dates"}`;
  - `ganttTimeline(rows: GanttInput[], today: string): {axisStart: string; days: number; todayX: number; rows: GanttRow[]}` — порядок `rows` сохраняется; `readiness === null` → `readinessWidth: 0`;
  - `type GanttMoney = {kind: "no_estimate"} | {kind: "no_fact"} | {kind: "bar"; fill: number; over: number; overKopecks: bigint | null}`;
  - `ganttMoney(estimate: string | null, fact: string | null): GanttMoney` — на вход `total` сметы и факта участка строкой из экономики;
  - `SectionGantt({orderId})` во вкладке «участки» карточки; подпись хвоста — `t("gantt.overspend", {amount: formatRub(overKopecks, {kopecks: true})})`.

Геометрия (тело дано, потому что ошибку в ней тесты ловят только на точных числах):

```ts
const DAY = 86_400_000;
const dayDiff = (a: string, b: string) => {          // ISO-даты "YYYY-MM-DD", без часовых поясов
  const [ay, am, ad] = a.split("-").map(Number), [by, bm, bd] = b.split("-").map(Number);
  return (Date.UTC(by, bm - 1, bd) - Date.UTC(ay, am - 1, ad)) / DAY;
};
// Ось: от min(всех planned_start, today) до max(всех planned_end, today); days = dayDiff(start, end) + 1.
// Строка: left = dayDiff(axisStart, ps) / days; width = (dayDiff(ps, pe) + 1) / days;
//         readinessWidth = width * readiness (readiness — строка "0.4000", Number допустим: это геометрия, не деньги).
// todayX = (dayDiff(axisStart, today) + 0.5) / days — середина дня.
// Строка без planned_start/planned_end → {kind: "no_dates"}, подпись t("gantt.no_dates") = «сроков нет»; в ось не входит.

// Деньги — в копейках через parseKopecks (bigint), доли — Number только на выходе:
// estimate === null или 0n → {kind: "no_estimate"} («сметы нет»); иначе fact === null → {kind: "no_fact"} («факта нет»)
// fill = min(fact, est) / est;
// over = fact > est ? min(fact - est, est / 2) / est : 0;        // хвост перерасхода не длиннее половины сметы
// overKopecks = fact > est ? fact - est : null;   // точная разница, без обрезки; подпись собирает рисовальщик через t()
```

  - Пример для тестов: A `2026-11-02..2026-11-06`, B `2026-11-05..2026-11-11`, today `2026-11-04` → `days = 10`; A `left 0`, `width 0.5`; B `left 0.3`, `width 0.7`; `todayX 0.25`; A `readiness "0.4000"` → `readinessWidth 0.2`. Смета `1000.00`, факт `1300.00` → `fill 1`, `over 0.3`; факт `2000.00` → `over 0.5`, `overKopecks 100000n`, подпись рисовальщика `перерасход +1 000,00 ₽`.
  - Рендер: SVG с `role="img"` и `aria-label` из `t("gantt.label", {count})`; полоса сроков `fill-seq-200`, готовность `fill-seq-600`, линия «сегодня» `stroke-status-serious`, хвост перерасхода `fill-status-critical` и подпись текстом рядом (цвет не единственный носитель). Переключатель «график / таблица»; таблица — участок, сроки `formatDate`, готовность, смета, факт, перерасход.
  - Строки — в порядке `position` из `/sections`, участки без записи в заказе не показываются.
  - `FIXTURE_ROUTES` получает `order-sections.json`.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape` для `order-sections.json`.
  - `gantt-geometry.test.ts`:
    - `axis spans dates and today` — `days === 10` на примере;
    - `row left and width` — A `{left: 0, width: 0.5}`, B `{left: 0.3, width: 0.7}` (`toBeCloseTo(…, 10)`);
    - `today marker mid day` — `todayX === 0.25`;
    - `today outside range extends axis` — today `2026-11-15` → `days === 14`;
    - `readiness width` — `0.2`;
    - `row without dates is no_dates` — и ось считается без неё;
    - `money fill within estimate` — смета `1000.00`, факт `400.00` → `fill 0.4`, `over 0`, `overKopecks null`;
    - `money overspend tail capped at half` — факт `1300.00` → `over 0.3`; факт `2000.00` → `over 0.5`;
    - `money label uses exact kopecks` — смета `1000.00`, факт `2000.01` → `overKopecks === 100001n` (хвост обрезан до `over 0.5`, разница — нет);
    - `fact null gives no_fact` — `ganttMoney("1000.00", null)` → `{kind: "no_fact"}`;
    - `estimate zero gives no_estimate` — `ganttMoney("0.00", "5.00")` и `ganttMoney(null, null)` → `{kind: "no_estimate"}`.
  - `section-gantt.test.tsx`:
    - `svg has role img and label`;
    - `rows follow sections position` — порядок подписей равен порядку `position`, а не порядку ответа заказа;
    - `table view toggle` — таблица с подписью «перерасход +300,00 ₽».
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` и `uv run --offline pytest tests/test_web_fixtures.py -q` → FAIL.
- [ ] **Step 3: Реализация** — `gantt-geometry.ts` по телу выше, `SectionGantt`, вкладка «участки» в `OrderCard`. Строка `logs/desops.log`: `<дата прогона> plan5-task10: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`.
- [ ] **Step 4: Полный прогон** — четыре команды Task 8 Step 4, lint-design и lint-contract. Expected: vitest 67 passed; typecheck и build — exit 0; pytest 700 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files** поимённо; сообщение `feat(web): SectionGantt — сроки, готовность и перерасход участков (D9)`.

### Task 11: Создание и правка заказа (D13)

**Files:**
- Create: `web/src/orders/order-create-page.tsx`, `web/src/orders/order-edit.tsx`, `web/src/orders/sections-editor.tsx`, `web/src/orders/cost-lines-editor.tsx`, `web/src/orders/payment-stages-editor.tsx`, `web/src/orders/estimate-import.tsx`, `web/src/components/field-error.tsx`
- Create: `web/src/test/fixtures/counterparties.json`, `legal-entities.json`, `payment-stages.json`, `cost-lines.json`
- Create: `web/src/orders/order-form.test.tsx`
- Modify: `web/src/orders/order-card.tsx`, `web/src/app/routes.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes:
  - `GET /legal-entities`, `GET /counterparties`, `GET /orders/{order_id}/sections`, `GET /orders/{order_id}/cost-lines` (Task 2), `GET /orders/{order_id}/payment-stages`, `GET /sections`;
  - `POST /orders {number, legal_entity_id, counterparty_id, title, price_net, vat_rate, estimate_date?, mass_t?}`;
  - `POST /orders/{id}/status {status}`; `PUT /orders/{id}/sections`, `PUT /orders/{id}/cost-lines`, `PUT /orders/{id}/payment-stages` (`{name, share, due_date}`; сумму долей проверяет сервер);
  - `POST /orders/{id}/estimate-import` (multipart, поле `file`), ссылка `GET /templates/estimate.xlsx`;
  - `POST /orders/{id}/invoices {payment_stage_id}`.
- Produces:
  - `OrderCreatePage` (`/orders/new`, owner и staff) — суммы вводятся строкой и уходят строкой (`"1250000.00"`), без `Number`; после 201 — переход в карточку.
  - `OrderEdit` на маршруте `/orders/:orderId/edit` (из Task 7; кнопка «править» в `OrderCard`, owner и staff, заказ не `closed`): три редактора — участки, строки затрат (вид из `CostKind`: `materials`, `purchased`, `subcontract`, `logistics`), этапы оплаты. Каждый редактор читает свой `GET` и отправляет массив назад через `PUT` без переименований, сняв поля только для чтения: `completed_at` у участков, `id` и `note` у строк затрат. Модели ввода сервера запрещают лишние поля (`extra="forbid"`), лишнее поле — 422. Заметку строки затрат `PUT` не принимает: правка строк её снимает, как и правка через API сегодня (пункт BACKLOG заводит контроллер).
  - `FieldError` — ошибка 422 `invalid_request` с `loc` раскладывается к полю (`aria-invalid`, `aria-describedby`); ошибка без поля (`shares_not_100`, `order_closed` и любые другие коды) — над формой через `t("errors.<code>", fallback t("errors.unknown"))`.
  - `EstimateImport` — выбор файла, отправка, итог импорта (число участков и строк затрат) или ошибка формы; рядом ссылка «шаблон сметы» на `/api/v1/templates/estimate.xlsx`.
  - Смена статуса — кнопки по допустимым переходам `draft → active → closed`; закрытие — через `Dialog` с подтверждением.
  - Строка этапа оплаты — кнопка «выставить счёт» (`POST /orders/{id}/invoices`), после 201 — переход на вкладку «счета».
  - `FIXTURE_ROUTES` получает `counterparties.json`, `legal-entities.json`, `payment-stages.json`, `cost-lines.json`.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape` для четырёх фикстур.
  - `order-form.test.tsx`:
    - `create sends money as strings` — тело POST содержит `"price_net": "1250000.00"` и `"vat_rate": "0.20"` строками;
    - `create field error under field` — ответ 422 с `loc: ["body", "number"]` → у поля «номер» `aria-invalid="true"` и текст ошибки;
    - `staff can create master cannot` — у `staff` форма `/orders/new` видна, у `master` вместо неё заглушка `t("auth.master_stub")`;
    - `sections editor round trips` — `PUT /orders/{id}/sections` получает массив, равный прочитанному из фикстуры без `completed_at` и с одной изменённой `planned_end`;
    - `cost kinds from enum` — выпадающий список видов затрат ровно из четырёх значений `CostKind`;
    - `stages shares error on form` — 422 `shares_not_100` → текст над формой, не у поля;
    - `estimate import multipart` — запрос `FormData` с полем `file`, после ответа виден итог;
    - `template link` — `href === "/api/v1/templates/estimate.xlsx"`;
    - `close order asks confirmation` — без подтверждения POST статуса не уходит;
    - `invoice from stage` — POST `/api/v1/orders/<id>/invoices` с `{"payment_stage_id": "<id>"}`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` и `uv run --offline pytest tests/test_web_fixtures.py -q` → FAIL.
- [ ] **Step 3: Реализация** — компоненты из Interfaces, строки `ru.ts`. Строка `logs/desops.log`: `<дата прогона> plan5-task11: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`.
- [ ] **Step 4: Полный прогон** — четыре команды Task 8 Step 4, lint-design и lint-contract. Expected: vitest 77 passed; typecheck и build — exit 0; pytest 704 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files** поимённо; сообщение `feat(web): создание и правка заказа, импорт сметы, счёт по этапу (D13)`.

### Task 12: Деньги (D14)

**Files:**
- Create: `web/src/money/money-page.tsx`, `web/src/money/accounts-tab.tsx`, `web/src/money/operations-tab.tsx`, `web/src/money/allocate-dialog.tsx`, `web/src/money/invoices-tab.tsx`, `web/src/money/rules-tab.tsx`, `web/src/money/statement-report.tsx`, `web/src/money/categories.ts`
- Create: `web/src/test/fixtures/accounts.json`, `operations.json`, `invoices.json`, `allocation-rules.json`, `statements.json`, `statement-report.json`
- Create: `web/src/money/money.test.tsx`
- Modify: `web/src/orders/order-card.tsx` (вкладка «счета»), `web/src/app/routes.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes:
  - `GET /accounts`, `GET /accounts/{account_id}/statements` (Task 2), `GET /statements/{id}/report` (шесть счётчиков и доли, включая `proposed` и `agent_approved`);
  - `GET /operations?account_id&from&to&status=allocated|unallocated`, `PUT /operations/{id}/allocation` с телом-массивом `[{amount, category, order_id?, invoice_id?}]` (маршрут принимает `list[AllocationInput]`, лишние поля — 422), `DELETE /operations/{id}/allocation`;
  - `GET /invoices?order_id`, `POST /invoices/{id}/issue`, `POST /invoices/{id}/reminders {subject, body}`, `POST /invoices/{id}/cancel`;
  - `GET /allocation-rules`, `POST /allocation-rules/{id}/deactivate`, `POST /allocation-rules/{id}/move {position}`, `POST /allocation/run`.
- Produces:
  - `MoneyPage` (`/money`, owner и staff) — `Tabs`: «счета и выписки», «операции», «счета клиентам», «правила»; вкладка и фильтр берутся из query (`?tab=operations&status=unallocated` из «Утра»).
  - `categories.ts` — `MONEY_CATEGORIES` в порядке `MoneyCategory` сервера, подписи из `ru.ts`.
  - `OperationsTab` — фильтр счёта, периода и статуса; сумма со знаком прихода/расхода текстом, не только цветом.
  - `AllocateDialog` — одна строка на полную сумму операции (решение составителя: деление — BACKLOG): категория, заказ (для `client_receipt` — и счёт). Тело — массив из одной строки `[{amount: <сумма операции строкой>, category, order_id?, invoice_id?}]`; сумма операции в `/operations` положительная, знак несёт `direction`. «Снять разноску» — `DELETE` с подтверждением.
  - `InvoicesTab` (и та же таблица во вкладке «счета» карточки с `order_id`) — «выставить» для `draft`; «напомнить» — диалог темы и текста; «отменить» — `Dialog` с подтверждением, вариант `danger`.
  - `RulesTab` — список по `position`, «вверх / вниз» = `move` на `position ∓ 1` (крайние кнопки неактивны), «отключить», «прогнать правила» → итог прогона текстом.
  - `StatementReport` — шесть счётчиков отчёта выписки с долями `formatPercent`.
  - Касса — экрана нет: журнал кассы в BACKLOG (см. «Место плана»).
  - `FIXTURE_ROUTES` получает шесть фикстур; `tests/test_web_fixtures.py::test_web_categories_match_enum` — значения в `web/src/money/categories.ts`, вынутые регэкспом `"([a-z_]+)"` из литерала `MONEY_CATEGORIES`, равны `[c.value for c in MoneyCategory]` по порядку.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape` для шести фикстур; `test_web_categories_match_enum`.
  - `money.test.tsx`:
    - `tab from query` — `/money?tab=operations&status=unallocated` открывает «операции» и запрашивает `status=unallocated`;
    - `statements of account` — выбор счёта запрашивает `/api/v1/accounts/<id>/statements`;
    - `statement report six counters` — шесть подписей, среди них `proposed` и `agent_approved` словами;
    - `operation sign in words` — расход показан со знаком «−» и подписью «расход»;
    - `allocate one line full amount` — тело PUT — массив `[{"amount": "15000.00", "category": "materials", "order_id": "<id>"}]`;
    - `client receipt asks invoice` — для `client_receipt` появляется выбор счёта и `invoice_id` уходит в теле;
    - `unallocate confirms` — `DELETE` уходит только после подтверждения;
    - `issue draft invoice` — POST `/api/v1/invoices/<id>/issue`;
    - `reminder sends subject and body`;
    - `cancel invoice confirms` — без подтверждения POST не уходит;
    - `rules move up` — POST `move` с `{"position": <position − 1>}`;
    - `first rule cannot move up` — кнопка неактивна;
    - `run rules shows result`;
    - `staff sees money master does not` — у `staff` вкладки видны, у `master` — заглушка `t("auth.master_stub")`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` и `uv run --offline pytest tests/test_web_fixtures.py -q` → FAIL.
- [ ] **Step 3: Реализация** — компоненты из Interfaces, строки `ru.ts`. Строка `logs/desops.log`: `<дата прогона> plan5-task12: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`.
- [ ] **Step 4: Полный прогон** — четыре команды Task 8 Step 4, lint-design и lint-contract. Expected: vitest 91 passed; typecheck и build — exit 0; pytest 711 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files** поимённо; сообщение `feat(web): деньги — выписки, разноска, счета клиентам, правила (D14)`.

### Task 13: Настройки (D14)

**Files:**
- Create: `web/src/settings/settings-page.tsx`, `web/src/settings/shop-tab.tsx`, `web/src/settings/sections-tab.tsx`, `web/src/settings/workers-tab.tsx`, `web/src/settings/coefficients-tab.tsx`, `web/src/settings/holidays-tab.tsx`, `web/src/settings/autonomy-tab.tsx`
- Create: `web/src/test/fixtures/shop.json`, `holidays.json`, `coefficients.json`, `workers.json`, `actions.json`, `piece-rates.json`, `pay-rates.json`
- Create: `web/src/settings/settings.test.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py`, `logs/desops.log`

**Interfaces:**
- Consumes:
  - `GET /shop` (Task 1), `PUT /shop {name, timezone, unpaid_breaks}`, `PUT /shop/started-on`, `PUT /shop/decision-ttl {days}` (1–365);
  - `GET/POST /sections` (с `workdays`), `GET /sections/{id}/piece-rates` (Task 2), `POST /sections/{id}/piece-rates`;
  - `GET/POST /workers`, `GET /workers/{id}/pay-rates` (Task 2), `POST /workers/{id}/pay-rates`;
  - `GET/POST /coefficients`, `GET/POST /holidays`;
  - `GET /actions` (`name, title, risk, never, roles, agent, stage`; `stage: null` — не для агентов), `PUT /actions/{name}/stage {stage: 0..2}`.
- Produces:
  - `SettingsPage` (`/settings`, только owner) — `Tabs` из query `?tab=`: «цех», «участки», «работники», «коэффициенты», «праздники», «автономия». Вкладка `sections` — цель ссылки `no_effective_rate` из Task 8.
  - `ShopTab` — название, часовой пояс, неоплачиваемые перерывы, дата старта `started_on` (отдельная кнопка, отдельный `PUT`), срок решений в днях.
  - `SectionsTab` — список, создание участка с `workdays` (семь флажков пн–вс), история расценок (новые сверху) и добавление расценки с `valid_from`.
  - `WorkersTab` — список, создание работника, история ставок и добавление ставки; ставки и расценки — суммы строкой.
  - `CoefficientsTab`, `HolidaysTab` — история и добавление; правки задним числом нет, как и в API.
  - `AutonomyTab` — таблица действий из `/actions`: риск `StatusBadge`, стадия — `Tabs` 0 / 1 / 2. `never` ≠ null → стадия выше 1 недоступна, иконка `Lock` и подпись `t("autonomy.never")` («никогда»); `stage === null` → «не для агентов», без переключателя. Ответ 422 (`never_above_stage_1`, `action_not_for_agents`) — текст над таблицей, перечитка `/actions`.
  - Пользователи — экрана нет, подпись `t("settings.users_cli")`: пользователи заводятся командой `bulat users add`.
  - `FIXTURE_ROUTES` получает семь фикстур.

- [ ] **Step 1: Падающие тесты.**
  - pytest: `test_web_fixture_shape` для семи фикстур.
  - `settings.test.tsx`:
    - `owner only` — у `staff` маршрут `/settings` показывает `t("errors.role_forbidden")`;
    - `tab from query` — `/settings?tab=sections` открывает «участки»;
    - `shop save sends timezone` — `PUT /api/v1/shop` с `timezone` из формы;
    - `started on separate put` — изменение даты старта уходит в `PUT /api/v1/shop/started-on`, а не в `PUT /shop`;
    - `decision ttl bounds` — значение 0 и 366 не отправляются, у поля ошибка;
    - `section workdays checkboxes` — тело POST содержит `workdays` из семи отмеченных флажков;
    - `piece rate history newest first`;
    - `pay rate amount as string` — тело POST содержит `"amount": "350.00"` строкой;
    - `never action locked` — у `order.create` нет кнопки стадии 2, есть подпись «никогда»;
    - `not for agents has no switch` — у действия со `stage: null` переключателя нет;
    - `stage change puts` — `PUT /api/v1/actions/operation.allocate/stage` с `{"stage": 2}`.
- [ ] **Step 2: Прогон падающих** — `npm --prefix web test` и `uv run --offline pytest tests/test_web_fixtures.py -q` → FAIL.
- [ ] **Step 3: Реализация** — компоненты из Interfaces, строки `ru.ts`. Строка `logs/desops.log`: `<дата прогона> plan5-task13: engine=manual audit=<итог lint-design> contract=<итог lint-contract>`.
- [ ] **Step 4: Полный прогон** — четыре команды Task 8 Step 4, lint-design и lint-contract. Expected: vitest 102 passed; typecheck и build — exit 0; pytest 718 passed.
- [ ] **Step 5: Коммит (контроллер)** — файлы из **Files** поимённо; сообщение `feat(web): настройки — цех, участки, работники, коэффициенты, праздники, автономия (D14)`.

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

Expected: pytest 718 passed; vitest 102 passed; typecheck, build (включая check-dist) — exit 0; `git diff --exit-code docs/sbom.md` — exit 0 (SBOM уже актуален). lint-design командой контроллера — без находок уровня ошибки; в `logs/desops.log` есть строки `plan5-task6` … `plan5-task13`.

Приёмка на демо-цехе (§7.8 п. 1–2; данные вымышленные, ИНН демо с 00):

1. `uv run bulat demo seed --today 2026-11-03` — exit 0.
2. `uv run bulat users add --login owner-demo --display-name "Владелец демо" --role owner --password-stdin` — пароль подаётся через stdin, не в argv.
3. `npm --prefix web run build` — exit 0, есть `web/dist/index.html`.
4. `BULAT_WEB_DIST=web/dist uv run bulat serve` — сервер на `127.0.0.1:8000`.
5. В браузере `http://127.0.0.1:8000/` → экран входа; вход под `owner-demo`.
6. «Утро»: рядом с прибылью месяца видны метод и период; плитки заполнены; строка «не разнесено» ведёт в «Деньги» с фильтром.
7. «Заказы» → заказ демо без факта по участку → в экономике у участка текст «факта нет»; вкладка «участки» рисует SectionGantt с линией «сегодня».
8. Ответ на `GET /` несёт заголовок `Content-Security-Policy` ровно из Task 4; `GET /orders/<id>` (глубокая ссылка) отдаёт ту же `index.html`; `GET /api/v1/nope` — JSON 404, не страница.
9. Вход под `master` (заводится той же командой с `--role master`) показывает заглушку роли из Task 7, а не экраны владельца.

Сервер останавливается по PID процесса, запущенного в шаге 4.
