"""EW-11. Read-only catalog of shipped resources. No project search or writes."""
import argparse
from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import stat
import sys

_ROOT = Path(__file__).resolve().parent
_CORE = "engineering_calculations.py"
_CORE_SHA = "b3d8ddb84777b78a19b639d95b04340c792b468e617a3312bbb02d2e1cdce796"
_CORE_SIZE = 7587

_HEADER = """Проект / объект [заполнить]  
Обозначение документа и ревизия [заполнить]  
Автор и дата [заполнить]  
Статус документа [заполнить]
"""

_FORMS = {
    "report": ("Технический отчёт", """
## Задача и границы работ
[Цель, объект, проверяемые параметры, исключения.]

## Исходные данные
| Источник, ревизия и место в документе | Параметр | Значение | Единица |
|---|---|---|---|
| | | | |

## Методика
[Расчётная схема или порядок измерений, допущения и их влияние.]

## Результаты
| Показатель | Результат и единица | Критерий и основание | Отклонение |
|---|---|---|---|
| | | | |

## Выводы
[Что подтверждено, какие проверки остались, какие данные нужны.]
"""),
    "audit": ("Независимая проверка", """
Проверяющий и основание независимости [заполнить]  
Проверяемый файл, ревизия и SHA-256 [заполнить]

## Объём проверки
[Контрольные случаи, критерии, допуски и их обоснование.]

## Независимый расчёт
[Исходные данные и источники, схема, формулы, подстановка, размерности.]

| Параметр и единица | Исходный результат | Контрольный результат | Расхождение | Допуск |
|---|---|---|---|---|
| | | | | |

## Замечания и повторная проверка
| Место | Доказательство | Влияние | Исправленная ревизия | Результат проверки |
|---|---|---|---|---|
| | | | | |

## Заключение проверяющего
[Вывод в пределах проверки, открытые вопросы и исключения.]
"""),
    "article": ("Научная статья", """
Заглавие, авторы и организации [заполнить]

## Аннотация и ключевые слова
[Задача, метод, главный результат и область применимости.]

## Введение
[Что известно, на какие публикации опирается работа, исследовательский вопрос.]

## Материалы и методы
[Данные, единицы, оборудование, условия, воспроизводимый порядок обработки.]

## Результаты
[Наблюдения и оценки неопределённости со ссылками на таблицы и рисунки.]

## Обсуждение и выводы
[Интерпретация, сравнение с публикациями, ограничения и ответ на вопрос.]

## Данные и литература
[Доступность данных и кода, проверенные ссылки, сведения об источниках финансирования.]
"""),
    "experiment": ("Программа эксперимента", """
## Цель и критерий оценки
[Гипотеза, измеряемый эффект, точность и критерий принятия решения.]

## Образцы и оборудование
| Обозначение | Характеристика | Диапазон и единица | Сведения о калибровке |
|---|---|---|---|
| | | | |

## План серий
| Серия | Изменяемые факторы и уровни | Контрольные условия | Число повторов |
|---|---|---|---|
| | | | |

## Порядок проведения
[Подготовка, последовательность операций, меры безопасности и условия остановки.]

## Регистрация и обработка
[Формат первичных данных, частота измерений, обработка пропусков и оценка неопределённости.]
"""),
    "note": ("Пояснительная записка", """
## Основание и назначение
[Задание, его ревизия, объект, принятые требования и источники.]

## Исходные условия
[Геометрия, материалы, воздействия, единицы и ссылки на чертежи.]

## Принятые решения
[Описание конструкции, обоснование выбора и ограничения.]

## Расчётные обоснования
| Проверка | Схема и допущения | Ссылка на расчёт и ревизию | Результат и единица |
|---|---|---|---|
| | | | |

## Связанные документы
[Обозначения и ревизии чертежей и спецификаций, нерешённые вопросы.]
"""),
}


