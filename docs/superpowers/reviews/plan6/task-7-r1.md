# Ревью задачи 7, план 6 — раунд исправлений 1

## Находки

1. **Пауза и «Закончил» — атомарно и при сбое — ADDRESSED.**
   Общие `promisifyRequest` и `waitTx` вынесены в `web/src/worker/db.ts:7-23` и импортируются обоими модулями. В `pauseTimer` запись таймера и очереди защищена abort-путём в `web/src/worker/timers.ts:177-187`; в `finishTimer` записи интервала, количества и удаления таймера защищены тем же путём в `web/src/worker/timers.ts:281-333`. Перенос в `rejected` также откатывает транзакцию в `web/src/worker/queue.ts:184-204`. Тесты инъекции и проверки отката находятся в `web/src/worker/timers.test.ts:22-71` и `web/src/worker/timers.test.ts:103-139`.

2. **422 и прочие 4xx в тесте отклонений — ADDRESSED.**
   Тест расширен до шести записей с ответами 201, 403, 404, 409, 422 и 200, проверяет порядок отправки, `{sent: 2, rejected: 4, stopped: "done"}`, статусы и коды всех четырёх отклонённых записей и пустую очередь: `web/src/worker/queue.test.ts:75-136`.

3. **«Забыт» — строго старше 12 ч — ADDRESSED.**
   Сравнение стало строгим (`>`): `web/src/worker/timers.ts:45-48`. Граница ровно 12 часов и значение на 1 мс больше проверяются в `web/src/worker/timers.test.ts:163-168`.

4. **Соединения IndexedDB закрываются — ADDRESSED.**
   Функции очереди закрывают свои соединения в `finally` (`web/src/worker/queue.ts:34-54`, `web/src/worker/queue.ts:61-73`, `web/src/worker/queue.ts:76-88`, `web/src/worker/queue.ts:91-98`, `web/src/worker/queue.ts:149-207`), а функции таймеров — в `finally` (`web/src/worker/timers.ts:53-61`, `web/src/worker/timers.ts:80-127`, `web/src/worker/timers.ts:130-197`, `web/src/worker/timers.ts:200-235`, `web/src/worker/timers.ts:249-340`). Проверки удаления базы без `blocked` добавлены в `web/src/worker/queue.test.ts:319-335` и `web/src/worker/timers.test.ts:73-82`.

## Новая поломка

Не обнаружена. В диффе `4eb2f4c..5115903` нет новой Critical/Important поломки, подтверждённой кодом или тестами.

Проверки из отчёта исполнителя не перепрогонялись согласно методике пакета; замеров в этом ревью нет.

## Вердикт

all addressed
