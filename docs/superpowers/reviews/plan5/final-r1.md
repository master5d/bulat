# Повторное ревью финального ревью плана 5

FIX_BASE: `f0ce7db672266831ad043e5f55a0454826e331be`  
DIFF: `.superpowers/sdd/2026-11-03-bulat-part1-cockpit/review-final-r1-f0ce7db..worktree.diff`

Дифф прочитан проходами: сначала сервер и тесты, затем компоненты и экраны, затем тесты, гейты и новые файлы. Рабочее дерево поверх базы не закоммичено; это соответствует брифу.

## Finding Verdicts

Все находки, включённые контроллером в эту волну, имеют статус ADDRESSED. Отложенные контроллером в BACKLOG пункты перечислены в разделе Out-of-Scope и в этом раунде не являются основанием для DROP.

| Находка | Вердикт и улика |
| --- | --- |
| Codex Minor 1 / Opus M2: линия «сегодня» использовала статусный цвет | **ADDRESSED** — `web/src/orders/section-gantt.tsx:267-275` использует `stroke-text-secondary` и `fill-text-secondary`; тест класса есть в `web/src/orders/section-gantt.test.tsx:208-210`. Нейтральный цвет не смешивает временную отметку со статусом; исправление — оставить линию и подпись на нейтральных чернилах. |
| Opus I1: ожидающее предложение разноски не видно в ленте заказа | **ADDRESSED** — `src/bulat/services/feed.py:55-64` проверяет `lines[].order_id` и `lines[].invoice_id` JSONB-содержимым; `tests/test_order_feed.py:79-98` проверяет неразнесённые предложения, заказ, счёт и отсутствие чужого. Это возвращает ожидающие и отклонённые предложения до появления `MoneyAllocation`. |
| Opus I2: в «Утре» нет блока заказов варианта B | **ADDRESSED** — `web/src/morning/morning-page.tsx:104-155,195-202` добавляет `OrdersSlot` над загрузкой, показывает серверные суммы маржи, мини-трек участков и ссылку; `web/src/morning/morning.test.tsx:128-202` проверяет отображение и изоляцию ошибки. |
| Opus I3: рамка полей невидима на белой карточке | **ADDRESSED** — токен `--color-outline` в `web/src/styles/tokens.css:35`, обёртка `TextInput` в `web/src/components/text-input.tsx:9-10`, а также `Select` и `TextArea` в `web/src/components/select.tsx:6-12` и `web/src/components/text-area.tsx:6-12`; гейт классов — `web/src/test/gates/tokens.test.ts:17-50`. Контракт и визуальная граница поля теперь имеют отдельный контрастный токен. |
| Opus M1: `_allowed` пропускал AND с неразрешённой частью | **ADDRESSED** — `tests/test_licenses.py:69-118` разбирает выражение с AND/OR/WITH и скобками; `tests/test_licenses.py:141-154` содержит MIT AND SSPL, OR и WITH. AND теперь требует разрешённость обеих частей, OR — хотя бы одной. |
| Opus M3: плотный вспомогательный текст оставался 12 px | **ADDRESSED** — `web/src/styles/tokens.css:36`, `web/src/morning/load-heatmap.tsx:84,114,130`, `web/src/orders/section-gantt.tsx:211,260,291`, `web/src/components/tooltip.tsx:36`, `web/src/components/table.tsx:12` используют `text-dense`; контракт токена описан в `DESIGN.md:26-27,64`. |
| Opus M4: «Запустить в работу» не подтверждался | **ADDRESSED** — `web/src/orders/order-edit.tsx:19-81` ведёт и активацию, и закрытие через `ConfirmDialog`; `web/src/orders/order-form.test.tsx:251-266` доказывает, что POST до подтверждения не уходит. Необратимый переход защищён диалогом. |
| Opus M6: ошибка отрисовки снимала всё дерево | **ADDRESSED** — `web/src/components/block.tsx:32-68` изолирует тело каждого блока через `BodyBoundary`, а `web/src/components/block.test.tsx:39-69` проверяет ошибочное значение, соседний блок и повтор. Для составных чтений повтор выбирает failed/all в `web/src/api/use-api.ts:49-52`, с проверкой в `web/src/api/use-api.test.ts:9-22`; Гант строится внутри boundary в `web/src/orders/section-gantt.tsx:342-369`. |
| Opus M7: в очереди «Утра» не было «открыть» | **ADDRESSED** — `web/src/morning/morning-page.tsx:40-47` ведёт на `/decisions?id=...`, а `web/src/decisions/decisions-page.tsx:101-128` помечает и фокусирует решение; маршрут проверен в `web/src/decisions/decisions.test.tsx:134-141`. |
| Opus M9: в тексте оставались сырые коды акторов | **ADDRESSED** — `web/src/lib/actor.ts:6-14` переводит `agent:<role>` через i18n, `human:<login>` показывает логин; вызовы в `web/src/orders/feed-block.tsx:7,58` и `web/src/decisions/decisions-page.tsx:9,54,62`. |
| Opus M10: сверка фикстур проверяла только первый элемент | **ADDRESSED** — `tests/test_web_fixtures.py:422-446` рекурсивно сверяет каждый элемент, а `tests/test_web_fixtures.py:480-482` требует полного равенства JSON-файлов и маршрутов. |
| Opus M11: замена копии ui-kit не восстанавливалась после второго rename | **ADDRESSED** — `web/scripts/sync-desops-kit.mjs:32-36,57-68` возвращает `.old` на место при ошибке swap и удаляет временное; `web/scripts/sync-desops-kit.test.ts:86-105` проверяет восстановление. |
| Opus M12: общий текст 409 призывал обновить страницу | **ADDRESSED** — `web/src/i18n/ru.ts:718` говорит «Такое значение уже есть. Измените его и повторите.»; это соответствует фактическим конфликтам уникальности. |
| Opus M14: гейт не видел `method_not_allowed` | **ADDRESSED** — `web/src/test/gates/errors-gate.test.ts:12-18,40-46` добавляет образец словаря статусов, а `web/src/i18n/ru.ts:772` содержит ключ. |
| Opus M16: ничья по position не имела стабильного tie-breaker | **ADDRESSED** — `src/bulat/services/reports.py:58-59,175-176`, `src/bulat/api/routers/orders.py:67-70,102-105`, `src/bulat/api/routers/settings.py:87-89` и `src/bulat/demo/seed.py:154-156` сортируют по `position, id`; `tests/test_api_lists.py:123-164` проверяет ничьи. |
| Парковка :271: хрупкий таймаут теста sync | **ADDRESSED** — `web/scripts/sync-desops-kit.test.ts:8,55,83,105` задаёт единый явный `TIMEOUT_MS` для обоих тестов копирования. |
| Парковка :291: Select/FormField были слиты в field-error | **ADDRESSED** — отдельные файлы `web/src/components/select.tsx:1-15` и `web/src/components/form-field.tsx:1-34`; импорты потребителей проверены гейтом `web/src/test/gates/imports.test.ts:1-40`. |
| Парковка :294: `ConfirmDialog` требовал `money.sending` у всех вызовов | **ADDRESSED** — `web/src/components/confirm-dialog.tsx:12-18` использует `common.sending` по умолчанию, а вызовы больше не передают повторяющийся текст; ключ есть в `web/src/i18n/ru.ts:54`. |

