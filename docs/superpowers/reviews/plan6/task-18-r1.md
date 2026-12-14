# Ревью задачи 18, план 6 — раунд исправлений 1

Источник проверки: `.superpowers/sdd/2026-11-04-bulat-part1-worker/review-18-r1.diff` (`eb1edb3..6f6dddf`).
Проверены бриф, исходные находки, отчёт исполнителя, Global Constraints и полный diff. Код и спека в этом раунде не изменялись.

## Находки

1. **Important №1 — ADDRESSED.** `invalid_end` теперь выводится с `role="alert"` в `web/src/worker/timer-page.tsx:395`. Это покрывает требование интерфейса; тест `timer actions show errors` также проверяет alert для этой ошибки в `web/src/worker/timer.test.tsx:478-479`.

2. **Important №2 — ADDRESSED.** В `web/src/worker/timer.test.tsx:442-490` добавлен сценарий `timer actions show errors`: он проверяет забытый таймер без кнопки «Пауза», ошибку будущего времени в alert и ошибку старта при сбое IndexedDB с `action_failed` в alert. Проверки используют реальный `TimerPage`, `timersOf` и `cleanup()` между сценариями, а временная подмена `indexedDB.open` восстанавливается.

3. **Important №2 — ADDRESSED.** В `web/src/worker/shell.test.tsx:96-110` добавлен сценарий `flush status unknown on storage failure`: подмена `indexedDB.open` вызывает отказ, проверяются `console.error("worker_queue_status_failed", error)`, отсутствие «всё отправлено» и отсутствие queue status. Это соответствует поведению `useFlush`/`WorkerShell` в diff.

4. **Important №3 — ADDRESSED.** В `web/src/worker/rejected.test.tsx:43-75` сценарий переименован в требуемый, добавлены pending-запись, проверка обоих чисел и ссылки `/w/rejected`, а после dismiss первой записи проверяются её исчезновение, одна оставшаяся rejected-запись и сохранение pending 1.

## Новая поломка

Critical/Important-поломок, внесённых именно diff `eb1edb3..6f6dddf`, не обнаружено. Изменения ограничены усилением тестов и добавлением `role="alert"`; они не ослабляют эталоны и не меняют рабочую логику таймера, очереди или маршрутов.

## Вердикт

all addressed
