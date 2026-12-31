# Contributing to Codex Engineering Team

English and Russian reports are welcome. Start with a [worked example](examples/README.md), a documentation correction or a small test for a case you can reproduce.

## Report a problem

Use [Issues](https://github.com/open-engineering-lab/codex-engineering-team/issues/new/choose) for reproducible bugs. Use fictional inputs. Remove client names, file paths, credentials, session logs and private drawings. Do not post sensitive security findings in a public issue.

Distinguish a Python failure from a model response. For Python, give the command, version, exit code and minimal output. For an agent response, give the role, a sanitized prompt, the expected units and a calculation that shows the discrepancy. Describe which tools actually ran.

## Check a change

Use a clean checkout and Python 3.11 on Windows to match [CI](.github/workflows/tests.yml). From the repository root, run the offline checks first.

```sh
python -X utf8 check.py
python -X utf8 examples/demo.py
python -X utf8 -m unittest test_install
```

For module changes, use a disposable environment. Install the optional dependencies and run the relevant suite from its own directory.

```sh
python -m pip install -r requirements-optional.txt
```

| Working directory | Command |
|---|---|
| adaptive-engineering-router | `python -m unittest discover` |
| resource-optimizer | `python -m unittest discover` |
| engineering-research-toolkit | `python -m unittest discover` |
| engineering-workspace/operations | `python -m unittest discover -s tests` |

If you edit a role, keep the matching TOML profile and source SKILL.md consistent. For an engineering example, state the assumptions and units and include a second way to check the answer. A test of the reference calculation does not establish how an agent will answer.

## Submit a pull request

Keep each change focused. Explain the original behavior, link the issue if one exists, list the commands you ran and identify anything you could not verify. Include a regression case for a bug fix. For changes to file handling, show what happens if a user has modified an installed file.

## По-русски

Можно писать по-русски. Для замечания к расчёту укажите исходные данные, единицы, ожидаемое значение и способ проверки. Для ошибки программы приложите минимальный пример и команду запуска. Используйте вымышленные данные. В описании правки перечислите выполненные проверки и оставшиеся ограничения.
