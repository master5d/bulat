<!-- reviewer: agy:gemini-4-neon-xhigh -->
# Финальное ревью ветки `bulat/offer-debt-32` (план 32)

Диапазон: `b296b6d..0b6c899` (3 коммита: `c62f0cf`, `2eaf578`, `0b6c899`; 14 файлов, +396 / −20).
Спека: `docs/superpowers/specs/2026-11-30-bulat-offer-debt-design.md`.
Примечание: ревью выполнено статическим разбором диффа и смежного кода (тесты не прогонялись по условиям пакета).

## Spec compliance

- ✅ **Состояние загрузки даты выпуска («…», не «—», текст для скринридера)** — `web/src/inquiries/offer-tab.tsx:116-122`, `web/src/i18n/ru.ts:42`, `web/src/inquiries/offer-tab.test.tsx:310-342, 355-363`.
  Пока `GET /shop` не ответил, у выпущенных версий (`offer.issued_at !== null`) выводится `<span aria-hidden="true">…</span><span className="sr-only">{t("offer.date_loading")}</span>` («Загрузка»), а не «—». У черновиков (`issued_at === null`) всегда остаётся «—» и `/shop` не запрашивается. При ошибке `/shop` выводится «—» и `ErrorLine` с кнопкой «Повторить» (`web/src/inquiries/offer-tab.tsx:130`).
- ✅ **Сеансовый кеш пояса цеха и отказ от кеширования ошибок** — `web/src/inquiries/shop-timezone.ts:5-68`, `web/src/inquiries/offer-tab.tsx:38`, `web/src/inquiries/shop-timezone.test.tsx:11-104`, `web/src/inquiries/offer-tab.test.tsx:344-353`.
  Хук `useShopTimezone(enabled)` возвращает `{ timezone, loading, error, reload }`, хранит пояс в модульном кеше на сеанс, разделяет активный запрос между параллельными монтированиями, не кеширует ошибки и защищает новый кеш от позднего ответа до `resetShopTimezone()` проверкой `pending === request` (`web/src/inquiries/shop-timezone.ts:19-23`). Повторное открытие вкладки КП не шлёт второй `GET /shop`.
- ✅ **Сброс кеша после сохранения «Магазина» и изоляция тестов** — `web/src/settings/shop-tab.tsx:144-146`, `web/src/settings/settings.test.tsx:186-222`, `web/src/test/setup.ts:4-9`, `web/vite.config.ts:31`.
  `resetShopTimezone()` вызывается сразу после успешного `PUT /shop` и не вызывается при ошибке сохранения; в глобальном `afterEach` (`web/src/test/setup.ts:6-9`) кеш сбрасывается после `cleanup()`, так что состояние не протекает между тестами.
- ⚠️ **Сброс кеша при выходе из системы** — `web/src/auth/auth-context.tsx:46-49, 79-89`, `web/src/inquiries/shop-timezone.test.tsx:106-121`.
  Явный выход через `logout()` сбрасывает кеш в блоке `finally` (`web/src/auth/auth-context.tsx:85`) как при 204, так и при ошибке сервера. Однако принудительное завершение сеанса по HTTP `401` через `setUnauthorizedHandler` (`web/src/auth/auth-context.tsx:46-49`) и последующий `login()` (`web/src/auth/auth-context.tsx:69-77`) `resetShopTimezone()` не вызывают (см. Minor 1).
- ✅ **Независимость теста даты выпуска от часового пояса машины и времени фикстуры** — `web/src/inquiries/offer-tab.test.tsx:52`, `web/src/worker/shop-day.ts:1-22`, `web/src/lib/format.ts:48-62`.
  Срез `offer.issued_at!.slice(0, 10)` заменён на `formatDateWithYear(shopDay("Europe/Moscow", Date.parse(offer.issued_at!)))`: день считается явно в поясе стаба `/shop`, `formatDateWithYear` форматирует календарный день в UTC. Других срезов `issued_at.slice(0, 10)` в `web/src/` нет.
