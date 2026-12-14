# Ревью задачи 11, план 6 — раунд исправлений 1

## Находки

1. **Important №1 — ADDRESSED.** Секрет бейджа проверяется не только в `location.state`, но и в маршруте: проба выводит pathname, search и hash, а тест требует ровно `/w/master/badge` и отсутствие секрета также в `window.location.href` — `web/src/worker/master/master.test.tsx:31-36`, `web/src/worker/master/master.test.tsx:437-440`. Реализация очистки состояния истории сохраняется из BASE, а добавленные проверки закрывают оставшийся пробел.

2. **Important №2 — ADDRESSED.** Форма отклоняет одновременно заполненные и одновременно пустые часы/количество, показывает требуемую ошибку, валидирует количество регулярным выражением и ненулевым значением, а в тело кладёт только один ключ — `web/src/worker/master/brigade-entry.tsx:85-125`, `web/src/worker/master/brigade-entry.tsx:225-273`. Тест подтверждает отсутствие очереди для обоих ошибочных случаев и отсутствие `quantity` при записи часов — `web/src/worker/master/master.test.tsx:208-245`.

3. **Minor №1 и №2 — ADDRESSED.** Известные источники переводятся через `t()`, а ошибка ПИН отображается через `errorText`, а не внутренний код — `web/src/worker/master/day-approval.tsx:73-78`, `web/src/worker/master/day-approval.tsx:193-198`, `web/src/credentials/pin-dialog.tsx:80-84`. Тест проверяет видимое «Мастер» без сырого `master` и перевод `section_forbidden` — `web/src/worker/master/master.test.tsx:318-320`, `web/src/worker/master/master.test.tsx:483-488`.

4. **Находка контроллера — ADDRESSED.** Таблица формирует часы через строковый `formatHours`, не преобразует часы в число, не теряет количество и объединяет обе части через ` · `; нулевые часы скрываются по строковому шаблону — `web/src/worker/master/day-approval.tsx:51-70`, `web/src/worker/master/day-approval.tsx:193-198`. Тест проверяет `8 ч`, `1,5` и отсутствие `0 ч` — `web/src/worker/master/master.test.tsx:322-325`.

## Новая поломка

Не обнаружена в diff `4862d3c..ff4083d`. Проверены только изменения раунда исправлений; тесты не запускались по условию пакета.

## Вердикт

all addressed
