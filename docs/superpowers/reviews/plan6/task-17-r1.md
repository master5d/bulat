# Ревью задачи 17, план 6 — раунд исправлений 1

## Находки

1. **ADDRESSED — планшет не показывал ошибку `me` (Important №1).**
   `web/src/worker/worker-app.tsx:121-137` теперь получает `error` и `reload` в
   `TabletDeviceBranch` и показывает общую `MeErrorScreen` до экрана проверки;
   общая составляющая содержит ветвление `status === 0`, текст `errorText` и
   кнопку повторной загрузки в `web/src/worker/worker-app.tsx:108-118`.

2. **ADDRESSED — ключ таймера после перерегистрации был собран неверно
   (Important №3).** `web/src/worker/queue.ts:22-36` пересобирает ключ через
   `timerKey(to, workerId, orderId, sectionId)`, проверяет занятый целевой ключ
   и при коллизии оставляет исходную запись без увеличения счётчика. Поле
   `timerKey` из локального типа удалено.

3. **NOT ADDRESSED — неполные тесты Step 1 (Important №2).** В diff есть только
   тест ошибки планшетного `me` для HTTP 500 в
   `web/src/worker/device.test.tsx:21-40` и третья часть SID-кэша в
   `web/src/worker/offline.test.tsx:416-427`. Отсутствуют требуемые сценарии:
   обе части `device lost screen after 401 keeps pending count`; полный набор
   offline/500/retry для телефона и планшета; тест перерегистрации с очередью,
   rejected, таймером, новым `timerKey` и коллизией целевого ключа.

## Новая поломка

**Нет.** В изменённом diff статически не выявлена новая Critical/Important
поломка. Тесты в этом ревью не запускались по условиям пакета.

## Вердикт

open: неполные тесты Step 1 (находка 3)
