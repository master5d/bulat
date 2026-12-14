# План 44. Вложения к отзыву: снимок экрана и файлы — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** в окне «Сообщить» человек прикладывает снимок экрана одной кнопкой и файлы (PNG, JPEG, WebP, PDF); вложения
хранятся в базе цеха, владелец видит миниатюры, лаборатория забирает их вместе с отзывом.

**Architecture:** таблица `feedback_files` (миграция 0021) и маршруты `POST …/feedback/{id}/files` с клиентским `id`
файла поверх отзывов плана 42; элемент `GET /lab/feedback` несёт `files`, содержимое — отдельным GET тем же токеном
`lab`, вложение, пришедшее после забора, возвращает отзыв в выдачу; в вебе снимок `#root` библиотекой
`modern-screenshot`, кабина шлёт сразу, планшет и мастер — через очередь IndexedDB вслед за отзывом.

**Tech Stack:** FastAPI (multipart `UploadFile`), SQLAlchemy 2, Alembic, PostgreSQL; React 19, `@desops/ui-kit`,
`modern-screenshot` 4.7.0, IndexedDB-очередь `web/src/worker/queue.ts`; Python 3 stdlib (сборщик репо лаборатории).

**Spec:** `docs/superpowers/specs/2026-12-07-bulat-feedback-attachments-design.md` (основа — план 42:
`docs/superpowers/plans/2026-12-06-bulat-feedback-widget.md` с разделом «Итог исполнения»).

## Global Constraints

- Миграция — следующая за головой `main` на момент нарезки ветки: если в `main` последняя 0019 (план 43 ещё не слит),
  это `0020_feedback_files.py`, `revision = "0020"`, `down_revision = "0019"`; если план 43 уже слит —
  `0021_feedback_files.py` поверх 0020. Ветку плана 44 режут от `main`, не от ветки плана 43. Кто сливается в `main`
  вторым — перенумеровывает свою миграцию и её `down_revision` (ниже по тексту «0021» читать как «номер по этому правилу»).
- Лимиты на отзыв: не больше 3 вложений (`MAX_FEEDBACK_FILES = 3`) и не больше 10 МиБ в сумме
  (`MAX_FEEDBACK_BYTES = 10 * 1024 * 1024`). Типы определяются по сигнатуре содержимого, а не по имени:
  PNG `89 50 4E 47 0D 0A 1A 0A`, JPEG `FF D8 FF`, WebP `RIFF????WEBP`, PDF `%PDF-`. Остальное — отказ.
- Сверх лимита — отказ с кодом: `413 file_too_large` (сумма или тело запроса, `detail.max_bytes`),
  `422 feedback_files_limit` (`detail.max_files`), `422 feedback_file_type`. Чужой или несуществующий отзыв —
  `404 not_found`. Отзыв не в статусе `new` — `409 feedback_not_new`. Повтор того же `id` файла к тому же отзыву от
  того же автора — `200` и прежняя запись, без дубля и без проверки статуса. Тот же `id` у другого отзыва —
  `409 feedback_conflict`.
- Прикрепить может только автор отзыва: `(author_kind, author)` отзыва равны актору запроса.
- Каждая запись идёт через `with acting(...)`. Новые действия заносятся в `src/bulat/autonomy/registry.py`:
  `feedback.file_add` (люди, `ANY_HUMAN`) и `feedback.file_submit` (устройства, `FLOOR`). Колонки `name` и `content`
  в журнал не идут (`info={"journal": "omit"}`).
- В лабораторию идут только `id, name, mime, size, sha256` файла и его содержимое. Логин, статус и заметка автора
  туда не идут. `LAB_FIELDS` плана 42 не расширяется полями автора.
- Новая веб-зависимость — `modern-screenshot` `4.7.0` (MIT, без зависимостей, в сборке нет URL, кроме пространства
  имён SVG). Версия закрепляется точно в `web/package.json` (`"dependencies"`) и `web/package-lock.json` через
  `npm --prefix web install modern-screenshot@4.7.0 --save-exact`. Сеть запрещена: `fetchFn` отдаёт пустую картинку
  для любого URL не своего origin. Разрешения браузера не запрашиваются.
- Тесты только на вымышленных данных: тексты, имена файлов и байты картинок или PDF собираются в самом тесте.
- `/feedback/{id}/files…` и `/lab/feedback/{id}/files/{file_id}` не входят в `AGENT_READABLE`. Токен `lab` проходит
  только через `reader(..., devices=frozenset({TokenKind.LAB}))`.
