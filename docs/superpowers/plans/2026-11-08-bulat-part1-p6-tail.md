# Хвост приёмки части 1 — обрыв ответа модели и мелочи плана 8 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** закрыть п. 6 §7.8 по отказам модели (порог владельца — не больше 10 % вызовов) и три мелочи финального ревью
плана 8; свести готовность части 1 по §7.8 в один документ.

**Architecture:** причина отказов «не JSON» измерена контроллером 2026-11-08 (трасса прогона 3 приёмки п. 6): все пять
отказов из 14 вызовов — `finish_reason: "length"` при `completion_tokens == 300`, видимый ответ 0–135 знаков (пул
тратит лимит на скрытое рассуждение). Лечение — бюджет ответа, а не повтор и не `response_format`. Мелочи — в местах,
которые назвало финальное ревью плана 8.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, pytest (как в планах 2–8).

**Spec:** `docs/superpowers/specs/2026-11-01-bulat-design.md` (§7.8 п. 6, п. 8). Решения владельца:
порог п. 6 принят 2026-11-08 (`BACKLOG.md`, «Долг плана 8»).

## Global Constraints

- LLM — только через шлюз по алиасу пула (`BULAT_LLM_POOL`); имя пула и адрес шлюза в репо не пишутся.
- Данные — только вымышленные; ИНН и счета демо — с «00».
- Без `response_format` в запросе: не все пулы его держат (план 4, D2) — правило остаётся.
- Миграция `0008_external_links` не выпущена (ни на одной поставке не применялась): правится сама, новая не заводится.
- Проверка: `uv run pytest -q`, `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build`.

## Review Focus

- Ответ шлюза с `finish_reason: "length"`, но с полным годным JSON — должен приниматься (обрыв — только когда
  разобрать нельзя).
- `BULAT_LLM_MAX_TOKENS` пустая, `0`, `-5`, `abc` — пустая значит по умолчанию, остальное — отказ при запуске, не
  при первом вызове.
- Неверный `BULAT_ELBA_URL` при нажатии кнопки в кабине и при одобрении решения — понятный отказ API, не 500.
- Связь Эльбы без организации — отказ базы, а не тихая вторая строка.

---

### Task 1: Бюджет ответа модели и код обрыва

**Files:**
- Modify: `src/bulat/llm.py`
- Modify: `src/bulat/dispatcher/prompts.py`
- Modify: `README.md`
- Test: `tests/test_llm.py`

**Interfaces:**
- Produces: `GatewayClient(base_url, pool, *, key=None, timeout=30.0, max_tokens=1024)`;
  `DEFAULT_MAX_TOKENS = 1024`; `gateway_from_env` читает `BULAT_LLM_MAX_TOKENS`; `ModelAnswerInvalid("truncated")`.

- [ ] **Step 1: Тесты** в `tests/test_llm.py`:
  - `test_complete_json_posts_pool_and_messages` — `max_tokens == 1024` (было 300), `"response_format" not in body`;
  - `test_max_tokens_from_constructor` — `GatewayClient(..., max_tokens=2048)` шлёт `2048`;
  - `test_truncated_answer_is_its_own_class` — ответ `{"choices": [{"finish_reason": "length", "message": {"content":
    "{\"choice\": null, \"category\": \"materials\", \"reason\": \"Назнач"}}]}` → `ModelAnswerInvalid`, `str(err) ==
    "truncated"`;
  - `test_truncated_empty_content_is_truncated` — `finish_reason: "length"`, `content: ""` → `"truncated"`;
  - `test_length_with_complete_json_is_accepted` — `finish_reason: "length"`, content `{"a": 1}` → `{"a": 1}`;
  - `test_not_json_without_length_stays_not_json` — `finish_reason: "stop"`, content `"привет"` → `"not_json"`;
  - `test_gateway_from_env_max_tokens` — `BULAT_LLM_MAX_TOKENS` нет / `""` → 1024; `"2048"` → 2048; `"0"`, `"-5"`,
    `"abc"` → `ValueError("llm_max_tokens_invalid")`.
