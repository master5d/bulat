# План 31. Долг форм реквизитов и КП

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** закрыть восемь мелких пунктов «Долга плана 28/29/30»: формы реквизитов, форма адреса на вкладке КП, совет `offer_stale`,
подсказка прокрутки таблицы.

**Architecture:** только фронтенд (`web/`), бэкенд не меняется. Три независимые правки: реквизиты (`web/src/settings/`, `ru.ts`), вкладка КП
(`web/src/inquiries/`), общий `Table` (`web/src/components/table.tsx`).

**Tech Stack:** React 19, TypeScript, Tailwind-токены, `@desops/ui-kit`, vitest + Testing Library, `stubFetch`.

**Spec:** `docs/superpowers/specs/2026-11-30-bulat-forms-debt-design.md`; долг — «Долг плана 28/29/30» в `BACKLOG.md`.

## Global Constraints

- Только токены `DESIGN.md`, примитивы `@desops/ui-kit` и `components/*`; текст через `t(...)` и `i18n/ru.ts`; без сырых цветов
  и произвольных значений Tailwind с цветом. Данные вымышленные.
- Права, двойные отправки и сохранение введённого не ослаблять; существующие тесты остаются зелёными (тесты, которые ссылаются на
  удаляемые ключи `settings.requisites.*`, переписать на `errors.*`).
- Контракт API не меняется: `PUT /legal-entities/{id}/requisites` с шестью полями, `PUT /counterparties/{id}/requisites` с `{address}`.
- Проверка: `cd web && npx vitest run --dir .. <путь теста>` и `npm run typecheck`. Исполнитель не коммитит; `git add` поимённо.
- README и BACKLOG корня правит контроллер, исполнитель их не трогает.

## Review Focus

1. БИК и счёт с пробелами по краям проходят локальную проверку и уходят в `PUT` обрезанными; пустое по-прежнему стирает значение.
2. Форма адреса вне контейнера `aria-describedby` кнопки «Выпустить», а пункт «Не задано: … адрес» остаётся в описании; форма адреса
   не теряет введённое при ошибке и сбрасывается при смене контрагента.
3. Совет «Подтвердите заявку заново…» при `offer_stale` не показывается тому, кто не может подтвердить заявку.
4. Затухание таблицы не появляется, когда она помещается, и гаснет у конца прокрутки; `Table` без прокрутки выглядит как раньше.
5. Ни одна правка не сдвигает вёрстку на 390 px так, чтобы страница получила горизонтальную прокрутку.

---

### Task 1: Реквизиты юрлица — пробелы, тексты, дубли

**Files:**
- Modify: `web/src/settings/requisites-tab.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/settings/requisites-tab.test.tsx`

**Interfaces:**
- Produces: локальные ключи `settings.requisites.bik_digits`, `.account_digits`, `.too_long` удалены; локальная проверка берёт тексты из
  `errors.invalid_bik`, `errors.invalid_bank_account`, `errors.too_long` (тексты совпадают с удаляемыми). `errors.requisites_invalid` =
  «Реквизиты заполнены неверно. Проверьте значения полей.».

- [ ] **Step 1: Тесты** (`requisites-tab.test.tsx`): БИК `" 004525001 "` и счёт `" 40702810900000000001 "` проходят локальную проверку и уходят
  в `PUT` обрезанными (`bik: "004525001"`, `bank_account: "40702810900000000001"`); БИК из пробелов превращается в пустую строку и уходит пустой;
  параметризованная таблица ошибок (строки 94–99) ссылается на `errors.invalid_bik`, `errors.invalid_bank_account`, `errors.too_long`;
  `t("errors.requisites_invalid")` не содержит «ИНН» и «КПП».
- [ ] **Step 2: Реализация** в `requisites-tab.tsx`: в `invalidFields` и перед отправкой значения БИК и счёта обрезаются `trim()` (в `PUT` уходит
  обрезанное значение; остальные поля как есть); тексты ошибок — ключи `errors.*`; в `ru.ts` удалить три ключа `settings.requisites.*_digits/too_long`
  и сменить текст `errors.requisites_invalid`. Прогон `npx vitest run --dir .. web/src/settings/requisites-tab.test.tsx web/src/inquiries/counterparty-address-form.test.tsx`
  и `npm run typecheck`. Не коммитить.

### Task 2: Вкладка КП — форма адреса и совет `offer_stale`

