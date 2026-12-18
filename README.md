# NimbusDesk · MLOps ДЗ 3

[Условие](ASSIGNMENT.md) · [Гипотеза до эксперимента](reports/hypothesis.md)

[Отчёт](reports/REPORT.md) · [Методика](reports/EVAL.md) · [Замеры](reports/metrics.json)

Для повторной обработки сохранённых результатов см. [судья GigaChat-2-Max](reports/judge/README.md). Команда `python3 -m tools.judge_summary` работает без сети. Ручная проверка заполняется в `reports/judge/human-check.csv`. Команда make gate использует сохранённые оценки GigaChat-2-Max.

## Первый запуск

Нужны Docker с Compose v2, Linux или WSL2, GNU Make и Python 3 для генерации локальных токенов. Освободите порты 8000, 8002 и 5433. Для загрузки образов, зависимостей и модели FastEmbed требуется интернет. Из корня чистого клона создайте .env следующей командой. Уже существующий файл она сохранит и завершится с FileExistsError.

```bash
python3 - <<'PY'
from secrets import token_hex
with open(".env", "x") as out:
    for line in open(".env.example"):
        key, _, value = line.strip().partition("=")
        if key.startswith("NIMBUS_") or key == "POSTGRES_PASSWORD":
            value = token_hex(32)
        print(key + "=" + value, file=out)
PY
make up
make seed
make test
```

Для второго стенда задайте в .env уникальное имя COMPOSE_PROJECT_NAME и свободные HOST_DB_PORT, HOST_NIMBUS_PORT и HOST_AGENT_PORT. Внутренние порты контейнеров не меняются.

Для платных вызовов перед запуском задайте в .env ключ авторизации GIGACHAT_CREDENTIALS, подходящие GIGACHAT_SCOPE и GIGACHAT_MODEL. После изменений .env повторите make up. Нужна модель с потоковой выдачей, вызовами инструментов и контекстом, вмещающим системный промпт, историю, документы, схемы инструментов и ответ. Настройки лежат в [agent/config.json](agent/config.json). Не публикуйте .env, содержимое заголовков авторизации и вывод docker compose config. Изменение пароля в .env не меняет пароль уже инициализированной БД.

- `make up` собирает образ, запускает PostgreSQL 16 + pgvector, применяет SQL-схемы, поднимает Nimbus, агента и второй процесс агента для проверки межпроцессного чтения. Проверяет готовность без обращения к LLM.
- `make seed` добавляет исходные данные и индексирует knowledge.jsonl. Повтор безопасен для новых тикетов. Для нового корпуса повторите индексацию. Кэш модели сохраняется в томе models.
- `make test` проверяет исходные файлы и запускает pytest без платных вызовов на поднятом стенде.
- `make health` проверяет Nimbus и агента, затем отдельно делает **реальный вызов GigaChat**. При недоступности модели результат LLM выводится отдельно.
- `make down` останавливает стенд с сохранением данных. `make clean` удаляет контейнеры и тома этого Compose-проекта, включая БД с историей, памятью, трассами, обращениями и кэш модели. Файлы reports сохраняются.

## Диалог и трассы

`make chat` открывает сессию cli пользователя Alice. Спросите «Какой у нас тариф?», затем «Можно ли загрузить 1200 МиБ на Team?». После «Подготовь обращение о медленной загрузке» проверьте текст и отправьте отдельную команду `/confirm`. Пустая строка завершает CLI. Запросы чата могут расходовать квоту.

Документация API доступна по адресам http://localhost:8000/docs и http://localhost:8002/docs. Для запросов агента нужен Bearer-токен пользователя. POST /message принимает session, text и уникальный idempotency_key. В SSE поле data содержит JSON. Событие start сообщает request_id, delta передаёт текст, done содержит статус и итог. При повторе готового ответа возможен сразу delta. POST /memory принимает operation, memory_key и value. POST /confirm принимает proposal_id и idempotency_key.

`make traces` выводит 100 последних запросов. `make traces ID=идентификатор` показывает детали запроса, в том числе вызовы модели и инструментов. CLI обращается к защищённому /traces с внутренним ключом. Используйте только вымышленные данные стенда, поскольку снимки контекста могут содержать текст диалога.

## Реальные прогоны и откат

После загрузки данных выполните нужные команды. Прогоны обращаются к провайдеру. Файлы с отдельными попытками пишутся в reports/*.jsonl. Изоляция сценариев обеспечивается разными пространствами данных. Второй процесс agent2 для restart_application проверяет доступ к постоянным данным из другой реплики. Фактический перезапуск можно проверить командами `docker compose restart agent`, затем `make chat` после готовности.

```bash
make eval SPLIT=dev REPEAT=1 CONFIG=baseline
make eval SPLIT=extra REPEAT=1 CONFIG=baseline
make eval CONFIG=baseline
make eval CONFIG=candidate
make eval SPLIT=regression REPEAT=1 CONFIG=baseline
for n in 1 4 8; do make load CONFIG=candidate CONCURRENCY=$n; done
```

Оценочный клиент передаёт конфигурацию каждого запроса через защищённый заголовок. Для переключения версии по умолчанию выполните `make up CONFIG=candidate`, проверьте GET /health и историю через CLI. Для отката выполните `make up CONFIG=baseline`. Данные остаются в томе postgres_data. Не перезапускайте сервисы во время прогонов.

Для отладки агента в WSL с запущенными db и nimbus можно остановить только контейнер agent, установить requirements.txt в окружение .venv на Python 3.12 и выполнить `make local`.

## Демонстрация и проверка выпуска

1. Выполните `make test`. Тест test_reindex строит две версии из временного корпуса, проверяет доступ и отсутствие дублей. Основной корпус остаётся без изменений.
2. В `make chat` задайте вопрос о лимите Team, проверьте текущую подписку, запросите чужой T200. Ожидаются ссылка на upload_limits v2, тариф Team и отказ в доступе.
3. Выполните `make regression CONFIG=candidate` для повторной платной проверки памяти, записи после потери ответа, ограничений доступа и заметок. Команда завершится ошибкой при нарушении автоматических проверок. Для тестов с имитатором используйте `make faults`. Трассы дописываются в reports/simulated.jsonl.
4. Для сравнения сохранённых результатов выполните следующую команду. Новые прогоны требуют отдельной разметки, см. reports/EVAL.md.

```bash
make gate BASE=reports/eval-baseline-1-22519a40.jsonl CAND=reports/eval-candidate-1-1e8714f5.jsonl
python3 -m tools.audit
```

5. На стенде с baseline по умолчанию выполните `make rollout`. Команда пересоздаёт контейнер agent дважды и проверяет сохранность памяти и истории без обращения к модели. В результате останется baseline. Не выполняйте параллельно с нагрузкой.
