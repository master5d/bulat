<!-- reviewer: codex:gpt-6.2-sol -->
# Булат · план 16 · ревью задачи 3 «Версия на экране»

Проверен дифф `6945513..b1e590f` и связанный код. Ссылки на файлы без указания коммита относятся к `b1e590f`. Результаты запусков исполнителя приведены по его отчёту. Ревьюер тесты, сборку и дизайн-линтер не запускал.

## Spec compliance

| Требование брифа | Статус и улика |
| --- | --- |
| Прочитать `inquiry.revision` и распознать HTTP 409 `inquiry_stale` | ✅ Версия обязательна в `InquiryHeader`. Общий предикат проверяет статус и код. `web/src/inquiries/types.ts:21`, `web/src/inquiries/save.ts:36`. |
| `InquiryUpdateBody.revision: number` и `updateBody(card, change)` | ✅ Значение берётся из карточки после раскрытия полей правки. `web/src/inquiries/save.ts:19`, `web/src/inquiries/save.ts:22`. |
| `PUT …/metal` отправляет текущую версию | ✅ Тело использует `card.inquiry.revision`. `web/src/inquiries/metal-block.tsx:159`. |
| Точные `inquiry.stale.text` и `inquiry.stale.reload` | ✅ «Заявку изменили в другом окне. Правка не сохранена.» и «Обновить карточку» заданы в словаре и используются общим компонентом. `web/src/i18n/ru.ts:71`, `web/src/inquiries/save.ts:40`. |
| Шаг 1. `save.test.ts` проверяет перенос версии | ✅ Ожидаемое полное тело содержит `revision` из входной карточки. `web/src/inquiries/save.test.ts:10`. |
| Шаг 1. Диалог показывает 409, перечитывает карточку по кнопке и не отправляет правку снова | ✅ Тест проверяет текст, один GET до клика, новую позицию после клика, закрытие диалога, два GET и ровно один PUT с исходной версией. `web/src/inquiries/inquiry-card.test.tsx:300`. |
| Шаг 1. Тест металла проверяет `revision` и тот же текст при 409 | ✅ Тесты проверяют JSON тела, текст в `alert`, вызов обновления по кнопке и отсутствие второго PUT. `web/src/inquiries/metal-block.test.tsx:132`, `web/src/inquiries/metal-block.test.tsx:141`. |
| Шаг 2. Красный прогон `npm --prefix web test -- --maxWorkers=2 src/inquiries` | ⚠️ Cannot verify from diff. Исполнитель привёл `3 failed \| 9 passed` для файлов, `8 failed \| 133 passed` для тестов и код 1. Диагностика отдельных падений в отчёте отсутствует. `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-report.md:13`. |
| Шаг 3. Общее распознавание и отображение `inquiry_stale` в `save.ts` | ✅ Карточка и металл вызывают один предикат и рендерят один компонент. Карточка закрывает диалог и ждёт клика для GET. `web/src/inquiries/save.ts:36`, `web/src/inquiries/inquiry-card.tsx:279`, `web/src/inquiries/inquiry-card.tsx:312`, `web/src/inquiries/metal-block.tsx:110`, `web/src/inquiries/metal-block.tsx:222`. |
| Шаг 3. `revision` в трёх JSON-фикстурах, проверка формы | ✅ Поля уже присутствуют в базе диффа. Новый тест сверяет версии списка по номерам заявок, сверки карточек и формы ответа сохранены. `web/src/test/fixtures/inquiries.json:18`, `web/src/test/fixtures/inquiry-operations.json:18`, `web/src/test/fixtures/inquiry-tonnage.json:18`, `tests/test_web_fixtures.py:893`. |
| Перечень файлов | ✅ Изменения внутри заявленного перечня. Три JSON-фикстуры уже содержат версии. `positions-block.test.tsx`, `tonnage-form.test.tsx` и `operations-form.test.tsx` остались без правок, исполнитель указал отдельные запуски этих файлов. `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/review-3.diff:3`, `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-report.md:64`. |
| Шаг 4. Зелёный `npm --prefix web test -- --maxWorkers=2` | ⚠️ Cannot verify from diff. Отчёт приводит `python .superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/vt.py web/src/inquiries web/src/test` → `18 passed` файлов, `153 passed` тестов, код 0. Обёртка передаёт пути как фильтры. Свидетельства полного зелёного прогона нет. `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-report.md:123`, `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/vt.py:5`. |
| Шаг 4. Зелёный `npm --prefix web run typecheck` | ⚠️ Cannot verify from diff. В отчёте точная команда, `tsc --noEmit`, код 0. `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-report.md:115`. |
| Шаг 4. Зелёный `uv run --offline pytest -q tests/test_web_fixtures.py tests/test_web_quote_keys.py` | ⚠️ Cannot verify from diff. В отчёте отдельный `uv run --offline pytest -q tests/test_web_fixtures.py` → `50 passed`, код 0. Более широкий вызов `uv run --offline pytest -q` с явным списком файлов включает оба требуемых файла → `773 passed`, код 0. Команда ровно с двумя файлами в отчёте отсутствует. `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-report.md:91`, `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-report.md:98`. |
| Шаг 5. Коммит с указанным заголовком | ❌ Бриф задаёт `feat(web): версия заявки в правке и сообщение об устаревшей карточке (план 16, задача 3)`. У `b1e590f` заголовок `feat(plan16): задача 3 — Версия на экране`. По Global Constraints коммит делает контроллер. `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-brief.md:27`, `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/review-3.diff:1`, `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/global-constraints.md:14`. |

Предоставленный бриф заканчивается шагом Commit. Отдельного блока «Решение контроллера» в нём нет. Проверены решения из предоставленного `global-constraints.md`. `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/task-3-brief.md:23`, `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/global-constraints.md:16`.

