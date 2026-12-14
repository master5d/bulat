<!-- reviewer: agy:gemini-4-neon-xhigh -->
# Финальное ревью ветки `bulat/resilience-33` (план 33)

Диапазон: `ae56001..dd4b11a` (4 коммита: `200b3cc`, `9e75a9d`, `9c36314`, `dd4b11a`; 6 файлов, +188 / −27).
Спека: `docs/superpowers/specs/2026-11-30-bulat-offer-tab-resilience-design.md`.
Примечание: ревью выполнено статическим разбором полного диффа и смежного кода (тесты не прогонялись по условиям пакета).

## Spec compliance

- ✅ **Вкладка КП и ссылка «Открыть заказ» сохраняются при ошибке перечитывания версий; сверху строка ошибки с «Повторить»** — `web/src/inquiries/inquiry-card.tsx:250-255, 260-262, 359, 368-376`, `web/src/components/block.tsx:20-32`, `web/src/inquiries/inquiry-card.test.tsx:262-319`.
  Последние успешно загруженные версии сохраняются в `savedOffers`, а `lastOffers` подставляет их, когда `useApi` сбрасывает `offers.data` в `null` после ошибки повторного чтения. В блоке вкладки КП `ErrorLine` стоит в первом слоте фрагмента (`inquiry-card.tsx:370`), а `<OfferTab>` остаётся во втором слоте (`inquiry-card.tsx:371-374`), поэтому при появлении и снятии ошибки React не размонтирует `OfferTab`: сохраняются выбранная версия, внутреннее состояние `OfferActions` (`createdOrder` / ссылка «Открыть заказ»), счётчик на вкладке `КП ({count})` и бейдж статуса КП в шапке (`latestOffer`). Повтор через кнопку «Повторить» вызывает `offers.reload()`, после успеха снимает `ErrorLine` и обновляет версии. Параметризованный тест покрывает оба пути (`reload` и `accept`), проверяет DOM-позицию `alert` над `Выбранное КП`, сохранение DOM-узлов и успешный повтор.
- ✅ **Первая загрузка версий с ошибкой — только строка ошибки, без вкладки КП** — `web/src/inquiries/inquiry-card.tsx:369-376`, `web/src/inquiries/inquiry-card.test.tsx:346-364`.
  Когда `lastOffers === null` и `offers.error !== null`, рендерится только `<ErrorLine error={offers.error} onRetry={offers.reload} />`; ни `OfferTab`, ни «КП ещё нет», ни статус загрузки не выводятся. При успешном повторе ошибка исчезает и вкладка отображается.
- ✅ **Смена заявки не показывает версии прежней заявки** — `web/src/inquiries/inquiry-card.tsx:242-245`, `web/src/inquiries/inquiry-card.test.tsx:321-344`.
  `InquiryCardPage` рендерит `<InquiryDetails key={inquiryId} inquiryId={inquiryId} />`, поэтому переход на другую заявку перемонтирует компонент с чистым `savedOffers` и `useApi`. Маршрутный тест перехода через `<Link>` проверяет, что при `500` на `/offers` следующей заявки версии и ссылка «Открыть заказ» от прежней заявки не появляются (о мёртвой страховке внутри `InquiryDetails` см. Minor 2).
- ✅ **`useApi` не изменён** — `web/src/api/use-api.ts` отсутствует в диффе `ae56001..dd4b11a`; контракт `data === null` при ошибке для остальных экранов сохранён.
- ✅ **`useShopTimezone` без кадра «—» при `enabled` `false → true` (холодный и прогретый кеш) и без запроса при `enabled: false`** — `web/src/inquiries/shop-timezone.ts:38-46, 61-70`, `web/src/inquiries/offer-tab.tsx:38, 116-122`, `web/src/inquiries/shop-timezone.test.tsx:50-83`.
  На первом рендере после переключения `enabled` из `false` в `true` (до запуска `useEffect`) при холодном кеше `known === null` и `loading === true` (`OfferTab` сразу показывает «…», а не «—»), при прогретом кеше `known === timezone` и `loading === false` (`OfferTab` сразу показывает дату без лишнего `GET /shop` и без кадра загрузки). При `enabled === false` ни эффект, ни `reload()` не отправляют запросов. Оба сценария проверены снимками первого рендера после `rerender({ enabled: true })`.
- ✅ **Тест сброса кеша пояса при HTTP `401`** — `web/src/auth/auth-context.tsx:46-52`, `web/src/auth/auth.test.tsx:103-129`.
  Тест прогревает кеш `useShopTimezone(true)`, вызывает `401` на стороннем запросе `GET /money/profit` через реальный `apiFetch` под `AuthProvider`, проверяет сброс `hasToken`/`me` и подтверждает, что следующий `useShopTimezone(true)` отправляет новый `GET /shop` и получает обновлённый пояс.
- ✅ **Опора `inquiry-card.test.tsx` на `authMe.login` вместо литерала `"owner"`** — `web/src/inquiries/inquiry-card.test.tsx:66-71, 83`.
  В таблице кейсов для роли `owner` используется `authMe.login`, а для роли `technologist` — явный логин `"tech1"` в стабе `GET /auth/me` и в `lastEditor`; хрупкой зависимости от значения `"owner"` в `auth-me.json` нет.
