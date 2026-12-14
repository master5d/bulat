# План 29. Экран реквизитов юрлица цеха

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец правит шесть реквизитов юрлица цеха во вкладке настроек, блок готовности ведёт туда.

**Architecture:** только фронтенд (`web/`), бэкенд не меняется. Новая вкладка `requisites` в `/settings` по образцу
`web/src/settings/shop-tab.tsx`; ссылка в `readiness-block.tsx`.

**Tech Stack:** React 19, TypeScript, Tailwind-токены, `@desops/ui-kit`, vitest + Testing Library, `stubFetch`.

**Spec:** `docs/superpowers/specs/2026-11-30-bulat-legal-requisites-screen-design.md`; долг — «Долг плана 27» в `BACKLOG.md`
(Minor 10 — ссылка отчёта готовности).

## Global Constraints

- Только токены `DESIGN.md`, примитивы `@desops/ui-kit` и `components/*` (`FormField`, `TextInput`, `Block`, `ErrorLine`,
  `field-error`); текст через `t(...)` и `i18n/ru.ts`. Данные вымышленные (ИНН демо — с 00).
- Контракт API: `GET /legal-entities` → список с `id`, `name`, `tax_id`, `archived_at`, `requisites` (объект из шести
  необязательных строк `address`, `bank_name`, `bank_account`, `bik`, `signer_name`, `signer_title`);
  `PUT /legal-entities/{id}/requisites` принимает объект из этих же шести полей, заменяет набор целиком, пустая строка
  стирает значение; ошибка 422 `requisites_invalid` с `detail.field` (`address|bank_name|bank_account|bik|signer_name|signer_title`)
  и `detail.reason` (`invalid_bik`, `invalid_bank_account`, `too_long`, `invalid`, `unknown_field`) либо без `field`.
- Локальная проверка не заменяет серверную: БИК — ровно 9 цифр, счёт — ровно 20 цифр, прочие поля не длиннее 255;
  пустое допустимо.
- Права, двойные отправки и сохранение введённого не ослаблять; существующие тесты остаются зелёными.
- Проверка: `cd web && npx vitest run --dir .. <путь теста>` и `npm run typecheck`. Исполнитель не коммитит;
  `git add` поимённо.

## Review Focus

1. Пустое поле уходит в `PUT` пустой строкой и стирает значение; остальные поля набора не теряются (уходит весь набор из шести).
2. Архивное юрлицо не показывается; два юрлица не делят состояние формы, ошибки и «Сохранено».
3. Ошибка сервера без `detail.field` показывается строкой над формой, а не молча; повторный клик во время отправки не шлёт второй запрос.
4. Ссылка в блоке готовности для юрлица ведёт на `/settings?tab=requisites`, для цеховых пунктов остаётся прежней.
5. На 390 px форма не даёт горизонтальной прокрутки страницы (поля в одну колонку).

---

### Task 1: Вкладка «Реквизиты»

**Files:**
- Create: `web/src/settings/requisites-tab.tsx`
- Modify: `web/src/settings/settings-page.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/settings/requisites-tab.test.tsx`, `web/src/settings/settings.test.tsx` (только если он перечисляет вкладки)

**Interfaces:**
- Produces: `export function RequisitesTab()`; значение `"requisites"` в `TABS` страницы настроек (после `"shop"`),
  ключ `settings.tab.requisites` = «Реквизиты». Ключи `settings.requisites.*`: `title`, `none` («Юрлица цеха нет…»),
  `tax_id`, `address`, `bank_name`, `bank_account`, `bik`, `signer_name`, `signer_title`, `bik_hint`, `account_hint`,
  `bik_digits` («БИК — 9 цифр.»), `account_digits` («Счёт — 20 цифр.»), `too_long`, `save`. Ошибки серверных причин —
  `errors.invalid_bik`, `errors.invalid_bank_account`, `errors.too_long`, если ключей ещё нет.

- [ ] **Step 1: Тесты** (`requisites-tab.test.tsx`, `stubFetch`): `GET /legal-entities` с двумя юрлицами и одним архивным →
  две формы с названием и ИНН, значения реквизитов в полях, архивного нет; пустой список → текст «нет юрлица», форм нет;
  БИК из 8 цифр и счёт из 19 → ошибки у полей, `PUT` не вызван; корректный набор → один `PUT` с телом из шести полей, затем
  «Сохранено» и повторное чтение списка; поле очищено → в теле пустая строка; 422 с `detail.field: "bik"` → ошибка у БИК;
  422 без `field` → строка над формой; двойной клик по «Сохранить» → один `PUT`; сохранение первого юрлица не сбрасывает
  введённое во втором.
- [ ] **Step 2: Реализация** `RequisitesTab` (`useApi<LegalEntity[]>("/legal-entities")`, по форме на юрлицо по образцу
  `ShopForm`: `useId`, `useFocusFirstInvalid`, `failureOf`; если `failureOf` не кладёт `detail.field` к полю — разобрать `detail`
  напрямую), регистрация вкладки в `settings-page.tsx`, ключи в `ru.ts`. Прогон
  `npx vitest run --dir .. web/src/settings/requisites-tab.test.tsx web/src/settings/settings.test.tsx` и `npm run typecheck`. Не коммитить.

### Task 2: Ссылка из блока готовности, README, долг

**Files:**
- Modify: `web/src/inquiries/readiness-block.tsx`, `README.md`, `BACKLOG.md`
- Test: `web/src/inquiries/readiness-block.test.tsx`

**Interfaces:**
- Consumes: вкладка `requisites` из Task 1.
- Produces: для пункта с `scope === "legal_entity"` ссылка «Открыть настройки» ведёт на `/settings?tab=requisites`; для
  пунктов цеха — прежние адреса из `destinations`.

- [ ] **Step 1: Тест** `readiness-block.test.tsx`: пункт `legal_entity` → `href` оканчивается на `/settings?tab=requisites`;
  пункт `tariffs_empty` → `/settings?tab=tariffs`.
- [ ] **Step 2: Реализация**; в README «Экран КП в кабине» одна строка о вкладке «Реквизиты»; в `BACKLOG.md` в «Долге плана 27»
  пометить закрытыми «Нет экрана правки реквизитов юрлица» и Minor 10 (ссылка отчёта), создать раздел «Долг плана 29» (пустой, если долга нет).
  Прогон `npx vitest run --dir .. web/src/inquiries/readiness-block.test.tsx` и `npm run typecheck`. Не коммитить.
