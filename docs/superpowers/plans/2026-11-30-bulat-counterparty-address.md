# План 30. Адрес контрагента на вкладке КП

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец вводит адрес контрагента под пунктом «не хватает» на вкладке КП, после сохранения КП перечитывается.

**Architecture:** только фронтенд (`web/`), бэкенд не меняется. Новый компонент `CounterpartyAddressForm` рядом с
`offer-actions.tsx`; `OfferActions` показывает его вместо текстовой строки для кода `counterparty.address`.

**Tech Stack:** React 19, TypeScript, `@desops/ui-kit`, vitest + Testing Library, `stubFetch`.

**Spec:** `docs/superpowers/specs/2026-11-30-bulat-counterparty-address-design.md`.

## Global Constraints

- Только токены `DESIGN.md`, примитивы `@desops/ui-kit` и `components/*` (`FormField`, `TextInput`, `ErrorLine`,
  `field-error`); текст через `t(...)` и `i18n/ru.ts`. Данные вымышленные (ИНН демо — с 00).
- Контракт API: `PUT /counterparties/{counterparty_id}/requisites` принимает `{ "address": string }`, возвращает контрагента;
  422 `requisites_invalid` с `detail.field` (`address`) и `detail.reason` (`too_long`, `invalid`, `unknown_field`) либо без `field`.
- Локальная проверка не заменяет серверную: адрес после обрезки не пуст и не длиннее 255.
- `OfferActions` рендерится только при `canWrite` (роль офиса) — тот же круг, что у действия `counterparty.requisites`; права не ослаблять.
- Двойные отправки, сохранение введённого при ошибке, существующие тесты остаются зелёными.
- Проверка: `cd web && npx vitest run --dir .. <путь теста>` и `npm run typecheck`. Исполнитель не коммитит; `git add` поимённо.
- README и BACKLOG корня правит контроллер, исполнитель их не трогает.

## Review Focus

1. Форма показана только для кода `counterparty.address` у черновика с `counterparty_id`; остальные пункты `missing` остаются текстом.
2. Пустой или из пробелов адрес не уходит в запрос; в `PUT` уходит обрезанное значение.
3. Ошибка сервера без `detail.field` видна строкой над формой, с `field: "address"` — у поля; введённое сохраняется.
4. Двойной клик по «Сохранить» шлёт один `PUT`; после успеха вызывается обновление КП.
5. Форма не ломает вёрстку на 390 px (поле и кнопка в колонку, без горизонтальной прокрутки).

---

### Task 1: Компонент `CounterpartyAddressForm`

**Files:**
- Create: `web/src/inquiries/counterparty-address-form.tsx`
- Modify: `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/counterparty-address-form.test.tsx`

**Interfaces:**
- Produces: `export function CounterpartyAddressForm({ counterpartyId, onSaved }: { counterpartyId: string; onSaved: () => void })`.
  Ключи `offer.counterparty_address.label` («Адрес контрагента»), `.hint`, `.save` («Сохранить адрес»), `.too_long`
  («Адрес не длиннее 255 символов.»). Ошибки сервера — через `failureOf`/`errors.*`; если `errors.too_long` уже есть, использовать его.

- [ ] **Step 1: Тесты** (`stubFetch`): пустое и из пробелов → ошибка `field.missing` у поля, `PUT` не вызван; 256 символов →
  ошибка длины, `PUT` не вызван; корректный адрес (с пробелами по краям) → один `PUT /counterparties/<id>/requisites`
  с телом `{ address: "<обрезанный>" }`, затем `onSaved` вызван один раз; двойной клик → один `PUT`; 422 с `detail.field: "address"` →
  ошибка у поля, введённое на месте, `onSaved` не вызван; 422 без `field` → строка над формой; сетевая ошибка → строка над формой.
- [ ] **Step 2: Реализация** по образцу `ShopForm` из `web/src/settings/shop-tab.tsx` и `ActionDialog` из `offer-actions.tsx`:
  `useId`, `useFocusFirstInvalid`, `failureOf`, `apiFetch` с `method: "PUT"`, `json: { address }`; защита от двойной отправки
  через `useRef`-флаг; поле и кнопка в колонку на узком экране (`flex-col`, на `sm` — в ряд). Прогон
  `npx vitest run --dir .. web/src/inquiries/counterparty-address-form.test.tsx` и `npm run typecheck`. Не коммитить.

### Task 2: Подключение в `OfferActions`

**Files:**
- Modify: `web/src/inquiries/offer-actions.tsx`, `web/src/inquiries/offer-tab.tsx`
- Test: `web/src/inquiries/offer-actions.test.tsx`

**Interfaces:**
- Consumes: `CounterpartyAddressForm` из Task 1; `offer.counterparty_id: string | null`, `offer.missing: string[]` (`offers-api.ts`).
- Produces: в списке `offer.missing` строка с кодом ровно `counterparty.address` для черновика (`offer.status === "draft"`) с
  непустым `offer.counterparty_id` заменена формой; после сохранения вызывается новый необязательный проп
  `onRequisitesSaved?: () => void` компонента `OfferActions` (не `onChanged`: у него другой тип действий); `OfferTab` передаёт `onReload`.

- [ ] **Step 1: Тесты** в `offer-actions.test.tsx`: черновик с `missing: ["counterparty.address", "price_net"]` и `counterparty_id` →
  форма адреса и текст «Не задано: цена без НДС»; без `counterparty_id` → прежняя текстовая строка, формы нет; `missing`
  без `counterparty.address` → формы нет; после сохранения `onReload` вызван; роль без записи (`canWrite` ложно) → формы нет;
  при `issueBlocked` (несохранённая форма КП) остальной текст не пропадает.
- [ ] **Step 2: Реализация**: в `offer-actions.tsx` для кода `counterparty.address` рендерить `CounterpartyAddressForm` внутри
  своего `<li>` вместо `missingText`; в `OfferTab` (`web/src/inquiries/offer-tab.tsx`, вызов `OfferActions`) передать
  `onRequisitesSaved={onReload}`. Прогон `npx vitest run --dir .. web/src/inquiries/offer-actions.test.tsx web/src/inquiries/offer-tab.test.tsx
  web/src/inquiries/counterparty-address-form.test.tsx` и `npm run typecheck`. Не коммитить.
