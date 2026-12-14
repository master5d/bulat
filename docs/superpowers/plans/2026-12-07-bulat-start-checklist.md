# План 48. Чеклист «Начало работы» на экране «Утро» — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец на пустом цехе видит на экране «Утро» живой чеклист из семи шагов: что уже сделано, что нет, зачем
каждый шаг и кнопку в нужную вкладку «Настроек». Когда всё сделано, чеклист исчезает.

**Architecture:** новый читающий маршрут `GET /api/v1/setup` (только владелец) считает шаги по базе в
`services/setup.py`; веб-блок `SetupChecklist` рисует ответ над экраном «Утро» и ведёт кнопками на `/settings?tab=<id>`.
Новых таблиц, миграций и действий реестра нет.

**Tech Stack:** FastAPI + SQLAlchemy, React/Vite (vitest).

**Spec (короткий дизайн, `docs/superpowers/specs/2026-12-07-bulat-start-checklist-design.md`, решения владельца
2026-12-07):** новому человеку на пустом цехе нужно знать, «с чего начать»; выбран живой чеклист на «Утро»; видит только
владелец; порядок шагов — как в README для пустой установки; «как устроены экраны» и подсказки у полей — позже; ссылка
«Посмотреть в демо» — с планом 47, в этом плане только место. Подходы: клиентское сведение из существующих GET и
расширение `offer-readiness` — отвергнуты (см. дизайн).

## Global Constraints

- Маршрут `GET /setup` — `reader(False, roles=OWNER)`: агент, не владелец (staff, technologist, master), рабочий и планшет
  получают отказ как у других владельческих чтений. Ничего не пишет: ни `acting`, ни действия реестра, ни журнала.
  `/setup` не входит в `AGENT_READABLE`; `tests/test_registry.py::test_route_completeness` остаётся зелёным без правок
  списков.
- Ответ — 200 и на пустой базе (без цеха): `{"steps": [{"key", "done", "count", "missing"}], "done": int, "total": 7,
  "complete": bool}`; порядок и ключи шагов — как в дизайне: `shop`, `requisites`, `sections`, `workers`, `pricing`,
  `coefficients`, `access`. `count` — число для `sections` и `workers`, у остальных `null`; `missing` — список кодов,
  у сделанного шага пустой. Условия «сделано» — в таблице дизайна; `requisites` и `pricing` берут `offer_readiness`
  (`services/readiness.py`) без копирования условий.
- «Сегодня» для коэффициентов — дата в часовом поясе цеха, как `shop_today` (`services/offers.py:94`); без цеха шаг
  `coefficients` не сделан.
- Миграций нет: чеклист считается по существующим таблицам (`shop_settings`, `legal_entities`, `sections`, `workers`,
  `tonnage_tariffs`, `operations`/`operation_rates`, `cost_coefficients`, `users`, `api_tokens`). Если в ходе работы
  понадобилась миграция — стоп, вопрос владельцу.
- Тексты — только в `web/src/i18n/ru.ts`, по-русски, коротко, «зачем это» одной фразой (≤ 80 знаков), без «пожалуйста».
  UI — по скиллу `desops-architect`: семантические токены и примитивы `@desops/ui-kit`; статус шага — значок и слово
  (в доступном имени), не один цвет; блок не использует `role="alert"` (его ищут существующие тесты `NoShop`).
- Тестовые данные вымышленные (ИНН и счета с `00`).
- Python-тесты не идут на этом ноутбуке: `bash ".superpowers/sdd/2026-11-27-bulat-project-intake-model/remote.sh" pytest -q <пути>`
  из корня worktree (известные падения полного прогона: 10 в `tests/test_backup.py`,
  `tests/test_web_fixtures.py::test_every_fixture_has_route`). Веб: `npm --prefix web test`, `npm --prefix web run typecheck`,
  `npm --prefix web run build`.
- Коммиты делает контроллер: последний шаг задачи — сообщение во временном каталоге `commit-msg-48-taskN.txt`. README — в той же
  задаче, где меняется поведение. `design/identity.json` не трогать.

## Review Focus

1. Свежая установка без цеха: `GET /setup` отвечает 200 (не 404), `shop` не сделан, `coefficients` не сделан; на экране
   «Утро» владелец видит и строку `NoShop`, и чеклист «0 из 7»; существующие тесты `NoShop` остаются зелёными.
