# Ревью задачи 24, план 6

## Spec compliance

- ✅ Масса на `/w/` и `/w/o/<id>` форматируется через `formatQuantity`, поэтому `12.500` отображается как `12,5`: `web/src/worker/home-page.tsx:155-159`, `web/src/worker/timer-page.tsx:522-526`.
- ✅ `BadgePrintPage` использует `InShellContext`: внутри оболочки возвращает `div`, вне оболочки сохраняет один `main`; содержимое и классы не меняются: `web/src/credentials/badge-print.tsx:55-88`, `web/src/credentials/badge-print.tsx:90-120`.
- ✅ `resetBackoff(owner, channel, now)` обновляет только совпадающие отложенные записи, не меняет `attempts`, использует одну `readwrite`-транзакцию и возвращает число изменений: `web/src/worker/queue.ts:128-152`.
- ✅ Обработчик `online` сначала отмечает online, ожидает `resetBackoff`, при его ошибке всё равно вызывает отправку: `web/src/worker/use-flush.ts:86-94`.
- ✅ Остальные правила очереди и backoff не меняются в диффе; существующая отправка по-прежнему удаляет 200/201, останавливается на 401 и backoff-ит сеть/429/5xx: `web/src/worker/queue.ts:183-297`.
- ✅ Итог утверждения дня получил `role="status"` без изменения текста или классов: `web/src/worker/master/day-approval.tsx:183-191`.
- ✅ Тест `order mass formatted like cockpit` проверяет оба маршрута, входные `mass_t: "12.500"`, отображение `12,5` и отсутствие сырой строки: `web/src/worker/timer.test.tsx:573-591`.
- ✅ Тест `badge print in cockpit has one main` проверяет внешний `main`, `InShellContext`, QR, ФИО, очистку состояния/URL и ровно один `main`; отдельный тест проверяет режим вне оболочки: `web/src/worker/master/master.test.tsx:281-345`.
- ✅ Тест `online sends at once despite backoff` засевает запись с backoff, проверяет отсутствие запроса до `online`, ровно одну отправку, пустую очередь и `worker.queue.synced`; точечный тест проверяет фильтрацию `resetBackoff`: `web/src/worker/offline.test.tsx:386-423`.
- ✅ Тест `approve day summary is a status` проверяет утверждение дня и ближайший `[role="status"]`: `web/src/worker/master/master.test.tsx:233-259`.
- ✅ Дифф содержит требуемую строку аудита: `logs/desops.log:30`.
- ⚠️ Cannot verify from diff — исторический Step 2-прогон до реализации (обязательные тесты должны были быть красными) не воспроизводится по итоговому диффу; отчёт его не заявляет: `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-24-brief.md:26-45`.
- ⚠️ Cannot verify from diff — Python-проверка не выполнена из-за ошибки доступа uv к `.git`; это явно указано в отчёте исполнителя, а не скрыто: `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-24-report.md:49-60`.
- ✅ По отчёту исполнителя vitest достиг ожидаемого счёта 228, typecheck/build завершились с кодом 0: `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-24-report.md:25-47`.

## Issues

Нет подтверждённых дефектов по диффу. Ограничения воспроизводимости перечислены в `Spec compliance`; тесты проекта в рамках этого ревью не запускались по условиям пакета.

## Strengths

- Изменения локальны и соответствуют заявленной области задачи: масса, структура печати, сброс backoff при `online` и доступность итога для скринридера.
- Обработчик `online` сохраняет отказоустойчивость: ошибка IndexedDB-сброса не подавляет обычную попытку flush.
- Тесты проверяют не только позитивный результат, но и отсутствие сырой массы, отсутствие секрета в URL, очистку очереди и сохранение отдельного режима печати.
- В диффе нет адресов узлов, ключей шлюза или локальных путей машины; единственные URL в тестовых данных — `http://testserver`.

## Вердикт

spec ✅; quality approved
