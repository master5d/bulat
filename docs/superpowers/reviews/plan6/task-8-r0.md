# Ревью задачи 8, план 6 (codex)

## Spec compliance

- ✅ Все заявленные файлы из `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-8-brief.md:3-5` присутствуют в диффе: зависимости и SBOM — `web/package.json:169-176`, `web/package-lock.json:84-94,113-145`, `docs/sbom.md:33-46`; код, тесты, локализация и журнал — в изменениях диффа `review-8.diff:57-73,184-246,246-752`.
- ✅ `qrMatrix(text)` использует `qrcode-generator`, тип `0`, уровень `M` и возвращает булеву матрицу (`web/src/qr/qr-matrix.ts:1-17`).
- ✅ `QrCode({text, label, className?})` формирует SVG с `role="img"`, `aria-label`, `data-qr-text`, тихой зоной 4 модуля, `fill="currentColor"` и `shape-rendering="crispEdges"` (`web/src/qr/qr-code.tsx:438-477`).
- ✅ `decodeQr(image)` использует `jsqr` с `inversionAttempts: "dontInvert"` и возвращает текст либо `null` (`web/src/qr/qr-decode.ts:485-492`).
- ✅ `QrScanner` запрашивает заднюю камеру, опрашивает кадры каждые 250 мс, вызывает `onResult` один раз, различает отказ доступа и недоступную камеру, а при успехе/размонтировании останавливает дорожки (`web/src/qr/qr-scanner.tsx:539-635`). Отсутствие защищённого контекста, дающее отказ `getUserMedia`, попадает в ветку `camera_unavailable` (`web/src/qr/qr-scanner.tsx:622-629`).
- ✅ `badgeLink`, `orderLink` и `parseWorkerLink` реализуют требуемые формы, проверку собственного `origin`, UUID и 43-символьного base64url-секрета во фрагменте (`web/src/qr/links.ts:363-428`). Тесты покрывают оба вида ссылок, битый UUID, длины секрета 42/44, чужой origin, `javascript:` и `?b=` вместо фрагмента (`web/src/qr/links.test.ts:272-331`).
- ✅ `badgeHash` вычисляет hex SHA-256 и выбрасывает `Error("insecure_context")` без `crypto.subtle` (`web/src/qr/badge-hash.ts:252-260`); эталонная проверка для `"abc"` и проверка ошибки есть в `web/src/qr/links.test.ts:333-350`.
- ✅ Строка о кандидате `QrCode` в ui-kit добавлена в журнал (`logs/desops.log:72-73`), локализация новых сообщений добавлена (`web/src/i18n/ru.ts:196-196,219-235`).
- ✅ Требуемые функциональные тесты из брифа присутствуют: QR round trip, SVG-атрибуты и недоступная камера (`web/src/qr/qr.test.tsx:663-751`), парсер ссылок и хэш (`web/src/qr/links.test.ts:272-351`).
- ⚠️ Cannot verify from diff — промежуточный прогон падающих тестов из шага 2 (`task-8-brief.md:29`) не зафиксирован отдельной командой/выводом ни в диффе, ни в отчёте; итоговый тестовый прогон заявлен в отчёте (`task-8-report.md:61-124`).
- ✅ По предоставленному отчёту исполнителя итоговые команды завершились успешно: `npm --prefix web test` — 155 тестов, typecheck, build и `uv run --offline pytest -q` — 792 теста (`task-8-report.md:63-124`). Этот ревьюер команды не запускал согласно условиям пакета.

## Issues

### Critical

None.

### Important

- `web/src/qr/links.ts:415-424`: `parseWorkerLink` проверяет только наличие требуемого фрагмента, но не отклоняет query-параметры у badge-ссылки. Например, URL вида `/w/enter?b=<secret>&x=1#b=<other-secret>` будет принят по фрагменту, хотя секрет присутствует в query, тогда как контракт W9 требует, чтобы секрет бейджа находился только во фрагменте (`global-constraints.md:54-58,295-303`). Тест проверяет лишь query без фрагмента (`web/src/qr/links.test.ts:325-326`), поэтому этот случай не зафиксирован.

### Minor

None.

## Strengths

- Реализация QR-матрицы и обратного декодирования проверяется настоящим round trip через `jsqr`, включая модульный масштаб и тихую зону (`web/src/qr/qr.test.tsx:664-704`).
- Жизненный цикл камеры аккуратно завершает и polling, и все media tracks при успехе и размонтировании (`web/src/qr/qr-scanner.tsx:545-559,632-635`).
- Парсер ссылок использует allowlist протоколов и сравнение нормализованных origin, а секрет ограничен base64url-алфавитом и точной длиной (`web/src/qr/links.ts:366-374,397-424`).
- Новые зависимости точно зафиксированы и отражены в SBOM с разрешёнными лицензиями (`web/package-lock.json:113-145`, `docs/sbom.md:33-46`).

## Вердикт

spec ✅ | quality changes requested
