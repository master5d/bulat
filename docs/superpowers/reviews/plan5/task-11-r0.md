# Review: Task 11 — создание и правка заказа

## Spec Compliance

- ✅ Бриф выполнен: добавлены создание заказа, редактирование участков/затрат/этапов, импорт сметы, выставление счёта и переходы маршрутов.
- ✅ Денежные и десятичные значения остаются строками до отправки; `Number` для денег не используется (`web/src/orders/order-create-page.tsx:38-56`, `web/src/components/field-error.tsx:109-113`).
- ✅ Ошибки 422 раскладываются по `loc`, ошибки формы показываются над формой; неизвестные коды используют общий перевод (`web/src/components/field-error.tsx:20-54`).
- ✅ Read-only поля удаляются из PUT-тел: `completed_at`, `id`, `note`, `position` и `amount` не отправляются редакторами (`web/src/orders/sections-editor.tsx:58-72`, `web/src/orders/cost-lines-editor.tsx:28-31`, `web/src/orders/payment-stages-editor.tsx:40-48`).
- ✅ Ролевой доступ, закрытие с подтверждением, multipart-поле `file`, ссылка на шаблон и переход на вкладку счетов покрыты реализацией и тестами (`web/src/orders/order-edit.tsx:28-76`, `web/src/orders/estimate-import.tsx:20-44`, `web/src/orders/payment-stages-editor.tsx:102-110`).
- ✅ Визуальный контракт соблюдён: покомпонентные импорты ui-kit, строки через `t()`, семантические классы, статус с цветом/иконкой/подписью, без анимаций.

## Strengths

- Изменяемые массивы формируются из прочитанных данных и отправляются в серверном формате, что снижает риск случайных лишних полей.
- `FormField` единообразно связывает `aria-invalid` и `aria-describedby` с сообщением ошибки (`web/src/components/field-error.tsx:56-87`).
- Редактор этапов блокирует выставление счёта на несохранённых данных и явно показывает, когда сначала требуется сохранить правку (`web/src/orders/payment-stages-editor.tsx:67-70`, `web/src/orders/payment-stages-editor.tsx:171-184`).
- Фикстуры и генераторы fixture-route добавлены согласованно для всех четырёх новых GET (`web/src/test/fixtures/`, `tests/test_web_fixtures.py:155-207`).

## Issues

### Critical

Нет.

### Important

Нет.

### Minor

Нет.

## Assessment

Работа соответствует брифу задачи 11 и требованиям качества кабинета. Найденных Critical/Important-проблем нет; реализация готова к приёмке.

VERDICT KEEP | spec ✅ | quality Approved
