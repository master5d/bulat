# Приёмка плана 24: КП — сущность, выпуск, документы

Дата каркаса: 2026-11-28. Ветка `bulat/offer-24`, база `84dec58`. Спека —
`docs/superpowers/specs/2026-11-28-bulat-quote-design.md` (§ 5.1–5.4, § 6 «План 24»).

## Что сделано

1. **Задача 1 (схема и реквизиты):** миграция `0015` (таблица `offers`, реквизиты `legal_entities` и `counterparties`),
   модель `Offer`, проверка и очистка реквизитов (`src/bulat/offers/requisites.py`), маршруты
   `PUT /api/v1/legal-entities/{id}/requisites` и `PUT /api/v1/counterparties/{id}/requisites`.
2. **Задача 2 (сервис КП):** расчёт НДС, проверка этапов оплаты (`check_terms`, 100 %), разбивка клиентских строк
   (`split_client_lines` с остатком округления в последней строке работы), `create_offer`, `update_offer`, `issue_offer`
   (проверка цены в вилке снимка, полноты реквизитов и полей, актуальности отпечатка, замена прежней выпущенной версии
   в той же транзакции), действия реестра `offer.create`, `offer.update`, `offer.issue` (`never=3`, `risk="high"`).
3. **Задача 3 (генерация документов):** клиентский PDF (`client_pdf` — без ставок, тарифов, диапазона и происхождения) и
   внутренние формы (`internal_pdf`, `internal_xlsx` с листами «КП» и «Расшифровка», источниками строк и сводкой
   происхождения); проверка кириллического шрифта (`OfferDocumentFontMissing`).
4. **Задача 4 (API, реестр, демо, приёмка):**
   - ошибки `OfferDocumentUnsupported` (422 `offer_document_unsupported`) и `OfferNotIssued` (409 `offer_not_issued`)
     в `src/bulat/errors.py`;
   - `document_data(s, offer_id)` в `src/bulat/services/offers.py`;
   - схемы `OfferCreateInput`, `OfferUpdateInput` в `src/bulat/api/schemas.py`, `offer_payload` (без `snapshot`,
     с `vat_amount`, `price_gross`, `missing`, `expired`) в `src/bulat/api/serialize.py`;
   - исполнители `offer.create`, `offer.update` в `src/bulat/autonomy/executors.py`;
   - роутер `src/bulat/api/routers/offers.py` (подключён в `src/bulat/api/app.py`):
     `POST /api/v1/inquiries/{inquiry_id}/offers`, `GET /api/v1/inquiries/{inquiry_id}/offers`,
     `GET /api/v1/offers/{offer_id}`, `PUT /api/v1/offers/{offer_id}`,
     `POST /api/v1/offers/{offer_id}/issue`, `GET /api/v1/offers/{offer_id}/document`;
   - демо `bulat demo inquiries` (`src/bulat/demo/inquiries.py`): подтверждает `ДЕМО-ЗАЯВКА-КМД`, задаёт вымышленные
     реквизиты юрлица и контрагента (ИНН и счета с `00`) и создаёт один черновик КП без выпуска;
   - тесты `tests/test_offers_api.py`, обновление `tests/test_registry.py`, `tests/test_journal_completeness.py`,
     `tests/test_mcp.py`, `tests/test_never.py`, `tests/test_demo_inquiries.py`;
   - `README.md` (раздел «КП (предложение клиенту)»), `BACKLOG.md` (строка плана 24 и «Долг плана 24»), этот файл.

## Снимки страниц PDF

Рендер из `client_pdf` и `internal_pdf` через `pypdfium2` (150 dpi, контейнер Linux `bulat-check:py312`):

- Клиентский PDF (1 стр.): [client-page-1.png](client-page-1.png) — 1241×1754 px; кириллица, таблица спецификации, итоги,
  условия оплаты и подпись отрисованы без «пустых квадратов», внутренних ставок и происхождения нет.
- Внутренний PDF (2 стр.): [internal-page-1.png](internal-page-1.png), [internal-page-2.png](internal-page-2.png) —
  1241×1754 px; диапазон предрасчёта, расшифровка с колонкой «Источник», перенос шапки таблицы на 2-ю страницу и
  сводка происхождения до копейки.

## Проверки

Все прогоны выполнены 2026-11-28 на эталонном Linux-узле в контейнере `bulat-check:py312` через `remote.sh`
(на локальном Windows ARM64 Python-тесты не запускаются из-за отсутствия колеса `pgserver`).

- `bash .superpowers/sdd/2026-11-28-bulat-offer-entity-and-documents/remote.sh pytest -q tests/test_offers_api.py tests/test_registry.py tests/test_journal_completeness.py tests/test_mcp.py tests/test_never.py tests/test_demo_inquiries.py`
  → `207 passed, 1 warning in 136.43s (0:02:16)`, `REMOTE_RC=0`.
- `bash .superpowers/sdd/2026-11-28-bulat-offer-entity-and-documents/remote.sh pytest -q tests/test_inquiry_review.py`
  → `31 passed, 1 warning in 25.70s`, `REMOTE_RC=0`.
- `bash .superpowers/sdd/2026-11-28-bulat-offer-entity-and-documents/remote.sh pytest -q`
  → `15 failed, 2319 passed, 8 skipped` (до правок контролёра), `REMOTE_RC=1`. Разбор:
  - 11 известных падений среды: `tests/test_backup.py` × 10 (`BackupError: pg_dump_failed`),
    `tests/test_delivery.py::test_install_unsupported_os_rc2`; плюс `test_every_fixture_has_route` (есть и на чистом main);
  - 3 своих падения исправлены контролёром: две веб-фикстуры (`requisites: {}`) и
    `test_demo_kmd_inquiry_from_review_to_order` (демо-КМД теперь подтверждена). После правок остаются 12 красных,
    те же 12 красных — на чистом main.

## Стенд

Прогон 2026-11-28 на эталонном Linux-узле, контейнер `bulat-check:py312`, дерево `main` после слияния (`0869307`). Одноразовый
сценарий (удалён): `bulat demo inquiries` на демо-базе → по HTTP-API диспетчера `GET /inquiries/{id}/offers` →
`PUT /offers/{id}` (цена — середина вилки снимка, срок «6 недель», оплата 50 % в день принятия + 50 % через 14 дней) →
`missing == []` → `POST /offers/{id}/issue` → `GET /offers/{id}/document` (клиентский PDF, внутренний PDF, внутренний
xlsx), все три ответа 200.

- Клиентский PDF с реального API-пути: [client-page-1.png](client-page-1.png) (снимки внутреннего — те же файлы
  `internal-page-*.png`, заменены снимками стенда). Текст извлечён `pdfplumber`: слова `other` нет; строки «прочего» —
  «Покупные изделия 4 186,50» и «Логистика 6 925,00» (названия из `snapshot["other_lines"]`).
- Сумма строк спецификации 418 908,83 + 221 781,45 + 46 350,00 + 4 186,50 + 6 925,00 = 698 151,78 = `price_net`.
- Находка стенда: при пустом примечании клиентский PDF печатает «Примечание: нет значения» — строку надо опускать
  (в BACKLOG, «Долг плана 24»).
- Ставка НДС демо-юрлица (УСН) — 0 %; ставка 22 % отвергнута пакетом страны (`invalid_vat_rate`), что подтверждает
  замечание ревью про устаревшую ставку в пакете.

## Не проверено

Не проверено: открытие PDF в чужих просмотрщиках, отправка клиенту.