## New Breakage in the Fix Diff

Новой Critical или Important поломки в просмотренном диффе не обнаружено.

Проверки целостности изменений:

- Серверная выборка ленты использует JSONB `@>` по строковым UUID, соответствующим `model_dump(mode="json")`; тест покрывает и order-, и invoice-вариант.
- `OrdersSlot` читает `/reports/orders` отдельно, поэтому его ошибка не скрывает соседние блоки; клиент не вычисляет процент маржи.
- `BodyBoundary` ограничивает исключение телом блока, а повтор для составных чтений не оставляет устаревший ответ после ошибки отрисовки.
- В рабочем дереве нет реальных данных: изменённые фикстуры и демо используют синтетические значения; новые файлы не расширяют правовую границу проекта.

## Out-of-Scope Observations

Следующие пункты явно оставлены контроллером в BACKLOG и поэтому не оцениваются как незакрытые находки этой волны: Opus M5 (часовой пояс для дня решения) вместе с M13 (обновление даты цеха), Opus M8 (две колонки карточки заказа), Opus M15 (radiogroup вместо Tabs), а также :165, :253, :280 (свой код), :281 и замечание о ничьей в `stage_amounts`. Ранее припаркованная заглушка `/counterparties` включена в волну; она не остаётся отложенной.

В брифе приведён отчёт контроллера о полном прогоне, typecheck/build, scope-check, lint и сверке копии ui-kit. Это данные контроллера, а не выполненный мной прогон; собственные результаты указаны в финальном ответе.

### Итог раунда

Починка сохраняет границы спеки, дифф не добавляет Critical/Important поломки, а включённые в эту волну находки закрыты с уликами file:line.

VERDICT KEEP | fixes ✅
