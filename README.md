<p align="center"><img src="docs/logo.svg" width="98" alt="Ферма моста"></p>
<h1 align="center">Codex Engineering Team</h1>
<p align="center">Инженерные расчёты, проверка ведомостей и работа с ревизиями в Codex</p>
<p align="center"><a href="docs/English.md">English guide</a> · <a href="examples/README.md">Учебные задачи</a> · <a href="docs/benchmark.md">Эксперимент</a> · <a href="LICENSE">MIT</a></p>

[![Tests](https://github.com/open-engineering-lab/codex-engineering-team/actions/workflows/tests.yml/badge.svg)](https://github.com/open-engineering-lab/codex-engineering-team/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/open-engineering-lab/codex-engineering-team)](https://github.com/open-engineering-lab/codex-engineering-team/releases)
![Python](https://img.shields.io/badge/Python-3.11%2B-176880)

## Try a calculation in one minute

Codex Engineering Team pairs Russian-language engineering roles with small Python programs that let you check a result independently. The examples run offline with Python 3.11, without a Codex account, CAD software or an API key.

Run `python examples/demo.py` from the repository root. In [example 2](examples/README.md), a 24 kN point load acts 3 m from the left support of an 8 m simply supported beam. The script checks **15 kN** and **9 kN** at the supports. The peak moment is **45 kN·m** from either side of the load.

To try the same case in Codex, ask `structural_engineer` to solve it and compare the result with the script. The automated tests cover the reference calculations and software behavior. Agent responses and real designs require separate review.

[English setup guide](docs/English.md) · [Test runs](https://github.com/open-engineering-lab/codex-engineering-team/actions/workflows/tests.yml) · [Release history](https://github.com/open-engineering-lab/codex-engineering-team/releases) · [Contribute / Как помочь](CONTRIBUTING.md)

## Версия 0.5.0

**Проверка Excel.** В ведомости подрядчика формулу могли заменить числом, а в смете изменить ссылку. [Пройдите два примера](examples/excel_review.md) и сравните свою книгу с предыдущей редакцией. Файлы остаются на компьютере. Формулы не пересчитываются.

```sh
python -m pip install "openpyxl>=3.1"
python examples/excel_review.py demo cet-demo
```

[Найти ошибку в браузере](https://open-engineering-lab.github.io/codex-engineering-team/#excel) · [Excel walkthrough in English](examples/excel_review.md#english)


[Демонстрационный сайт / Live demo](https://open-engineering-lab.github.io/codex-engineering-team/) · [Windows x64](https://github.com/open-engineering-lab/codex-engineering-team/releases/download/v0.5.0/CET-Setup-0.5.0.exe) · [Проверка контрольных задач](docs/team-trial.md)

Для графической установки в Windows x64 скачайте EXE и [сверьте SHA-256](docs/windows.md). Файл без цифровой подписи. В установщик встроена среда запуска окна. Для дальнейшей работы со скриптами нужен Python 3.11+. Используйте новую папку и сохраните установщик для удаления.

## Инструменты

- Запустите `python setup_gui.py` из распакованного архива. Для графической установки нужен Tkinter. В Windows также можно открыть файл через Python. Выберите новую папку, просмотрите список файлов и подтвердите установку. Для обновления используйте отдельную папку. Для удаления предыдущей версии сохраните её исходный архив.
- `python doctor.py` проверяет исходный комплект, а `python doctor.py ../engineering-demo` сверяет установленную копию и её контрольные суммы. Отчёт на английском.
- [Выбор формата](docs/format.md) сравнивает число токенов нескольких представлений таблиц. Требуется `python -m pip install tiktoken==0.12.0`.
- [Сравнение ответов](docs/comparison.md) показывает результаты трёх сеансов Codex на одинаковых задачах.
- [Консоль и подвеска](examples/structures.md) проверяются командой `python examples/structures.py`. Для интерактивной демонстрации откройте [beam.html](examples/beam.html) из распакованной папки в браузере.
- [Оставьте отзыв о первом запуске](https://github.com/open-engineering-lab/codex-engineering-team/issues/new?template=field_test.md). Используйте только учебные данные.

**Версия 0.5.0** объединяет 15 профилей специалистов, 10 инженерных методик и четыре набора инструментов Python. Можно начать с расчёта балки, проверить формулу в таблице или сравнить две редакции ведомости. Для учебных примеров достаточно Python 3.11.

## Быстрый старт

1. [Скачайте ZIP](https://github.com/open-engineering-lab/codex-engineering-team/archive/refs/tags/v0.5.0.zip) и распакуйте вместе со скрытыми каталогами.
2. Откройте терминал в папке с `check.py`. В Windows вместо `python` можно использовать `py -3.11`.
3. Проверьте комплект и запустите три задачи с контрольными ответами.

```sh
python -X utf8 check.py
python -X utf8 examples/demo.py
```

Для пустого учебного реестра ожидаемо предупреждение REVIEW. Итоговая строка проверки начинается с OK. Во второй задаче реакции опор составляют 15 и 9 кН, максимальный изгибающий момент равен 45 кН·м.

## Установка в отдельный проект

Из распакованного комплекта укажите новую папку рядом с ним. Родительский каталог должен существовать. Первая команда показывает план без записи.

```sh
python install.py install ../engineering-demo --dry-run
python install.py install ../engineering-demo
```

Откройте **engineering-demo** в Codex, ознакомьтесь с [правилами](AGENTS.md) и начните новый чат. Для работы ролей нужен клиент с поддержкой проектных субагентов. Попробуйте такой запрос.

> Возьми вторую задачу из examples/README.md. Поручи structural_engineer определить реакции опор, а independent_auditor отдельно пересчитать их по исходным данным. Покажи уравнения равновесия и сравни ответы. Если второй запуск недоступен, укажи это.

Установщик копирует компоненты по списку. Глобальная конфигурация, серверы MCP и программы CAD остаются без изменений. Сохраните исходный комплект той же версии для удаления.

```sh
python install.py uninstall ../engineering-demo --dry-run
python install.py uninstall ../engineering-demo
```

При изменении установленного файла удаление прервётся. Сохраните свои правки отдельно. Посторонние файлы и целевая папка останутся. Не изменяйте файлы параллельно с установкой или удалением. Автоматического отката при сбое диска нет.

## Как устроен проект

![Профили, навыки, справочные материалы и отдельные инструменты](docs/architecture.svg)

| Компонент | Что можно сделать |
|---|---|
| [Команда](.codex/agents) и [исходные роли](plugins/engineering-team/skills) | Разделить постановку задачи, расчёт и проверку между специалистами |
| [Методики](.agents/skills) | Проверить расчётную схему, МКЭ, соединения, результаты обследования или книгу Excel |
| [Adaptive Engineering Router](adaptive-engineering-router/route-guide.md) | Подбирать исполнителей и отслеживать завершение задач при наличии интеграции MCP |
| [Resource Optimizer](resource-optimizer) | Сравнить CSV и передать на разбор только изменённые строки |
| [Engineering Workspace](engineering-workspace) | Вести реестр документов, ревизий и контрольных сумм |
| [Research Toolkit](engineering-research-toolkit) | Найти публикации, проверить DOI и оформить карточку источника |

## Как меняется объём запроса

Для двух CSV по 1000 строк подсчитали входные токены с кодировкой o200k_base. При 10 изменённых строках локальная выборка сократила объём с 20 037 до 510 токенов. При изменении всех строк результат сравнения занял 46 050 токенов. [Методика и все три опыта](docs/benchmark.md) позволяют воспроизвести измерение. Стоимость сеанса и качество ответа модели не измерялись.

## Ограничения и участие

Дополнительные [библиотеки](requirements-optional.txt) нужны для отдельных форматов. Устанавливайте их в виртуальной среде. Инструменты для домашнего профиля и сбора метрик запускайте отдельно в тестовом окружении. Сетевой поиск предназначен для открытых запросов. Рабочие чертежи, ключи и журналы не прикладывайте к сообщениям об ошибках.

Тесты проверяют программные операции и учебные ответы. Проектные решения и применимость нормативов проверяет инженер. При [сообщении об ошибке](https://github.com/open-engineering-lab/codex-engineering-team/issues) укажите версию, команду, обезличенный пример и ожидаемый результат.

Независимый проект сообщества · [История выпусков](https://github.com/open-engineering-lab/codex-engineering-team/releases)
