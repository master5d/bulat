# Ревью задачи 3 плана 1 — раунд починки 1 (повторное ревью)

### Finding Verdicts

1. **`validate_tax_id` / `complete_inn` падают `ValueError` на цифре-надстрочнике** — ADDRESSED.
   `src/bulat/country/ru.py:29` — `not value.isascii() or not value.isdigit()` отсекает `"00123456²3"` до `int()`, возвращается `False`.
   `ru.py:15` и `ru.py:17` — `head.isascii() and head.isdigit()`: `"00123456²"` доходит до `raise ValueError("head must contain 9 or 10 digits")` (`ru.py:21`) с брифовым текстом.
   Тесты: `tests/test_country_ru.py` параметр `("00123456²3", False)` в `test_inn`; `test_complete_inn_rejects_non_ascii_digits` с `match="^head must contain 9 or 10 digits$"`.
2. **Юникодные десятичные цифры проходят в ИНН и КПП** — ADDRESSED.
   ИНН: тот же `isascii()` (`ru.py:29`, `ru.py:15`, `ru.py:17`) закрывает полноширинные и арабские цифры.
   КПП: `ru.py:4` — `\d` заменено на `[0-9]` (`^[0-9]{4}[0-9A-Z]{2}[0-9]{3}$`), `fullmatch` на `ru.py:39` оставлен.
   Тесты: `("００１２３４５６７3", False)` в `test_inn`, `("٠٠١٦01001", False)` в `test_kpp`, полноширинная голова `"００１２３４５６７"` в тесте `complete_inn`.
3. **Комментарии брифа убраны из тестов** — ADDRESSED.
   `tests/test_workcal.py` (`test_capacity`): `# праздник` у 2026-11-04 и `# суббота` у 2026-11-07.
   `tests/test_country_ru.py`: два комментарных строки над `test_inn` («Синтетические ИНН и КПП с «00»…» и «0010000000 — случай, когда сумма mod 11 = 10…»).
   Сверено с брифом `task-3-brief.md:53-54` и `:67-68` — слово в слово.
4. **`workdays_to_mask` молча принимает числа вне 0…6** — ADDRESSED.
   `src/bulat/workcal.py:20-21` — `if day not in range(7): raise ValueError("weekday must be in 0..6")` до сдвига; круг `mask_to_workdays` теперь замкнут.
   Тест: `tests/test_workcal.py` `test_workdays_to_mask_rejects_invalid_weekday` с `{7}` и `{-1}`, проверка текста сообщения.
5. **Нет тестов на `BulatError` и на `month_norm_hours` в декабре** — ADDRESSED.
   `tests/test_errors.py:4-16` — `code` по умолчанию `"bulat_error"`, `http_status == 422`, `detail is None`; перекрытие `code=` экземпляром не меняет `BulatError.code`; `detail` передаётся по ссылке.
   `tests/test_workcal.py` `test_december_2026` — ветка `month == 12` (`workcal.py:43-44`) исполняется; ожидание `D("184")` верно (декабрь 2026 начинается со вторника, 23 будних дня × 8).

Проверка заявлений отчёта исполнителя: отчёт (`task-3-report.md`, раздел «Раунд починки 1») показывает красный прогон новых тестов (7 failed) до починки и зелёный после (28 passed), затем 44 passed + 1 error PostgreSQL в песочнице; контроллерский перезапуск вне песочницы — 45 passed. Согласуется с диффом (+9 тестов). Тесты мной не перезапускались, кроме команды приёмки пакета.

### New Breakage in the Fix Diff

None.

Заметка (Minor, не блокирует, правки не требует): `workcal.py:20` — `day not in range(7)` пропустит `True`/`False` как 1/0 (`bool` — подкласс `int`) и `1.0` (`1.0 in range(7)` истинно, затем `1 << 1.0` даст `TypeError`). Вне контракта `Iterable[int]`; если API задачи 8 будет передавать сюда JSON-значения, привести к `int` до вызова или проверять `isinstance(day, int)`.

### Out-of-Scope Observations

None.

### Итог раунда

**Fix round:** все находки ADDRESSED, новой поломки Critical/Important нет. Открытых нет.

VERDICT KEEP | fixes ✅