2. Всё сделано → блок не рисуется совсем (ни заголовка, ни «7 из 7»); пока идёт первая загрузка — тоже не рисуется
   (без мигания).
3. Владелец с частью данных: каждое условие «сделано» проверено на границе — архивный работник не считается; юрлицо с
   пустыми обязательными реквизитами — нет, без ИНН — да; коэффициенты с `valid_from` в будущем — нет; отозванный или
   просроченный планшет и неактивный пользователь — нет; `pricing` ведёт на первую недостающую вкладку.
4. Не владелец: staff, technologist, master, агент, рабочий, планшет — отказ на `/setup`; на экране «Утро» у не владельца
   запроса `/setup` нет вовсе (тест на отсутствие вызова), блока нет.
5. Ошибка сети или 500 на `/setup`: остальной экран «Утро» стоит, в блоке одна строка ошибки с «Повторить» (как другие
   блоки), а не пустое место; после повторного успеха блок встаёт. Побочный вопрос — `material_rules_empty`: если цех
   сознательно оставил правила по умолчанию, шаг `pricing` не закроется (тест фиксирует текущее поведение отчёта готовности).

---

### Task 1: Сервер — `GET /api/v1/setup`

**Files:**
- Create: `src/bulat/services/setup.py`
- Modify: `src/bulat/api/routers/settings.py` (рядом с `get_offer_readiness`, `settings.py:317`), `README.md` (подраздел после
  «Отчёта готовности цеха» + строка в абзаце «Пустой цех без демо-данных»)
- Test: `tests/test_setup_steps.py` (новый), `tests/test_web_fixtures.py` (фикстура `setup.json`: функция-строитель и
  строка в `FIXTURE_ROUTES` по образцу `legal-entities.json`), `web/src/test/fixtures/setup.json` (создаётся тестом
  фикстур по правилам файла)

**Interfaces:**
- Produces: `setup_steps(s: Session, now: datetime) -> dict` — форма ответа из Global Constraints; `GET /api/v1/setup` →
  200 с этим словарём, `Depends(reader(False, roles=OWNER))`, сессия `S`, время `Depends(now)`.
- Consumes: `offer_readiness(s)`; `ShopSettings`, `LegalEntity`, `Section`, `Worker.archived_at`, `CostCoefficients.valid_from`,
  `User.active`/`role`, `ApiToken` (`kind == TABLET`, `revoked_at is None`, `expires_at > now`).

- [ ] Step 1: тесты `tests/test_setup_steps.py` (сервис через `session`, маршрут через `client_as`):
  `test_empty_database_is_200_and_zero_of_seven` (без цеха: 200, семь шагов в порядке дизайна, `done == 0`,
  `complete is False`); `test_shop_step` (строка `ShopSettings` → `shop` сделан); `test_requisites_need_active_entity_with_required_fields`
  (нет юрлица — нет; юрлицо с пустыми реквизитами — нет; заполненное без ИНН — да; архивное не считается);
  `test_sections_and_workers_count` (`count` равен числу; архивный работник не считается);
  `test_pricing_follows_offer_readiness` (пусты тариф/операции/правила — `missing` с тремя кодами; закрыты по одному —
  список убывает; все три — сделано); `test_coefficients_need_effective_row` (строка с `valid_from` завтра — нет; сегодня — да;
  без цеха — нет); `test_access_counts_active_non_owner_or_live_tablet` (только владелец — нет; активный staff — да;
  неактивный staff — нет; действующий планшет — да; отозванный и просроченный — нет); `test_all_done_is_complete`
  (`done == 7`, `complete is True`); `test_setup_writes_no_journal_row` (число строк журнала до и после чтения равно);
  `test_non_owner_forbidden` (staff, technologist, master — 403 `role_forbidden`; агент — 403 `humans_only`; рабочий и
  планшет — 403; без токена — 401).
- [ ] Step 2: прогон через remote.sh: `tests/test_setup_steps.py` — FAIL.
- [ ] Step 3: `services/setup.py` (шаги — таблица-список `(key, проверка)`, один проход, без записи; `offer_readiness`
  вызывается один раз и делится между `requisites` и `pricing`), маршрут в `routers/settings.py`, фикстура
  `setup.json`, README (поля ответа, условия «сделано», «только владелец, ничего не пишет»).