# Original blank OOXML packages. Keep the exact bytes across Python versions.
_PACKAGES = {
    "excel": (
        b"UEsDBBQAAAAIAPsBl13H3zDC3gAAADsBAAAPAAAAeGwvd29ya2Jvb2sueG1sjZAxTgMxFESvYv2etRMgRKv1pqGh5QaO"
        b"/TdrxfZf2U6yLQUVF+AYFKEMZ/DeCJEg0tLNjEajp2lWo3dsjzFZChJmlQCGQZOxYSNhl7ubJazaZqwPFLdroi0bvQup"
        b"HiX0OQ8150n36FWqaMAwetdR9CqniuKGpyGiMqlHzN7xuRAL7pUN8LN3TtOfYkF5lFDep5fptXyVYzlNb+WTlWP5KKeL"
        b"AXauPhkJM2CxtkbCsxZC3N4rs14qfbfQD/ALGP8DSF1nNT6S3nkM+UIY0alsKaTeDgkYbxt+peXXI9pvUEsDBBQAAAAI"
        b"APsBl13xMX415gEAAC4KAAANAAAAeGwvc3R5bGVzLnhtbN1Wy27bMBD8FYL3WpIfim1ECZwiAnrJJT30SkkrmcCSFEg6"
        b"kPv1BUXqkRRIkboF6uqi2QV3drSkBry97wSSF9CGK5nRZBFTArJUFZdNRk+2/rSl93e33d7YM8LzEcCSTqA0+y6jR2vb"
        b"fRSZ8giCmYVqQXYCa6UFs2ahdBOZVgOrjCsTGC3jOI0E45I6xlpJa0ipTtJmdD2m+mbfyQvDjCYJJZFLSCbApw6aM+yz"
        b"0bR+eBd+9ViehvJSodJEN0VG8/B8jPgnQa8Y43j9sNtdJjW5TGoApm/BEcfBbvxgOaJ7t8xa0DLniCTgr+cWMiqVhJEx"
        b"LP5lUaPZOVluPlxnFPLK62o+z783uVndbB4Hvln9H+NPd2n69/gfD/kq377PH0C/U4XSFehxrxI6JR1CqK3fe82bY4BW"
        b"tR4UylolPK44a5RkGDoPFCPsu5WA+Ox+42/1m5ZdTeRJ5MJ+qTIaU+KO0gA5YoCeKgS+0ZxyaDFj3/4ue1dPbS4jYG2L"
        b"56eTKEDnvTG5b/bZXMl5xBGn6KEnm+ID8kYKmEbGhoQzT8tL91+WIC3oYTZd/Z725P/Qvrw27csrnvvsvK+uTfvqirXP"
        b"zsz639QerHjmwr0rv7H5MU/cXSKjT04ovnbbuambPpxufnc/AFBLAwQUAAAACAD7AZdd3EBvGgYDAADQDQAAEwAAAHhs"
        b"L3RoZW1lL3RoZW1lMS54bWy9V9lymzAU/RWN3hsWm80Tkkkcu31Ip50mPyCDADVCeCQ5dv6+g9gEmNRZHOchWs6596B7"
        b"ObIvrw85Bc+YC1KwEFoXJgSYRUVMWBrCnUy++fD66hItZIZzDBjKcQiXGZLffz9CcMgpEwsUwkzK7cIwRJThHImLYovZ"
        b"IadJwXMkxUXBUyPmaE9YmlPDNk3XyBFhsI27ojjHTIpyIaL8ITqSrNyLn6zyn3gRS8rBM6Ih3BMWF/tHfJAQUCTkkvIQ"
        b"muoDgXF1abQsKifIGnGtPg2xZsRPtiLydNMyzZXtz60ug0JQOQau/PKvi6gQKIowq+XoYMtxTd9uwBqqGh6JHnjWbEDQ"
        b"MszGGQL31p73CQpVDefjB10HqzunT1CoauiMCDemfRvM+gSFqobuiDBf3Xj2qk9QqIwS9jSGu57vuw28xSQF/XEUH7iu"
        b"6d01+A5maK1WBWCy13i/koREWPVdjv4WfF0wqaqMJGFAvmxxgiIcwhtOEFXx0QIjbWOJKNlwAu5JmskaEIlXAcYgV07Y"
        b"+xO/krJN1sU39CNQB5LLyRcxIZQ+yBeK74WSJgpK4jWhVE0Uqy3ANltS3iTsAVOOurGoQ6UCbAsRQhNOxlK+QZis1lyv"
        b"edfRgu7yn0Vct7rVmgBaCCS7DdPR3KHNoGap0DWUuJN1eLMJHV26oY7ZiTrUk5wsxLfeLCR4VYihlYcSBlB5Nzjz2mRF"
        b"hCiOy4LVAXpl/ZQSB/OpJ7I/erQnlFhkKMZNXHNKyVSzdV34CUXWpHj+cSVBMCGkPKpzFNkY2wFl/RnYl/m95uneZRZb"
        b"LuQdElmFU1vtrcq0NIHpfEEauzyZ86UxhmeIkwRHcmKlm94LWUc5uv1RdDkpdhLzhyzegw3d8T8oDqHjWY4JQUyEbAoA"
        b"YsK79hl/q+jWEd1mqHby3ktb4dW4zamJVXKG0vvzWvEmXX/KdfV/1sC1puzWm34Tz3A/Btq9pPlH4L/VUyur/OxrU9eh"
        b"y5s02tmEvNmZjLbryq8z1GHLlh7bfB1Ts8HPpmbl6h9QSwMEFAAAAAgA+wGXXQ0euehlAAAAcwAAABQAAAB4bC9zaGFy"
        b"ZWRTdHJpbmdzLnhtbAXBUQrDIAwA0KtI/mfcPsaQ2p5F2rQKJhaTDY+/95ZtcnM/Glq7JHj6AI5k70eVK8HXzscHtnWZ"
        b"UdXc5CYaZ4JidkdE3QtxVt9vksnt7IOzqe/jQr0H5UMLkXHDVwhv5FwFHK5/UEsDBBQAAAAIAPsBl12ngZ4f5gMAAIQR"
        b"AAAYAAAAeGwvd29ya3NoZWV0cy9zaGVldDEueG1snZjNbttGFIVfZTD7mvq3I5gOEv60BbIIWqBdFF0w0sgiwh+BHFtq"
        b"V46DtIsGCFC06KKL9hHUwoKFJFJe4fKNihnJEpk5aumuBH6cc3nm3BEuyNOHszhilyLLwzSxefOowZlIBukwTM5tfiFH"
        b"n5zwh2ens/40zZ7nYyEkm8VRkvdnNh9LOelbVj4YizjIj9KJSGZxNEqzOJD5UZqdW/kkE8FQy+LIajUaPSsOwoSrgpp+"
        b"FYppXrli+TidfpqFwydhInKbNzhTj36Wps/V7c+HCinFJEgE++7LSRRKm3c4k+nkiRhJR0SRzR91OQsGMrwUT4NE2PxZ"
        b"KmUaq/uc5TKQwuajLP1eJJxZZ6dW6fnVq703X2/racaGYhRcRPKLdPqZCM/H0ubNrq4y6w/SSAsGacTiUMXJWRzM9O80"
        b"HMqxzdstzsbhcCgSvbXBRS7T+OvNvea+zEbe2spbO3mzdw95eytv7+Wde8g7W3lnJ2+d3EPe3cq7/+/pva28t3/6f0Zn"
        b"7Vuge+YGMlAXWTplmV6k2qVasBHvGqgP1ECtedTkLNeRSZvnMtN3Ls/oZ1rQDa3pPa2LF8V18ZrRsnhRvKI13dCq+Kl4"
        b"xeiG5rTaXCgrlxtDu9KPd6WtHXMAcwHzAPPLzNK7LG1WhSU3oR3ebEtX6Hy82T+KK1rTgt4W14yWjNb0F63pllY0L36k"
        b"Ba1oSQu13zW9LV7Se4WKa5qzb+iW5vSB1vROLVI5fQuj2D24FAVgLmAeYH6ZGVG0N1H0/i2Jti6wO4XaJGAOYC5gHmB+"
        b"mRkmO3X61dEVeka/aF5c0Vw1orgurmDiB6S/VZuKpM4B6a90Q0vd5h9ojoTuAeEv1XODpN4B6Z+0oL9pSbe0LN4goX9A"
        b"+Lv+u6rjTO/Ukf5QvKSVOuCVIkZXunW60tWPPK6cHcAcwFzAPMD8MjNc9uq47Jl/m8eAOYC5gHmA+WVmuDyu4/IYZAmY"
        b"A5gLmAeYX2aGy5M6Lk9AloA5gLmAeYD5ZWa4fFDH5QOQJWAOYC5gHmB+mRkum406NtUqI00EHQRdBD0E/Qo0zTZrmW2C"
        b"UBF0EHQR9BD0K9A0W2u8q1Vmsmj2Iugi6CHoV6Bptl3LbBslC6CDoIugh6BfgabZWoNYrTKTBdBB0EXQQ9CvQNNsrfmk"
        b"VpnJogmFoIugh6BfgabZWmNKrTKTRYMKQRdBD0G/Ak2ztaaVWmUmi+YVgi6CHoJ+BZpmaw0ttcpMFo0tBF0EPQT9CjTN"
        b"1ppdTTS8EHQQdBH0EPQr8M7s3SeAuxfIWGTnQn1Z0O+WuyuWiZHy2levYrrmx7daffVqsqlcLmKVPqic/QNQSwMEFAAA"
        b"AAAA/AGXXVBWjCAoAQAAKAEAAAsAAABfcmVscy8ucmVsc++7vzw/eG1sIHZlcnNpb249IjEuMCIgZW5jb2Rpbmc9InV0"
        b"Zi04Ij8+PFJlbGF0aW9uc2hpcHMgeG1sbnM9Imh0dHA6Ly9zY2hlbWFzLm9wZW54bWxmb3JtYXRzLm9yZy9wYWNrYWdl"
        b"LzIwMDYvcmVsYXRpb25zaGlwcyI+PFJlbGF0aW9uc2hpcCBUeXBlPSJodHRwOi8vc2NoZW1hcy5vcGVueG1sZm9ybWF0"
        b"cy5vcmcvb2ZmaWNlRG9jdW1lbnQvMjAwNi9yZWxhdGlvbnNoaXBzL29mZmljZURvY3VtZW50IiBUYXJnZXQ9Ii94bC93"
        b"b3JrYm9vay54bWwiIElkPSJSY2UyZDZhZTdiM2UyNDYxYiIgLz48L1JlbGF0aW9uc2hpcHM+UEsDBBQAAAAIAPwBl10C"
        b"3cTtEQEAAPICAAAaAAAAeGwvX3JlbHMvd29ya2Jvb2sueG1sLnJlbHO1kk1OwzAQRq9ieU/sJE6boqbdsGFbeoGJPU6i"
        b"+ieyXUjPxoIjcQUERShBLNh0M4tvpKc3n+b99W27n6whzxji4F1D84xTgk56Nbiuoeek72q6320PaCAN3sV+GCOZrHGx"
        b"oX1K4z1jUfZoIWZ+RDdZo32wkGLmQ8dGkCfokBWcr1iYM+iSSY6XEf9D9FoPEh+8PFt06Q8wi+liMFJyhNBhaiibzHeW"
        b"TdZQ8qgaelBKl3W1wbzYtELonBJ2M6HUo8Wlz1d0nfnMCiEvKlmptahbIer1La1iDwHVUwqD6363NV/N9HQFAgFa0XIl"
        b"ylzcUu/Fh1PsEdNS7Sf+PAAxzduTnPOyAtXWIMVKXttji8/dfQBQSwMEFAAAAAgA/AGXXY2C2akWAQAAUwMAABMAAABb"
        b"Q29udGVudF9UeXBlc10ueG1srZNBTsMwEEWvEnmLaqcsEEJJuwC2gAQXsJxJYtUeW55pSM/GgiNxBVQHRYCQItRuPJvx"
        b"e/8v5uPtvdqO3hUDJLIBa7GWpSgATWgsdrXYc7u6FttN9XKIQMXoHVIteuZ4oxSZHrwmGSLg6F0bktdMMqRORW12ugN1"
        b"WZZXygRkQF7xkSE21R20eu+4uB8ZcNKO3onidto7qmqhY3TWaLYB1YDNL8kqtK010ASz94AsKSbQDfUA7J3MU3pt8SKD"
        b"1Z/OBI7+J/1qJRO4vEO9jTQrHgdIyTZQPOnED9pDLdToFPHBAckzN8zQJTX34GF61ycHyJjFsr1O0DxzstidvfN39lKQ"
        b"15B2+SOpPE7v/zPMzJ+DqHwim09QSwECFAMUAAAACAD7AZddx98wwt4AAAA7AQAADwAAAAAAAAAAAAAApIEAAAAAeGwv"
        b"d29ya2Jvb2sueG1sUEsBAhQDFAAAAAgA+wGXXfExfjXmAQAALgoAAA0AAAAAAAAAAAAAAKSBCwEAAHhsL3N0eWxlcy54"
        b"bWxQSwECFAMUAAAACAD7AZdd3EBvGgYDAADQDQAAEwAAAAAAAAAAAAAApIEcAwAAeGwvdGhlbWUvdGhlbWUxLnhtbFBL"
        b"AQIUAxQAAAAIAPsBl10NHrnoZQAAAHMAAAAUAAAAAAAAAAAAAACkgVMGAAB4bC9zaGFyZWRTdHJpbmdzLnhtbFBLAQIU"
        b"AxQAAAAIAPsBl12ngZ4f5gMAAIQRAAAYAAAAAAAAAAAAAACkgeoGAAB4bC93b3Jrc2hlZXRzL3NoZWV0MS54bWxQSwEC"
        b"FAMUAAAAAAD8AZddUFaMICgBAAAoAQAACwAAAAAAAAAAAAAApIEGCwAAX3JlbHMvLnJlbHNQSwECFAMUAAAACAD8AZdd"
        b"At3E7REBAADyAgAAGgAAAAAAAAAAAAAApIFXDAAAeGwvX3JlbHMvd29ya2Jvb2sueG1sLnJlbHNQSwECFAMUAAAACAD8"
        b"AZddjYLZqRYBAABTAwAAEwAAAAAAAAAAAAAApIGgDQAAW0NvbnRlbnRfVHlwZXNdLnhtbFBLBQYAAAAACAAIAAMCAADn"
        b"DgAAAAA="
    ),
    "word": (
        b"UEsDBBQAAAAIAA4Cl11ruLGh/QAAAC0CAAATAAAAW0NvbnRlbnRfVHlwZXNdLnhtbK2Ru07DMBSGd57C8uKhShwYEEJJ"
        b"OnAZgaE8wJFzklj1TT5uad4eJy0dUIGF0f4v3y+7Xh+sYXuMpL1rxHVZCYZO+U67oRHvm+fiTjBK4Dow3mEjJiSxbq/q"
        b"zRSQWA47aviYUriXktSIFqj0AV1Weh8tpHyMgwygtjCgvKmqW6m8S+hSkeYO3taP2MPOJPZ0yNfLEB7REGcPR+PMajiE"
        b"YLSClHW5d903SnEilDm5eGjUgVbZwOVFwqz8DDjlXvPLRN0he4OYXsBml/zwsZOdVzubk+XvNRd2+r7XCs/5uS1Er5Ao"
        b"P7k15VmxoN3qrx2UJoP0/yuOvV94ufx2+wlQSwMEFAAAAAgADgKXXSvsLciyAAAAKgEAAAsAAABfcmVscy8ucmVsc43P"
        b"vQ7CIBAH8N2nICxMltbBGFPoYky6mvoABK6UWD4C+NG3l8FBjYPj3f3vd7m2e9gZ3SAm4x0jTVUTBE56ZZxm5Dwc1zuC"
        b"UhZOidk7YGSBRDq+ak8wi1x20mRCQgVxieEp57CnNMkJrEiVD+DKZPTRilzKqGkQ8iI00E1db2l8NzD/MFGvGI69ajAa"
        b"lgD/2H4cjYSDl1cLLv848ZUosogaMsN3HxVVr3ZVWEx5Sz9e5E9QSwMEFAAAAAgADgKXXa9ACRIQBAAAlAwAABEAAAB3"
        b"b3JkL2RvY3VtZW50LnhtbLVXTW/bRhC991cQvOhim6RkKA4ROQcHTnMoYNTtKeiBoiiJCMklyJVU9yQpsdMmQY3kEiAB"
        b"mvYf2IpVC3Kk/oXlP+qbJamPFHHkj0IAuTu78+a9mVmSunf/Z99T2k4UuyyoFIwNvaA4gc1qbtCoFH78YXd9q6DE3Apq"
        b"lscCp1I4cOLC/e1v7nXMGrNbvhNwBQhBbHZCu6I2OQ9NTYvtpuNb8Ybv2hGLWZ1v2MzXWL3u2o7WYVFNK+qGLkdhxGwn"
        b"jhFuxwraVqxmcD5bDc237HxY1PUtzN1ghvFfRix0AizWWeRbHNOoAY/oSStcB2Zocbfqei4/IKzyDKZdUVtRYGYY6zMe"
        b"5GOCgNn2vXwzu2xvSjS75R7RKiRTlwdZyiU9LXI8EGZB3HTDed6ui4bFZg5yqeAFsZ3Q2LxZ0R9EVge3OeAq9Gupk++l"
        b"zC9HNPQVKkIQM49VKCzHzJksNl/neqlZTG7jZrl9GLFWOEdzb4b2KHgyw8KD4CpYWY0WpcU3I7PftEIcIN82HzUCFllV"
        b"D4yQcYU6Ut3G06nKagd0D+kSycuevFU1usa/KB2zbXkVdbOowqLN1vm2eC9GSS/pK0lfDJNDMcH0OUY9MRZT8VFMlaSL"
        b"6a9iKJeOyZmnEPIaLscF4Ac4TLF9DFAxUjA+TV5k88fiXJyIf2C7kHD95NVPX0f8Q5zC4xweJ8SNPMVwTRITA4zPiZiM"
        b"dYYdfXFyxThhmoxwnx94Tp6qbx2L3gtGlrBsz4wSEjQB/ABhJJ2vqngs3mLvWb4f9PtSwOkcJTmGtYffS9Aekx4oVmR9"
        b"DrHrTEywMiSVU2TzqfhEuQDMS6l9lBwupUSMNm5X859ILtgh7DTjPskZQQAMI5JBfFZIxptljzUFirpUKTQb2UeUiS6W"
        b"B4iS9V7WTh+lPWvUdOWWlX6QFCbJMeiglZeOwEqlfoO0oLBJd032P0aftYuSCvy81NSxZwg6kFn4W/bz78lv0oNUw+F5"
        b"8poSdsuK/xKD5FgemskXu2wF3e8AME7Z0kOkS+WEjFEqF/KGyRHq9QxbxlBzJAtNqvPDgHhDjHuy2ODzKaswDvD/UONp"
        b"luixPGbEkB55F5Tna5xtcIXq2UkmURKf5MjRPLcX2HIkTtbSJp+mHSA7ok9PsORp0vsCm8t7fV7OaYolHwYX13zuLqbo"
        b"SiixY/O9CHXAl3bt+4qq67s75bulXTU37UVk1Mt6ubSTG/fhJK2lzbJRlu+1sLFPry58pBjGXfpG7ZhNjMtbpS1VSzd8"
        b"Z1EczvAtZRQ370gwt9Hk82mVcc78+dxz6gurTTSJAzZ3ijpN64zxhWmjxeVUT8PZzIthjUPLdtI90ow/Bw8jt0bYbuDs"
        b"udwGy1JZzxovzYYcpi9qbf5/YvtfUEsDBBQAAAAIAA4Cl10fHnz9sAAAABsBAAAcAAAAd29yZC9fcmVscy9kb2N1bWVu"
        b"dC54bWwucmVsc43PsQrCMBAG4N2nCFky2VQFEWnaRYSuUh8gpNc2mCYhd4p9ewMuCg6OP8f/HX/VPGfHHpDQBq/EpigF"
        b"A29Cb/2oxLU7rw+CIWnfaxc8KLEAiqZeVRdwmnIHJxuRZcSj4hNRPEqJZoJZYxEi+HwZQpo15ZhGGbW56RHktiz3Mn0a"
        b"vP4yWdsrntp+x1m3RPjHDsNgDZyCuc/g6ccLibQ4wCzqNAIp/s5FdrisK/m1qX4BUEsDBBQAAAAIAA4Cl10fAqaG5gEA"
        b"AE8EAAAPAAAAd29yZC9zdHlsZXMueG1snZLbbtswDIbv9xSGbnzV+NAtaY06RZctWIGiK4btARRZjrXqNFFOmj19KTk2"
        b"UGTYgt3YIkX+JD/q5vZFyWTHHQij67SY5WnCNTON0Ns6/fF9fXGVJuCpbqg0mtfpgUN6u3x3s6/AHySHBPM1VIrVpPPe"
        b"VlkGrOOKwsxYrvGyNU5Rj6bbZoq6595eMKMs9WIjpPCHrMzzOTnKuHNUTNsKxj8Z1iuufczPHJeoaDR0wsKotj9HbW9c"
        b"Y51hHABnVnLQU1ToSaZ4fyKkBHMGTOtnOMyxoyiF6UUeT0qSRLHqfquNoxvJa4JCZDmSS/aVP1j0Wuro1lHbEXQ1vKW9"
        b"9DUpghUD75uaPIaGZUzWVIXcHZWTOwv+X+s4VDzjNpsxJs/Xq/n15XqIsk8udmApw2kxhraeI/WizENBKXDHpFzMR+Nb"
        b"HxqnvTchP5sE3PG3NtpDkAEmRE3unMB+0O7uNEx2rAy/x47K8qgVRbLjmP8AM6H4wml4nMUJjG64SIqh3oYCb77qP6Hq"
        b"xZMTxuHjG2+v/4PhM+f2kb8M0cF4QF6QvcW74fjWAtI88h1poxUDTe8D5YednEr9nTMDjw8QBRX9adxH0QhyFv3N8F0N"
        b"/TEjjRsrFovLxYfPJ0u6Gj0reOs7Xdx4guUrUEsBAhQAFAAAAAgADgKXXWu4saH9AAAALQIAABMAAAAAAAAAAAAAAIAB"
        b"AAAAAFtDb250ZW50X1R5cGVzXS54bWxQSwECFAAUAAAACAAOApddK+wtyLIAAAAqAQAACwAAAAAAAAAAAAAAgAEuAQAA"
        b"X3JlbHMvLnJlbHNQSwECFAAUAAAACAAOApddr0AJEhAEAACUDAAAEQAAAAAAAAAAAAAAgAEJAgAAd29yZC9kb2N1bWVu"
        b"dC54bWxQSwECFAAUAAAACAAOApddHx58/bAAAAAbAQAAHAAAAAAAAAAAAAAAgAFIBgAAd29yZC9fcmVscy9kb2N1bWVu"
        b"dC54bWwucmVsc1BLAQIUABQAAAAIAA4Cl10fAqaG5gEAAE8EAAAPAAAAAAAAAAAAAACAATIHAAB3b3JkL3N0eWxlcy54"
        b"bWxQSwUGAAAAAAUABQBAAQAARQkAAAAA"
    ),
}
_BINARY_SHA = {
    "excel": "f100812e61abd8facef1bd3fc1d3d3e0dc6f67fd804e40d7aca33bdd20cb75a3",
    "word": "8bb982f8fccfdcdf994e390d2c5866ddabc330e0520001c7263f6d8382aecdff",
    "nanocad": "5f9436914ab4fa366b2021b0c9825460bf7d690341d41ad05646edd5ef253b53",
    "detail": "a281b0acc54c9b5c7a5b5aa720fc5ed73e5d01aa0cf04ee2e9f619279c506be8",
}


