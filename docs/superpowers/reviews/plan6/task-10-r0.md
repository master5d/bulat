# Ревью задачи 10, план 6

## Spec compliance

- ✅ `formatHours` принимает строку, не использует `number`, срезает нули дробной части и форматирует целую часть через `Intl.NumberFormat("ru-RU")`: `web/src/lib/format.ts:61-76`. Проверены примеры из брифа тестами: `web/src/lib/format.test.ts:25-29`.
- ✅ `formatDuration(3_909_000)` даёт `1:05:09`: `web/src/lib/format.ts:79-84`, тест `web/src/lib/format.test.ts:31-33`.
- ⚠️ `HomePage` получает таймеры, QR-подсказку и активные заказы со ссылками `/w/o/:orderId`: `web/src/worker/home-page.tsx:40-72`, `web/src/worker/home-page.tsx:91-139`. Для телефона экран подключён в `web/src/worker/worker-app.tsx:98-110`; для планшета `/w/` по-прежнему рендерит только `TabletLogin`: `web/src/worker/worker-app.tsx:244-251`, а активная сессия `TabletLogin` показывает старый текст без навигации: `web/src/worker/tablet-login.tsx:173-191`. Поэтому требование «в телефоне и сессии киоска» не выполнено.
- ❌ Выбор участка по умолчанию не отражён в контролируемом `select`: вычисленный `activeSectionId` используется для таймера, но DOM получает `value={selectedSectionId}`, начинающийся с пустой строки: `web/src/worker/timer-page.tsx:82-86`, `web/src/worker/timer-page.tsx:249-265`. Требование требует визуально выбрать участок рабочего, если он есть в заказе.
- ✅ Кнопки действий имеют `min-h-touch w-full`, таймер — `text-5xl font-mono tabular-nums`: `web/src/worker/timer-page.tsx:299-352`; тест кнопок есть в `web/src/worker/timer.test.tsx:423-468`.
- ✅ Для закрытого/чернового заказа объяснение показывается, а кнопка «Начал» создаётся только при `isOrderActive`: `web/src/worker/timer-page.tsx:269-285`, `web/src/worker/timer-page.tsx:299-310`.
- ✅ Для сдельной схемы открывается диалог с единицей участка и количество записывается в очередь с датой из `/worker/me`: `web/src/worker/timer-page.tsx:195-199`, `web/src/worker/timer-page.tsx:316-352`, `web/src/worker/timer-page.tsx:211-230`; сценарий есть в `web/src/worker/timer.test.tsx:138-226`.
- ✅ Забытый активный таймер показывает баннер и требует допустимое время конца перед постановкой отметки: `web/src/worker/timer-page.tsx:181-208`, `web/src/worker/timer-page.tsx:287-297`; сценарий есть в `web/src/worker/timer.test.tsx:268-365`.
- ✅ `HoursPage` содержит вкладки дня/месяца, часы, условное отображение сдельной оплаты, подсказку планшету без денег, статусы через `StatusBadge` и очередь: `web/src/worker/hours-page.tsx:73-85`, `web/src/worker/hours-page.tsx:90-184`.
- ⚠️ Реализация строк статусов использует `StatusBadge`, но тест проверяет только подписи и не проверяет наличие иконки: `web/src/worker/hours.test.tsx:59-64`. Кодовый компонент действительно рендерит иконку, но требуемая проверка «иконка и подпись» в тесте неполна.
- ❌ Маршруты `/w/`, `/w/o/:orderId`, `/w/hours` подключены для телефонной сессии, но планшетная ветка недостижима для новых экранов: `web/src/worker/worker-app.tsx:125-162`, `web/src/worker/worker-app.tsx:192-226`, `web/src/worker/worker-app.tsx:244-251`; `TabletLogin` нигде не записывает `bulat.kiosk_worker` и не перенаправляет в эти маршруты (`web/src/worker/tablet-login.tsx:158-160`, `web/src/worker/tablet-login.tsx:173-191`).
- ✅ В изменённом diff нет бейджа в URL/логах/localStorage/IndexedDB и нет новых адресов, ключей, имён пулов шлюза или локальных путей машины. Токены читаются через существующий `workerFetch`/`device-session`: `web/src/worker/home-page.tsx:42`, `web/src/worker/hours-page.tsx:52`, `web/src/worker/timer-page.tsx:66`.
- ⚠️ Проверить по этому diff неизвестный табельный номер, архивного работника, отсутствие ПИН, сверку с `DUMMY_HASH`, lockout и серверное отсутствие денег в `/worker/*` нельзя: backend-файлы и соответствующие серверные тесты в diff задачи 10 не меняются. Замер/перепрогон тестов в этом пакете не выполнялся по условиям задания; приведённые в отчёте исполнителя результаты не являются выполненной здесь проверкой.

## Issues

1. **Important — планшетный kiosk flow остаётся заглушкой.** `web/src/worker/worker-app.tsx:244-251` всегда отдаёт `TabletLogin` при наличии планшетного токена, а `web/src/worker/tablet-login.tsx:173-191` после входа только показывает имя и текст. При этом новые маршруты требуют `sessionStorage["bulat.kiosk_worker"]` (`web/src/worker/worker-app.tsx:131-144`, `web/src/worker/worker-app.tsx:197-209`), но этот ключ в diff нигде не записывается. Кнопки таймера и «Мои часы» на общем планшете недоступны, что нарушает явное требование маршрутов для kiosk-сессии.
2. **Important — UI не показывает выбранный по умолчанию участок.** `activeSectionId` вычисляется правильно, но `select` привязан к `selectedSectionId`, который первоначально пуст (`web/src/worker/timer-page.tsx:82-86`, `web/src/worker/timer-page.tsx:253-258`). Пользователь видит пустой/невыбранный участок, хотя старт будет записан на другой, вычисленный участок; это создаёт риск ошибочной отметки.
3. **Minor — тест статуса неполон.** `web/src/worker/hours.test.tsx:59-64` проверяет слова «утверждена» и «ждёт», но не проверяет иконку, хотя сценарий брифа требует обе части. Реализация `StatusBadge` иконку рендерит, поэтому это пробел теста, а не доказанная утечка или отсутствие иконки.

## Strengths

- Таймеры и очередь используют существующие атомарные операции Task 7; `finishTimer` получает дату рабочего и ставит интервал/количество в IndexedDB.
- Клиентская денежная цепочка соблюдает `parseKopecks` → `bigint` → `formatRub`, а часы идут через строковый `formatHours`.
- Динамика таймера, запрет второго таймера, forgotten timer, reload, quantity validation и очередь покрыты отдельными сценариями в добавленных vitest-тестах.
- В diff добавлены только заявленные файлы задачи; спецификации, планы и `.superpowers` не изменяются.

## Вердикт

spec ❌

quality changes requested
