# План 28. Экран КП: долг после плана 27 и таблица заявок на телефоне

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** список заявок читается и прокручивается на 390 px; закрыт мелкий долг экрана КП из «Долг плана 27».

**Architecture:** только фронтенд (`web/`), без новых экранов и без правок бэкенда. Правки точечные в
`components/table.tsx`, `inquiries/offer-*.tsx`, `i18n/ru.ts`.

**Tech Stack:** React 19, TypeScript, Tailwind-токены, vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-29-bulat-quote-screen-design.md`; долг — раздел «Долг плана 27» в `BACKLOG.md`.

## Global Constraints

- Только токены `DESIGN.md`, примитивы `@desops/ui-kit` и `components/*`; текст через `t(...)` и `i18n/ru.ts`.
- Цифры экрана = ответу API; суммы на клиенте не считаются (подсказка суммы долей — не деньги).
- Права, двойные отправки и сохранение введённого не ослаблять; существующие тесты остаются зелёными.
- Проверка: `cd web && npx vitest run --dir .. <путь теста>` и `npm run typecheck`. Исполнитель не коммитит;
  `git add` поимённо. Данные вымышленные.

## Review Focus

1. Таблица на 390 px прокручивается внутри своей обёртки, страница не получает горизонтальной прокрутки; на 1024 px вид
   прежний; остальные таблицы приложения не ломаются.
2. `offer_stale` при заявке не в статусе «подтверждена» не предлагает бесполезного «Пересоздать черновик».
3. Локальная проверка доли этапа не блокирует допустимые значения (`50`, `33.33`, `100`) и не заменяет серверную.

---

### Task 1: Таблица заявок на узком экране и формат этапов

**Files:**
- Modify: `web/src/components/table.tsx`, `web/src/inquiries/inquiries-page.tsx`, `web/src/inquiries/offer-tab.tsx`
- Test: `web/src/components/table.test.tsx`, `web/src/inquiries/offer-tab.test.tsx`, `web/src/inquiries/inquiries-page.test.tsx`

**Interfaces:**
- Produces: `Table` получает необязательный проп `minWidth?: string` (CSS-класс токена вида `min-w-[40rem]`, по
  умолчанию нет); при заданном классе внутри обёртки с `overflow-x-auto` таблица не сжимается уже этой ширины и
  прокручивается, не режет текст ячеек. `inquiries-page.tsx` передаёт `minWidth` для списка заявок.
- Формат этапов оплаты на вкладке КП: доля показывается как «50 %» (хвостовые нули `.00` отброшены, значение берётся
  из `share` ответа; дробные «33.33» остаются), срок — «10 дн.»; шрифт без моно, как у остальных полей.

- [ ] **Step 1: Тесты.** `table.test.tsx`: без `minWidth` разметка прежняя; с `minWidth` у `table` есть переданный класс, а
  обёртка `overflow-x-auto`. `offer-tab.test.tsx`: этапы `50.00`/`30.00`/`20.00` → «50 %», «30 %», «20 %»; `33.33` →
  «33.33 %»; `100.00` → «100 %».
- [ ] **Step 2: Реализация** и прогон `npx vitest run --dir .. web/src/components/table.test.tsx
  web/src/inquiries/offer-tab.test.tsx web/src/inquiries/inquiries-page.test.tsx` и `npm run typecheck`. Не коммитить.

### Task 2: Мелкий долг вкладки КП

**Files:**
- Modify: `web/src/inquiries/offer-form.tsx`, `web/src/inquiries/offer-actions.tsx`, `web/src/inquiries/offer-tab.tsx`,
  `web/src/inquiries/inquiry-card.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/offer-form.test.tsx`, `web/src/inquiries/offer-actions.test.tsx`,
  `web/src/inquiries/offer-tab.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`offer-tab.tsx` с форматом этапов), `useShopDate` из `web/src/app/shop-date.ts`.
- Produces:
  1. Подсказка суммы долей в `offer-form.tsx` без `role="status"` (обычный текст, связанный с полем через
     `aria-describedby`), чтобы не озвучиваться на каждый символ.
  2. Локальная проверка доли этапа перед отправкой: число больше 0 и не больше 100 (десятичная точка или запятая);
     иначе ошибка у строки этапа и запрос не уходит. Допустимые `50`, `33.33`, `100` проходят.
  3. Скачивание документа: `URL.revokeObjectURL` — через `setTimeout(..., 1000)` (а не 0).
  4. Дата выпуска на вкладке КП — по времени цеха (`issued_at` — момент времени; показывать дату в часовом поясе
     цеха через `useShopDate`/существующий помощник `formatDateWithYear` от даты цеха), а не `slice(0, 10)` от UTC.
  5. `errors.price_outside_quote` в `ru.ts`: «Цена вне подтверждённого предрасчёта.» (работает для заказа и КП).
  6. `offer_stale`: «Пересоздать черновик» показывается только когда заявка подтверждена (`inquiry.status ===
     "confirmed"`, `OfferTab` получает пропуск `inquiryConfirmed`); иначе вместо кнопки текст «Подтвердите заявку
     заново и пересоздайте черновик». При `offer_stale` в ответ на «Принято» совет про черновик не показывается —
     только текст ошибки.

- [ ] **Step 1: Тесты** на каждый пункт (по одному на пункт; для 4 — часовой пояс цеха, где UTC-дата и дата цеха
  различаются; для 6 — заявка не подтверждена → нет кнопки, есть текст; «Принято» + `offer_stale` → нет совета).
- [ ] **Step 2: Реализация**; прогон `npx vitest run --dir .. web/src/inquiries/offer-form.test.tsx
  web/src/inquiries/offer-actions.test.tsx web/src/inquiries/offer-tab.test.tsx web/src/inquiries/inquiry-card.test.tsx`
  и `npm run typecheck`. Не коммитить.