- Прогоны тестов. Python — только
  `bash ".superpowers/sdd/2026-11-27-bulat-project-intake-model/remote.sh" pytest -q <пути>`
  (ниже — `remote.sh pytest -q …`). Известные падения вне плана: 10 в `tests/test_backup.py`,
  `tests/test_web_fixtures.py::test_every_fixture_has_route`. Веб — `npm --prefix web test`,
  `npm --prefix web run typecheck`, `npm --prefix web run build`. репо лаборатории — `python scripts/run-all-tests.py --changed`
  из корня репо лаборатории.
- Коммиты делает контроллер. Каждая задача кончается сообщением коммита в файле
  `<scratch>/commit-msg-44-taskN.txt`.

## Review Focus

1. Повтор после частичного успеха: отзыв дал 201, второй из трёх файлов упал по сети, «Повторить» шлёт всё заново.
   Ожидается одна запись отзыва и по одной строке на файл, все ответы 200 или 201. Тесты в задачах 1 и 3.
2. Маскировка типа: файл с именем `photo.png`, внутри HTML или PDF. Тип определяется по байтам, HTML получает 422,
   а отдаётся файл с сохранённым `mime` и `nosniff`. Тест в задаче 1.
3. Четвёртый файл или сумма больше 10 МиБ, в том числе при двух параллельных загрузках. Нужен отказ с кодом, ничего не
   записано, прежние вложения целы, в диалоге текст и остальные вложения на месте. Тесты в задачах 1 и 3.
4. Вложение пришло после того, как лаборатория уже забрала отзыв (планшет долго был без связи). Отзыв выдаётся снова,
   сборщик докачивает файл и дописывает строку, курсор не теряет ничего. Тесты в задаче 2.
5. Мусор или враждебный ответ цеха сборщику: `id` с `../`, sha256 не совпал, размер больше лимита. Нужен rc 1, курсор
   на месте, вне `<state>/files/` ничего не появилось. Тест в задаче 2.

---

### Task 1: Сервер — хранение вложений и маршруты людей, устройств и владельца

**Files:**
- Create: `migrations/versions/0021_feedback_files.py`
- Modify: `src/bulat/db/models.py` (класс `FeedbackFile` рядом с `Feedback`), `src/bulat/errors.py`,
  `src/bulat/services/feedback.py`, `src/bulat/api/routers/feedback.py`, `src/bulat/autonomy/registry.py`,
  `README.md` (раздел «Обратная связь (план 42)», абзац «Вложения»)
- Test: `tests/test_feedback_files.py`

**Interfaces:**
- Consumes: `Feedback`, `create_feedback`, `author_payload`, `feedback_payload` (план 42); `FileTooLarge`; приём
  `ProjectUploadRoute` из `src/bulat/api/routers/inquiry_intake.py` (проверка `content-length` до чтения тела).
- Produces:
  - Таблица `feedback_files`: `id` UUID PK (с клиента), `feedback_id` FK → `feedback.id` `ON DELETE CASCADE`,
    `name` String(255), `mime` String(32) CHECK в 4 типах, `size` Integer, `sha256` String(64),
    `content` LargeBinary (deferred), `uploaded_at` timestamptz `now()`. Индекс `(feedback_id, uploaded_at)`.
  - `services/feedback.py`: `MAX_FEEDBACK_FILES = 3`, `MAX_FEEDBACK_BYTES = 10 * 1024 * 1024`,
    `FILE_MIMES = ("image/png", "image/jpeg", "image/webp", "application/pdf")`;
    `sniff_mime(content: bytes) -> str | None`;
    `attach_file(s, actor, feedback_id: UUID, *, id: UUID, name: str, content: bytes, author_kind: str,
    author: str) -> tuple[FeedbackFile, bool]` (bool — создан ли новый);
    `files_of(s, feedback_ids: Sequence[UUID]) -> dict[UUID, list[FeedbackFile]]` (без `content`, порядок
    `uploaded_at, id`); `feedback_file(s, feedback_id: UUID, file_id: UUID) -> FeedbackFile` (с `content`, иначе
    `NotFound`).
  - `errors.py`: `FeedbackFilesLimit` (`feedback_files_limit`, 422, `detail={"max_files": 3}`),
    `FeedbackFileType` (`feedback_file_type`, 422), `FeedbackNotNew` (`feedback_not_new`, 409).
  - Маршруты в `routers/feedback.py` на `upload_router = APIRouter(route_class=FeedbackUploadRoute)`
    (порог тела — `MAX_FEEDBACK_BYTES + 64 KiB`, сверх — `FileTooLarge`), который включается в `router`:
    `POST /feedback/{feedback_id}/files` (`human_action("feedback.file_add")`) и
    `POST /worker/feedback/{feedback_id}/files` (`device_action("feedback.file_submit", DEVICES)`). Форма multipart:
    `id` (UUID) и `file`. Ответ — `{id, feedback_id, name, mime, size, sha256, uploaded_at}`: 201 новый, 200 повтор.
    `GET /feedback/{feedback_id}/files/{file_id}` (`reader(False, roles=OWNER)`) отдаёт `Response(content,
    media_type=mime)` с `Content-Disposition: inline; filename*=UTF-8''…` и `Cache-Control: no-store`.
  - `feedback_payload(row: Feedback, files: list[FeedbackFile]) -> dict` добавляет
    `files: [{id, name, mime, size}]`. `GET /feedback` и `PUT /feedback/{id}/status` берут список через `files_of`.

