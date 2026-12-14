# Финальное ревью ветки Булат план 30 — адрес контрагента на вкладке КП

Ветка `bulat/counterparty-30`, диапазон `0437975..063bcdb` (коммиты `7a8043e`, `063bcdb`; 6 файлов в `web/src/`, бэкенд не менялся). Прочитаны полный дифф, Global Constraints и Review Focus, спека `docs/superpowers/specs/2026-11-30-bulat-counterparty-address-design.md`, все затронутые файлы целиком и смежные модули фронта и бэкенда (`offer-tab.tsx`, `offer-form.tsx`, `inquiry-card.tsx`, `field-error.tsx`, `form-field.tsx`, `api/client.ts`, `api/use-api.ts`, `auth/roles.ts`, `src/bulat/api/routers/settings.py`, `src/bulat/api/schemas.py`, `src/bulat/offers/requisites.py`, `src/bulat/services/offers.py`, `src/bulat/autonomy/registry.py`). Тесты не запускались (по условиям пакета).

## Spec compliance

- ✅ **Показ формы только для `counterparty.address` у черновика с непустым `counterparty_id`; остальные пункты `missing` остаются текстом:** `web/src/inquiries/offer-actions.tsx:223-230` (проверяются `offer.status === "draft"`, `code === "counterparty.address" && offer.counterparty_id`; остальные коды идут через `missingText(code)`). Покрыто тестами в `web/src/inquiries/offer-actions.test.tsx:72-113`.
- ✅ **Контракт `PUT /counterparties/{counterparty_id}/requisites` с телом `{ "address": "<текст>" }` без `GET /counterparties`:** `web/src/inquiries/counterparty-address-form.tsx:56-58` (URL-экранирование `encodeURIComponent(counterpartyId)`, тело `{ address }`). Соответствует бэкенду: `src/bulat/api/routers/settings.py:121-130`, `src/bulat/api/schemas.py:342-343`, `src/bulat/offers/requisites.py:18` (`COUNTERPARTY_FIELDS = ("address",)` — единственное поле набора, затирать нечего).
- ✅ **Локальная валидация до отправки и отправка обрезанного значения:** `web/src/inquiries/counterparty-address-form.tsx:44-51, 56-58` — обрезка `value.trim()`, пустое/пробелы → ошибка поля `field.missing`, `> 255` после обрезки → `offer.counterparty_address.too_long`, запрос не уходит; валидное значение уходит обрезанным. Длина проверяется после `trim()`, как на сервере (`src/bulat/offers/requisites.py:40-44`). Покрыто в `web/src/inquiries/counterparty-address-form.test.tsx:32-58`.
- ✅ **Обработка ошибок 422 `requisites_invalid` (с `field: "address"` и без) и сетевых ошибок; сохранение введённого:** `web/src/inquiries/counterparty-address-form.tsx:11-22, 39, 60-61, 71-78` — `field: "address"` привязывается к полю (`too_long` → `errors.too_long`, прочие `reason` → `field.invalid`) с переводом фокуса через `useFocusFirstInvalid`; 422 без `field`, с чужим `field`, `null` и сетевые/HTTP-ошибки выводятся через `<ErrorLine>` над полями формы; `value` в поле не сбрасывается. Покрыто в `web/src/inquiries/counterparty-address-form.test.tsx:96-149`.
- ✅ **Права доступа совпадают с остальными действиями КП и бэкендом (`OFFICE`):** `web/src/inquiries/inquiry-card.tsx:253` (`isOffice(me?.role)`), `web/src/auth/roles.ts:3-7`, `web/src/inquiries/offer-tab.tsx:157` (`{canWrite && ... <OfferActions ... />}`), что совпадает с `human_action("counterparty.requisites")` и `OFFICE` в `src/bulat/api/routers/settings.py:125`, `src/bulat/autonomy/registry.py:10, 57`. При `canWrite={false}` `OfferActions` не рендерится целиком (как и до плана 30, соответствует Global Constraints; в спеке фраза «остаётся текст» фактически означает read-only вид карточки КП в `web/src/inquiries/offer-tab.tsx:135-156`, поскольку список `missing` без права записи на вкладке не выводится). Покрыто в `web/src/inquiries/offer-actions.test.tsx:115-122`.
- ✅ **Перечитывание КП после сохранения, без строки «Сохранено» и без ложного `onAccepted`:** `web/src/inquiries/counterparty-address-form.tsx:59`, `web/src/inquiries/offer-actions.tsx:139, 227`, `web/src/inquiries/offer-tab.tsx:160`, `web/src/inquiries/inquiry-card.tsx:367` (`onRequisitesSaved={onReload}` → `offers.reload`). При обновлении `useApi` сохраняет `offers.data` (`web/src/api/use-api.ts:31`), поэтому несохранённые правки в `OfferForm` (`web/src/inquiries/offer-form.tsx:64-66`) не теряются. Покрыто в `web/src/inquiries/counterparty-address-form.test.tsx:57`, `web/src/inquiries/offer-actions.test.tsx:124-147`.
- ✅ **Защита от двойного клика и параллельных отправок:** `web/src/inquiries/counterparty-address-form.tsx:25-27, 35, 43, 52, 63, 80-81` (`busy` ref + `disabled={sending}` + `stopRepeatedClick` на `event.detail > 1`) и `web/src/inquiries/offer-actions.tsx:48-53, 196` (`onClickCapture={stopRepeatedClick}` для кнопок, не мешающий двойному клику по тексту в `<TextInput>`). Покрыто в `web/src/inquiries/counterparty-address-form.test.tsx:60-94`, `web/src/inquiries/offer-actions.test.tsx:138-142`.
- ✅ **Токены `DESIGN.md`, примитивы и i18n:** `web/src/inquiries/counterparty-address-form.tsx:1-10, 69-85`, `web/src/i18n/ru.ts:84-87` — поштучный импорт `@desops/ui-kit/components/button`, обёртки `FormField`, `TextInput`, `ErrorLine`, `field-error`, все видимые строки через `t(...)` и `ru.ts`, без сырых цветов, кириллицы в коде и классов переходов/анимаций; демо-данные в тестах вымышленные.
- ✅ **Вёрстка на 390 px (колонка, без горизонтальной прокрутки):** `web/src/inquiries/counterparty-address-form.tsx:70-85` — `min-w-0` на форме, ряду, обёртке поля и `TextInput`, `flex-col gap-2` до брейкпоинта `sm`, `w-full` у поля ввода.
- ⚠️ **Визуальная проверка стенда на 390 и 1024 px (`docs/superpowers/specs/2026-11-30-bulat-counterparty-address-design.md:45`):** статически проверена по классам (390 px корректно в колонку; на 1024 px см. Minor 1 ниже), живой стенд в этом ревью не запускался.