- ✅ **Единое правило `canConfirmInquiry(card, me)` для `ReviewActions` и `InquiryCard`** — `web/src/inquiries/review-actions.tsx:93-100, 117, 123, 169-170`, `web/src/inquiries/inquiry-card.tsx:31, 366`, `web/src/inquiries/review-actions.test.tsx:26-61, 138-154`, `web/src/inquiries/inquiry-card.test.tsx:64-94`.
  Правило вынесено в `canConfirmInquiry(card, me)`: проверяет наличие `me`, роль ревьюера (`owner` / `technologist`), отсутствие исхода (`card.inquiry.outcome == null`) и запрет самоподтверждения технологу-последнему-редактору на статусе `review` (с защитой `lastEditor === null` от ложного срабатывания при `me.login === null`). Владелец подтверждает всегда, `staff` и `master` — никогда. `ReviewActions` сохраняет прежнее поведение кнопки «Подтвердить расчёт» и `aria-describedby`; `InquiryCard` пробрасывает `canConfirm={canConfirmInquiry(card, me)}` в `OfferTab`, что проверено сквозным тестом по всем 4 комбинациям роли и редактора.
- ✅ **Ограничения и закрытие долга** — `BACKLOG.md:709-737`.
  Бэкенд (`src/`) не менялся, тексты вынесены в `web/src/i18n/ru.ts`, сырых цветов и запрещённых импортов `@desops/ui-kit` нет, данные вымышленные, все 5 пунктов долга планов 28/31 отмечены закрытыми.

## Issues

### Critical

Нет.

### Important

Нет.

### Minor

1. **Кеш часового пояса не сбрасывается при принудительном завершении сеанса по `401`** — `web/src/auth/auth-context.tsx:46-49, 69-77` (связь с `web/src/api/client.ts:84-86, 105-108` и `web/src/inquiries/shop-timezone.ts:5-11`).
   - **Что не так:** `resetShopTimezone()` вызывается только в `logout()` (`web/src/auth/auth-context.tsx:85`). При ответе `401` от любого эндпоинта `apiFetch` очищает токен и вызывает `setUnauthorizedHandler` (`web/src/auth/auth-context.tsx:47`), который переводит пользователя на `/login` в обход `logout()`. В отличие от `ShopDateProvider` (размонтируется вместе с `AppShell` под `RequireRole`, `web/src/app/routes.tsx:38-42`), `timezone` в `shop-timezone.ts:5` хранится на уровне модуля и переживает 401-разлогин и повторный `login()`.
   - **Чем грозит:** если токен пользователя истёк (например, за ночь), владелец сменил часовой пояс цеха, а пользователь вошёл повторно в той же вкладке без перезагрузки страницы, даты выпуска КП будут считаться по устаревшему часовому поясу до перезагрузки страницы. Достаточно вызвать `resetShopTimezone()` также в обработчике `setUnauthorizedHandler` (и/или в `login`).

2. **Однокадровое мигание «—» вместо «…» при переходе `enabled` из `false` в `true` без размонтирования** — `web/src/inquiries/shop-timezone.ts:32-48, 67` и `web/src/inquiries/offer-tab.tsx:38, 116-118`.
   - **Что не так:** `useShopTimezone` инициализирует `loading: enabled && timezone === null` только в `useState` при первом монтировании (`web/src/inquiries/shop-timezone.ts:32-36`), а при изменении `enabled` с `false` на `true` (например, когда на вкладке КП выпускается самый первый черновик и после `onReload()` у версии появляется `issued_at !== null`) обновляет `state` только в пассивном `useEffect` (`web/src/inquiries/shop-timezone.ts:38-48`). В кадре рендера до запуска эффекта хук возвращает `{ timezone: null, loading: false, error: null }`, и `offer-tab.tsx:116-118` отрисовывает «—».
   - **Чем грозит:** кратковременная (на 1 кадр до `useEffect`) вспышка «—» перед переходом к «…» (или кешированной дате) при выпуске первого КП в текущей вкладке. При обычном открытии вкладки с уже выпущенными КП проблемы нет.

