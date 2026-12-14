# Ревью задачи 16, план 6 — раунд 2

## Находки

1. **`tablet timer uses the tablet section only` — ADDRESSED.**
   В тесте убран несуществующий `POST /worker/timer/queue`; после «Пауза» проверяется реальная очередь `pending("tablet:tab-1")`, включая `first.body.section_id === "sec-B"` (`web/src/worker/tablet.test.tsx:446-547`). Проверяется также отсутствие выбора участка и запрет старта для заказа без участка планшета (`web/src/worker/tablet.test.tsx:526-547`).

2. **`kiosk scanner keeps reading after a foreign code` — ADDRESSED.**
   `orderLink` импортирован из `../qr/links`, а тест сначала сканирует ссылку маршрутного листа и проверяет `worker.kiosk.not_a_badge`, затем тем же мок-сканером принимает валидный бейдж рабочего (`web/src/worker/tablet.test.tsx:12`, `web/src/worker/tablet.test.tsx:625-665`).

3. **`kiosk badge sign-in hints pay only to piece workers` — ADDRESSED.**
   Мок использует один маршрут `GET /worker/summary`, переключаемое тело сводки и отдельно проверяет, что вызваны адреса с `worker_id=w-piece` и `worker_id=w-hourly`; для сдельщика проверяется совет, для почасовика — его отсутствие (`web/src/worker/tablet.test.tsx:315-363`, `web/src/worker/tablet.test.tsx:381-441`).

## Новая поломка

Не обнаружена. В диффе меняется только `web/src/worker/tablet.test.tsx`; подтверждаемой диффом Critical/Important-поломки тестируемого продукта или ослабления проверок не найдено.

## Вердикт

all addressed
