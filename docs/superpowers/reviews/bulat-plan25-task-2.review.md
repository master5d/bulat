# Ревью: план 25, задача 2 (КП: API, поля payload, документы), 850b61a..3f004e2

## Spec compliance
- ✅ `offer_payload` содержит sent_at/sent_by/sent_note/accepted_at/accepted_by/declined_at/declined_by/decline_reason/order_id: `entity()` (serialize.py:47-59) отдаёт все колонки модели (models.py:821-832), исключён только `snapshot` (serialize.py:212).
- ✅ `expired` = статус issued/sent и `valid_until < сегодня цеха` (serialize.py:224-228); черновик и итоговые статусы не истекают. Граница строгая `<`: в день окончания срока не истекло. В сервисе та же граница (`_require_unexpired`, services/offers.py:371-373); принятие в день окончания и отказ на следующий день покрыты тестами задачи 1 с подменой `shop_today` (test_offers.py около 739-844).
- ✅ `POST /offers/{id}/accept` -> 201 `{"offer", "order_id"}` (routers/offers.py:74-82); send и decline -> `offer_payload`.
- ✅ Документ отклонённой версии отдаётся (`DECLINED` в `_DOCUMENT_STATUSES`, services/offers.py:485); черновик по-прежнему 409 `offer_not_issued` (test_offers_api.py:96-98).
- ✅ Мастер 403 `role_forbidden` на все три маршрута; агент 403 `humans_only` на маршрутах и `action_not_for_agents` на `/agent/actions/offer.*` при ступенях 0, 1, 2; КП и список заказов не меняются (последний тест test_offers_api.py).
- ✅ Сквозной тест: выпуск -> send -> accept -> GET заказа, `price_net` заказа = цене КП, этапы 0,4/0,6, повторный accept 409 `offer_already_accepted`; истёкшее accept 409 `offer_expired`; decline без причины и с пробелами 422.
- ✅ Правка `test_offer_outcome_routes` приводит тест к контракту accept; проверка статуса и id версии не ослаблена (те же проверки над `payload["offer"]`), добавлена сверка `order_id`. Расхождения контракта между test_offers.py и test_offers_api.py нет: оба ждут `{"offer", "order_id"}`.
- ✅ Новых форматов ошибок нет; схемы `OfferSendInput/AcceptInput/DeclineInput` и действия реестра (risk high, never 3, без agent) на месте.

## Issues
### Critical
Нет.
### Important
Нет.
### Minor
1. tests/test_offers.py (правка в `test_offer_outcome_routes`): `payload["order_id"] == payload["offer"]["order_id"]` истинно и при двух `None`; добавить проверку непустоты `order_id`. Сквозной API-тест это закрывает, ослабления нет.
2. src/bulat/api/schemas.py:560-569: `OfferAcceptInput.number` без `max_length=32` при `String(32)` в заказе (models.py:388); `OfferSendInput.note` и `OfferDeclineInput.reason` без лимита (у `OfferUpdateInput.note` лимит 4000). Слишком длинный номер даст ошибку БД вместо 422. Тот же паттерн у существующего ввода заказа.
3. tests/test_offers_api.py: в API-тестах нет `send` истёкшего КП (409 `offer_expired`) и принятия при `valid_until = сегодня`; граница покрыта только сервисным тестом.
4. tests/test_offers_api.py, последний тест: `action_not_for_agents` не зависит от ступени (в `run_agent_action` отказ `not spec.agent` идёт до чтения ступени), цикл по ступеням 0..2 с SQL-вставкой в `action_stages` проверяет одно и то же и записывает ступени для действий, которым `set_stage` отказал бы (422). Безвредно.

## Strengths
- Минимальный дифф: поля, схемы и сериализация уже были сделаны задачей 1; добавлены только контракт accept и `DECLINED` в документах.
- Для агента закрыты обе линии: `human_action` на маршрутах и `agent=False` в реестре; тест проверяет неизменность КП и числа заказов.
- Сквозной тест сверяет деньги через `Decimal`.
- Контракт accept приведён единообразно в обоих тестовых файлах.

Вердикт: Approved
