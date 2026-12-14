# Ревью задачи 6, раунд исправлений 1

## Находки

1. **ADDRESSED — точный разбор precache (Important №1).** `web/scripts/check-dist.mjs:123-159` извлекает ровно одну строку `const PRECACHE = ...`, разбирает её как JSON-массив строк, выдаёт `precache_unreadable:sw.js` при невозможности разбора и сравнивает записи множествами с точными путями, включая `precache_missing` и `precache_extra`. Защита от комментария и похожего имени файла покрыта `web/scripts/check-dist.test.ts:83-116`.

2. **ADDRESSED — цвета иконок и манифеста только из токенов (Minor №2 и решение контроллера).** `web/scripts/pwa-plugin.mjs:269-282` принимает CSS-текст, требует `--color-primary`, `--color-on-primary` и `--color-background` до первого `emitFile`, а резервные цветовые литералы удалены. `web/vite.config.ts:1,12-16` читает `tokens.css` и передаёт текст. Проверки отсутствующих токенов и декодирования PNG из реально выпущенных плагином файлов находятся в `web/scripts/pwa-plugin.test.ts:36-77,117-186`.

3. **ADDRESSED — имя кэша, один `addAll` и порядок активации (Minor №3).** Вызовы `installVersion` и их проверки находятся в `web/scripts/pwa-plugin.test.ts:203-239`: проверяются `bulat-w-v1`, ровно один `addAll`, отсутствие `put`, включая отказ `addAll`. Порядок `claim` после последнего `delete` проверен через `mock.invocationCallOrder` в `web/scripts/pwa-plugin.test.ts:240-253`.

## Новая поломка

Critical/Important-находок, внесённых именно диффом `2ceb808..bd733e1`, не обнаружено. Дифф ограничен пятью файлами; проверка выполнена чтением полного `review-6-r1.diff` и сопоставлением изменённых участков с брифом и Global Constraints. Тесты не запускались по условиям пакета.

## Вердикт

all addressed
