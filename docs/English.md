# Codex Engineering Team v0.5.0

[Russian README](../README.md) · [Examples](../examples/README.md) · [Project rules](../AGENTS.md) · [MIT license](../LICENSE)

This community project provides Russian-language instructions and Python tools for civil and bridge engineering. You can inspect a project register or run the offline checks without a Codex account. To delegate work, you need a Codex client that supports project agents. Most prompts, reference notes and some diagnostic messages are in Russian.

## Review an Excel revision

[Try the browser challenge](https://open-engineering-lab.github.io/codex-engineering-team/#excel) or [generate and review two workbook revisions locally](../examples/excel_review.md#english). No Excel installation or Codex account required. The CLI uses openpyxl for static checks without recalculating formulas.

## First run

Extract the release archive, including the hidden `.agents` and `.codex` directories. Open a terminal in the directory containing `check.py`. Use Python 3.11 or later. On Windows you can substitute `py -3.11` for `python`.

```sh
python --version
python -X utf8 check.py
```

The offline check uses the standard library. It checks the role profiles, skills, manifests and Python syntax, then exercises a temporary workspace. A new register may show `REVIEW` because it has no engineering data yet. Look for the final `OK` line and a zero exit status. This check cannot verify a model, connect to a CAD session or approve a design.

You can open the extracted directory as a Codex project after reviewing [AGENTS.md](../AGENTS.md). To keep an untouched source copy, install into a separate, new and empty directory. The commands below use a sibling directory named `engineering-demo`. Replace that path consistently if needed.

```sh
python -X utf8 install.py install ../engineering-demo --dry-run
python -X utf8 install.py install ../engineering-demo
```

Open the target as the project root. The root installer makes a local copy without changing your global Codex profile. Keep existing projects and your home directory out of the target. The individual modules have separate setup procedures that can change global settings. Skip those procedures for this walkthrough.

To remove the copy, save your work elsewhere first. Return to the original release directory, preview the operation and check the target path before proceeding.

```sh
python -X utf8 install.py uninstall ../engineering-demo --dry-run
python -X utf8 install.py uninstall ../engineering-demo
```

## Six modules

| Module | When to use it | Entry point |
| --- | --- | --- |
| Engineering Team | Assign responsibilities and define what each reviewer must return. | [15 project profiles](../.codex/agents) and [role instructions](../plugins/engineering-team/skills) |
| Engineering skills | Select a technical method for the current question. | [10 specialist guides](../.agents/skills) |
| Adaptive Engineering Router | Choose among available models, reserve a slot and record the outcome of delegated work. | [Routing protocol](../adaptive-engineering-router/route-guide.md) |
| Resource Optimizer | Extract relevant file content, compare revisions and inspect local usage observations. | [Module guide](../resource-optimizer/README.md) |
| Engineering Workspace | Track documents, revisions and file hashes in a local register. | [Workspace CLI](../engineering-workspace/ew.py) |
| Engineering Research Toolkit | Look up publications, check DOI metadata and prepare source records. | [Research guide](../engineering-research-toolkit/README.md) |

The ten guides cover bridge inspection, hybrid CFRP structures, creep, shrinkage and temperature effects, engineering spreadsheets, scientific research, fatigue and low-temperature resistance, finite element verification, high-strength bolted connections, steel-concrete composite bridges and structural optimization.

## Choosing a reviewer

Use the profile identifiers below in a delegation request. For a simple question, work directly. For a multidisciplinary review, ask the team lead to define independent tasks and acceptance criteria. Give each editable file a single owner.

| Profile | Responsibility |
| --- | --- |
| `team_lead` | Define scope, sequence tasks and coordinate handoffs. |
| `chief_engineer` | Choose the method and resolve conflicting assumptions. |
| `bridge_loads_engineer` | Determine bridge loads, influence lines, load effects and combinations. |
| `structural_engineer` | Check resistance, stability and deflections. |
| `steel_connections_engineer` | Check bolts, welds, net sections and splices. |
| `geotechnical_engineer` | Interpret soil data and assess foundations and settlement. |
| `numerical_modeling_engineer` | Review boundary conditions, mesh convergence and model sensitivity. |
| `autocad_engineer` | Check drawing geometry, dimensions, layers and coordinates. |
| `robur_engineer` | Review road and railway alignments, profiles and quantities. |
| `excel_engineer` | Trace workbook formulas, links and macros. |
| `engineering_developer` | Build reproducible scripts and regression tests. |
| `standards_expert` | Verify applicable editions, clauses and factors. |
| `project_configuration_manager` | Reconcile revisions and check deliverable completeness. |
| `independent_auditor` | Recalculate critical results independently from the inputs. |
| `technical_writer` | Prepare reports from verified results and identify open questions. |

Try a synthetic request before using project data.

> Review a simply supported beam with a 6 m span and a vertical 12 kN point load at midspan. Ignore self-weight. Ask structural_engineer for the reactions and peak bending moment. Ask independent_auditor to derive both from the original inputs. Show units, equilibrium checks and any discrepancy. Exclude design code checks. Report which agents actually ran.

For this example, each support reaction is 12/2 = 6 kN upward. The maximum sagging moment is 6 × 3 = 18 kN·m. If delegation is unavailable, label any local check accordingly. See the [worked examples](../examples/README.md) for additional exercises.

## Command-line tools

Run the following commands from the repository root. Start with an unused directory for the workspace exercise.

```sh
mkdir demo
python -X utf8 engineering-workspace/ew.py init demo --name Demo
python -X utf8 engineering-workspace/ew.py status demo
python -X utf8 engineering-workspace/ew.py check demo
```

The register lives in `demo/.engineering/project.json`. Record the source, units and revision of each input. A matching file hash confirms file identity. Engineering acceptance requires a separate review.

```sh
python -X utf8 engineering-workspace/ew.py --help
python -X utf8 adaptive-engineering-router/router.py --help
python -X utf8 resource-optimizer/optimizer.py --help
python -X utf8 engineering-research-toolkit/toolkit.py --help
python -X utf8 engineering-research-toolkit/toolkit.py verify --help
```

* **Routing.** Live integration requires a compatible Codex CLI and separately configured MCP connection. Check inventory first. A reservation still needs launch authorization, a native launch and confirmation of the actual thread. Record the verified outcome with `finish`. For independent stages use `route_batch` and `finish_batch`.
* **File processing.** Use a dedicated virtual environment for optional readers. Run `python -m venv .venv`, activate it, then run `python -m pip install -r requirements-optional.txt`. Check the [dependency list](../requirements-optional.txt) for Excel, DXF, PDF and Word support. Local extraction cannot confirm live workbook recalculation or native drawing behavior.
* **Research.** Use public identifiers only. Inspect the output path and the `--allow-public-query` option before making network requests. Verify the full source and applicable edition before relying on a citation. Search leads alone cannot establish compliance.

## Reproduce the token comparison

In an activated virtual environment, run these commands from the repository root.

```sh
python -m pip install tiktoken==0.12.0
python -X utf8 benchmark.py
```

The first run may need network access to download the vocabulary for `o200k_base`. The benchmark compares the tokens in two complete CSV inputs with the tokens in the JSON returned by `compare_csv` when 1%, 10% and 100% of rows change. Compare each case separately. The result depends on the data and output format. It does not measure billed tokens, quota savings, engineering accuracy or total conversation cost.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Python cannot find a script | Return to the folder containing the root README and check the interpreter version. |
| Missing profiles or skills | Verify that extraction preserved both hidden directories. Reopen the project root in a fresh session. |
| Installer refuses the target | Check the preview, choose a fresh sibling directory and leave existing files intact. |
| A reader fails to import | Check that the active interpreter matches the one used for `python -m pip`. |
| The benchmark cannot load its encoding | Check access to the vocabulary download or use a previously populated tokenizer cache. The offline check remains available. |
| A desktop tool is unavailable | Record the file or export actually inspected and list the checks that still need the native application. |
| Routing cannot confirm a launch | Inspect the native thread and the [recovery guide](../adaptive-engineering-router/RECOVERY.md) before retrying. |

External applications, MCP servers and credentials are separate prerequisites for the features that use them. Keep project files, logs, access keys and client names private. For a bug report, include the release version, exact command, sanitized input and expected and actual behavior. A qualified engineer must review all results before use in design or construction.


## Explore version 0.5.0

Open [beam.html](../examples/beam.html) locally in your browser after extracting the ZIP. Move the load to midspan. Both reactions should read 12 kN and the peak bending moment should be 48 kN·m. Reset to compare with example 2. Run `python examples/structures.py` for cantilever deflection and a two-bar suspension. These examples use idealized linear elastic models.

Use `python setup_gui.py` with Tkinter, switch to English, select a fresh folder, preview and install. Keep the original release for removal. Use `python doctor.py` to inspect the source or `python doctor.py ../engineering-demo` to check an installation. Optional packages are reported separately. Do not overwrite older installations.

Install `tiktoken==0.12.0` and run `python select_format.py A.csv B.csv` for comma-delimited UTF-8 files with unique id values and a mass_kg column. The first run may fetch the tokenizer vocabulary. Counts go to stderr and the shortest eligible prompt goes to stdout. Use `--mass-only` only when other column changes do not matter. Review the output before sharing.

[Read the pilot comparison](comparison.md) or [report your first run](https://github.com/open-engineering-lab/codex-engineering-team/issues/new?template=field_test.md).


## Windows installer and interactive examples

Visit the [bilingual demo](https://open-engineering-lab.github.io/codex-engineering-team/) or open docs/index.html locally. Download CET-Setup-0.5.0.exe from the [release](https://github.com/open-engineering-lab/codex-engineering-team/releases/tag/v0.5.0). It is unsigned. Verify the SHA-256 digest before running it. Select a new empty folder and preview the installation. Keep the installer for removal. The wizard includes its own runtime. Installed Python scripts still require Python 3.11 or later.

[Review trial](team-trial.md) · [Build instructions](windows.md)