- [ ] **Step 1: Тесты** `tests/test_feedback_files.py` (байты собираются в тесте: `PNG = b"\x89PNG\r\n\x1a\n" + …`,
  `PDF = b"%PDF-1.4\n…"`):
  - `test_author_attaches_png_and_pdf`: 201, `mime` по сигнатуре, `sha256` и `size` верны, журнал
    `feedback.file_add` без `name` и `content`;
  - `test_device_attaches_via_worker_path`: токен планшета, журнал `feedback.file_submit`;
  - `test_repeat_file_id_is_200_no_duplicate`: повтор даёт 200 и одну строку, повтор проходит и после смены статуса
    владельцем;
  - `test_type_by_signature_not_name`: `photo.png` с `<html>` даёт 422 `feedback_file_type`, `scan.pdf` с байтами PNG
    сохраняется как `image/png`;
  - `test_fourth_file_is_422_and_total_over_limit_is_413`: 4-й файл — `feedback_files_limit`, сумма
    `MAX_FEEDBACK_BYTES + 1` — `file_too_large`, ранее загруженные на месте;
  - `test_body_over_limit_refused_before_read`: `content-length` больше порога даёт 413;
  - `test_other_author_or_missing_feedback_is_404`;
  - `test_not_new_feedback_is_409`;
  - `test_file_id_of_other_feedback_is_409`;
  - `test_parallel_uploads_respect_limit`: два потока по 6 МиБ к одному отзыву дают ровно один 201 и один 413;
  - `test_owner_reads_file_and_list_has_files`: GET отдаёт байты, `mime` и `nosniff`, в `GET /feedback` есть
    `files` без `sha256` и `content`;
  - `test_non_owner_agent_lab_refused_on_file_read`: staff получает 403, агент и `lab` на `GET` и `POST` — 403;
  - `test_cascade_delete_removes_files`.
- [ ] **Step 2:** `remote.sh pytest -q tests/test_feedback_files.py` — FAIL (нет маршрутов).
- [ ] **Step 3:** реализовать модель, миграцию 0021 и сервис `attach_file`. Порядок в сервисе: повтор по `id` до
  любых проверок (тот же отзыв и автор — вернуть `False`, иначе 409/404). Затем `SELECT … FOR UPDATE` строки отзыва,
  проверка автора (404), статуса (409), типа по `sniff_mime` (422), числа и суммы `size` существующих (422/413).
  Вставка — в `with acting(s, actor, action=…)` внутри `begin_nested()` с `IntegrityError` → повтор, как в
  `create_feedback`. Имя очищается как в `upload_project`: basename, без `\x00`, ≤ 255 с сохранением расширения.
  Регистрация: `_spec("feedback.file_add", "Вложение к отзыву", ANY_HUMAN)`,
  `_spec("feedback.file_submit", "Вложение к отзыву с устройства", FLOOR)`. В README — маршруты, лимиты и коды.
- [ ] **Step 4:** `remote.sh pytest -q tests/test_feedback_files.py tests/test_feedback.py tests/test_lab_feedback.py
  tests/test_registry.py tests/test_mcp.py tests/test_migrations.py` — PASS.
