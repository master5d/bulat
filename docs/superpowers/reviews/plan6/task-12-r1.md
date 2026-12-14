# Ревью задачи 12, план 6, раунд исправлений 1

## Находки

1. **Important №2 — секрет бейджа не попадает в адрес и хранилища: ADDRESSED.**
   `web/src/settings/credentials.test.tsx:1-107` подключает IndexedDB и собирает значения из localStorage, sessionStorage и всех объектных хранилищ IndexedDB; `:147-157` проверяет правильный `data-qr-text`, `/settings/badge`, `location.state === null`, отсутствие секрета в `window.location.href` и хранилищах.

2. **Important №1 — задание ПИН из настроек: ADDRESSED.**
   `web/src/settings/credentials.test.tsx:160-218` проверяет невалидный ПИН без PUT, валидный `1234` с ровно одним `PUT /workers/<id>/pin` и телом `{"pin":"1234"}`, закрытие диалога, повторный GET работников, статус «есть» и отсутствие ПИН в хранилищах.

3. **Minor №1 — вкладка «Планшеты» видна всегда: ADDRESSED.**
   `web/src/settings/settings-page.tsx:13-19,47-59` использует единый список из семи вкладок, включая `tablets`; `web/src/settings/settings.test.tsx:29` содержит `tablets` после `workers`; `web/src/settings/credentials.test.tsx:221-233` начинает с `?tab=workers` и переключается кликом на вкладку планшетов.

4. **Minor №2 — порядок участков: ADDRESSED.**
   `web/src/orders/route-sheet.test.tsx:18-22` отдаёт участки в обратном порядке, а `:56-71` проверяет строки таблицы в порядке «Сборка», «Заготовка», «Покраска» и отсутствие сырых даты и количества.

5. **Находка контроллера — форматирование чисел и дат маршрутного листа: ADDRESSED.**
   `web/src/lib/format.ts:87-91` экспортирует перенесённый `formatQuantity`, `web/src/worker/master/day-approval.tsx:15,53-64` использует его без локальной копии; `web/src/orders/route-sheet.tsx:8,67-80,104-119` форматирует даты, количество и массу и заменяет произвольный `max-w-[180px]` на `max-w-48`. Тесты в `web/src/lib/format.test.ts:31-35` и `web/src/orders/route-sheet.test.tsx:52-71` покрывают значения из требования.

## Новая поломка

**Critical/Important: не обнаружена.** В изменённом diff перенос `formatQuantity` сохраняет прежнее поведение и обновляет оба места импорта; проверки раунда добавлены в заявленном объёме. Тесты по контракту ревью не запускались.

## Вердикт

all addressed
