# План 33. Устойчивость вкладки КП и хвосты плана 32

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** вкладка КП остаётся на экране с последними данными при ошибке перечитывания версий; закрыть хвосты плана 32
(кадр «—», тест сброса кеша при 401, опора теста на `authMe.login`).

**Architecture:** только фронтенд (`web/`), бэкенд не меняется. Задача 1 — блок вкладки КП в `web/src/inquiries/inquiry-card.tsx`;
задача 2 — `web/src/inquiries/shop-timezone.ts` и тесты.

**Tech Stack:** React 19, TypeScript, vitest + Testing Library, `stubFetch`.

**Spec:** `docs/superpowers/specs/2026-11-30-bulat-offer-tab-resilience-design.md`.

## Global Constraints

- Только токены `DESIGN.md`, примитивы `@desops/ui-kit` и `components/*`; текст через `t(...)` и `i18n/ru.ts` (существующие ключи и
  `ErrorLine` с «Повторить»); данные вымышленные.
- `useApi` (`web/src/api/use-api.ts`) не менять: другие экраны полагаются на `data === null` при ошибке. Последние данные хранит вкладка КП.
- Права, двойные отправки и существующие тесты не ослаблять.
- Проверка: `cd web && npx vitest run --dir .. <путь теста>` и `npm run typecheck`. Исполнитель не коммитит; `git add` поимённо.
- README и BACKLOG корня правит контроллер, исполнитель их не трогает.

## Review Focus

1. Ошибка перечитывания версий при уже загруженных версиях: вкладка и ссылка «Открыть заказ» остаются, над ней строка ошибки с «Повторить»;
   успешный повтор убирает строку и обновляет версии.
2. Первая загрузка версий с ошибкой — только строка ошибки (без вкладки), как сегодня; смена заявки не показывает версии прежней заявки.
3. `useShopTimezone` при `enabled` false→true без размонтирования сразу отдаёт `loading: true` (без кадра «—»); при `enabled` false запроса нет.
4. 401-обработчик сбрасывает кеш часового пояса: следующий показ шлёт `GET /shop`.
5. `inquiry-card.test.tsx` не зависит от литерала «owner»: логин берётся из `authMe.login`.

---

### Task 1: Вкладка КП при ошибке перечитывания версий

**Files:**
- Modify: `web/src/inquiries/inquiry-card.tsx`
- Test: `web/src/inquiries/inquiry-card.test.tsx`

**Interfaces:**
- Consumes: `offers` — результат `useApi<Offer[]>(offersPath)` в `inquiry-card.tsx` (поля `data`, `error`, `reload`), `OfferTab`, `ErrorLine({ error, onRetry })`.
- Produces: блок вкладки КП (около строки 363): `offers.error !== null && lastOffers !== null` → `ErrorLine` и под ним `OfferTab` с `lastOffers`; `offers.error !== null`
  без `lastOffers` → только `ErrorLine` (как сейчас). `lastOffers` — последние успешно загруженные версии ТЕКУЩЕЙ заявки (сбрасываются при смене `inquiryId`).

- [ ] **Step 1: Тесты** (`inquiry-card.test.tsx`, `stubFetch`): принятое КП (есть ссылка «Открыть заказ») загружено → второй `GET .../offers` отвечает 500 после принятия/перезагрузки →
  вкладка и «Открыть заказ» на месте, над ней `alert` с «Повторить»; клик «Повторить» с успешным ответом убирает `alert`; первая загрузка версий с 500 → только `alert`, вкладки нет;
  переход на другую заявку при ошибке её версий не показывает версии прежней заявки.
- [ ] **Step 2: Реализация:** в `inquiry-card.tsx` хранить последние успешные версии с идентификатором заявки (`useRef`/`useState` с `inquiryId`), обновлять при `offers.data !== null`;
  в блоке вкладки показать `ErrorLine` над `OfferTab`, если есть и ошибка, и сохранённые версии той же заявки. Прогон
  `npx vitest run --dir .. web/src/inquiries/inquiry-card.test.tsx` и `npm run typecheck`. Не коммитить.

### Task 2: Хвосты плана 32

**Files:**
- Modify: `web/src/inquiries/shop-timezone.ts`
- Test: `web/src/inquiries/shop-timezone.test.tsx`, `web/src/inquiries/inquiry-card.test.tsx`, `web/src/auth/auth.test.tsx` (или тот тест `auth-context`, что уже есть; если файла с таким именем нет — найти существующий тест провайдера авторизации)

**Interfaces:**
- Consumes: `useShopTimezone(enabled: boolean): { timezone: string | null; loading: boolean; error: ApiError | null; reload: () => void }`, `resetShopTimezone(): void`,
  `setUnauthorizedHandler` (`web/src/api/client.ts`), `authMe` из `web/src/test/fixtures/auth-me.json`.
- Produces: тот же интерфейс; `loading` вычисляется из `enabled` и кеша (а не только из `useState` при монтировании): при `enabled` true, пустом кеше и без ошибки он истинен с первого рендера.

- [ ] **Step 1: Тесты:** `shop-timezone.test.tsx` — rerender с `enabled` false→true: первый же рендер после смены даёт `loading: true` (перехват значений через сбор рендер-снимков хука); тест авторизации —
  ответ 401 на любой запрос вызывает сброс кеша (после кеширования пояса и 401 следующий показ `useShopTimezone` шлёт `GET /shop`); `inquiry-card.test.tsx` — таблица `lastEditor` (строки 49–67) использует
  `authMe.login` вместо литерала `"owner"`, кейс технолога-последнего-редактора читается как правка самим технологом (в стабе `GET /auth/me` задан явный логин технолога).
- [ ] **Step 2: Реализация** в `shop-timezone.ts` (производный `loading`); остальное — тесты. Прогон
  `npx vitest run --dir .. web/src/inquiries web/src/auth` и `npm run typecheck`, затем `npx vitest run --dir .. web/src` целиком. Не коммитить.
