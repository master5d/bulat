# Повторное ревью задачи 6 плана 5 — раунд 1

## Finding Verdicts

1. **ADDRESSED — title вне i18n.** В `web/index.html:6` больше нет статической строки `<title>Булат</title>`; bootstrap теперь не содержит видимого текста вне согласованного i18n-механизма задачи 7. Повторно добавлять literal не нужно; при реализации задачи 7 заголовок следует устанавливать через её `t()`/bootstrap и покрыть заявленным тестом.

2. **ADDRESSED — запрещённое движение в ui-kit surface.** В `web/src/styles/motion.css:6-11` добавлен неслоёный motion-пол: `animation: none`, а `transition-property` ограничен семью цветовыми свойствами. Он подключён в `web/src/styles/tokens.css:1-5`, поэтому подавляет motion-классы вендорной копии без ручной правки `web/vendor/desops-ui-kit/**`. Гейт `web/src/test/gates/motion.test.ts:13-70` запрещает новые `animate-*`, движения и keyframes вне пола, а `web/scripts/check-dist.mjs:24-35,105-113` ловит keyframes и отсутствие пола в dist. Вендорная документация фиксирует это решение в `web/vendor/README.md:51-52`; кандидат в общий ui-kit записан в `logs/desops.log:5`.

3. **ADDRESSED — покрытие lint-design.** Это процессная находка r0, а не дефект продукта. В текущем раунде lint был вызван на `web/src` (см. проверки ниже); утверждение о полном покрытии всего дерева не принимаю как замер этого делегата, потому что переданный пакет не разрешает менять/stage-файлы и lint сообщил системную ошибку Semgrep до результата. Контроллеру следует повторить предусмотренный им прогон `--changed`/полный lint после staging.

## New Breakage in the Fix Diff

Новых Critical/Important поломок в diff не обнаружено. Исправление не меняет исходник вендорного ui-kit и не ослабляет существующие гейты. Проверка `check-dist` требует пол только в top-level universal rule, что соответствует размещению `motion.css` вне `@layer`; тесты покрывают отсутствие `animation: none`, лишние transition-свойства, слой и keyframes (`web/scripts/check-dist.test.ts:39-68`).

## Out-of-Scope Observations

- `npm --prefix web test` — `Tests 12 passed (12)`; typecheck — код 0; build — `check-dist: 2 files clean`, код 0.
- Проверка формы этого файла до его создания закономерно получила `FileNotFoundError`; после создания будет повторена.
- Точный pytest-эквивалент с уникальным `%TEMP%`-каталогом не стартовал: `uv` вернул `Failed to initialize cache ... Access is denied` (код 2). Это ограничение окружения, не результат тестов.
- `lint-design -Path web/src` не дал содержательного результата: Semgrep завершился ошибкой X509 `CertOpenSystemStore returned NULL`, после чего команда вышла с кодом 1. `lint-contract` вернул `ok`.

### Итог раунда

Все находки r0 адресованы; новая поломка уровня Critical/Important не найдена. Один acceptance lint и pytest требуют повторного запуска в среде с исправленным доступом к системному сертификатному хранилищу и uv-кэшу.

VERDICT KEEP | fixes ✅