3. **Нет регрессионного теста на ветку `lastEditor === null` из коммита `0b6c899`** — `web/src/inquiries/review-actions.test.tsx:49-61` (код: `web/src/inquiries/review-actions.tsx:99`).
   - **Что не так:** в коммите `0b6c899` в `canConfirmInquiry` добавлена проверка `lastEditor === null ||` для защиты от ложного самоподтверждения при отсутствии редактора и `me.login === null` (или при `last_edited_by` вида `agent:...`). В таблице `review-actions.test.tsx:49-54` во всех кейсах хотя бы один из `reviewEditor`/`inquiryEditor` задан строкой `human:*`, а `me.login` всегда `"test"`.
   - **Чем грозит:** удаление `lastEditor === null ||` не сломает ни один тест в `review-actions.test.tsx`.

4. **Избыточная перегрузка сигнатуры и импорт `Role`** — `web/src/inquiries/review-actions.tsx:6, 93-95`.
   - **Что не так:** первая перегрузка `canConfirmInquiry(card, me: { role: Role; login: string } | null | undefined)` является строгим подтипом второй (`Pick<Me, "role" | "login"> | null | undefined`), а импортированный `type Role` больше нигде в файле не используется.
   - **Чем грозит:** только лишний шум при сопровождении (нулевой риск в рантайме).

*(Зафиксированный ранее в `BACKLOG.md:737` минор про неявную опору `lastEditor: "owner"` в `web/src/inquiries/inquiry-card.test.tsx:65-68` на `auth-me.json` уже учтён в долге плана 32 и отдельно не дублируется.)*

## Strengths

- **Защита от гонки «сброс кеша + поздний ответ»** — `web/src/inquiries/shop-timezone.ts:17-25` и тест `web/src/inquiries/shop-timezone.test.tsx:88-104`: сравнение `pending === request` гарантирует, что медленный `GET /shop` из предыдущего сеанса или до сохранения настроек не перезапишет свежий кеш; дополнительно дедуплицируются параллельные запросы и сохраняется результат при размонтировании первого подписчика (`shop-timezone.test.tsx:61-74`).
- **Чистая инвариантность ошибок и сброса** — ошибки `GET /shop` и `PUT /shop` не отравляют и не ломают кеш (`shop-timezone.test.tsx:31-48`, `settings.test.tsx:209-222`), а `logout()` сбрасывает кеш в `finally` даже при `500` от сервера (`shop-timezone.test.tsx:106-121`).
- **Единый источник истины для права подтверждения** — `canConfirmInquiry` (`web/src/inquiries/review-actions.tsx:93-100`) устраняет расхождение между кнопкой «Подтвердить расчёт» в `ReviewActions` и советом при `offer_stale` в `OfferTab`, причём проверка проброса в `web/src/inquiries/inquiry-card.test.tsx:64-94` идёт сквозь реальные `AppRoutes` -> `InquiryCardPage` -> `OfferTab` -> `OfferActions`, исключая маскировку пропа значением по умолчанию `canConfirm = canCreate`.
- **Корректная доступность и порядок веток в `OfferTab`** — `web/src/inquiries/offer-tab.tsx:116-122`: проверка `offer.issued_at === null` идёт раньше `shop.loading`, поэтому черновик в списке рядом с выпущенной версией никогда не показывает индикатор загрузки даты, а сам индикатор использует `aria-hidden="true"` для «…» и `sr-only` для локализованного текста.

## Вердикт

`ready to merge`

Блокирующих (Critical / Important) замечаний нет: все требования спеки и фокуса ревью выполнены, сквозная логика кеширования пояса цеха и единого правила подтверждения корректна и подтверждена тестами. Четыре замечания уровня Minor можно забрать в долг плана 32 или закрыть отдельными короткими правками перед/после слияния.
