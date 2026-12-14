# План 36. Установка с пустой базой (`--empty`)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `sh install.sh --empty` ставит Булат без демо-данных: схема, сервисы, токен диспетчера, ни одного пользователя и заказа.

**Architecture:** параметр `empty` у `bootstrap` (`src/bulat/demo/bootstrap.py`), флаг `--empty` у `bulat demo bootstrap` (`src/bulat/cli.py`), флаг `--empty` у `install.sh` с отдельной итоговой справкой.

**Tech Stack:** Python 3.12, SQLAlchemy, pytest (Postgres через `remote.sh`), POSIX sh.

**Spec:** `docs/superpowers/specs/2026-12-04-bulat-shop-install-design.md`.

## Global Constraints

- Режим `empty`: состояние базы `demo` (`ShopSettings.name == "Демо-цех"`) → `DemoRefused` (`demo_refused`, rc 2 в CLI); засев (`seed_demo`) и `load_statement` не вызываются; пользователей и заказов не создаётся.
- Токен: имя агента `dispatcher`, файл `--agent-token-out` с правами `0600`, запись через временный файл (как сейчас); файл на месте — токен не перевыпускается.
- Вывод CLI: `bootstrap=empty` (токен выпущен) или `bootstrap=present` (ничего не сделано). Прежнее поведение без `--empty` не меняется.
- Секреты (пароль базы, токен, пароль владельца) не печатаются и не попадают в argv. Справка установщика секретов не содержит.
- Прежние тесты и права не ослаблять. Исполнитель не коммитит; `git add` поимённо. README и BACKLOG корня правит контроллер.
- Известные красные вне пакета: `tests/test_delivery.py::test_install_unsupported_os_rc2`, `tests/test_backup.py`, `tests/test_web_fixtures.py::test_every_fixture_has_route`.
- Тесты Python: `remote.sh pytest <путь>` (на ARM-ноутбуке локально не идут).

## Review Focus

1. Повторный `--empty` на уже установленной базе не меняет данные и не перевыпускает токен, пока файл есть; пропал файл — новый токен, старые отозваны.
2. `--empty` на «Демо-цех» отказывает `demo_refused`, ничего не записывает и не стирает файл токена.
3. После `--empty` в базе ноль строк в `users`, `orders`, `money_operations`; `ShopSettings` не создаётся.
4. Реальный цех (имя не «Демо-цех», есть заказы) в режиме `--empty` считается нормальным состоянием (не `foreign`-отказом): обновление проходит.
5. Установщик без `--empty` ведёт себя как раньше (демо-засев, прежняя справка); неизвестный аргумент даёт `install: arguments_invalid`.

---

### Task 1: Режим `empty` у bootstrap и CLI

**Files:**
- Modify: `src/bulat/demo/bootstrap.py`, `src/bulat/cli.py`
- Test: `tests/test_demo_bootstrap.py`

**Interfaces:**
- Consumes: `_state(s) -> Literal["empty","demo","foreign"]`, `issue_agent_token`, `revoke_agent_tokens`, `_write_token`, `DemoRefused` (все уже в модуле).
- Produces: `bootstrap(s: Session, *, today: date, token_out: Path, empty: bool = False) -> Literal["seeded", "present", "empty"]`; команда `bulat demo bootstrap --today D --agent-token-out P [--empty]`.

- [ ] **Step 1: Тесты** в `tests/test_demo_bootstrap.py` (образец — существующие тесты файла):
  `test_bootstrap_empty_mode_issues_token_without_seed` — на пустой базе `bootstrap(..., empty=True)` возвращает `"empty"`, файл токена есть и разрешается в `AGENT`/`dispatcher`, `Order`, `User`, `MoneyOperation`, `ShopSettings` — нули;
  `test_bootstrap_empty_mode_second_run_keeps_token` — второй вызов возвращает `"present"`, содержимое файла то же, активных агентских токенов один;
  `test_bootstrap_empty_mode_rewrites_missing_token` — файл удалён → `"empty"`, новый токен, старый отозван (активных один);
  `test_bootstrap_empty_mode_refuses_demo_shop` — после `seed_demo` вызов с `empty=True` бросает `DemoRefused`, файл токена не создан;
  `test_bootstrap_empty_mode_accepts_real_shop` — `make_shop` с именем не «Демо-цех» и пользователь/заказ в базе: `empty=True` не бросает, выпускает токен, данные целы;
  `test_bootstrap_cli_empty_output` — по образцу `test_bootstrap_cli_output`: с `--empty` печатает `bootstrap=empty`, повтор — `bootstrap=present`.
- [ ] **Step 2: Прогон** `remote.sh pytest tests/test_demo_bootstrap.py` — новые тесты красные.
- [ ] **Step 3: Реализация** `bootstrap(..., empty: bool = False)` в `src/bulat/demo/bootstrap.py`: при `empty` — состояние `demo` → `DemoRefused`, иначе выпуск токена только если `token_out` не существует (revoke → issue → `_write_token`), возврат `"empty"`/`"present"`, без `seed_demo`/`load_statement`; ветка без `empty` не меняется. В `src/bulat/cli.py`: `bootstrap_parser.add_argument("--empty", action="store_true")`, передача в `bootstrap(...)` из `_demo_bootstrap`.
- [ ] **Step 4: Прогон** `remote.sh pytest tests/test_demo_bootstrap.py` — все зелёные, прежние тесты файла тоже. Не коммитить.

### Task 2: `install.sh --empty`

**Files:**
- Modify: `install.sh`
- Test: `tests/test_delivery.py`

**Interfaces:**
- Consumes: `bulat demo bootstrap --today D --agent-token-out P [--empty]` (задача 1).
- Produces: `sh install.sh [--today ГГГГ-ММ-ДД] [--empty]`; в режиме `--empty` итоговая справка без строки про «пароль владельца демо».

- [ ] **Step 1: Тесты** в `tests/test_delivery.py` (образец — тесты `install_dir` на подложных командах):
  `test_install_empty_passes_flag_to_bootstrap` — с `--empty` в журнале вызовов docker есть `demo bootstrap --today … --agent-token-out /run/bulat/agent/dispatcher.token --empty`;
  `test_install_default_has_no_empty_flag` — без `--empty` строки с `--empty` в журнале нет (прежнее поведение);
  `test_install_empty_output_explains_owner_creation_without_secret` — вывод содержит `users add --login owner` и `--role owner`, не содержит слова «демо»; пароль базы в выводе отсутствует (как в `test_install_output_has_no_secret`);
  `test_install_unknown_argument_rc2` — `--bogus` → rc 2, в stderr `install: arguments_invalid`.
- [ ] **Step 2: Прогон** `remote.sh pytest tests/test_delivery.py` — новые тесты красные.
- [ ] **Step 3: Реализация** в `install.sh`: разбор `--empty` в цикле аргументов (переменная `EMPTY`), добавление ` --empty` к вызову `bulat demo bootstrap`, итоговая справка `case`-веткой: при `--empty` — адрес и туннель как сейчас, затем «владельца заводит `docker compose exec -T core bulat users add --login owner --display-name <имя> --role owner --password-stdin`» и строка про бэкап; шапку файла дополнить описанием флага.
- [ ] **Step 4: Прогон** `remote.sh pytest tests/test_delivery.py` — новые зелёные, красным остаётся только известный `test_install_unsupported_os_rc2`. Не коммитить.