def _dxf(detail):
    """Deterministic ASCII DXF 2000. Handles 20-27 are reserved for geometry."""
    pairs = []

    def add(*fields):
        pairs.extend(map(str, fields))

    def table(name, handle, count):
        add(0, "TABLE", 2, name, 5, handle, 330, 0, 100, "AcDbSymbolTable", 70, count)

    def record(kind, handle, owner, subclass, name):
        add(0, kind, 5, handle, 330, owner, 100, "AcDbSymbolTableRecord",
            100, subclass, 2, name, 70, 0)

    def entity(kind, handle, owner, layer, subclass):
        add(0, kind, 5, handle, 330, owner, 100, "AcDbEntity", 8, layer, 100, subclass)

    add(0, "SECTION", 2, "HEADER", 9, "$ACADVER", 1, "AC1015",
        9, "$HANDSEED", 5, "28", 9, "$INSUNITS", 70, 4, 9, "$MEASUREMENT", 70, 1,
        0, "ENDSEC", 0, "SECTION", 2, "TABLES")
    table("LTYPE", 1, 3)
    for handle, name in enumerate(("ByBlock", "ByLayer", "Continuous"), 2):
        record("LTYPE", handle, 1, "AcDbLinetypeTableRecord", name)
        add(3, "Solid line" if handle == 4 else "", 72, 65, 73, 0, 40, 0)
    add(0, "ENDTAB")
    table("LAYER", 5, 4)
    layers = (("0", 7), ("OUTLINE", 7), ("HOLES", 3), ("REFERENCE", 8))
    for handle, (layer, color) in enumerate(layers, 6):
        record("LAYER", handle, 5, "AcDbLayerTableRecord", layer)
        add(62, color, 6, "Continuous", 390, "F")
    add(0, "ENDTAB")
    table("BLOCK_RECORD", "A", 2)
    spaces = (("*Model_Space", "B", "10", "11"), ("*Paper_Space", "C", "12", "13"))
    for space, owner, _, _ in spaces:
        record("BLOCK_RECORD", owner, "A", "AcDbBlockTableRecord", space)
    add(0, "ENDTAB", 0, "ENDSEC", 0, "SECTION", 2, "BLOCKS")
    for space, owner, start, end in spaces:
        entity("BLOCK", start, owner, "0", "AcDbBlockBegin")
        add(2, space, 70, 0, 10, 0, 20, 0, 30, 0, 3, space, 1, "")
        entity("ENDBLK", end, owner, "0", "AcDbBlockEnd")
    add(0, "ENDSEC", 0, "SECTION", 2, "ENTITIES")
    if detail:
        # Arbitrary geometry for CAD exchange only. No bolt or plate design.
        corners = [(0, 0), (120, 0), (120, 80), (0, 80)]
        for handle, ((x, y), (u, v)) in enumerate(zip(corners, corners[1:] + corners[:1]), 20):
            entity("LINE", handle, "B", "OUTLINE", "AcDbLine")
            add(10, x, 20, y, 30, 0, 11, u, 21, v, 31, 0)
        for handle, (x, y) in enumerate(((25, 20), (25, 60), (95, 20), (95, 60)), 24):
            entity("CIRCLE", handle, "B", "HOLES", "AcDbCircle")
            add(10, x, 20, y, 30, 0, 40, 6)
    add(0, "ENDSEC", 0, "SECTION", 2, "OBJECTS",
        0, "DICTIONARY", 5, "D", 330, 0, 100, "AcDbDictionary", 281, 1,
        3, "ACAD_PLOTSTYLENAME", 350, "E",
        0, "ACDBDICTIONARYWDFLT", 5, "E", 330, "D", 100, "AcDbDictionary", 281, 1,
        3, "Normal", 350, "F", 100, "AcDbDictionaryWithDefault", 340, "F",
        0, "ACDBPLACEHOLDER", 5, "F", 330, "E", 0, "ENDSEC", 0, "EOF")
    return ("\r\n".join(pairs) + "\r\n").encode("ascii")


