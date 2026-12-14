# Ревью задачи 23, план 6

## Spec compliance

- ✅ Реактивный выбор устройства добавлен: событие `DEVICE_EVENT`, подписка и `useDeviceKind()` видны в `web/src/worker/device-session.ts:5-59`; `WorkerApp` использует хук в `web/src/worker/worker-app.tsx:296-343`.
- ✅ Регистрация планшета меняет токены, сначала переходит на `/w/`, затем завершает человеческую сессию и ждёт переключения владельцев в `web/src/worker/tablet-setup.tsx:44-49`; значение по умолчанию — `worker.tablet_label_default` в `web/src/worker/tablet-setup.tsx:19` и `web/src/i18n/ru.ts:849-850`.
- ✅ Ссылка на отклонённые записи стала router-ссылкой: `web/src/worker/queue-status.tsx:433-458`; маршрут мастера передаётся из `web/src/worker/master/master-app.tsx:100-105`.
- ✅ У мастера добавлен маршрут `rejected` и отдельный экран в `web/src/worker/master/master-app.tsx:195-201`; экран фильтрует канал `master`, показывает заказ, работника, участок, время, причину и снимает запись в `web/src/worker/master/master-rejected.tsx:372-424`.
- ✅ Форматирование интервала по поясу цеха и даты с часами/количеством реализовано в `web/src/worker/rejected-format.ts:481-518`; `RejectedPage` его использует в `web/src/worker/rejected-page.tsx:545-576`.
- ✅ `missing_amount` для интервальной записи получает отдельное объяснение об оплачиваемом времени в `web/src/worker/rejected-format.ts:513-518`; общий перевод ошибки и новая строка находятся в `web/src/i18n/ru.ts:806, 885-890`.
- ✅ `formatHoursAndQuantity` вынесен и экспортирован из `web/src/lib/format.ts:109-119`, а `DayApproval` импортирует его в `web/src/worker/master/day-approval.tsx:226-239`.
- ✅ Строка `logs/desops.log` добавлена в `logs/desops.log:51`.
- ⚠️ Cannot verify from diff — пять обязательных acceptance-функций из Step 1 отсутствуют в diff: stat содержит только 15 файлов и не содержит `enter.test.tsx`, `tablet.test.tsx` или `master.test.tsx` (`.superpowers/sdd/2026-11-04-bulat-part1-worker/review-23.diff:3-18`). Отчёт подтверждает фактический итог 219 тестов вместо ожидаемых 224 и отсутствие этих функций (`.superpowers/sdd/2026-11-04-bulat-part1-worker/task-23-report.md:20-26, 40-42`).
- ✅ По представленному diff нет изменений в `docs/superpowers/specs/`, нет добавления URL/ключей/пулов шлюза или локальных путей; изменённые UI-файлы используют только существующие классы и `Link`/`TextInput` (`.superpowers/sdd/2026-11-04-bulat-part1-worker/review-23.diff:3-18, 427-468, 685-838`). Поведение секретов и серверные ограничения этим diff не меняются, поэтому их полную проверку по diff подтвердить нельзя.
- ⚠️ Cannot verify from diff — отсутствие денег на экране мастера и отсутствие денег в `/worker/*` не доказываются только изменениями фронтенда; в изменённых файлах прямого чтения денег нет, но обязательные серверные проверки находятся вне diff.

## Issues

1. **Important** — обязательные acceptance-тесты не добавлены (`.superpowers/sdd/2026-11-04-bulat-part1-worker/review-23.diff:3-18`; отчёт `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-23-report.md:40-42`). Из-за этого не проверены без перезагрузки вход по бейджу, регистрация планшета, сохранение входа рабочего при переходе, экран отклонённых мастера и формат времени/причины ровно по контракту; приёмка задачи требует 224 теста, а заявлено 219.
2. **Minor** — контракт объявляет `QueueStatusBadge({ status, rejectedTo })` с обязательным `rejectedTo: string`, но реализация оставляет его необязательным и задаёт fallback (`web/src/worker/queue-status.tsx:437-446`). Это скрывает ошибку маршрута у новых вызывающих мест и не совпадает с точной сигнатурой интерфейса брифа; runtime-маршруты в diff передают значение явно.
3. **Minor** — отчёт заявляет прогон пяти файлов как 24 теста (`.superpowers/sdd/2026-11-04-bulat-part1-worker/task-23-report.md:20-22`), но diff не содержит требуемых новых функций и их файлов (`.superpowers/sdd/2026-11-04-bulat-part1-worker/review-23.diff:3-18`). Это не отдельный дефект реализации, а несогласованность отчётного доказательства; контроллеру нужно опираться на содержимое diff и число 219, указанное там же.

## Strengths

- Реактивное обновление устройства сделано через `useSyncExternalStore` с отдельным событием и `storage`, что покрывает смену токена без перемонтирования (`web/src/worker/device-session.ts:48-59`).
- Переход планшета выполнен до `logout()`, что адресно устраняет описанную в брифе гонку `RequireRole` (`web/src/worker/tablet-setup.tsx:44-49`).
- Форматирование отклонений централизовано: и рабочий, и мастер используют одни `rejectedWhen`/`rejectedReason` (`web/src/worker/rejected-page.tsx:530-576`, `web/src/worker/master/master-rejected.tsx:363-416`).
- Экран мастера ограничивает локальные записи каналом `master` и владельцем `human:<login>` (`web/src/worker/master/master-rejected.tsx:372-384`), а не показывает очередь устройства.
- В diff нет правок запрещённой спеки и нет изменений backend-кода или хранилищ секретов (`.superpowers/sdd/2026-11-04-bulat-part1-worker/review-23.diff:3-18`).

## Вердикт

spec ❌ и quality changes requested