- ✅ **Чистка `BACKLOG.md` и соблюдение Global Constraints** — `BACKLOG.md:697-705, 737-743`.
  Все пункты «Долга плана 27» и «Долга плана 32», отмеченные закрытыми, подтверждены в коде (`web/src/inquiries/offer-actions.tsx:129`, `web/src/inquiries/offer-form.tsx:39-45, 113, 181, 194, 200`, `web/src/i18n/ru.ts:1299`, `web/src/inquiries/offer-tab.tsx:120`, `web/src/components/table.tsx:55`). Использованы только существующие примитивы (`ErrorLine`), ключи `i18n` и вымышленные демо-данные; права, защита от двойной отправки и существующие тесты не ослаблены.

## Issues

### Critical

Нет.

### Important

Нет.

### Minor

1. **Несимметричная защита `enabled === false` и неиспользуемое поле `state.loading` в `useShopTimezone`** — `web/src/inquiries/shop-timezone.ts:34, 40, 44, 48, 51, 55, 68-70`.
   - **Что не так:** в выражении `const known = (enabled ? timezone : null) ?? state.timezone;` (`shop-timezone.ts:68`) проверка `enabled` закрывает только модульный кеш `timezone`, но не `state.timezone`, а `state.error` возвращается через `...state` без учёта `enabled`. При переходе `enabled` из `true` в `false` без размонтирования хук на один рендер до выполнения `useEffect` (`shop-timezone.ts:39-41`) вернёт прежние `state.timezone` / `state.error` вместо `null`. Кроме того, поле `loading` внутри `useState` (`shop-timezone.ts:34, 40, 44, 48, 51, 55`) больше нигде не читается и безусловно перезаписывается в `return` (`shop-timezone.ts:70`).
   - **Чем грозит:** в текущем единственном потребителе (`OfferTab`, `offer-tab.tsx:38`) `enabled` на практике не переходит из `true` в `false` (дата выпуска у версий не очищается, смена заявки перемонтирует `InquiryDetails`), и при `issued_at === null` ветка `offer-tab.tsx:116` всё равно перекрывает `shop.timezone`. Однако для самого переиспользуемого хука замена на `enabled ? (timezone ?? state.timezone) : null` и `error: enabled ? state.error : null` (с удалением мёртвого `state.loading`) сделала бы контракт симметричным в обе стороны.

2. **Недостижимая и ошибочная ветка сброса `savedOffers` при смене `inquiryId`** — `web/src/inquiries/inquiry-card.tsx:250-255` (связь с `web/src/api/use-api.ts:31`).
   - **Что не так:** ветка `savedOffers.inquiryId !== inquiryId` вызывает `setSavedOffers({ inquiryId, data: offers.data })` (`inquiry-card.tsx:251-252`), а строка 255 вычисляет `const lastOffers = offers.data ?? ...`. Поскольку `useApi` при смене `path` не очищает `previous.data` (`web/src/api/use-api.ts:31`), в первом рендере с новым `inquiryId` переменная `offers.data` ещё содержит версии прежней заявки — эта ветка записала бы чужие версии под новый `inquiryId` и сразу отдала бы их в `lastOffers`.
   - **Чем грозит:** сегодня не воспроизводится, так как `InquiryDetails` не экспортируется и монтируется исключительно через `<InquiryDetails key={inquiryId} inquiryId={inquiryId} />` (`inquiry-card.tsx:244`). Замечание уже зафиксировано в `BACKLOG.md:743`, но остаётся скрытой ловушкой на случай, если `key={inquiryId}` когда-нибудь снимут.

## Strengths

- **Точечное сохранение состояния вкладки без изменения общего `useApi`** — `web/src/inquiries/inquiry-card.tsx:250-255, 368-376`: устойчивость при ошибке перечитывания решена локально в `InquiryDetails`, с сохранением индекса дочернего узла `<OfferTab>` во фрагменте, благодаря чему не теряются ни выбранная версия, ни локальный `createdOrder` в `OfferActions`, ни черновой ввод в `OfferForm`, ни бейдж в шапке.
- **Убедительная проверка DOM-идентичности и порядка элементов в тестах** — `web/src/inquiries/inquiry-card.test.tsx:262-319`: тест проверяет не только наличие текста, но и тождественность DOM-узлов `detail`/`rows` до ошибки, во время ошибки и после повтора, взаимное расположение `alert` выше `detail` (`compareDocumentPosition`) и оба сценария — ручной `reload` и `accept`.
- **Поимка регрессии «одного кадра» тестами `useShopTimezone`** — `web/src/inquiries/shop-timezone.test.tsx:50-83`: запись снимка каждого рендера и проверка `snapshots[firstEnabledRender]` гарантируют отсутствие кадра «—» при холодном кеше и отсутствие лишнего кадра «…» при прогретом кеше до срабатывания `useEffect`.
- **Сквозной тест сброса кеша по `401`** — `web/src/auth/auth.test.tsx:103-129`: проверяет реальную связку `apiFetch` → `setUnauthorizedHandler` → `AuthProvider` → `resetShopTimezone()` → повторный `GET /shop`, закрывая последний пробел плана 32.

## Вердикт

`ready to merge`

Блокирующих замечаний (Critical / Important) нет: все требования спеки, Global Constraints и фокуса ревью выполнены, тесты качественно закрывают целевые сценарии и регрессии. Оба замечания уровня Minor не мешают слиянию (второе уже зафиксировано в `BACKLOG.md:743`, первое можно при желании поправить позже в рамках гигиены).