@dataclass(frozen=True)
class _Entry:
    kind: str
    description: str
    scope: str
    format: str


_ENTRIES = {
    "excel": _Entry("excel", "Ведомость исходных данных Excel", "Параметры, единицы и источники", "XLSX"),
    "word": _Entry("word", "Лист технического решения Word", "Обоснование и согласование решения", "DOCX"),
    "nanocad": _Entry("nanocad", "Заготовка слоёв для импорта в nanoCAD",
                      "Обмен DXF 2000, мм. Без СПДС и оформления. Импорт в nanoCAD не проверен.", "DXF"),
    "detail": _Entry("cad_detail", "Пластина с четырьмя отверстиями",
                     "Учебный фрагмент узла DXF 2000, 1 ед. = 1 мм. Без расчёта и подбора крепежа.", "DXF"),
    "ew07": _Entry("algorithm", "Аналитические расчёты EW-07",
                   "Прямоугольное сечение, однопролётная балка, линия влияния момента. "
                   "Единицы СИ. Без проверки несущей способности.", "Python"),
    "report": _Entry("technical_report", "Форма технического отчёта", "Описание работ и результатов", "Markdown"),
    "audit": _Entry("independent_audit", "Форма независимого аудита", "Контрольный расчёт и замечания", "Markdown"),
    "article": _Entry("scientific_article", "Рукопись научной статьи", "Описание исследования до вёрстки", "Markdown"),
    "experiment": _Entry("experiment_program", "Программа эксперимента", "Планирование серий измерений", "Markdown"),
    "note": _Entry("explanatory_note", "Форма пояснительной записки", "Обоснование проектных решений", "Markdown"),
}
KINDS = tuple(sorted({entry.kind for entry in _ENTRIES.values()}))
STATUSES = ("draft", "accepted", "unverified")
AVAILABILITY = ("available", "missing", "unsafe", "changed", "unreadable")