**Files:**
- Modify: `web/src/inquiries/offer-actions.tsx`, `web/src/inquiries/counterparty-address-form.tsx`, `web/src/inquiries/offer-tab.tsx`
- Test: `web/src/inquiries/offer-actions.test.tsx`, `web/src/inquiries/counterparty-address-form.test.tsx`, `web/src/inquiries/offer-tab.test.tsx`

**Interfaces:**
- Consumes: `CounterpartyAddressForm({ counterpartyId, onSaved })` (план 30), `OfferActions` с `onRequisitesSaved?: () => void`.
- Produces: тот же публичный интерфейс; форма адреса рендерится не внутри `<div id={reasonId}>` (описание кнопки «Выпустить»), а следом за ним;
  в `<li>` пункта `counterparty.address` остаётся текст `missingText`; форме задан `key={offer.counterparty_id}`.

- [ ] **Step 1: Тесты:**
  - `offer-actions.test.tsx`: элемент по `aria-describedby` кнопки «Выпустить» не содержит поле ввода адреса и содержит текст пункта адреса; форма адреса
    остаётся на странице; при смене `offer.counterparty_id` у того же КП (rerender) введённый в поле текст сбрасывается.
  - `offer-tab.test.tsx`: при `offer_stale` без подтверждённой заявки (`inquiryConfirmed` ложно) совет «Подтвердите заявку заново…» виден
    ролям, которые могут создавать версию (`canCreate`), и не показывается при `canCreate` ложном (проверить фактическое поведение сначала:
    если совет уже скрыт для роли без права, добавить только тест и код не менять).
  - `counterparty-address-form.test.tsx`: кнопка и поле выровнены по одной линии на `sm+` — класс контейнера задаёт выравнивание по полю, а не по подписи
    (проверка по классу, который выбрал исполнитель, например `sm:items-end` у обёртки поля).
- [ ] **Step 2: Реализация:** в `offer-actions.tsx` вынести `<CounterpartyAddressForm key={offer.counterparty_id} …/>` из `<ul>` описания; в
  `counterparty-address-form.tsx` выровнять кнопку по полю ввода на `sm+` (подпись и подсказка поля не сдвигают кнопку); в `offer-tab.tsx` показывать
  совет только при `canCreate`, если проверка шага 1 показала, что сейчас он виден без этого условия. Прогон
  `npx vitest run --dir .. web/src/inquiries` и `npm run typecheck`. Не коммитить.

### Task 3: Подсказка прокрутки таблицы

**Files:**
- Modify: `web/src/components/table.tsx`
- Test: `web/src/components/table.test.tsx`, `web/src/inquiries/inquiries-page.test.tsx`

**Interfaces:**
- Produces: `Table` без изменений сигнатуры; обёртка (`div.overflow-x-auto`, сегодня `className` ровно `"overflow-x-auto"` в `table.test.tsx` и
  `inquiries-page.test.tsx`) получает атрибут `data-scroll-more` (`"true"`/`"false"`), пока справа есть скрытое содержимое
  (`scrollLeft + clientWidth < scrollWidth - 1`); правый край затухает через маску (`mask-image`, без цветов), только когда атрибут `"true"`.

- [ ] **Step 1: Тесты** (`table.test.tsx`): при `scrollWidth > clientWidth` (подмена свойств у обёртки) атрибут `data-scroll-more="true"`; при `scrollWidth <= clientWidth` —
  `"false"`; после `scroll` с `scrollLeft + clientWidth >= scrollWidth` — `"false"`; существующие проверки `className` обновить под новое значение (атрибут не
  входит в `className`; если для маски нужен класс, поправить ожидаемую строку и в `inquiries-page.test.tsx:160`).
- [ ] **Step 2: Реализация** `table.tsx`: `useRef` обёртки, `useState`/`useEffect` с `scroll`-слушателем и `ResizeObserver` (если его нет — слушатель `resize` окна);
  затухание правого края через `[mask-image:linear-gradient(to_right,black_calc(100%-1.5rem),transparent)]` под условием `data-[scroll-more=true]:` (Tailwind-вариант
  атрибута); без JS-зависимости от внешних библиотек. Прогон `npx vitest run --dir .. web/src/components/table.test.tsx web/src/inquiries/inquiries-page.test.tsx` и
  `npm run typecheck`, затем `npx vitest run --dir .. web/src` целиком. Не коммитить.
