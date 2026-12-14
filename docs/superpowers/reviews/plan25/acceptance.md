# Приёмка плана 25: КП — отправка, принятие и отказ

Ветка `bulat/offer-25`. Спека — `docs/superpowers/specs/2026-11-28-bulat-quote-design.md`
(§ 5.2–5.3, § 5.6–5.7, § 6 «План 25»); уточнения — бриф задачи 3 и ограничения плана.

## Что сделано

1. Сервисные переходы `send_offer`, `accept_offer`, `decline_offer`: срок по дате цеха, актуальность снимка,
   создание заказа и графика оплаты в одной транзакции с принятием КП, защита от повторного принятия.
2. Маршруты `POST /api/v1/offers/{id}/send`, `/accept`, `/decline`; действия `offer.send`, `offer.accept`,
   `offer.decline` — только человеку с ролью «офис» и выше, `risk="high"`, `never=3`. Документ отклонённого КП
   доступен, исход заявки при отказе от КП остаётся открытым.
3. `uv run bulat demo offers`: только на демо-базе после `demo inquiries`; черновик КМД выпускается,
   отправляется и принимается через сервисы с номером заказа `ДЕМО-ЗАКАЗ-КП`. Цена — середина вилки с `q2`,
   срок действия — текущая дата цеха + 45 дней, изготовление — «20 рабочих дней», оплата — 50 % сразу и 50 %
   через 14 дней. Первый вывод — `offers_accepted=1 orders=1`, повтор — `offers_accepted=0 orders=0` без записей.
4. PDF опускает пустое примечание; заполненное печатается. README описывает переходы, срок и этапы;
   BACKLOG отражает план 25 и оставшуюся приёмку.

## Автоматические проверки

```text
bash .superpowers/sdd/2026-11-29-bulat-offer-acceptance/remote.sh pytest -q tests/test_offers.py tests/test_offers_api.py tests/test_offer_documents.py
78 passed, 1 warning in 42.63s
REMOTE_RC=0

bash .superpowers/sdd/2026-11-29-bulat-offer-acceptance/remote.sh pytest -q tests/test_demo_offers.py tests/test_offer_documents.py
18 passed, 1 warning in 20.73s
REMOTE_RC=0
```

История TDD и полный вывод хвостов — в `.superpowers/sdd/2026-11-29-bulat-offer-acceptance/task-3-report.md`.

Полный набор на ветке после финальной волны исправлений (2026-11-29, узел Linux-узел):

```text
bash …/remote.sh pytest -q
12 failed, 2401 passed, 8 skipped, 1 warning in 856.48s (0:14:16)
REMOTE_RC=1
```

12 красных — известные и на чистом main: `test_backup` × 10, `test_delivery::test_install_unsupported_os_rc2`,
`test_web_fixtures::test_every_fixture_has_route`. Красный `test_runtime_licenses_allowed` (лицензия ReportLab после
переноса в основные зависимости) исправлен отдельным коммитом (`OVERRIDES`).

## Стенд

Прогон 2026-11-29 на эталонном Linux-узле (контейнер `bulat-check:py312`), HTTP-API диспетчера на демо-базе после
`bulat demo inquiries`; одноразовый сценарий удалён. Вывод:

```text
ISSUE 200                                   (PUT цена = середина вилки, 30 % в день принятия + 70 % через 14 дней; выпуск)
SEND 200 sent Письмо клиенту
ACCEPT 201 accepted e189c104-…              (КП принято, создан заказ СТЕНД-ЗАКАЗ-1)
ORDER price 698151.78 offer price 698151.78 equal True
STAGES [('Этап 1', '0.3000', '2026-11-29'), ('Этап 2', '0.7000', '2026-12-13')] sum 1.0000
REPEAT same 200 True                        (тот же номер: тот же заказ, второго нет)
REPEAT other 409 {'error': 'offer_already_accepted', 'detail': {'order_id': 'e189c104-…'}}
DECLINE after accept 409
ORDERS with number ['СТЕНД-ЗАКАЗ-1']        (один заказ)
INQUIRY outcome order
```

Граничные случаи (срок в день `valid_until` и на следующий день, откат при занятом номере, гонка двух принятий,
права мастера, запрет агенту на ступенях 0–2, отказ без причины, документ отклонённой версии, пустое примечание в
PDF) подтверждены автотестами, не стендом: `tests/test_offers.py`, `tests/test_offers_api.py`,
`tests/test_offer_documents.py`, `tests/test_demo_offers.py`.

## Не проверено

Живая приёмка стенда, внешние просмотрщики PDF и реальная отправка клиенту не выполнялись в задаче 3.