## Issues

### Critical

Нет.

### Important

Нет.

### Minor

1. **Вертикальное выравнивание кнопки на экранах `>= 640 px` (`web/src/inquiries/counterparty-address-form.tsx:72-84`).**
   - **Что не так:** Контейнер использует `sm:flex-row sm:items-start`, ставя `<Button size="sm">` (`h-8`, верх на `y = 0`, `web/vendor/desops-ui-kit/components/button.tsx:17`) рядом с `<FormField>` целиком. Внутри `FormField` (`web/src/components/form-field.tsx:28-30`) первым идёт `<Label>` (`text-sm leading-none`, ~14 px, `web/vendor/desops-ui-kit/components/label.tsx:12`) и `gap-1` (4 px), поэтому `<TextInput>` (`h-9`, `web/vendor/desops-ui-kit/components/input.tsx:13`) начинается на ~18 px ниже верхнего края кнопки.
   - **Чем грозит:** На 1024 px кнопка «Сохранить адрес» визуально смещена вверх на уровень подписи поля, а не поля ввода. На 390 px (`flex-col`) дефекта нет.

2. **Отсутствует `key={offer.counterparty_id}` у `CounterpartyAddressForm` (`web/src/inquiries/offer-actions.tsx:226-227`).**
   - **Что не так:** `OfferActions` имеет `key={selected.id}` (`web/src/inquiries/offer-tab.tsx:158`), а `<li>` — `key={code}` (`"counterparty.address"`). Если у того же черновика КП сменить `counterparty_id` через API/MCP (`src/bulat/services/offers.py:68, 188`), и у нового контрагента тоже нет адреса, React переиспользует экземпляр `CounterpartyAddressForm` со старыми `value` и `failure`.
   - **Чем грозит:** Введённый черновик адреса или ошибка предыдущего контрагента могут остаться в поле для нового контрагента и уйти в `PUT` уже по новому `counterparty_id`. Риск низкий: в текущем UI `OfferForm` не меняет `counterparty_id` черновика.

3. **Интерактивная `<form>` находится внутри контейнера `aria-describedby` кнопки «Выпустить» (`web/src/inquiries/offer-actions.tsx:198-199, 223-230`).**
   - **Что не так:** Кнопка «Выпустить» ссылается через `aria-describedby` на `<div id={reasonId}>`, внутри которого вместо текстового пункта теперь рендерится `<CounterpartyAddressForm>` с `<input>` и `<button>`.
   - **Чем грозит:** По алгоритму AccName скринридеры включают в описание отключённой кнопки «Выпустить» подпись формы, текущее введённое значение поля, подсказку и текст кнопки «Сохранить адрес». Само расположение формы на месте пункта `missing` соответствует спеке (`docs/superpowers/specs/2026-11-30-bulat-counterparty-address-design.md:29-30, 49`), дефект носит исключительно вспомогательный (a11y) характер.

## Strengths

- **Точное соответствие бэкенд-контракту и существующей архитектуре кабины:** `addressFailure` (`web/src/inquiries/counterparty-address-form.tsx:11-22`) согласован с `_RequisitesInput` (`src/bulat/api/schemas.py:319-344`), `clean_requisites` (`src/bulat/offers/requisites.py:27-51`) и паттерном `requisites-tab.tsx`, корректно разводя `field: "address"` на уровень поля, а прочие 422 и сетевые сбои — в `ErrorLine` над формой.
- **Чистая сквозная интеграция без побочных эффектов:** выделенный коллбэк `onRequisitesSaved` (`web/src/inquiries/offer-actions.tsx:139`, `web/src/inquiries/offer-tab.tsx:160`) не ломает тип `Action`, не триггерит `onAccepted` и не сбрасывает несохранённый черновик `OfferForm` при перечитывании КП.
- **Надёжная защита от повторных отправок:** закрыты оба окна гонки — синхронные повторные клики/сабмиты при активном запросе (`busy` ref + `disabled`) и второй клик быстрого двойного клика уже после мгновенного ответа (`event.detail > 1`).
- **Сильные, предметные тесты:** 149 строк в `counterparty-address-form.test.tsx` и 77 строк в `offer-actions.test.tsx` проверяют все граничные случаи (включая 255/256 символов с пробелами, экранирование `demo/counterparty`, `issueBlocked`, все статусы КП, роли без записи, порядок DOM ошибки над полем, фокус на невалидном поле и сквозную разблокировку «Выпустить» в `OfferTab`).

## Вердикт

`ready to merge`