def _core():
    """Read one fixed local file. Only return the exact accepted bytes."""
    path = _ROOT / _CORE
    try:
        info = path.lstat()
        flags = (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE |
                 0x40000 | 0x400000)  # RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                getattr(info, "st_file_attributes", 0) & flags or
                path.resolve(strict=True) != path):
            return "unsafe", None
        if info.st_size != _CORE_SIZE:
            return "changed", None
        with path.open("rb") as stream:
            raw = stream.read(_CORE_SIZE + 1)
    except FileNotFoundError:
        return "missing", None
    except (OSError, RuntimeError):
        return "unreadable", None
    if sha256(raw).hexdigest() != _CORE_SHA:
        return "changed", None
    return "available", raw


def _inspect(key):
    if not isinstance(key, str) or key not in _ENTRIES:
        raise ValueError("Неизвестный идентификатор карточки")
    entry = _ENTRIES[key]
    if key in _FORMS:
        title, body = _FORMS[key]
        raw = f"# {title}\n\n{_HEADER}{body}".encode("utf-8")
        version, status, source = "1.0", "draft", "builtin:" + key
        availability, digest = "available", sha256(raw).hexdigest()
    elif key == "ew07":
        availability, raw = _core()
        status = "accepted" if raw is not None else "unverified"
        version, source, digest = "0.5.0", _CORE, _CORE_SHA
    else:
        version = "1.1" if entry.format == "DXF" else "1.0"
        source, digest = "builtin:" + key, _BINARY_SHA[key]
        try:
            raw = (b64decode(_PACKAGES[key], validate=True) if key in _PACKAGES
                   else _dxf(detail=key == "detail"))
        except ValueError:
            raw = None
        if raw is None or sha256(raw).hexdigest() != digest:
            availability, status, raw = "changed", "unverified", None
        else:
            availability, status = "available", "draft"
    return {
        "id": key, "kind": entry.kind, "description": entry.description,
        "scope": entry.scope, "format": entry.format, "card_revision": "2" if entry.format == "DXF" else "1",
        "version": version, "status": status, "availability": availability,
        "source": source, "sha256": digest,
    }, raw


