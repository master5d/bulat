# Ревью задачи 6, план 6

## Spec compliance

- ✅ PWA-плагин экспортирует требуемые функции, читает `--color-*`, строит манифест с `start_url`, `scope`, `display`, `lang` и цветами из токенов: `web/scripts/pwa-plugin.mjs:12-56`.
- ✅ Precache отбирает и сортирует все пути `assets/`, а версия — первые 12 hex-знаков SHA-256 JSON-списка: `web/scripts/pwa-plugin.mjs:62-75`, `web/scripts/pwa-plugin.mjs:285-296`.
- ✅ PNG/SVG-иконки используют цвета токенов и требуемую геометрию двутавра; PNG кодируется локально через `node:zlib` и собственный CRC32: `web/scripts/pwa-plugin.mjs:131-165`, `web/scripts/pwa-plugin.mjs:172-180`, `web/scripts/pwa-plugin.mjs:183-257`.
- ✅ Service worker вставляет ядро, кэширует `/w/` и precache одним `addAll`, удаляет только старые `bulat-w-*`, обрабатывает `skip-waiting`, маршрутизирует оболочку/ассеты/API по требованиям: `web/pwa/sw-core.js:13-62`, `web/pwa/sw-template.js:6-59`.
- ✅ Оболочка имеет сетевой тайм-аут 4 секунды и fallback на кэш; fetch не вызывает `.put`: `web/pwa/sw-template.js:29-56`.
- ✅ `check-dist` проверяет наличие `sw.js`, манифеста и наличие precache-записей для assets: `web/scripts/check-dist.mjs:95-167`.
- ✅ Ядро раздаёт пять корневых PWA-файлов с `no-cache`, неизвестные пути fallback-ятся в `index.html`, добавлен точный `Permissions-Policy`: `src/bulat/api/web.py:19-34`, `src/bulat/api/web.py:101-120`.
- ✅ Добавлены ссылки в HTML, подключение плагина последним и ключи локализации из решения контроллера: `web/index.html:5-8`, `web/vite.config.ts:8-16`, `web/src/i18n/ru.ts:5-6`.
- ⚠️ Cannot verify from diff — команды из отчёта исполнителя не запускались в этом ревью; заявленные результаты находятся в `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-6-report.md:74-135`.
- ✅ В проверенном diff нет адресов узлов, ключей, имён пулов шлюза или локальных путей машины; пример `127.0.0.1` в существующей конфигурации/тестах допустим по Global Constraints: `web/vite.config.ts:22`, `tests/test_web_serving.py:129-145`.

## Issues

1. **Important** — `web/scripts/check-dist.mjs:123-127`: полнота precache проверяется через `sw.includes(needle)`, а не через разбор точного массива precache. Строка ассета в комментарии, другом литерале или имени другого ресурса может дать ложное прохождение build-гейта; тест `web/scripts/check-dist.test.ts:71-78` проверяет только отрицательный случай и не ловит такой false positive.

2. **Minor** — `web/scripts/pwa-plugin.test.ts:52-100`: тест PNG захардкоживает `#2a78d6` и `#ffffff`, вместо чтения `--color-primary` и `--color-on-primary` из реального `tokens.css`. Поэтому при рассинхронизации генератора и токенов тест всё ещё будет зелёным, хотя требование цветов иконки нарушено.

3. **Minor** — `web/scripts/pwa-plugin.test.ts:116-129`: тест install проверяет отклонение `addAll` и отсутствие `.put`, но не проверяет имя открытого кэша и что `addAll` вызван ровно один раз с полным списком URL. Несколько существенных частей контракта `installVersion` остаются непроверенными.

4. **Minor** — `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-6-report.md:78`: в хвосте отчёта исполнителя оставлен абсолютный локальный путь `<repo>/web`, хотя Global Constraints требуют заменять такие пути на `<repo>` в отчётах.

## Strengths

- Service worker разделён на чистое ядро и шаблон событий; API, чужой источник, POST и навигация вне `/w/` явно проходят мимо: `web/pwa/sw-core.js:13-23`.
- Кэширование установки действительно атомарное на уровне `addAll`, а activation не затрагивает чужие префиксы: `web/pwa/sw-core.js:31-50`.
- Серверная раздача PWA-файлов и заголовок безопасности покрыты интеграционными тестами для обычных, API и 500-ответов: `tests/test_web_serving.py:81-110`, `tests/test_web_serving.py:155-197`.
- Изменения ограничены файлами задачи 6; `docs/superpowers/specs/` в diff не затронут.

## Вердикт

spec ✅
quality changes requested
