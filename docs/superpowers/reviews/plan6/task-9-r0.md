# Ревью задачи 9, план 6

## Spec compliance

- ✅ `apiRequest`/`RequestAuth` добавлены, а прежний `apiFetch` сохранён через обёртку: `web/src/api/client.ts:48-88`.
- ✅ Токены рабочего и планшета имеют отдельные ключи и пишутся только в `localStorage`: `web/src/worker/device-session.ts:1-20`.
- ✅ `workerFetch` очищает только токен устройства своего вида при 401 и вызывает обработчик: `web/src/worker/worker-client.ts:20-32`.
- ✅ `makeSender` различает каналы, подтверждает 200/201 только совпавшим `id`, а `ApiError` и сетевые/не-JSON ошибки переводит в требуемые результаты: `web/src/worker/worker-client.ts:34-65`.
- ✅ `useFlush` использует mount, `online`, `visibilitychange`, `QUEUE_EVENT` и 30-секундный интервал; счётчики фильтруются по каналу: `web/src/worker/use-flush.ts:21-128`.
- ✅ Регистрация service worker ограничена secure context, использует `/sw.js`, scope `/w/`, ждёт кнопку и применяет waiting worker: `web/src/worker/sw-register.ts:1-46`.
- ✅ Очередь имеет три состояния с цветом, lucide-иконкой и `t`/`tp`: `web/src/worker/queue-status.tsx:1-46`.
- ✅ `WorkerShell` рисует шапку, очередь, условную кнопку обновления и нижний контейнер навигации: `web/src/worker/worker-shell.tsx:8-59`.
- ✅ `WorkerMeProvider` делает запрос `/worker/me` и сохраняет `today` в `meta`: `web/src/worker/worker-me.tsx:47-105`.
- ✅ `/w/*` подключён lazy-вне `RequireRole` и `AppShell`; заявленные маршруты и заглушки присутствуют: `web/src/app/routes.tsx:10-39`, `web/src/worker/worker-app.tsx:74-91`.
- ✅ `RequireRole` принимает роль `master` и показывает master-заглушку только если роль не разрешена: `web/src/auth/require-role.tsx:15-48`.
- ✅ Сканирование планшета скрыто вне secure context, форма ПИН присутствует всегда и имеет `inputMode="numeric"`/`autoComplete="off"`: `web/src/worker/tablet-login.tsx:45-47`, `web/src/worker/tablet-login.tsx:215-249`.
- ❌ Roster обновляется только обработчиком `online`; при первом открытии киоска уже при наличии связи запрос не выполняется. Это нарушает обновление состава «при связи»: `web/src/worker/tablet-login.tsx:52-80`.
- ✅ Сессия рабочего планшета хранится в React state, а таймер выхода сбрасывается только `pointerdown`/`keydown` и истекает через 60 секунд: `web/src/worker/tablet-login.tsx:81-105`.
- ✅ В `FIXTURE_ROUTES` добавлены четыре новые фикстуры с фабриками токенов: `tests/test_web_fixtures.py:131-221`.
- ⚠️ Cannot verify from diff — серверные требования о запрете денег цеха в `/worker/*`, доступе мастера к прибыли, архивном работнике, неизвестном табельном номере, отсутствии ПИН и равенстве ответа/числа сверок для неверного ПИН реализуются вне этого диффа.
- ⚠️ Cannot verify from diff — фактическая работа маршрутов `/worker/*`, серверное журналирование и отзыв токенов при перевыпуске бейджа не изменяются этим диффом.
- ✅ В клиентском диффе нет внешних адресов, ключей, имён пулов шлюза или локальных путей машины; секрет бейджа не кладётся в storage/IndexedDB по видимому коду и проверкам: `web/src/worker/enter-page.tsx:24-55`, `web/src/worker/tablet-login.tsx:108-139`, `web/src/worker/enter.test.tsx:77-100`.

## Issues

1. Important — `web/src/worker/enter-page.tsx:35-61`: телефонный бейдж удаляется из `location.hash` только после успешного ответа `/worker/sign-in`. Пока запрос выполняется или завис/упал, секрет остаётся в URL кабины, хотя требование требует немедленного удаления фрагмента. Это оставляет секрет видимым в адресной строке и при сетевой ошибке не гарантирует очистку. Тест проверяет только состояние после успешного входа и не проверяет момент до ответа: `web/src/worker/enter.test.tsx:38-75`.

2. Important — `web/src/worker/tablet-login.tsx:52-80`: `syncRoster` только регистрируется на `online` и не вызывается при монтировании, поэтому онлайн-планшет стартует с устаревшим или пустым IndexedDB roster до следующего перехода offline→online. Тест объявляет stub `GET /worker/tablet/roster`, но не проверяет его вызов: `web/src/worker/tablet.test.tsx:146-172`.

## Strengths

- Проверка доставки очереди по идентификатору записи защищает от ответа прокси/портала «200 на всё»: `web/src/worker/worker-client.ts:34-65`, `web/src/worker/device-session.test.ts:48-96`.
- Планшет имеет приоритет над рабочим токеном, а регистрация планшета стирает старый рабочий токен и завершает человеческую сессию: `web/src/worker/worker-app.tsx:73-91`, `web/src/worker/tablet-setup.tsx:38-42`.
- Клиентские тесты проверяют раздельное хранение токенов, 401, ответы sender, очистку URL после успешного входа, отсутствие бейджа в IndexedDB и 60-секундный выход: `web/src/worker/device-session.test.ts:21-121`, `web/src/worker/enter.test.tsx:38-100`, `web/src/worker/tablet.test.tsx:159-200`.

## Вердикт

spec ❌ и quality changes requested

Проверка по условиям пакета: тесты и сборки не запускались; выполнено только статическое чтение полного `review-9.diff` и указанных материалов. Приёмочная команда из брифа после создания файла должна вывести `missing: []` и завершиться кодом 0.