- [ ] **Step 2: Прогнать** `uv run pytest tests/test_llm.py -q` — новые падают.
- [ ] **Step 3: Реализация.** `_content` возвращает и `finish_reason`; `complete_json` при `ModelAnswerInvalid("not_json")`
  разбора и `finish_reason == "length"` поднимает `ModelAnswerInvalid("truncated")`. В `SYSTEM_PROMPT` строка о
  категории: «Категория — одно из value в categories[<вид>], а не имя вида: слово none — вид, не категория.»
  (измерено в прогоне 2 приёмки: модель ответила `category: "none"`). README: строка `BULAT_LLM_MAX_TOKENS` — бюджет
  ответа, по умолчанию 1024; пулы с рассуждением тратят его до видимого ответа.
- [ ] **Step 4: Прогнать** `uv run pytest tests/test_llm.py tests/test_dispatcher_allocate.py -q` — зелёный.
- [ ] **Step 5: Коммит** `feat(llm): бюджет ответа 1024 и код обрыва truncated`.

### Task 2: Неверные настройки Эльбы — отказ API, не 500

**Files:**
- Modify: `src/bulat/country/ru/elba/client.py`
- Modify: `src/bulat/cli.py`
- Test: `tests/test_elba_client.py`, `tests/test_elba_sync.py`

**Interfaces:**
- Produces: `ElbaConfigError(ElbaError, BulatError)`, `code == "elba_config_invalid"`, `http_status == 503`,
  `detail == {"reason": "elba_url_invalid" | "elba_timeout_invalid"}`; `elba_from_env` поднимает его вместо `ValueError`.
  `ElbaClient.__init__` по-прежнему поднимает `ValueError` (прямой вызов кодом — ошибка программиста).

- [ ] **Step 1: Тесты:** `elba_from_env({"BULAT_ELBA_KEY": "k", "BULAT_ELBA_URL": "ftp://x"})` →
  `ElbaConfigError`, reason `elba_url_invalid`; timeout `abc` и `0` → reason `elba_timeout_invalid`; HTTP-ручка
  выгрузки счёта в Эльбу при `BULAT_ELBA_TIMEOUT=abc` → 503, код `elba_config_invalid`; `elba poll` при том же →
  rc 2, в stderr `elba: elba_config_invalid`.
- [ ] **Step 2: Прогнать** — падают (сейчас `ValueError` → 500).
- [ ] **Step 3: Реализация.** `elba_from_env` ловит `ValueError` конструктора и разбора таймаута и поднимает
  `ElbaConfigError`; `_elba_poll` ловит `ElbaError` вместо `ValueError`.
- [ ] **Step 4: Прогнать** `uv run pytest tests/test_elba_client.py tests/test_elba_sync.py -q` — зелёный.
- [ ] **Step 5: Коммит** `fix(elba): неверные настройки — 503 elba_config_invalid, не 500`.

### Task 3: Связь Эльбы всегда с организацией

**Files:**
- Modify: `src/bulat/db/models.py`
- Modify: `migrations/versions/0008_external_links.py`
- Modify: `tests/test_elba_contract.py` (только комментарий строки 277)
- Test: `tests/test_elba_sync.py`

- [ ] **Step 1: Тест** `test_external_link_requires_organization` — `ExternalLink` без `organization_id` → `IntegrityError`
  при flush.
- [ ] **Step 2: Прогнать** — падает.
- [ ] **Step 3: Реализация.** `organization_id` — `nullable=False` в модели и в `0008`; тип `Mapped[str]`. Комментарий
  `tests/test_elba_contract.py:277` — «Сверяем перечисления».
- [ ] **Step 4: Прогнать** `uv run pytest tests/test_elba_sync.py tests/test_migrations.py -q` — зелёный.
- [ ] **Step 5: Коммит** `fix(elba): external_links.organization_id NOT NULL`.

### Task 4: Замер п. 6 и сводка части 1 (контроллер)

- [ ] Прогон приёмки п. 6 дважды на свежей базе (как в плане 8), дописать прогоны 3 и 4 в
  `docs/superpowers/reviews/plan8/acceptance.md` против порога владельца.
- [ ] `docs/superpowers/reviews/part1-readiness.md` — каждый пункт §7.8: статус, где принят, чем проверен, что осталось.
- [ ] BACKLOG: статус долга плана 8 по сделанному.
