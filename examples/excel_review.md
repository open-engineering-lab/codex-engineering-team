# Проверка двух редакций Excel

[English](#english) · [Задача в браузере](https://open-engineering-lab.github.io/codex-engineering-team/#excel)

Ведомость объёмов и смета содержат вымышленные данные. Они показывают, что проверить перед согласованием новой редакции. Книги коллег и заказчиков в проект не входят.

## Первый запуск

Из папки проекта с Python 3.11 или новее выполните команды ниже. Для установки openpyxl нужен доступ к пакету. Сама проверка работает локально без Excel и учётной записи Codex.

```sh
python -m pip install "openpyxl>=3.1"
python examples/excel_review.py demo cet-demo
```

Для повторного запуска укажите новое имя папки. Сравните показанные адреса с формулами в созданных книгах. Если Excel попросит сохранить изменения после пересчёта, закройте файл без сохранения.

### Что должно получиться

В папке появятся четыре файла. В каждой паре `-base.xlsx` содержит эталон, `-rev.xlsx` содержит изменения.

| Пара | Ячейка | Что изменилось | Как сверить |
|---|---|---|---|
| volumes | Volumes!E2 | Формулу заменили числом 5 | 10 × 3 × 0,2 = 6 м³ |
| volumes | Volumes!E3 | В формуле появилась ссылка #REF! | 8 × 2 × 0,25 = 4 м³. Общий объём 10 м³ |
| estimate | Estimate!D2 | Взяли цену из C3 вместо C2 | 6 × 5 000 = 30 000 ₽. По ошибочной цене вышло бы 36 000 ₽ |
| estimate | Estimate!D4 | Итог включает сам себя | Сумма D2 и D3 после исправления равна 30 000 + 24 000 = 54 000 ₽ |

Ожидайте `PASS: 6 expected findings across 4 cells.` Это четыре изменения формул и два дополнительных замечания, `BROKEN_REF` и `CYCLE`. Код `NO_CACHE` означает, что для формулы нет сохранённого результата. Он выводится отдельно и не влияет на статус. Демо возвращает 0 при совпадении с ожидаемым набором.

Проверьте отдельно смету. Ожидаемый код выхода 1, поскольку в новой редакции есть замечания.

```sh
python examples/excel_review.py check cet-demo/estimate-rev.xlsx --baseline cet-demo/estimate-base.xlsx
```

## Проверка своей книги

Сохраните копии обеих редакций в отдельной папке. Первым аргументом укажите текущую редакцию, после `--baseline` укажите согласованную. Замените пути в примере своими.

```sh
python examples/excel_review.py check "current.xlsx" --baseline "approved.xlsx"
```

Без эталона запустите `python examples/excel_review.py check "current.xlsx"`. Так нельзя установить, что в конкретной ячейке раньше была другая формула. Сопоставление по адресу имеет смысл при одинаковой структуре листов. После вставки строки проверьте, что сравниваются одни и те же позиции.

Код выхода `check` | Что делать
---|---
0 | Замечаний в пределах проверки нет. Отдельно сверьте исходные данные и единицы.
1 | Просмотрите указанные ячейки. Изменение формулы может быть обоснованным.
2 | Проверка не завершена. Уточните путь, формат книги и сообщения об ошибках.

Проверка не выполняет макросы, не обновляет внешние связи и не пересчитывает формулы. Она не подтверждает стоимость работ или правильность расчёта. Для проверки результата пересчитайте спорную строку независимо и сравните итог по разделу.

## English

Run the first two commands above from the extracted project with Python 3.11+. Use a fresh output directory each time. The demo creates synthetic workbook pairs. It needs neither Excel nor a Codex account.

Compare each `-rev.xlsx` with its `-base.xlsx`. In volumes, E2 is fixed at 5 instead of 6 m³ and E3 has a broken reference instead of 4 m³. In estimate, D2 uses the wrong rate and D4 sums itself. The corrected total is 6 × 5,000 + 4 × 6,000 = 54,000 RUB. Expect four formula changes plus a broken reference and a cycle. The demo passes when all six findings match. Missing cached results (NO_CACHE) are informational and excluded from exit status.

To review your own saved XLSX, run `python examples/excel_review.py check "current.xlsx" --baseline "approved.xlsx"`. Omit the baseline for a single-file scan. Compare like-for-like layouts. Inserted rows can shift addresses. Exit codes for `check` are 0 for no findings, 1 for findings to review and 2 for an incomplete check or error. Static checks do not recalculate formulas, refresh links or run macros. Review inputs, units and totals separately.

[Share a test result / Оставить отзыв](https://github.com/open-engineering-lab/codex-engineering-team/issues/new?template=field_test.md). Use only the demo cases. Не прикладывайте свои файлы, пути или журналы.
