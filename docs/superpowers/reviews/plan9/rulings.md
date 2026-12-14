# План 9 — решения контроллера и отложенные мелочи

Строки журнала исполнения, в порядке принятия.

- Ruling: исполнение inline, а не через драйвер на agy — план из 3 малых задач, настройка драйвера дороже работы; финальное ревью свежим агентом остаётся — цена ошибки: нет ревью по задаче, ловит только финальное.
- Ruling: дубль документа внутри одного файла (minor плана 8) — 422 duplicate_external_id остаётся — тихий пропуск второго одинакового документа может потерять настоящий второй платёж, отказ виден человеку и указывает строку — цена ошибки: банк с повтором документа в выгрузке требует ручной правки файла.
- Ruling: без повтора на not_json и без response_format — замер показал обрыв по лимиту во всех 5 случаях, повтор с temperature 0 дал бы тот же обрыв — цена ошибки: если у другого пула причина иная, отказы останутся до нового замера.
- Task 1: complete (c0b6b6e, tests: test_llm+dispatcher_cli+allocate+steps → 71 passed). Ruling: CLI диспетчера отдавал llm_url_invalid на любой ValueError шлюза — проброшен код причины, тест test_cli_bad_llm_max_tokens RED→GREEN — цена ошибки: нет.
- Task 1: Ruling: строка промпта о категории из брифа («none — вид, не категория») дала 3 отказа category null из 28 — заменена на «категория нужна всегда, при choice null — из categories.none» — замер 0 из 28 — цена ошибки: на другом пуле формулировка может работать хуже, замер повторяется при смене пула.
- Task 2: complete (22f8031, tests: test_elba_client+sync+contract → 25 passed 1 skipped; test_decisions bad_elba RED→GREEN). Ruling: /integrations при неверных настройках отвечает elba true (ключ есть) — иначе кабина прячет кнопки и причина не видна — цена ошибки: кнопка видна, но всегда отвечает 503.
- Task 2: Ruling: гейт errors-gate кабины потребовал ключ для нового кода elba_config_invalid — добавлен (не в Files брифа) — цена ошибки: нет. Наблюдение: device.test 'device lost screen after 401' упал один раз под нагрузкой параллельного pytest, 3 повтора — 236/236.
- Final: fixed I1 (0008 правилась на месте при уже установленной A1) — 0008 возвращена, NOT NULL в 0009; test_external_links_org_not_null_arrives_in_0009 RED→GREEN.
- Final: Ruling: ограничение плана «0008 не выпущена» перестало действовать 2026-11-08 установкой на A1 — дальше схема меняется только новыми ревизиями — цена ошибки: нет.
- Final: fixed I2 (truncated не виден) — extra.model_invalid с классами в итоге шага; test_model_invalid_cases[*] RED→GREEN.
- Final: fixed M1 (content null при length → no_content) — test_truncated_null_content_is_truncated RED→GREEN. Ruling: Minor исправлен — дёшев и без него I2 подписывал бы обрывы неверно — цена ошибки: нет.
- Final: fixed M3 (таймаут nan/inf) — test_from_env_bad_settings_is_config_error RED→GREEN. Ruling: Minor исправлен — правило 7 лаборатории (таймауты на всей сети) — цена ошибки: нет.
- Final: minor (deferred): M2 — неверные настройки Эльбы при одобрении делают решение failed навсегда (как elba_unavailable), агент предлагает заново.
- Final: minor (deferred): M4 — ошибка настройки LLM блокирует шаги диспетчера без модели; планировщик не проверяет её при старте.