- [ ] **Step 5:** сообщение коммита `feat(feedback): план 44 задача 1 — вложения к отзыву на сервере` в
  `commit-msg-44-task1.txt`, коммит делает контроллер.

### Task 2: Лаборатория — файлы в выдаче и сборщик (два репо)

**Files (репо Булата `<корень репозитория>`):**
- Modify: `src/bulat/services/feedback.py` (`attach_file` сбрасывает `lab_pulled_at`), `src/bulat/api/routers/feedback.py`
  (`lab_payload`, новый маршрут на `lab_router`), `README.md` (абзац о токене `lab` в «Вход и агенты»)
- Test: `tests/test_lab_feedback.py`

**Files (репо лаборатории, отдельный коммит):**
- Modify: `scripts/bulat-feedback-pull.py`, `scripts/tests/test_bulat_feedback_pull.py`

**Interfaces:**
- Consumes: `attach_file`, `files_of`, `feedback_file` (задача 1); `pull_for_lab`, `lab_router`, `LAB_FIELDS` (план 42);
  в сборщике — `fetch_page`, `_pinned`, `append_items`, `read_cursor`/`write_cursor`, `known_ids`.
- Produces (Булат):
  - `lab_payload(row: Feedback, files: list[FeedbackFile]) -> dict` — поля `LAB_FIELDS` плюс
    `files: [{id, name, mime, size, sha256}]`;
  - `GET /lab/feedback/{feedback_id}/files/{file_id}` на `lab_router`,
    `reader(False, roles=frozenset(), devices=frozenset({TokenKind.LAB}))`. Отдаёт байты с `media_type=mime`, чужая
    пара даёт 404. Журнал не пишет: забор журналит `feedback.lab_pull`;
  - новое вложение к отзыву с непустым `lab_pulled_at` ставит `lab_pulled_at = None` в той же `acting`. Отзыв снова
    «никогда не выданный» и придёт следующим забором с новой отметкой.
- Produces (репо лаборатории, `scripts/bulat-feedback-pull.py`):
  - `fetch_file(cfg: dict, feedback_id: str, file_id: str, ssl_context=None) -> bytes` — тот же pinned-IP TLS, что у
    `fetch_page`. Не 200, сеть или тело больше `MAX_FILE_BYTES = 10 * 1024 * 1024` дают `FetchError`;
  - `store_files(state: Path, item: dict, fetch: Callable[[str, str], bytes]) -> int` — для каждого `item["files"]`
    пишет `<state>/files/<feedback_id>/<file_id>`. Если файл есть и его sha256 совпадает — пропуск. Иначе скачать,
    сверить `sha256` и `size`, записать temp → fsync → `os.replace` → fsync каталога. Возвращает число скачанных.
    `feedback_id` и `file_id` проходят `uuid.UUID(...)` и сравнение с `str(UUID)`, `sha256` — `^[0-9a-f]{64}$`,
    иначе `FetchError`;
  - `known_ids(state) -> dict[str, set[str]]` (id отзыва → id его файлов по всем строкам jsonl) вместо множества.
    Элемент страницы свежий, если id нет или его `files` не подмножество известных. Строки jsonl — журнал выдач:
    повтор id означает тот же отзыв с более полным `files`, читатель берёт последнюю строку;
  - порядок в `pull` для страницы: `store_files` всех элементов → `append_items(fresh)` → `write_cursor(next)`.
    Любой `FetchError` даёт `return NET` до записи строки и курсора;
  - уведомление `summary` считает только отзывы с новыми id (типы и число, как раньше), без имён файлов.

- [ ] **Step 1: Тесты Булата** в `tests/test_lab_feedback.py`:
  - `test_lab_item_lists_files_without_author`: `files` с `sha256`, ключей `author`, `status`, `status_note` нет;
  - `test_lab_reads_file_content`;
  - `test_lab_file_of_other_feedback_is_404`;
  - `test_human_agent_device_refused_on_lab_file`: 403;
  - `test_late_attachment_redelivers_feedback`: забор, затем вложение, затем забор с прежним `next` — отзыв пришёл
    снова с двумя файлами и новым ключом > курсора, `next` сдвинулся.
