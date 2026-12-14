# report-stats

Консольная утилита для анализа каталогов с отчётами, валидации их структуры и расчёта сводных метрик по JSON-спецификации. Поддерживает сессии отчётов (`base`) и вычисление цепочных величин.

## Требования

- **ОС:** Debian 12 (Bookworm) / Debian 13 (Trixie) или любая POSIX-совместимая система.
- **Python:** версия `>= 3.11`.
- **Зависимости:** только стандартная библиотека Python (`stdlib`), установка сторонних пакетов не требуется.

## Входные данные

Корень отчётов содержит каталоги `<дата>/<место>/<исполнитель>/<отчёт>`. Внутри каталога каждого отчёта должны быть `numbers/`, `records/` и `meta.json`. В `numbers/` считываются файлы `total.txt` и `count.txt`; они могут быть относительными симлинками на файлы других отчётов того же исполнителя за другие даты. В `records/` считываются только `*.json`-файлы. Остальные элементы обоих каталогов записью не являются и игнорируются, но симлинки среди них проверяются на выход за пределы каталога отчётов и на разрешимость независимо от имени файла.

Поле `base` в `meta.json` задаёт путь (относительно каталога самого отчёта) к предыдущему отчёту сессии. По цепочке `base` вычисляются `total`, `count`, `chain_depth`, `share`, `week`, `root_place`, `root_week`.

### Величины отчёта

`own_total`, `own_count`, `duration_s`, `records_files`, `size_sum`, `place`, `executor`, `total`, `count`, `chain_depth`, `share`, `week`, `root_place`, `root_week`.

### Диагностика

Битые отчёты печатаются в `stderr` строкой `<code>: <путь>: <пояснение>`, затем всегда печатается `broken: <N>`. Коды по порядку приоритета: `missing-structure`, `extra-entry`, `bad-json`, `bad-number`, `bad-meta`, `bad-record`, `outside-root`, `unresolved-link`, `bad-base`, `base-cycle`, `broken-base`.

### Спецификация

`spec.json` описывает разделы: `name`, `group_by` (`place`, `executor`, `week`, `root_place`, `root_week`), `where` (`field`/`gt`) и `characteristics` (операции `count`, `sum`, `p90`, `max`, `ratio`, `char`, ссылки между характеристиками в любом порядке). Полное описание и решения по граничным случаям — в [docs/specification_and_decisions.md](docs/specification_and_decisions.md).

## Структура проекта

```text
.
├── report-stats          # Исполняемая CLI-точка входа
├── report_stats/         # Основной пакет приложения
│   ├── __init__.py
│   ├── cli.py            # Обработка аргументов CLI и оркестрация конвейера
│   ├── models.py         # Структуры данных (dataclass)
│   ├── spec_parser.py    # Парсинг, валидация spec.json и граф характеристик
│   ├── scanner.py        # Обход каталогов, проверки 1–8, индекс отчётов
│   ├── resolver.py       # Граф сессий base, проверки 9–11, цепочные величины
│   ├── evaluator.py      # Фильтрация, группировка и расчёт характеристик
│   ├── formatter.py      # Форматирование вывода stdout и stderr
│   └── numeric.py        # Decimal-арифметика и форматирование чисел
├── tests/                # Модульные и интеграционные тесты (unittest)
├── docs/                 # Техническая документация проекта
├── Dockerfile            # Продакшен-образ на базе debian:12-slim
├── .dockerignore         # Исключения для сборки Docker-образа
└── Makefile              # Команды для запуска тестов и сборки Docker
```

## Быстрый старт

### Локальный запуск

Убедитесь, что скрипт имеет права на исполнение, и запустите утилиту из корня репозитория:

```bash
./report-stats <path> <spec.json>
```

Запуск тестов локально (через `Makefile` или напрямую через `unittest`):

```bash
make test
# или
python3 -m unittest discover -s tests -v
```

Набор тестов оформлен пакетом (`tests/__init__.py`), поэтому из корня репозитория работают также `python3 -m unittest discover` и `python3 -m unittest discover -s tests -t .` — во всех вариантах обнаруживается один и тот же набор тестов.

### Запуск в Docker

Сборка образа и прогон тестов в изолированном контейнере Debian 12:

```bash
make docker-test
```

Запуск утилиты в контейнере с пробросом каталога данных:

```bash
docker build -t report-stats .
docker run --rm -v /path/to/data:/data report-stats /data /data/spec.json
```

## Документация

- [docs/architecture.md](docs/architecture.md) — архитектура модулей и конвейера обработки.
- [docs/specification_and_decisions.md](docs/specification_and_decisions.md) — описание CLI, кодов возврата, величин, диагностики и принятых решений.

## Статус разработки

- **Этап 0 (завершён):** инициализирован каркас репозитория, настроены окружения Debian 12/13, подготовлены `Dockerfile`, `Makefile` и базовый smoke-тест.
- **Этап 1 (завершён):** структура и содержимое отчётов валидируются; реализована безопасность ссылок с дедупликацией `records/` внутри каждого отчёта; спецификация проверяется по схеме; выполняются фильтрация, группировка по `place`/`executor` и вычисление `count`, `sum`, `p90`, `max`, `ratio`.
- **Этап 2 (завершён):** разрешаются цепочки `base` с диагностикой `bad-base`, `base-cycle`, `broken-base`; вычисляются `total`, `count`, `chain_depth`, `share`, `week`, `root_place`, `root_week`; поддерживаются признаки `week`, `root_place`, `root_week`, ссылки `char` между характеристиками в любом порядке и строгий разбор некорректных спецификаций.
