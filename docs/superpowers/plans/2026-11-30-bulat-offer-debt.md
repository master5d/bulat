# План 32. Долг вкладки КП: дата выпуска и совет подтвердить

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** закрыть пять пунктов «Долга плана 28/31»: состояние загрузки даты выпуска, кеш `GET /shop`, хрупкий тест даты,
правило подтверждения для совета `offer_stale`, тест проброса `canConfirm`.

**Architecture:** только фронтенд (`web/`), бэкенд не меняется. Задача 1 — дата выпуска и часовой пояс цеха
(`web/src/inquiries/`, `web/src/settings/shop-tab.tsx`, `web/src/auth/auth-context.tsx`); задача 2 — правило подтверждения
(`web/src/inquiries/review-actions.tsx`, `inquiry-card.tsx`).

**Tech Stack:** React 19, TypeScript, `@desops/ui-kit`, vitest + Testing Library, `stubFetch`.

**Spec:** `docs/superpowers/specs/2026-11-30-bulat-offer-debt-design.md`; долг — «Долг плана 28/31» в `BACKLOG.md`.

## Global Constraints

- Только токены `DESIGN.md`, примитивы `@desops/ui-kit` и `components/*`; текст через `t(...)` и `i18n/ru.ts`; без сырых цветов.
  Данные вымышленные.
- Дата выпуска и далее считается в поясе цеха: `formatDateWithYear(shopDay(timezone, Date.parse(issued_at)))` (`web/src/worker/shop-day.ts`).
- Права, двойные отправки и существующие тесты не ослаблять. Кеш часового пояса не должен делиться между тестами: сброс в
  `web/src/test/setup.ts` (`afterEach` уже есть).
- Проверка: `cd web && npx vitest run --dir .. <путь теста>` и `npm run typecheck`. Исполнитель не коммитит; `git add` поимённо.
- README и BACKLOG корня правит контроллер, исполнитель их не трогает.

## Review Focus

1. Пока `/shop` грузится, у выпущенной версии стоит «…» (с текстом «Загрузка» для скринридера), а не «—»; при ошибке — «—» и «Повторить».
2. Второе открытие вкладки КП в том же сеансе не шлёт `GET /shop`; ошибка в кеш не попадает; кеш сбрасывается после сохранения
   вкладки «Магазин» (смена пояса) и при выходе из системы.
3. Тест даты не зависит от пояса машины и времени фикстуры: день считается в поясе стаба `/shop`.
4. Технолог, который последним правил заявку на проверке, не видит совет «Подтвердите заявку заново…»; владелец видит; `staff` не видит.
5. Правило «может подтвердить» одно на `ReviewActions` и `InquiryCard`; кнопка «Подтвердить» ведёт себя как раньше.

---

### Task 1: Дата выпуска — загрузка, кеш пояса, тест

**Files:**
- Create: `web/src/inquiries/shop-timezone.ts`
- Modify: `web/src/inquiries/offer-tab.tsx`, `web/src/settings/shop-tab.tsx`, `web/src/auth/auth-context.tsx`, `web/src/test/setup.ts`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/shop-timezone.test.tsx`, `web/src/inquiries/offer-tab.test.tsx`, `web/src/settings/settings.test.tsx` (если проверяет сохранение магазина)

**Interfaces:**
- Produces: `export function useShopTimezone(enabled: boolean): { timezone: string | null; loading: boolean; error: ApiError | null; reload: () => void }`;
  `export function resetShopTimezone(): void` (сбрасывает кеш в памяти модуля). Ключ `offer.date_loading` («Загрузка») — только текст
  для скринридера (`sr-only`) рядом с «…».

- [ ] **Step 1: Тесты:**
  - `shop-timezone.test.tsx`: два последовательных показа хука (размонтирование и новый рендер) → один `GET /shop`; после `resetShopTimezone()` —
    снова один запрос; ошибка 500 не кешируется (следующий показ шлёт запрос); `enabled=false` запроса не шлёт.
  - `offer-tab.test.tsx`: у выпущенной версии, пока `GET /shop` не завершён (отложенный ответ), в строке даты «…» и скринридерный текст «Загрузка», «—» нет;
    после ответа — дата; при ошибке `/shop` — «—» и кнопка «Повторить»; тест даты (около строки 51) считает ожидаемый день через `shopDay("Europe/Moscow", Date.parse(issued_at))`, а не `issued_at.slice(0, 10)`.
  - `settings.test.tsx` (или тест вкладки «Магазин»): после успешного `PUT /shop` кеш сброшен (следующее чтение хука шлёт запрос).
- [ ] **Step 2: Реализация:** `shop-timezone.ts` — кеш часового пояса и общий промис запроса в памяти модуля (параллельные хуки не дублируют запрос); `useShopTimezone`
  читает `GET /shop` через `apiFetch`, отдаёт `loading` до ответа; `offer-tab.tsx` переходит с `useApi("/shop")` на хук
  (`enabled` — есть выпущенная версия), строка даты: `loading` → «…» + `sr-only` «Загрузка»; `error` → «—» и существующий `ErrorLine` с «Повторить» (`reload`);
  `shop-tab.tsx` вызывает `resetShopTimezone()` после успешного `PUT /shop`; `auth-context.tsx` — в `logout` после запроса; `web/src/test/setup.ts` — в `afterEach`.
  Прогон `npx vitest run --dir .. web/src/inquiries web/src/settings web/src/auth` и `npm run typecheck`. Не коммитить.

### Task 2: Правило подтверждения заявки для совета `offer_stale`

**Files:**
- Modify: `web/src/inquiries/review-actions.tsx`, `web/src/inquiries/inquiry-card.tsx`
- Test: `web/src/inquiries/review-actions.test.tsx`, `web/src/inquiries/inquiry-card.test.tsx`

**Interfaces:**
- Consumes: `isReviewer(role)`, `isOffice(role)` (`web/src/auth/roles.ts`), `actorLogin` (`./format`), `InquiryCard`-тип карточки, `me` из `useAuth()`.
- Produces: `export function canConfirmInquiry(card: InquiryCard, me: { role: Role; login: string } | null | undefined): boolean` в `review-actions.tsx`:
  истинно, если `isReviewer(me.role)` и заявка не закрыта (`inquiry.outcome == null`) и нет самоподтверждения (статус `review`, роль не `owner`,
  последний редактор — `me.login`, как в `selfConfirm` сегодня). `ReviewActions` использует её вместо дублирующего вычисления `selfConfirm`
  (текст `errors.self_confirm_forbidden` и блокировка кнопки как раньше); `InquiryCard` передаёт `canConfirm={canConfirmInquiry(card, me)}` в `OfferTab`.

- [ ] **Step 1: Тесты:** `review-actions.test.tsx` — `canConfirmInquiry`: `owner` да; технолог не последний редактор да; технолог последний редактор на `review` нет;
  технолог последний редактор при статусе `draft` да (как сегодня); `staff` нет; закрытая заявка нет; `me` пуст нет; существующие тесты кнопки «Подтвердить» зелёные.
  `inquiry-card.test.tsx` — совет «Подтвердите заявку заново…» при `offer_stale` на неподтверждённой заявке: `owner` виден, `staff` скрыт, технолог-последний-редактор скрыт,
  технолог другой виден.
- [ ] **Step 2: Реализация** по описанию Interfaces; прогон `npx vitest run --dir .. web/src/inquiries` и `npm run typecheck`, затем `npx vitest run --dir .. web/src` целиком. Не коммитить.