- [ ] **Step 2:** `remote.sh pytest -q tests/test_lab_feedback.py` — FAIL.
- [ ] **Step 3:** реализовать в Булате. Коммит-сообщение — `commit-msg-44-task2.txt`.
- [ ] **Step 4:** `remote.sh pytest -q tests/test_lab_feedback.py tests/test_feedback_files.py tests/test_feedback.py` — PASS.
- [ ] **Step 5: Тесты репо лаборатории** в `scripts/tests/test_bulat_feedback_pull.py`. `FakeShop` получает файлы и путь
  `/api/v1/lab/feedback/<id>/files/<file_id>`.
  - `test_files_written_before_jsonl_line`: падение `append_items` оставляет файлы на месте, без строки и без сдвига
    курсора;
  - `test_file_sha_mismatch_rc1_no_line_cursor_kept`;
  - `test_present_file_not_downloaded_again`: счётчик запросов к файлу;
  - `test_late_attachment_appends_line_and_file`: второй прогон после добавления файла даёт вторую строку того же id,
    оба файла лежат на диске, уведомление не считает отзыв новым;
  - `test_hostile_ids_and_oversize_rc1_nothing_outside_files_dir`: `id` `../x`, размер больше лимита;
  - `test_file_http_404_rc1_next_run_catches_up`.
- [ ] **Step 6:** `python scripts/run-all-tests.py --changed` в репо лаборатории — FAIL на новых тестах, затем реализовать,
  затем PASS (полный хвост вывода в отчёт).
- [ ] **Step 7:** сообщение коммита репо лаборатории `feat(bulat-feedback): вложения отзывов — скачивание до строки jsonl` в
  `commit-msg-44-task2-lab.txt`. Коммит в репо лаборатории делает контроллер. Выкладка сборщика — после слияния Булата
  (сборщик со старым кодом игнорирует `files`, отзывы не теряются).

### Task 3: Веб — снимок экрана и файлы в окне «Сообщить» (кабина)

**Files:**
- Create: `web/src/feedback/attachments.ts`, `web/src/feedback/screenshot.ts`, `web/src/feedback/attachments.test.tsx`
- Modify: `web/package.json`, `web/package-lock.json` (`modern-screenshot` 4.7.0),
  `web/src/feedback/feedback-dialog.tsx`, `web/src/feedback/feedback-button.tsx` (атрибут `data-feedback-exclude`),
  `web/src/app/app-shell.tsx` (`sendOffice`), `web/src/credentials/badge-print.tsx` (`data-feedback-mask` на QR
  бейджа), `web/src/i18n/ru.ts`, `web/src/feedback/feedback.test.tsx`

**Interfaces:**
- Consumes: `POST /feedback`, `POST /feedback/{id}/files` (задача 1); `apiFetch`, `newId`.
- Produces:
  - `attachments.ts`: `ATTACH_MAX_FILES = 3`, `ATTACH_MAX_BYTES = 10 * 1024 * 1024`,
    `ATTACH_MIMES = ["image/png", "image/jpeg", "image/webp", "application/pdf"] as const`,
    `type FeedbackAttachment = { id: string; name: string; mime: string; size: number; bytes: ArrayBuffer }`
    (ArrayBuffer, а не Blob: он клонируется в IndexedDB везде, включая fake-indexeddb),
    `checkAdd(current: FeedbackAttachment[], size: number, mime: string): null | "count" | "size" | "type"`,
    `toAttachment(file: File): Promise<FeedbackAttachment>`, `attachmentForm(a: FeedbackAttachment): FormData`
    (поля `id` и `file` с именем `a.name`);
  - `screenshot.ts`: `captureScreen(root: HTMLElement = document.getElementById("root")!): Promise<FeedbackAttachment>`
    вызывает `domToBlob` из `modern-screenshot` с `type: "image/jpeg"`, `quality: 0.8`,
    `scale: Math.min(devicePixelRatio, 1.5)`, `filter: keepNode`, `onCloneEachNode: maskClone`, `fetchFn: sameOriginOnly`.
    Если вышло больше 2 МиБ — повтор с `quality: 0.6`. Имя `screen-YYYYMMDD-HHMMSS.jpg`.
    `keepNode(node: Node): boolean` — `false` для `[data-feedback-exclude]`;
    `maskClone(node: Node): void` — у `input[type=password]` и `[data-feedback-mask]` очищает значение и детей и
    закрашивает сплошным фоном `--color-text-primary` (без текста);
    `sameOriginOnly(url: string): Promise<string | false>` — `false` для своего origin, иначе пустой PNG data-URL.
    Окно отзыва в портале Radix вне `#root`, поэтому на снимок не попадает;
  - `FeedbackDialogProps.send: (body: FeedbackBody, files: FeedbackAttachment[]) => Promise<void>`. Вложения живут в
    состоянии диалога до отправки, черновик `sessionStorage` их не хранит;
  - `sendOffice(body, files)` в `app-shell.tsx`: `POST /feedback`, затем по очереди
    `POST /feedback/${body.id}/files` с `attachmentForm(a)`. Ошибка любого шага пробрасывается в диалог.
