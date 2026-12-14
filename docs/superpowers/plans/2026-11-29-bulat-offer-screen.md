# План 27. Экран КП: вкладка «КП» в карточке заявки и отчёт готовности

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец и офис ведут КП с экрана: версии, цена и условия, выпуск, скачивание, отправка, принятие, отказ;
в разделе «Заявки» виден отчёт готовности цеха.

**Architecture:** чисто фронтенд (`web/`), API КП и отчёта уже в `main`. Вкладки — существующий
`components/tabs.tsx`, состояние в `?tab=offer`. Новые файлы живут рядом с карточкой заявки
(`web/src/inquiries/offer-*.tsx`, `offers-api.ts`, `readiness-block.tsx`); правятся только `inquiry-card.tsx`,
`inquiries-page.tsx`, `i18n/ru.ts`. Ни одной суммы на клиенте не считается.

**Tech Stack:** React 19, react-router 8, TypeScript, Tailwind-токены, `@desops/ui-kit`, vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-29-bulat-quote-screen-design.md` (дизайн экрана, вариант A, макет —
https://claude.ai/artifact/3AiZxUR3d7cnfhN8eCmvHs), `docs/superpowers/specs/2026-11-28-bulat-quote-design.md` (§5.8, §6 «План 27»).

## Global Constraints

- Только токены `DESIGN.md`: никаких сырых цветов и `bg-[#…]`; примитивы `@desops/ui-kit` и существующие
  `components/*`; без вложенных Card; текст на цвете — основной.
- Статус КП всегда цвет + значок + подпись (`StatusBadge`): draft — neutral «Черновик», issued — good «Выпущено»,
  sent — good «Отправлено», accepted — good «Принято», declined — critical «Отклонено», replaced — neutral «Заменено».
  Просрочка (`expired: true` в ответе) — дополнительный warning «Срок действия истёк».
- Цифры экрана = ответу API: цена показывается как пришла (`price_net`, `vat_amount`, `price_gross` строками через
  `formatRub(parseKopecks(...))`), суммы этапов оплаты не вычисляются (ответ даёт только `share` и `days`).
- Весь текст — через `t(...)` и `i18n/ru.ts`, русский; даты — `formatDateWithYear`.
- Действия «Выпустить», «Отметить отправленным», «Принято», «Отклонено», правка условий и «Новая версия» доступны
  только `isOffice(me.role)`; остальным вкладка только читает.
- Каждое необратимое действие — через `ConfirmDialog` или диалог с полем; двойной клик не шлёт запрос дважды
  (`sending`-флаг как в `save.ts`/`review-actions.tsx`).
- 1024 px без горизонтальной прокрутки страницы; цели касания по ui-kit.
- Данные в фикстурах вымышленные. Миграций и правок Python нет.
- Проверка: `npx vitest run <файлы>` и `npm run typecheck` в `web/` (локально идут; известная нестабильность —
  `src/worker/enter.test.tsx`, в плане не трогать). Исполнитель не коммитит; `git add` поимённо.

## Review Focus

1. Права: мастер/рабочий не видят кнопок действий; офис видит; вкладка не падает на пустом списке версий.
2. Конфликт правки: ответ 409 на `PUT /offers/{id}` (`revision` устарел) не теряет введённое, показывает ошибку и
   предлагает перечитать; повтор «Принято» с тем же номером заказа не создаёт второго заказа (200 тот же заказ).
3. Статусы: все шесть состояний и просрочка отображаются значком и подписью; выпущенное КП не редактируется.
4. Пустой и частично пустой черновик: `missing` из ответа показан списком и блокирует «Выпустить» (кнопка disabled,
   причина рядом).
5. Скачивание: ошибка сервера (например 4xx на `document`) показывается строкой, а не молча; имя файла из заголовка
   `Content-Disposition` либо `offer-<номер>-v<версия>.<ext>`.

---

### Task 1: Вкладки, список версий, чтение КП

**Files:**
- Create: `web/src/inquiries/offers-api.ts`, `web/src/inquiries/offer-tab.tsx`, `web/src/inquiries/offer-status.tsx`,
  `web/src/test/fixtures/offers.json`
- Modify: `web/src/inquiries/inquiry-card.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/offer-tab.test.tsx`, `web/src/inquiries/inquiry-card.test.tsx`

**Interfaces:**
- Produces (`offers-api.ts`): `type OfferStatus = "draft"|"issued"|"sent"|"accepted"|"declined"|"replaced"`;
  `type PaymentStage = { share: string; days: number }`;
  `type Offer = { id; inquiry_id; legal_entity_id; counterparty_id: string|null; number: string; version: number;
  status: OfferStatus; price_net: string|null; vat_rate: string|null; vat_amount: string|null; price_gross: string|null;
  valid_until: string|null; lead_time: string|null; payment_terms: PaymentStage[]; note: string|null;
  issued_at/sent_at/accepted_at/declined_at: string|null; decline_reason: string|null; order_id: string|null;
  revision: number; missing: string[]; expired: boolean }`;
  `offersPath(inquiryId) = "/inquiries/<id>/offers"`; `offerPath(offerId) = "/offers/<id>"`.
- Produces (`offer-status.tsx`): `OfferStatusBadge({ offer }: { offer: Pick<Offer,"status"|"expired"> })` по таблице
  Global Constraints.
- Produces (`offer-tab.tsx`): `OfferTab({ inquiryId, canWrite }: { inquiryId: string; canWrite: boolean })` — читает
  `useApi<Offer[]>(offersPath(inquiryId))`, версии по убыванию номера, выбрана последняя; слева список версий
  (номер, дата, сумма, статус), справа выбранная: цена (`price_net`, НДС, `price_gross`), срок (`lead_time`),
  «действует до», этапы (доля %, срок в днях), примечание; пустой список — строка «КП ещё нет».
- Produces (`inquiry-card.tsx`): `Tabs` «Предрасчёт | КП (N)» над блоками; `?tab=offer` через `useSearchParams`;
  прежняя сетка блоков рендерится на «Предрасчёт» без изменений; в `InquiryHeading` рядом со статусом заявки —
  `OfferStatusBadge` последней не-заменённой версии, если она есть; N — число версий (запрос версий поднят в
  `InquiryDetails`, `OfferTab` получает его как проп `offers` и `onReload`).

- [ ] **Step 1: Тесты.** `offer-tab.test.tsx`: пустой список → «КП ещё нет»; три версии — порядок, статус каждой с
  подписью, выбор версии кликом меняет правую часть; цены на экране равны фикстуре (`formatRub(parseKopecks(...))`);
  `expired: true` даёт «Срок действия истёк»; `status="replaced"` не редактируется. `inquiry-card.test.tsx`:
  по умолчанию открыта «Предрасчёт» (блоки на месте), клик «КП» показывает вкладку и пишет `?tab=offer`, заход по
  `?tab=offer` открывает вкладку сразу, чип статуса КП в шапке, счётчик N в подписи вкладки, стрелки клавиатуры
  переключают вкладки.
- [ ] **Step 2: Фикстура `offers.json`** — три версии одной заявки (issued v3, replaced v2, replaced v1) и
  отдельные образцы остальных статусов; суммы согласованы (`price_gross` = `price_net` при НДС 0).
- [ ] **Step 3: Реализация** `offers-api.ts`, `offer-status.tsx`, `offer-tab.tsx`, правка `inquiry-card.tsx`
  (вкладки, `?tab=offer`, запрос версий в `InquiryDetails`, чип в шапке), ключи `offer.*` в `ru.ts`.
  Прогнать `npx vitest run src/inquiries/offer-tab.test.tsx src/inquiries/inquiry-card.test.tsx` и
  `npm run typecheck` — зелёные. Не коммитить.

### Task 2: Действия: выпуск, скачивание, отправка, принятие, отказ

**Files:**
- Create: `web/src/inquiries/offer-actions.tsx`
- Modify: `web/src/inquiries/offer-tab.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/offer-actions.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`Offer`, `offerPath`, `OfferTab`).
- Produces: `OfferActions({ offer, onChanged }: { offer: Offer; onChanged: () => void })`, показывается только при
  `canWrite`. Что видно по статусу:
  - `draft`: «Выпустить» (`POST /offers/{id}/issue`, без тела) — `disabled` пока `offer.missing` не пуст; список
    `missing` показан рядом человекочитаемо (ключи `offer.missing.<код>` с запасным «Не задано: <код>»);
  - `issued`/`sent`: «Скачать» — три кнопки: клиентский PDF (`kind=client&format=pdf`), внутренний PDF
    (`kind=internal&format=pdf`), xlsx (`kind=internal&format=xlsx`) через
    `apiFetch<Blob>("/offers/{id}/document?...", {responseType:"blob"})` и временную ссылку (образец —
    `downloadMetalNeed` в `metal-block.tsx`);
  - `issued`: «Отметить отправленным» (`POST /offers/{id}/send`, `{ note }` — необязательное поле в диалоге);
  - `issued`/`sent`: «Принято» — диалог с полем «Номер заказа» (обязательное; `POST /offers/{id}/accept`, `{ number }`;
    подпись: «Будет создан заказ и этапы оплаты»), «Отклонено» — диалог с обязательной причиной
    (`POST /offers/{id}/decline`, `{ reason }`);
  - после успеха — `onChanged()` (перечитать версии и карточку); при принятии показать ссылку на заказ
    `/orders/{order_id}` из ответа `{ offer, order_id }`;
  - `accepted`/`declined`/`replaced`: действий нет, кроме «Скачать» для `accepted`/`declined` не нужно — только чтение.
  Ошибки API — `ErrorLine` (`errorText`), `offer_already_accepted` с `detail.order_id` — ссылка на тот заказ.

- [ ] **Step 1: Тесты `offer-actions.test.tsx`** на `stubFetch`: каждое действие шлёт правильный метод, путь и тело;
  кнопки по статусам (таблица выше), `missing` не пуст → «Выпустить» disabled и причина видна; роль `foreman` и
  `worker`-аналог не видят кнопок; двойной клик по подтверждению шлёт один запрос; принятие без номера — ошибка
  поля, запрос не уходит; 409 `offer_already_accepted` показывает ссылку на заказ из `detail.order_id`; скачивание —
  запрос с нужными `kind`/`format`, ошибка 4xx показана строкой; после успеха вызывается `onChanged`.
- [ ] **Step 2: Реализация** `offer-actions.tsx` на `ConfirmDialog`/`Dialog`/`FormField`/`TextInput`/`TextArea` из
  `components/*`, подключение в `offer-tab.tsx` под правой частью; ключи `offer.action.*`, `offer.missing.*`,
  `errors.offer_*` (недостающие — в `ru.ts`). `npx vitest run src/inquiries/offer-actions.test.tsx
  src/inquiries/offer-tab.test.tsx` и `npm run typecheck` — зелёные. Не коммитить.

### Task 3: Черновик: новая версия и форма цены и условий

**Files:**
- Create: `web/src/inquiries/offer-form.tsx`
- Modify: `web/src/inquiries/offer-tab.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/offer-form.test.tsx`

**Interfaces:**
- Consumes: Task 1–2.
- Produces: `OfferForm({ offer, onSaved }: { offer: Offer; onSaved: () => void })` для `status === "draft"` и
  `canWrite`: поля «Цена без НДС» (`price_net`), «Ставка НДС» (`vat_rate`, доля, например `0.2200`),
  «Действует до» (`valid_until`, дата), «Срок изготовления» (`lead_time`), «Примечание» (`note`), этапы оплаты —
  строки `{share, days}` с добавлением и удалением, сумма долей показана и должна быть 100 (подсказка, не блок:
  сервер проверяет). Отправка `PUT /offers/{id}` с `{ revision: offer.revision, ...изменённые поля }`.
  Кнопка «Новая версия» в списке версий: `POST /inquiries/{id}/offers` с `{ vat_rate: null }` либо диалогом ставки;
  недоступна, пока есть черновик (`status === "draft"` среди версий) — вместо неё показывается черновик.
  Ошибки: `409` по `revision` (устаревшая правка) — введённые значения остаются, строка ошибки с «Перечитать»
  (перечитывает КП, значения формы сбрасываются на свежие только по этой кнопке); ошибки полей сервера
  (`OfferTermsInvalid`, цена/ставка) — у соответствующего поля через `failureOf`/`FormField`.

- [ ] **Step 1: Тесты `offer-form.test.tsx`:** для черновика форма предзаполнена из ответа; сохранение шлёт `PUT` с
  `revision` и только изменёнными полями; добавление/удаление этапа; подсказка суммы долей (100 / не 100);
  ответ 409 оставляет введённое и показывает «Перечитать»; поле «Цена» с запятой нормализуется `decimalText`;
  выпущенное КП формы не имеет; «Новая версия» шлёт `POST` и вызывает перечитывание; при существующем черновике
  кнопки «Новая версия» нет.
- [ ] **Step 2: Реализация** `offer-form.tsx` по образцу `FactorsForm`/`useInquiryForm`, подключение в `offer-tab.tsx`
  (черновик показывает форму вместо read-only блока), ключи `offer.form.*`. `npx vitest run
  src/inquiries/offer-form.test.tsx src/inquiries/offer-tab.test.tsx` и `npm run typecheck` — зелёные. Не коммитить.

### Task 4: Отчёт готовности в «Заявках», README, приёмка

**Files:**
- Create: `web/src/inquiries/readiness-block.tsx`, `docs/superpowers/reviews/plan27/acceptance.md`
- Modify: `web/src/inquiries/inquiries-page.tsx`, `web/src/i18n/ru.ts`, `README.md` (раздел «КП»: экран), `BACKLOG.md`
  (строка плана 27; в «Долг плана 27» — что не сделано)
- Test: `web/src/inquiries/readiness-block.test.tsx`, `web/src/inquiries/inquiries-page.test.tsx`

**Interfaces:**
- Consumes: `GET /settings/offer-readiness` → `{ ready: boolean; items: { code; scope: "shop"|"legal_entity";
  entity_id: string|null; entity_name: string|null; missing: string[]; where: string; what: string }[] }`.
- Produces: `ReadinessBlock()` — над списком заявок для `isOffice`: `ready` → одна строка «Готово к расчёту и КП»
  (good, значок); иначе заголовок «Не хватает для расчёта и КП» (warning, значок и подпись) и по строке на пункт:
  `what` как пришёл, для юрлица — имя и список недостающих полей, справа ссылка «Задать в настройках» на
  страницу настроек, соответствующую `where` (`/settings/tariffs` → экран тарифов и т. д.; юрлицо
  `/legal-entities/{id}/requisites` → карточка юрлица в настройках; неизвестный `where` — ссылка на «Настройки»
  без подстановок). Ошибка запроса — `ErrorLine` с повтором, список заявок остаётся.

- [ ] **Step 1: Тесты:** `ready: true` → одна строка готовности; четыре пункта цеха → четыре строки в порядке ответа;
  пункт юрлица показывает имя и `missing`; не-офис блок не видит и запрос не уходит; ошибка 500 → `ErrorLine`,
  список заявок отрисован; цифры и тексты равны фикстуре ответа.
- [ ] **Step 2: Реализация** блока и вставка в `inquiries-page.tsx`; README и BACKLOG; каркас
  `docs/superpowers/reviews/plan27/acceptance.md` по образцу `plan26/acceptance.md` («Стенд — заполнит контроллер»);
  полный `npx vitest run` и `npm run typecheck` в `web/`, известную нестабильность `enter.test.tsx` записать с
  выводом. Не коммитить.
