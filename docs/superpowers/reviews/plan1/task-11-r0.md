# Ревью задачи 11 (HTTP API), раунд 0

База e2091fd, голова — рабочее дерево (не закоммичено, это не находка). Проверено по диффу; вне диффа смотрел только сигнатуры сервисов (`services/settings.py`, `services/time_entries.py`, `services/orders.py`, `journal.parse_actor`) и один микро-прогон `**pydantic_model` (см. Important 1).

## Spec Compliance

- ❌ Issues found:
  - Три маршрута из таблицы брифа не работают: `POST /sections/{id}/piece-rates`, `POST /workers`, `POST /workers/{id}/pay-rates` падают в `TypeError` (`src/bulat/api/routers/settings.py:450`, `:455`, `:465`).
  - Деньги в ответах не везде строки через `q2`: `settings.py:417`, `:427`, `:432`, `:450`, `:465` отдают сырые значения; `app.py:131-132` и `_entity` округляют через `Decimal.quantize` (ROUND_HALF_EVEN), а не через `money.q2` (ROUND_HALF_UP).
  - «Фабрика строится из `BULAT_DATABASE_URL` при первом запросе» не выполнено: фабрика строится на каждый запрос (`src/bulat/api/deps.py:216`).
- ✅ Остальное по брифу: `create_app(session_factory=None)`; `/docs` и `/redoc` выключены, схема `/api/v1/openapi.json` (`app.py:147`); `get_actor` с 400 `actor_required` на пустой и неверный заголовок (`deps.py:228-234`); `BulatError` → `{"error", "detail"?}` со статусом `http_status` (`app.py:149-154`); 201/200 для `time-entries` (`time_entries.py:491-498`); `serve` на `127.0.0.1:8000` (`cli.py:36-40`); фикстура `client` с коммитом (`conftest.py:62-67`, `app.py:178-188`); все 8 тестов брифа есть (плюс `test_duplicate_order_number_conflict`, лишний, но полезный).
- ⚠️ Cannot verify from diff: маршрут `POST /counterparties` молча отбрасывает `vat_mode` (`settings.py:432`), хотя бриф включает его в тело; нужно решить, считается ли это поведением (у `create_counterparty` параметра нет, `services/settings.py:118-125`). Падение `test_sections_load_endpoint` (`NameError: make_coefficients`) — известная находка контроллера, здесь не считается; после правки импорта тело теста (`tests/test_api.py:715-725`) соответствует брифу.

## Strengths

- `Depends(get_session, scope="function")` (`routers/*.py`) заставляет коммит идти до отправки ответа: ошибка коммита становится ответом, а не обрывом после 200.
- Обработчики ошибок покрывают `BulatError`, валидацию, `HTTPException` с `{"error"}`-телом, `IntegrityError` (23505 → 409) и `DataError`; русских текстов нет (`app.py:149-176`).
- `APIModel` с `extra="forbid"` (`schemas.py:524-525`) отсекает опечатки в телах.
- Идемпотентность отметки сделана тонко: тело повтора берётся из того же `_entry`, поэтому `second.content == first.content` (`time_entries.py:491-498`, тест `tests/test_api.py:741`).
- Экономика отдаёт `fact_total = None` честно, без нуля (`reports.py:358`, тест `:701-705`).

## Issues

### Critical (Must Fix)

нет.

### Important (Should Fix)

1. **Три маршрута падают с 500.** `src/bulat/api/routers/settings.py:450` (`add_piece_rate(..., **body)`), `:455` (`create_worker(..., **body)`), `:465` (`add_pay_rate(..., **body)`): `body` — pydantic-модель, а не словарь. Замер: `f(**Model(a=1))` → `TypeError: argument after ** must be a mapping, not W`. Маршруты `workers`, `piece-rates`, `pay-rates` из брифа не работают, а без рабочих и ставок нельзя пройти цепочку «рабочий → ставка → отметка» через API. Чинить: `**body.model_dump()`. Тестов на эти маршруты нет, поэтому зелёный прогон ничего не говорит (см. пункт 4).
2. **Engine и пул соединений создаются на каждый запрос и не закрываются.** `src/bulat/api/deps.py:215-225`: `make_session_factory(os.environ["BULAT_DATABASE_URL"])` вызывается внутри `get_session`; `session.close()` возвращает соединение в пул engine, который никто не `dispose()`. Каждый запрос оставляет новый пул, и сервер исчерпает соединения PostgreSQL. Бриф требует построить фабрику один раз при первом запросе. Чинить: модульный кэш (`functools.lru_cache` на функцию, читающую `BULAT_DATABASE_URL`) или хранение фабрики в `app.state`; отсутствие переменной — понятная ошибка, а не `KeyError` → 500.
3. **Деньги и доли идут мимо `q2` и с другим режимом округления.** Глобальное ограничение: «округление … ROUND_HALF_UP — только на выходе API (`money.q2`)».
   - `app.py:131-132` (`fixed`) и `_entity` (`app.py:135-143`) используют `Decimal.quantize` в режиме контекста (по умолчанию ROUND_HALF_EVEN): `amount`, `price_net`, `planned_rate` отдаются не через `q2`.
   - Ответы POST для `coefficients` (`settings.py:417`), `legal-entities`, `counterparties` не квантуются вовсе (GET `coefficients` на `settings.py:422` — квантуется, ответы POST и GET расходятся).
   - `piece-rates.rate` (`:450`) и `pay-rates.amount` (`:465`) после починки пункта 1 пойдут без `decimals` — деньги без `q2`.
   Чинить: деньги — `money()`/`q2`; доли и нагрузка — отдельный helper с явным `ROUND_HALF_UP`; список `decimals` дополнить для `rate` и `amount` у `PieceRate`/`PayRate`.
