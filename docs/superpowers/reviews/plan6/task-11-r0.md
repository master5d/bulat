# Ревью задачи 11 плана 6

## Spec compliance

- ✅ Режим мастера доступен ролям `master` и `owner`, а `staff` получает отказ: `web/src/worker/worker-app.tsx:263-268`, `web/src/auth/require-role.tsx:82-100`, проверка — `web/src/worker/master/master.test.tsx:65-162`.
- ✅ Заглушка мастера содержит ссылку на `/w/master`: `web/src/auth/require-role.tsx:86-92`, проверка — `web/src/auth/auth.test.tsx:49-57`.
- ✅ Есть вкладки «Бригада», «День», «Бейджи и ПИН», «Планшеты»: `web/src/worker/master/master-app.tsx:54-59`, `web/src/worker/master/master.test.tsx:99-102`.
- ✅ Участок мастера берётся из `/auth/me`, владелец может выбрать участок при наличии нескольких: `web/src/worker/master/master-app.tsx:43-50`, `web/src/worker/master/master-app.tsx:104-121`.
- ✅ Отметка бригады содержит `source: "master"`, канал `master`, владельца `human:<login>` и путь `/time-entries`: `web/src/worker/master/brigade-entry.tsx:90-114`; тест также проверяет человеческий `Authorization`: `web/src/worker/master/master.test.tsx:209-230`.
- ✅ Для часов применяется требуемый формат и верхняя граница 24: `web/src/worker/master/brigade-entry.tsx:35`, `web/src/worker/master/brigade-entry.tsx:80-85`.
- ⚠️ Cannot verify from diff — серверная проверка допустимых работников, заказов и дат: клиент загружает и фильтрует данные в `web/src/worker/master/brigade-entry.tsx:41-56`, но backend в этом диффе не менялся.
- ✅ День загружается по участку и дате, утверждение передаёт `section_id` и `work_date`, а `skipped_own` показывается: `web/src/worker/master/day-approval.tsx:72-95`, `web/src/worker/master/day-approval.tsx:97-110`, `web/src/worker/master/day-approval.tsx:224-230`; тест — `web/src/worker/master/master.test.tsx:232-279`.
- ✅ Отклонение без причины не отправляется, с причиной отправляет `{reason}`: `web/src/worker/master/day-approval.tsx:122-140`; тест — `web/src/worker/master/master.test.tsx:281-338`.
- ✅ Выпуск бейджа идёт через подтверждение и передаёт секрет печати через router state, не через путь: `web/src/credentials/issue-badge.tsx:27-44`.
- ✅ Страница печати строит QR и после монтирования заменяет состояние истории на `null`: `web/src/credentials/badge-print.tsx:22-38`, `web/src/credentials/badge-print.tsx:48-72`.
- ❌ Проверка требования «секрет не попадает в URL» неполна: тест проверяет только `location.state === null`, но не проверяет `location.href`, как требует бриф: `web/src/worker/master/master.test.tsx:375-379`.
- ⚠️ Cannot verify from diff — отсутствие секрета бейджа и ПИН в серверном журнале, localStorage и IndexedDB, а также отзыв прежних токенов при перевыпуске: соответствующие backend и хранилища находятся вне диффа; в изменённом UI секрет хранится только в состоянии компонента (`web/src/credentials/badge-print.tsx:22-32`).
- ✅ ПИН валидируется как 4–6 цифр и отправляется PUT-запросом: `web/src/credentials/pin-dialog.tsx:21-55`; тест — `web/src/worker/master/master.test.tsx:391-426`.
- ✅ Планшеты фильтруются по участку, показывают даты и словесный статус, отзыв подтверждается: `web/src/credentials/tablets-list.tsx:60-66`, `web/src/credentials/tablets-list.tsx:76-94`, `web/src/credentials/tablets-list.tsx:108-119`; тест — `web/src/worker/master/master.test.tsx:428-467`.
- ⚠️ Cannot verify from diff — неразличимость неизвестного табельного номера, архивного работника, работника без ПИН и неверного ПИН по ответу и числу сверок: backend входа по ПИН в задаче не изменялся.
- ⚠️ Cannot verify from diff — мастер не читает деньги и прибыль, а маршруты `/worker` не отдают деньги цеха: изменённые компоненты используют `/workers`, `/worker/me`, `/worker/orders` и `/time-entries` (`web/src/worker/master/master-app.tsx:35-38`, `web/src/worker/master/brigade-entry.tsx:41-42`, `web/src/worker/master/day-approval.tsx:76-78`), но формы ответов серверных маршрутов не входят в дифф.
- ⚠️ Cannot verify from diff — токены рабочего и планшета хранятся только в localStorage, человеческий токен только в sessionStorage: эта задача не меняет код хранения токенов.
- ✅ В изменённых файлах не обнаружены адреса узлов, ключи, имена пулов шлюза или локальные пути машины; тестовые токены — фиктивные строки: `web/src/worker/master/master.test.tsx:66-70`, `web/src/auth/auth.test.tsx:41-51`.
- ✅ Фикстуры трёх новых маршрутов добавлены и зарегистрированы с непустой формой: `tests/test_web_fixtures.py:549-627`, `web/src/test/fixtures/badge.json:1-5`, `web/src/test/fixtures/tablets.json:1-10`, `web/src/test/fixtures/time-entries.json:1-18`.