def show(key):
    """Inspect a card by exact ID. No paths or external manifests accepted."""
    return _inspect(key)[0]


def search(query="", *, kind=None, status=None, availability=None, version=None):
    """Combine exact filters and a case-insensitive substring. Sort by ID."""
    for value, choices in ((kind, KINDS), (status, STATUSES), (availability, AVAILABILITY)):
        if value is not None and value not in choices:
            raise ValueError("Неизвестное значение фильтра")
    if not isinstance(query, str) or (version is not None and not isinstance(version, str)):
        raise ValueError("Запрос и версия должны быть строками")
    needle = query.strip().casefold()
    result = []
    for key, entry in sorted(_ENTRIES.items()):
        if kind is not None and kind != entry.kind:
            continue
        if not any(needle in field.casefold() for field in
                   (key, entry.kind, entry.description, entry.scope, entry.format)):
            continue
        card = show(key)
        if all(val is None or val == card[name] for name, val in
               (("status", status), ("availability", availability), ("version", version))):
            result.append(card)
    return result


def read(key, *, version, sha256):
    """Return pinned bytes, never a path for subsequent unverified use."""
    card, raw = _inspect(key)
    if raw is None:
        raise ValueError("Материал недоступен: " + card["availability"])
    if version != card["version"] or sha256 != card["sha256"]:
        raise ValueError("Изменилась версия или контрольная сумма материала")
    return raw


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("query", nargs="?", default="")
    listing.add_argument("--kind", choices=KINDS)
    listing.add_argument("--status", choices=STATUSES)
    listing.add_argument("--availability", choices=AVAILABILITY)
    listing.add_argument("--version")
    commands.add_parser("show").add_argument("id")
    reader = commands.add_parser("read")
    reader.add_argument("id")
    reader.add_argument("--version", required=True)
    reader.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "read":
            raw = read(args.id, version=args.version, sha256=args.sha256)
            if args.id in _PACKAGES and sys.stdout.isatty():
                parser.error("Для двоичных форм используйте read() из Python")
            sys.stdout.buffer.write(raw)
            return
        if args.command == "show":
            result = show(args.id)
        else:
            result = search(args.query, kind=args.kind, status=args.status,
                            availability=args.availability, version=args.version)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