4. **Тестами покрыты 6 из 27 маршрутов** (holidays POST, legal-entities POST, orders POST, time-entries POST, economics, sections/load). В `tests/test_api.py` нет ни одного вызова `POST /workers`, `/pay-rates`, `/piece-rates`, `/sections`, `/orders/{id}/status`, `PUT …/sections|cost-lines|payment-stages`, `…/complete`, `…/costs`, `/time-entries/approve`, `/reject`, `/coefficients`, `/shop` и остальных GET. Именно это пропустило Important 1. Тесты брифа обязательны, но они не доказывают, что таблица маршрутов работает. Чинить: по одному тесту «201/200 и поля ответа» на каждый непокрытый маршрут; для approve/reject — проверка `{"approved": n}` и статуса записи.

### Minor (Nice to Have)

1. `src/bulat/api/app.py:118-124` (`_json`): `hasattr(value, "value")` и `hasattr(value, "hex")` — угадывание типа по атрибутам. `float` и `bytes` имеют `.hex`, поэтому стали бы строкой; любой объект с `.value` вернёт его. Заменить на `isinstance(value, Enum)` и `isinstance(value, UUID)`.
2. `app.py:178-188`: `override` из `create_app(session_factory)` не закрывает сессию (`finally: session.close()` нет). В тесте это даже нужно (одна общая сессия), но при передаче настоящей фабрики сессии протекают; закрепить комментарием или параметром.
3. `app.py:160-164`: обработчик ловит только `fastapi.HTTPException`; ответы Starlette для неизвестного пути и 405 остаются `{"detail": …}` (тест `tests/test_api.py:691` проверяет только код 404, не форму тела). Для единого вида ошибок зарегистрировать `starlette.exceptions.HTTPException`.
4. Хелперы сериализации (`_entity`, `_json`, `money`, `fixed`) лежат в `app.py` и импортируются из него роутерами, а `app.py` импортирует роутеры внутри `create_app` — скрытый циклический импорт. Вынести в `api/serialize.py`; приватные имена из `__all__` (`app.py:197`) убрать.
5. `routers/settings.py:437-440` повторяет проверку `workdays` из `schemas.py:561-566`; ветка в роутере недостижима. Убрать.
6. `routers/orders.py:285`: `session.get(Order, id) or service._order(...)` — обращение к приватной функции сервиса; достаточно `service._order` через публичный геттер (добавить в сервис) либо `session.get` + явный `NotFound`.
7. Неиспользуемые импорты по диффу: `app.py:108` (`make_session_factory`), `orders.py:244,252` (`date`, `money`), `settings.py:389,386` (`PayScheme`, `fixed`), `reports.py:326` (`Decimal`).
8. `settings.py:432`: `vat_mode` у контрагента принимается схемой `TaxInput` и молча выбрасывается; либо отдельная схема без `vat_mode`, либо 422.

## Assessment

**Task quality:** Needs fixes

**Reasoning:** Каркас API и обработка ошибок сделаны аккуратно, но три маршрута из таблицы падают с TypeError (`**body` на pydantic-модели), engine создаётся на каждый запрос без закрытия, а деньги местами идут мимо `q2`; тесты не трогают эти маршруты. Исполнитель не имел PostgreSQL, поэтому проверка маршрутов с базой отложена на раунд починки; после правок нужны тесты на каждый непокрытый маршрут.

VERDICT DROP | чинить `**body` в settings.py:450/455/465, кэш фабрики сессий в deps.py, деньги через q2, добавить тесты на непокрытые маршруты