- Слова (`ru.ts`): `feedback.screenshot` «Снимок экрана», `feedback.attach` «Прикрепить файл», `feedback.camera`
  «Камера», `feedback.attach_remove` «Убрать», `feedback.attach_count` «Не больше 3 вложений.», `feedback.attach_size`
  «Вместе не больше 10 МБ.», `feedback.attach_type` «Только картинки PNG, JPEG, WebP и PDF.»,
  `feedback.screenshot_failed` «Снимок не получился — приложите файл.»; `errors.feedback_files_limit`,
  `errors.feedback_file_type`, `errors.feedback_not_new` «Отзыв уже взят в работу — вложение не добавить.».

- [ ] **Step 1: Тесты** (`vi.mock("modern-screenshot")`, байты собираются в тесте):
  - `attachments.test.tsx`: `checkAdd refuses fourth file, sum over 10 MiB, and a .txt`;
    `maskClone paints password and data-feedback-mask`; `keepNode drops data-feedback-exclude`;
    `sameOriginOnly refuses other origins`;
  - `feedback.test.tsx`: `screenshot adds a preview that can be removed`;
    `attach file shows name and size; over limit shows words and keeps text and other files`;
    `send posts feedback then each file as multipart with its id`;
    `retry after file failure resends feedback and files with the same ids`;
    `screenshot failure shows words, dialog stays usable`;
    `camera input only in worker app` (`capture="environment"`, `accept="image/*"`).
- [ ] **Step 2:** `npm --prefix web test` — FAIL.
- [ ] **Step 3:** `npm --prefix web install modern-screenshot@4.7.0 --save-exact`. Под полем текста — ряд кнопок
  «Снимок экрана» и «Прикрепить файл» (скрытый `<input type="file" multiple accept="…ATTACH_MIMES">`), в приложении
  рабочего ещё «Камера». Ниже — превью: миниатюра для картинки, имя и размер для PDF, у каждого «Убрать». Во время
  снимка кнопки выключены. Отказ `checkAdd` показывается словами у ряда кнопок, без потери набранного.
- [ ] **Step 4:** `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build` — PASS. В
  собранном бандле `grep` по `modern-screenshot` не находит внешних URL.
- [ ] **Step 5:** сообщение коммита `feat(feedback): план 44 задача 3 — снимок экрана и файлы в окне отзыва` в
  `commit-msg-44-task3.txt`, коммит делает контроллер.

### Task 4: Веб — вложения через офлайн-очередь (телефон, планшет, мастер)

**Files:**
- Modify: `web/src/worker/queue.ts`, `web/src/worker/worker-client.ts`, `web/src/worker/worker-app.tsx`
  (`queueFeedback`), `web/src/worker/rejected-feedback-card.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/worker/feedback-files.test.tsx`

**Interfaces:**
- Consumes: `FeedbackAttachment`, `FeedbackDialogProps.send` (задача 3); `POST /worker/feedback/{id}/files`,
  `POST /feedback/{id}/files` (задача 1).
- Produces:
  - `QueueItem.path` дополняется `` `/worker/feedback/${string}/files` | `/feedback/${string}/files` ``. Тело файла в
    очереди — `{ id, feedback_id, name, mime, bytes: ArrayBuffer }`;
  - `isFileItem(item: Pick<QueueItem, "path">): boolean` в `queue.ts`;
  - `enqueueAll(items: Pick<QueueItem, "id" | "channel" | "owner" | "path" | "body">[], now: number): Promise<void>` —
    одна транзакция, `createdAt = now + i`, повтор `id` пропускается. Порядок «отзыв раньше файлов» держит индекс
    `createdAt` и правило «голова в backoff держит остальных» в `flush`;
  - `makeSender`: для `isFileItem` шлёт `body: FormData` (`id`, `file = new Blob([bytes], {type: mime})`, имя `name`)
    вместо `json`. Успех — 200/201 и `data.id === item.body.id`, как сейчас;
  - `queueFeedback(channel, owner)` возвращает `(body, files) => enqueueAll([отзыв, ...файлы], Date.now())`. Пути:
    устройства `/worker/feedback/${id}/files`, мастер `/feedback/${id}/files`;
  - `RejectedFeedbackCard` для файла показывает `worker.rejected.feedback_file` «Вложение «{name}» не отправлено»,
    причину и «Убрать». `isFeedbackItem` включает файловые пути.