- [ ] Step 4: remote.sh: `tests/test_setup_steps.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py`,
  `tests/test_web_fixtures.py`, затем полный прогон — PASS (кроме известных).
- [ ] Step 5: сообщение коммита `commit-msg-48-task1.txt`.

### Task 2: Веб — блок «Начало работы» на экране «Утро»

**Files:**
- Create: `web/src/morning/setup-checklist.tsx`
- Modify: `web/src/morning/morning-page.tsx` (блок над `ProfitBlock` и под `NoShop`; запрос `/setup` — только при
  `me?.role === "owner"`), `web/src/i18n/ru.ts` (ключи `setup.*`), `README.md` (абзац про экран «Утро»)
- Test: `web/src/morning/setup-checklist.test.tsx` (новый), `web/src/morning/morning.test.tsx` (в общие `ROUTES` добавить
  `"GET /setup"` с завершённым ответом из фикстуры, в `NO_SHOP` — ответ «0 из 7»)

**Interfaces:**
- Consumes: `GET /setup` из задачи 1 (тип `SetupReply = {steps: {key: StepKey; done: boolean; count: number | null; missing:
  string[]}[]; done: number; total: number; complete: boolean}`); `useApi(path | null, {refresh: true})`, `useAuth()`.
- Produces: `SetupChecklist()` — без пропсов; сам решает, что рисовать. Таблица `key → вкладка` в одном месте файла:
  `shop`→`shop`, `requisites`→`requisites`, `sections`→`sections`, `workers`→`workers`, `coefficients`→`coefficients`,
  `access`→`users`, `pricing`→первая из `missing` по порядку `tariffs_empty`→`tariffs`, `operations_empty`→`quote-operations`,
  `material_rules_empty`→`materials`. Адрес — `/settings?tab=<id>`; значение вкладки сверять с `TABS` в
  `settings-page.tsx` (неизвестное — `/settings`).
- Ключи `ru.ts`: `setup.title` («Начало работы»), `setup.progress` («{done} из {total}»), `setup.step.<key>` (название),
  `setup.why.<key>` (одна фраза «зачем»), `setup.open` («Открыть»), `setup.status.done` / `setup.status.todo` (слова для
  значка), `setup.error` (одна строка ошибки). Первые пять «зачем» — из эскиза: работники — «без них нет отметок и загрузки»,
  тарифы и материалы — «без них нельзя добавить позиции».

- [ ] Step 1: тесты `setup-checklist.test.tsx` (`stubFetch`, `setToken`, `authMe` из фикстур): `0 из 7 на пустом цехе`
  (все семь шагов, у каждого «зачем» и кнопка, `href="/settings?tab=..."`; у `pricing` — на `tariffs`, при
  `missing: ["operations_empty"]` — на `quote-operations`); `3 из 7 — сделанные без кнопки и «зачем», со словом «сделано»`
  (у `sections` видно число); `всё сделано — блок не рисуется` (и до ответа не рисуется); `не владелец — запроса /setup
  нет` (staff: `calls` без `GET /setup`, блока нет); `500 — строка ошибки и «Повторить», остальной экран стоит; повтор
  успешен — блок встал`; `возврат фокуса перечитывает /setup`. В `morning.test.tsx`: `NO_SHOP` — владелец видит и `alert`
  `NoShop`, и «0 из 7»; прежние ожидания `findByRole("alert")` и «ни одной кнопки Повторить» остаются верны.
- [ ] Step 2: `npm --prefix web test` — новые тесты FAIL.
- [ ] Step 3: реализация: блок на примитивах `@desops/ui-kit` и `BlockFrame` экрана «Утро», токены вместо цветов, значок
  и слово статуса вместе; подвал блока без ссылки (место под ссылку плана 47 — комментарий в коде, DOM пуст); `ru.ts`;
  README.
- [ ] Step 4: `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build` — PASS. Проверка
  `desops-architect`: нет «сырых» цветов, у кнопок и ссылок есть доступные имена, шаги — `<ol>`.
- [ ] Step 5: сообщение коммита `commit-msg-48-task2.txt`.
