# Приёмка плана 26: отчёт готовности цеха к расчёту и выпуску КП

Ветка `bulat/readiness-26`. Спека — `docs/superpowers/specs/2026-11-28-bulat-quote-design.md`
(§5.5, §6 «План 26»); границы реализации — брифы и ограничения плана.

## Что сделано

1. Читающий сервис `offer_readiness`: недостающие тарифы, операции со ставками, правила материалов,
   активное юрлицо и его реквизиты. Стабильный порядок строк, `ready` означает пустой список; записей и оценок нет.
2. `GET /api/v1/settings/offer-readiness`: владелец, офис, технолог и агент читают; мастер получает 403,
   POST/PUT — 405. Путь зарегистрирован в `AGENT_READABLE`.
3. MCP `get_offer_readiness`: GET без аргументов, описание «Чего не хватает цеху для расчёта и выпуска КП».
4. README описывает адрес и формат; BACKLOG фиксирует умолчание оплаты юрлица вне отчёта
   (настройки в коде нет) и блок на экране в плане 27.

## Автоматические проверки

Команды и фактические хвосты вывода — в
`.superpowers/sdd/2026-11-29-bulat-offer-readiness/task-2-report.md`.

Все четыре команды приёмки из брифа завершились кодом 0. Полный набор выполнен один раз:

```text
bash .superpowers/sdd/2026-11-29-bulat-offer-readiness/remote.sh pytest -q
12 failed, 2428 passed, 8 skipped, 1 warning in 860.10s (0:14:20)
REMOTE_RC=1
```

Список падений совпал с известным перечнем из брифа: `test_backup` (ошибка `pg_dump_failed`),
`test_delivery::test_install_unsupported_os_rc2` (127 вместо 2: не найдены `dirname` и `date`),
`test_web_fixtures::test_every_fixture_has_route` (нет маршрута для `inquiry-intake.json`).
Фактический хвост с именами каждого теста сохранён в отчёте задачи 2. Чистый main отдельно не прогонялся.

## Стенд

Прогон 2026-11-29 на эталонном Linux-узле (`bulat-check:py312`), HTTP-API демо-базы, одноразовый сценарий удалён:

```text
после `demo seed`:           200, ready False, [tariffs_empty, operations_empty, material_rules_empty,
                                                legal_requisites_incomplete ×2]
после `demo inquiries` (диспетчер): 200, ready False, один пункт legal_requisites_incomplete —
    ООО «Демо-Металл», missing [address, bank_name, bank_account, bik, signer_name, signer_title],
    where /legal-entities/<id>/requisites
POST на адрес отчёта: 405
```

Находка: `bulat demo inquiries` заполняет реквизиты только того юрлица, на которое выпускается демо-КП; второе
демо-юрлицо остаётся без реквизитов, поэтому демо-цех не даёт пустого отчёта (Review Focus 3 плана выполняется только
после ручного заполнения). Отчёт работает верно: это не дефект отчёта, в BACKLOG записано как долг демо.
Пустой цех без строки настроек (`ShopSettings`) отчёт строит, а не отвечает 404 (тест
`test_report_without_shop_settings_row_is_not_an_error`, исправление после финального ревью).
Повтор вызова и неизменность таблиц и журнала подтверждены автотестами, не стендом.

## Не проверено

Живая демо-приёмка остаётся контроллеру. Экран отчёта входит в план 27.