- [ ] **Step 1: Тесты** (`fake-indexeddb`, байты собираются в тесте):
  - `feedback and its files are queued in one go, feedback first`;
  - `offline: files wait behind the feedback in backoff`;
  - `file item is sent as multipart with its id and bytes`;
  - `master files go to /feedback/{id}/files with the office token`;
  - `rejected attachment shows its name, reason and remove`;
  - `repeat enqueue of the same ids adds nothing`.
- [ ] **Step 2:** `npm --prefix web test` — FAIL.
- [ ] **Step 3:** реализовать.
- [ ] **Step 4:** `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build` — PASS.
- [ ] **Step 5:** сообщение коммита `feat(feedback): план 44 задача 4 — вложения через офлайн-очередь` в
  `commit-msg-44-task4.txt`, коммит делает контроллер.

### Task 5: Веб — миниатюры у владельца

**Files:**
- Create: `web/src/feedback/feedback-files.tsx`
- Modify: `web/src/feedback/feedback-page.tsx` (`FeedbackRow.files`, вывод под текстом отзыва), `web/src/i18n/ru.ts`,
  `README.md` (абзац о странице владельца и окне «Сообщить»)
- Test: `web/src/feedback/feedback-page.test.tsx`

**Interfaces:**
- Consumes: `GET /feedback` с `files: {id, name, mime, size}[]`, `GET /feedback/{id}/files/{file_id}` (задача 1);
  `apiFetch(…, { responseType: "blob" })`.
- Produces: `<FeedbackFiles feedbackId={string} files={FeedbackFileMeta[]} />`, где
  `type FeedbackFileMeta = { id: string; name: string; mime: string; size: number }`. Картинки загружаются через blob
  и `URL.createObjectURL` (`revokeObjectURL` при размонтировании). Миниатюра высотой 24 (6rem) — ссылка на полный
  размер в новой вкладке. PDF — ссылка «имя (размер)», blob открывается по нажатию. Ошибка загрузки показывает имя
  без миниатюры.

- [ ] **Step 1: Тесты:** `shows thumbnails for images and a link for pdf`; `thumbnail failure shows the name`;
  `object urls are revoked on unmount`; `feedback without files shows no attachments block`.
- [ ] **Step 2:** `npm --prefix web test` — FAIL.
- [ ] **Step 3:** реализовать, дописать README.
- [ ] **Step 4:** `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build` — PASS.
- [ ] **Step 5:** сообщение коммита `feat(feedback): план 44 задача 5 — вложения на странице владельца` в
  `commit-msg-44-task5.txt`, коммит делает контроллер.

## Порядок и параллельность

Задача 1 стоит на критическом пути. После неё задачи 2 и 3 идут параллельно: разные репо и непересекающиеся пути;
README пишет только задача 2, задача 5 дописывает его после неё. Задача 4 ждёт задачу 3 (сигнатура `send`,
`FeedbackAttachment`). Задача 5 ждёт задачу 1 и может идти параллельно с задачей 4: пути не пересекаются, кроме
`ru.ts`. Если 4 и 5 идут одновременно, правки `ru.ts` сводит контроллер.

## Решения поверх спеки

- **Вложение после забора** — спека этот случай не покрывает. Новое вложение сбрасывает `lab_pulled_at`, и отзыв
  приходит в лабораторию снова. Сборщик докачивает файлы и дописывает вторую строку того же `id` (журнал выдач,
  верна последняя строка).
- **Вложения в черновике** не переживают перезагрузку вкладки: `sessionStorage` хранит только текст и `id`. После
  «Отправить» на планшете они в IndexedDB и не теряются.
- **В очереди** вложение хранится как `ArrayBuffer` с `mime`, а не как `Blob`.
- **Миграция** — номер по правилу Global Constraints; ветка — от `main`.