## Issues

1. **Important — тест не страхует обязательное свойство URL.** В `badge issue goes to print without url secret` проверяется очистка `location.state`, но отсутствует утверждение, что `window.location.href` не содержит секрет (`web/src/worker/master/master.test.tsx:375-379`). Регрессия маршрутизации может снова вынести секрет в адресную строку и остаться зелёной. Добавить проверку href после перехода, не ослабляя существующие проверки QR и состояния.

2. **Important — одновременный ввод часов и количества silently теряет количество.** Оба поля доступны одновременно (`web/src/worker/master/brigade-entry.tsx:204-238`); при заполненных обоих `hasHours` имеет приоритет, и в очередь попадают только часы (`web/src/worker/master/brigade-entry.tsx:72-103`). Это нарушает смысл выбора «часы или количество» и может привести к неверной отметке. Нужно запретить второе поле при заполнении первого либо явно отклонять оба заполненных поля.

3. **Minor — источник отметки показывается сырым кодом.** В таблице дня поле `source` получает `entry.source` напрямую (`web/src/worker/master/day-approval.tsx:164-170`), поэтому пользователь увидит, например, `master`, а не локализованную подпись. Это нарушает требование проводить видимые строки через `t()` и делает интерфейс зависимым от внутренних enum-кодов.

4. **Minor — ошибка сервера ПИН показывается сырым кодом.** `serverError.code` передаётся прямо в `FormField` (`web/src/credentials/pin-dialog.tsx:80-84`), вместо ключа локализации ошибки. При ошибке пользователь увидит технический идентификатор вроде `section_forbidden`.

## Strengths

- Секрет печати переносится из router state в состояние компонента и затем очищается заменой записи истории (`web/src/credentials/badge-print.tsx:22-38`); это соответствует решению контроллера по жизненному циклу секрета.
- Очередь мастера явно связывает канал, владельца, путь и `source`, а тест проверяет не только содержимое очереди, но и заголовок авторизации (`web/src/worker/master/brigade-entry.tsx:106-114`, `web/src/worker/master/master.test.tsx:209-230`).
- Тесты покрывают роли, утверждение с `skipped_own`, обязательную причину отказа, ПИН, выпуск бейджа и отзыв планшета (`web/src/worker/master/master.test.tsx:65-468`).
- Фикстуры проверяются через реальные подготовители маршрутов и сверку формы ответа, а не только наличием JSON-файлов (`tests/test_web_fixtures.py:686-704`).

## Вердикт

spec ❌

quality changes requested