### Сквозные требования и фокус плана

- ✅ Оба PUT сверяют версию под блокировкой до разбора денег и до изменения заявки. Серверные тесты покрывают устаревшую правку человека, отказ агентскому предложению после чужой записи и повтор с актуальной версией без изменений. `src/bulat/services/inquiries.py:79`, `src/bulat/services/inquiry_metal.py:283`, `tests/test_inquiries.py:88`, `tests/test_inquiries.py:110`, `tests/test_inquiry_agent.py:87`, `tests/test_inquiry_agent.py:278`, `tests/test_inquiry_metal.py:78`. Проверка допустимости статуса выполняется раньше сверки и допускает `draft` и `review`, как при правке технологом по §5.6. `src/bulat/services/inquiry_metal.py:36`, `docs/superpowers/specs/2026-11-23-bulat-estimate-design.md:210`.
- ✅ Без ручной суммы прежний отпечаток сохраняется. Есть проверка против зафиксированного хеша, а признак изменения справочников сравнивает отпечатки. Версия в отпечаток не добавлена. `src/bulat/quoting/fingerprint.py:45`, `src/bulat/services/inquiries.py:137`, `tests/test_quoting_fingerprint.py:49`.
- ✅ При ведомости и в режиме заказчика ручная сумма заявки исключена из расчёта. Замена ведомости очищает поле и поднимает версию при изменении. Клиент явно посылает `null` при выборе металла заказчика и сохраняет прочитанное `"0.00"` при смене раскроя в режиме цеха. `src/bulat/quoting/calc.py:194`, `src/bulat/services/inquiry_metal.py:243`, `tests/test_inquiry_metal.py:130`, `web/src/inquiries/metal-block.tsx:162`, `web/src/inquiries/metal-block.test.tsx:158`.
- ✅ В расчёте ноль остаётся суммой, а `null` даёт `no_manual_metal`. Код задачи 3 передаёт сумму без денежной арифметики. Текущий рендер строки показывает причину пробела, а при неполном расчёте карточка скрывает итог. Поле ручного ввода и удаление старых подписей вынесены в задачу 4. `tests/test_quoting_calc.py:324`, `web/src/inquiries/metal-block.tsx:121`, `web/src/inquiries/positions-block.tsx:16`, `web/src/inquiries/price-panel.tsx:92`, `docs/superpowers/plans/2026-11-24-bulat-inquiry-manual-metal-revision.md:193`.
- ✅ Новые экранные строки берутся из `ru.ts`. В диффе нет новых зависимостей и изменений демо-данных. ❌ При буквальной проверке кириллицы вне `ru.ts` новые литералы есть в двух тестах. `web/src/inquiries/save.ts:40`, `.superpowers/sdd/2026-11-24-bulat-inquiry-manual-metal-revision/review-3.diff:3`, `web/src/inquiries/inquiry-card.test.tsx:305`, `web/src/inquiries/metal-block.test.tsx:150`.

## Issues

- **Important** · `web/src/inquiries/inquiry-card.tsx:79`, `web/src/inquiries/inquiry-card.tsx:256`, `web/src/inquiries/metal-block.tsx:110`, `web/src/inquiries/review-actions.tsx:109`, `web/src/inquiries/review-actions.tsx:155`, `src/bulat/services/inquiry_review.py:46`. После 409 карточка продолжает показывать действия проверки на заведомо устаревших данных. Например, у открытого полного черновика другая вкладка меняет цену. Сервер отклоняет PUT из первой вкладки. Кнопка отправки на проверку остаётся активной по прежнему `quote.complete`. Сервер проверяет полноту текущего черновика и переводит его на проверку. Пользователь может отправить версию с ценой, которую ещё не видел. Правило о действиях проверки без `revision` можно сохранить, блокируя на экране эти действия до успешного перечитывания после известного конфликта.
- **Minor** · `web/src/inquiries/inquiry-card.test.tsx:305`, `web/src/inquiries/inquiry-card.test.tsx:315`, `web/src/inquiries/metal-block.test.tsx:150`. Новые кириллические тестовые данные и текстовые ожидания выходят за буквальную границу «кириллицы вне `ru.ts` нет». Для соблюдения этой границы нужны нейтральные тестовые данные и ожидания через ключи переводов.

## Strengths

- Конфликт определяется по паре HTTP-статуса и кода. Ошибки полей и прочие ошибки продолжают идти по своим веткам. `web/src/inquiries/save.ts:36`, `web/src/inquiries/inquiry-card.tsx:291`, `web/src/inquiries/inquiry-card.test.tsx:331`.
- Проверка диалога наблюдает фактические запросы и новый ответ GET. Проверка металла отдельно ловит потерю нулевой суммы и неверное тело при переходе на металл заказчика. `web/src/inquiries/inquiry-card.test.tsx:300`, `web/src/inquiries/metal-block.test.tsx:141`, `web/src/inquiries/metal-block.test.tsx:158`.

Проверка файла ревью дала `missing: []`, код 0.

```powershell
python -c "import pathlib,sys; t=pathlib.Path('docs/superpowers/reviews/plan16/bulat-task-3.review.md').read_text(encoding='utf-8'); m=[h for h in ('Spec compliance', 'Issues', 'Strengths', 'Вердикт') if h not in t]; print('missing:', m); sys.exit(1 if m else 0)"
```

## Вердикт

`spec ❌` · `quality changes requested`

Интерфейсы обоих PUT и основной сценарий 409 выполнены. Заголовок коммита и кириллические литералы в тестах расходятся с буквальными условиями. Полный зелёный запуск web-тестов не подтверждён отчётом. До одобрения качества нужно закрыть действие на заведомо устаревшей карточке после 409.
