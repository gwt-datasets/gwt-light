# GWT-Light

> A reduced subset of GWT-Verified with the same snapshot properties, selected to retain diversity across repositories, languages, and BDD scenario structures.

GWT-Light generates a compact dataset of **Behavior-Driven Development (BDD) scenario snapshots** from [GWT-Verified](https://github.com/gwt-datasets/gwt-verified). It selects repositories and scenarios using a coverage-based sampling strategy, making the corpus smaller while retaining a broad range of BDD structures.

Each selected entry keeps the original snapshot fields and values: feature content, scenario identity, step definitions, linked system code, execution commands, and snapshot metadata. The generator writes these records in their original input order. It derives selection metrics separately and serializes the original JSON objects into the output.

**Current BDD run:** 713 → 171 snapshots · 27 → 20 repositories · **76.02% fewer entries** · **96.30% of reachable repository coverage**.

[Quick start](#quick-start) · [Source paper](#source-paper) · [How it works](#how-it-works) · [Metrics](#bdd-metrics) · [Results](#reference-results) · [Configuration](#configuration)

## What it generates

| Artifact | Contents |
| --- | --- |
| `output/GWT-Light.jsonl` | Selected GWT-Verified snapshots, one JSON object per line, with their original schema and values. |
| `output/GWT-Light-Summary.json` | Input paths, sampling configuration, coverage statistics, entry budget, language distributions, scenario matching diagnostics, and repository quotas. |

The same snapshot properties are preserved by selecting complete input records. The generator does not execute the stored commands or repeat the upstream verification process.

## Source paper

The sampling methodology is inspired by **Meiyappan Nagappan, Thomas Zimmermann, and Christian Bird (2013), _Diversity in Software Engineering Research_**, published at **ESEC/FSE 2013**, pp. 466–476. The paper introduces sample coverage and algorithms for choosing projects that increase it. See the [publication page](https://www.microsoft.com/en-us/research/publication/diversity-in-software-engineering-research/) and [DOI: 10.1145/2491411.2491415](https://doi.org/10.1145/2491411.2491415).

GWT-Light adapts this idea to BDD snapshots. Its BDD dimensions, dynamic entry budget, repository quotas, and scenario-level ranking are choices implemented in this repository. **GWT-Verified is the source dataset; the paper is the methodological foundation for sampling.**

<details>
<summary>BibTeX</summary>

```bibtex
@inproceedings{nagappan2013diversity,
  author    = {Meiyappan Nagappan and Thomas Zimmermann and Christian Bird},
  title     = {Diversity in Software Engineering Research},
  booktitle = {Proceedings of the 2013 9th Joint Meeting on Foundations of Software Engineering},
  series    = {ESEC/FSE 2013},
  year      = {2013},
  pages     = {466--476},
  publisher = {ACM},
  doi       = {10.1145/2491411.2491415}
}
```

</details>

## Quick start

Use **Python 3.10 or newer**. The generator uses only the Python standard library; Make is optional.

Place the input artifacts in `data/`:

| Input | Description |
| --- | --- |
| `data/GWT-Verified.jsonl` | Source dataset, with one BDD scenario snapshot per line. |
| `data/analysis_results.json` | Repository metadata, including language, CI/CD presence, file counts, commits, and contributors. |

These inputs and generated outputs are ignored by Git. Supply the input artifacts before running the generator. Every snapshot's `repository` identifier must match a repository identifier derived from the basename of `results[].local_path` in the analysis file.

From the repository root, run:

```bash
make run
```

The equivalent alias is `make light-dataset`. Both use the **BDD profile**, compare repositories within the input dataset, and target **95% of reachable coverage**.

Without Make:

```bash
python3 src/main.py \
  --metric-profile bdd \
  --dataset-path data/GWT-Verified.jsonl \
  --analysis-path data/analysis_results.json \
  --universe-scope dataset \
  --output-path output/GWT-Light.jsonl \
  --summary-path output/GWT-Light-Summary.json
```

To use different input locations:

```bash
make run \
  DATASET_PATH=/path/to/GWT-Verified.jsonl \
  ANALYSIS_PATH=/path/to/analysis_results.json
```

The output paths are created automatically, and existing output files at those paths are replaced.

## Snapshot format

The output retains the source records, including the following fields in the current input:

| Fields | Preserved information |
| --- | --- |
| `repository`, `repo_path`, `language` | Repository identity, recorded path, and language. |
| `feature_file`, `feature_content`, `scenario_name` | Gherkin file path, content, and scenario identity. |
| `step_definitions_files`, `step_definition_matches` | Step implementation files and their recorded matches. |
| `system_code_files` | System code associated with the snapshot. |
| `snapshot_step_definition_file`, `snapshot_path` | Snapshot-specific implementation and path metadata. |
| `commands` | Recorded execution commands. |

Additional fields in an input record are also preserved. JSON whitespace and escaping may change during serialization; parsed field values remain unchanged.

For example, inspect the generated dataset with:

```python
import json

with open("output/GWT-Light.jsonl", encoding="utf-8") as snapshots:
    for line in snapshots:
        snapshot = json.loads(line)
        print(snapshot["repository"], snapshot["scenario_name"])
```

## How it works

The generator first selects repositories that add coverage in the configured metric space. It then derives an entry budget, assigns quotas, and selects scenarios within each repository.

```mermaid
flowchart TD
    A["GWT-Verified.jsonl"] --> B["Match scenario blocks and extract BDD metrics"]
    C["analysis_results.json"] --> D["Combine repository metadata and BDD aggregates"]
    B --> D
    D --> E["Build repository similarity neighborhoods"]
    E --> F["Select repositories by marginal coverage gain"]
    F --> G{"Reachable coverage target met?"}
    G -->|No| F
    G -->|Yes| H["Derive the entry budget"]
    H --> I["Allocate repository quotas"]
    B --> J["Rank scenarios within each selected repository"]
    I --> J
    J --> K["Restore original input order"]
    K --> L["GWT-Light.jsonl"]
    K --> M["GWT-Light-Summary.json"]
```

### 1. Match each snapshot to its scenario

The generator locates `scenario_name` inside `feature_content` to measure the target scenario. It tries, in order:

1. An exact name match after whitespace normalization.
2. A pattern match that allows `<placeholders>` in scenario names.
3. The only scenario in the feature file, if there is exactly one.
4. The closest name using a similarity threshold of `0.6`.
5. The entire feature file if no scenario can be identified.

The summary records the matching mode for every entry as aggregate counts. In the reference run, all input and selected snapshots matched either exactly or through an outline pattern.

### 2. Extract BDD structure

The generator counts `Given`, `When`, and `Then` steps and assigns each `And` or `But` to the preceding primary phase:

```gherkin
Scenario: Successful login
  Given a registered user exists
  And the password is correct
  When the user signs in
  Then the response status is 200
  And an access token is returned
```

This scenario has **5 steps**: **2 effective Given**, **1 effective When**, and **2 effective Then** steps. A leading `And` or `But` without a preceding primary phase contributes only to the total step count.

Metrics also describe feature directories, linked files, and the presence of `Background`, `Scenario Outline`, docstrings, tables, and `Examples`. Repository metrics aggregate these observations across snapshots.

### 3. Select repositories by coverage

The **universe** is the set of repositories against which coverage is measured. The **space** is the configured set of numeric and categorical dimensions. The **configuration** specifies how similarity is evaluated.

Categorical values must match exactly. Numeric values are compared in log space, with a default threshold of `0.5`:

```text
similar_categorical(x, y, d) = (x[d] == y[d])
similar_numeric(x, y, d) =
    abs(log10(max(x[d], 1)) - log10(max(y[d], 1))) <= threshold
```

Two items are similar only when **all configured dimensions** satisfy their similarity rules. Numeric values below one are clamped to one; missing or nonnumeric values passed through numeric normalization also become one.

For a repository `r`, its neighborhood `N(r)` contains all similar repositories in the universe `U`. Only repositories present in the input JSONL are candidates `C`:

```text
Covered(S) = union of N(r) for selected repositories r in S
Reachable  = union of N(r) for candidate repositories r in C

coverage(S)           = |Covered(S)| / |U|
reachable_coverage(S) = |Covered(S)| / |Reachable|

gain(r) = |N(r) - Covered(S)|
```

At each iteration, the generator chooses the repository with the largest gain, breaking ties by sorted repository identifier. It stops when the selected sample reaches the requested fraction of reachable coverage, **0.95 by default**.

With the BDD profile and dataset universe, each candidate covers itself, so the entire universe is reachable. With the generic profile and a broader analysis universe, some repositories may be unreachable from the available snapshots.

**Coverage here measures repository similarity under the chosen dimensions.** It is separate from source-code coverage, test pass rates, and the fraction of scenarios retained.

### 4. Derive the entry budget

Let `c_i` be the available snapshot count for selected repository `i`, and `m` the number of selected repositories:

```text
p_i   = c_i / sum(c_j)
n_eff = 1 / sum(p_i^2)

B_raw = ceil(sum(c_i) * n_eff / m)
B     = min(max(B_raw, m), sum(c_i))
```

The effective repository count, `n_eff`, reflects how concentrated the entries are. More concentration lowers the budget relative to the available pool. If `--max-entries` is supplied, the final budget is also capped at that value.

For the reference run, **689 eligible entries**, **20 selected repositories**, and **n_eff = 4.9361** produce a budget of **171 snapshots**.

### 5. Allocate repository quotas

Each selected repository initially receives one entry, subject to the budget. Remaining slots are assigned using coverage gain and repository size:

```text
weight_i         = gain_i * sqrt(c_i)
next_slot_score  = weight_i / sqrt(quota_i + 1)
```

The next slot goes to the repository with the highest score and remaining entries. The denominator reduces its priority as its quota grows. Ties follow repository selection order.

If a hard cap is smaller than the number of selected repositories, only the first repositories in the ranking receive entries. In that case, the summary's coverage scores still describe the repository selection before quota trimming; they can overstate the coverage represented in the final JSONL.

### 6. Rank scenarios and write the subset

Within each selected repository, the generator applies the same neighborhood and marginal coverage logic to scenario metrics. Greedy ties use sorted entry identifiers.

Once no remaining scenario adds coverage, leftover entries are ordered by:

1. Longer matched scenario text.
2. More step definition files.
3. More linked system code files.
4. Earlier position in the original JSONL.

The first entries up to each repository's quota are selected. All selected records are then restored to their original input order and written alongside the summary.

## BDD metrics

### Repository dimensions

Numeric metrics summarize snapshots grouped by repository. Categorical metrics come from the analysis metadata.

| Dimension | Type | Definition and purpose |
| --- | --- | --- |
| `language` | Categorical | Repository language/ecosystem; distinguishes Java, Node.js, Ruby, and other input values. |
| `has_cicd` | Categorical | Boolean from `cicd.has_cicd`; distinguishes explicit automation infrastructure. |
| `scenario_count` | Numeric | Number of snapshot entries; captures corpus size. |
| `unique_feature_files_count` | Numeric | Distinct nonempty `feature_file` paths; captures feature-file breadth. |
| `unique_step_definition_files_count` | Numeric | Distinct nonempty paths in `step_definitions_files`; captures implementation breadth. |
| `avg_steps_per_scenario` | Numeric | Mean step count; describes scenario length. |
| `avg_effective_given_per_scenario` | Numeric | Mean effective setup/context steps. |
| `avg_effective_when_per_scenario` | Numeric | Mean effective action steps. |
| `avg_effective_then_per_scenario` | Numeric | Mean effective verification steps. |
| `background_ratio_pct` | Numeric | Percentage of snapshots whose feature has a detected background. |
| `scenario_outline_ratio_pct` | Numeric | Percentage matched to a `Scenario Outline`. |
| `docstring_ratio_pct` | Numeric | Percentage with a detected triple-double-quoted docstring. |
| `datatable_ratio_pct` | Numeric | Percentage with a detected pipe-prefixed table row. |

For example, 4 outline snapshots out of 10 produce `scenario_outline_ratio_pct = 40`. If those 10 snapshots contain 35 steps, `avg_steps_per_scenario = 3.5`.

### Scenario dimensions

| Dimension | Type | Definition and purpose |
| --- | --- | --- |
| `feature_directory` | Categorical | Parent directory of `feature_file`; distinguishes modules or feature areas. |
| `has_background` | Categorical | Whether the parser detects a background in the feature. |
| `is_scenario_outline` | Categorical | Whether the matched header is `Scenario Outline:`. |
| `has_docstring` | Categorical | Whether the matched text contains `"""`. |
| `has_datatable` | Categorical | Whether the matched text contains a line beginning with a pipe character, allowing leading whitespace. |
| `has_examples` | Categorical | Whether the matched text contains `Examples:`. |
| `step_count` | Numeric | Lines beginning with `Given`, `When`, `Then`, `And`, or `But`. |
| `effective_given_count` | Numeric | `Given` steps plus their `And`/`But` continuations. |
| `effective_when_count` | Numeric | `When` steps plus their `And`/`But` continuations. |
| `effective_then_count` | Numeric | `Then` steps plus their `And`/`But` continuations. |
| `step_definition_count` | Numeric | Number of associated step definition files, normalized to at least one. |
| `system_code_file_count` | Numeric | Number of associated system code files, normalized to at least one. |

Step counts come from the matched scenario block; background steps are not added to those counts. Table detection also matches rows in `Examples` blocks. These metrics use lightweight regular expressions for English Gherkin, rather than a full Gherkin parser.

## Reference results

These values correspond to the local input artifacts and the BDD configuration used by `make run`. Regenerate the summary when inputs or settings change.

| Metric | GWT-Verified input | GWT-Light output |
| --- | ---: | ---: |
| Scenario snapshots | 713 | 171 |
| Repositories represented | 27 | 20 |
| Average snapshots per repository | 26.41 | 8.55 |

| Selection measure | Value |
| --- | ---: |
| Entry reduction | 76.02% |
| Repository reduction | 25.93% |
| Repository universe | 27 |
| Reachable repositories | 27 |
| Repositories covered by the selected sample | 26 |
| Reachable coverage retained | 96.30% |
| Coverage target | 95.00% |
| Entries available after repository selection | 689 |
| Effective repository count | 4.9361 |
| Final entry budget | 171 |

The **20 selected repositories cover 26 of the 27 repositories** under the configured similarity rules. This score describes repository selection; scenario quotas and ranking determine which individual snapshots are retained.

### Language distribution

| Language/ecosystem | GWT-Verified input | GWT-Light output |
| --- | ---: | ---: |
| Java | 168 | 44 |
| Node.js | 177 | 38 |
| Ruby | 368 | 89 |
| **Total** | **713** | **171** |

### Scenario matching

| Matching mode | GWT-Verified input | GWT-Light output |
| --- | ---: | ---: |
| Exact name | 703 | 169 |
| Outline pattern | 10 | 2 |
| Fuzzy or fallback matching | 0 | 0 |

<details>
<summary>Repository selection order and quotas</summary>

Coverage gain is the number of previously uncovered repositories added at that selection step.

| Repository | Language | Coverage gain | Available snapshots | Selected snapshots |
| --- | --- | ---: | ---: | ---: |
| `adinizs/httparty-circleci` | Ruby | 3 | 2 | 2 |
| `ahsanasha/OrangeHrmLive` | Java | 3 | 2 | 2 |
| `sritaj/Automation_FW_API_RestAssured` | Java | 2 | 3 | 3 |
| `underc0delabs/Autoc0de-Hybrid` | Java | 2 | 3 | 3 |
| `Abdujilil/ZeroBank` | Java | 1 | 33 | 8 |
| `AgileVentures/LocalSupport` | Ruby | 1 | 25 | 6 |
| `AgileVentures/WebsiteOne` | Ruby | 1 | 284 | 71 |
| `Arc-E-Tect/arc-e-tect_phonebook` | Java | 1 | 24 | 6 |
| `benweese/Java_Automation` | Java | 1 | 13 | 3 |
| `briandunn/flatware` | Ruby | 1 | 15 | 3 |
| `Comcast/zucchini` | Java | 1 | 20 | 5 |
| `connor-hitchcock/Leftovers-The-Ecommerce-Food-Web-App` | Java | 1 | 32 | 7 |
| `gowda/todomvc.feature` | Ruby | 1 | 28 | 6 |
| `qavajs/console-formatter` | Node.js | 1 | 10 | 2 |
| `qavajs/html-formatter` | Node.js | 1 | 20 | 4 |
| `SuffolkLITLab/ALKiln` | Node.js | 1 | 80 | 19 |
| `tassioplima/pokedex_api` | Ruby | 1 | 7 | 1 |
| `TheKiddos/faith` | Java | 1 | 17 | 4 |
| `vinjatovix/ts-api` | Node.js | 1 | 56 | 13 |
| `znsio/teswiz` | Java | 1 | 15 | 3 |

</details>

## Configuration

`make run` selects the BDD profile explicitly. The standalone Python CLI defaults to `generic` and the legacy input filename `data/GivenWhenThenVerified.jsonl`, so pass `--metric-profile` and `--dataset-path` explicitly when invoking it directly.

| Option | Default | Purpose |
| --- | --- | --- |
| `--metric-profile` | `generic` in the CLI; `bdd` in Make | Select the metric preset. |
| `--universe-scope` | `dataset` for BDD; `analysis` for generic | Compare against input repositories or all analysis repositories. |
| `--reachable-coverage-target` | `0.95` | Repository selection stopping threshold. |
| `--numeric-threshold` | `0.5` | Log-scale similarity tolerance. |
| `--max-entries` | No hard cap | Limit the dynamically derived budget. |
| `--dataset-path`, `--analysis-path` | See quick start and CLI note above | Choose input artifacts. |
| `--output-path`, `--summary-path` | Files in `output/` | Choose output locations. |
| `--repo-numeric-dims`, `--repo-categorical-dims` | Profile-specific | Override repository dimensions with comma-separated names. |
| `--entry-numeric-dims`, `--entry-categorical-dims` | Profile-specific | Override scenario dimensions with comma-separated names. |

BDD repository metrics are derived only for repositories in the input JSONL. Use the dataset universe with the BDD preset; an analysis universe containing other repositories lacks those dimensions and fails validation.

For example, cap the BDD output at 150 snapshots while retaining the other defaults:

```bash
python3 src/main.py \
  --metric-profile bdd \
  --dataset-path data/GWT-Verified.jsonl \
  --max-entries 150 \
  --output-path output/GWT-Light-capped.jsonl \
  --summary-path output/GWT-Light-capped-Summary.json
```

### Generic profile

The generic preset measures broader project characteristics against all repositories in the analysis file by default. It uses the same selection, budget, and quota logic.

| Level | Categorical dimensions | Numeric dimensions |
| --- | --- | --- |
| Repository | `language`, `has_cicd` | `total_feature_files`, `total_language_files`, `total_commits`, `total_contributors` |
| Scenario | `feature_directory` | `feature_content_length`, `step_definition_count`, `system_code_file_count`, `command_count` |

Here, `feature_content_length` measures the entire stored feature text, while `command_count` counts recorded commands. Counts and lengths are normalized to at least one for numeric comparison. Repository metrics come from the analysis metadata.

```bash
python3 src/main.py \
  --metric-profile generic \
  --dataset-path data/GWT-Verified.jsonl \
  --universe-scope analysis \
  --output-path output/GWT-Light-generic.jsonl \
  --summary-path output/GWT-Light-generic-Summary.json
```

Inspect all options with `python3 src/main.py --help`.

## Reproducibility and interpretation

Selection is deterministic for the same inputs, input order, and configuration. Keep both input artifacts and the generated summary with any experiment so the universe, dimensions, thresholds, and quotas can be traced.

Coverage depends on the chosen dimensions. High repository coverage does not establish equivalent behavior, execution success, or complete coverage of scenario structures in the final subset. The language distribution emerges from coverage selection and quotas; it is not enforced by language-specific targets.

The parser recognizes a limited set of English Gherkin patterns. Fuzzy matches, whole-feature fallbacks, and unsupported syntax can affect the extracted metrics. The summary's matching diagnostics help identify such cases. Recorded paths and execution commands are inherited from the source snapshots and may depend on their original environment.

Updating the source dataset or analysis metadata can change coverage, repository selection, quotas, and final size.

<details>
<summary>Suggested methodology paragraph</summary>

We generated GWT-Light as a reduced subset of GWT-Verified using a coverage-based sampling strategy inspired by Nagappan et al. (ESEC/FSE 2013). We represented repositories and scenario snapshots using BDD metrics, including language, CI/CD presence, feature and step implementation files, effective Given/When/Then counts, and scenario structures. Repositories were selected greedily until they reached at least 95% of the coverage reachable within the input repository universe. We derived the snapshot budget from the effective number of selected repositories, distributed quotas with diminishing returns, and ranked scenarios within each repository by marginal coverage gain. Selected snapshot records retained their original fields and values. For the reference input, this process reduced 713 snapshots from 27 repositories to 171 snapshots from 20 repositories, with 96.30% reachable repository coverage under the configured metrics.

</details>

## Repository layout

```text
.
├── README.md                     # Usage, methodology, and reference results
├── LICENSE                       # MIT license
├── Makefile                      # BDD generation commands
├── src/
│   └── main.py                   # Python generator
├── data/                         # Local inputs; ignored by Git
│   ├── GWT-Verified.jsonl
│   └── analysis_results.json
└── output/                       # Generated artifacts; ignored by Git
    ├── GWT-Light.jsonl
    └── GWT-Light-Summary.json
```

<details>
<summary>Implementation map</summary>

All functions below are in [src/main.py](src/main.py).

| Function | Responsibility |
| --- | --- |
| `load_analysis`, `load_dataset` | Load metadata and snapshot records; validate repository references. |
| `select_scenario_block` | Match a snapshot to its Gherkin scenario. |
| `extract_bdd_entry_metrics`, `extract_effective_step_metrics` | Measure scenario structure and normalize step phases. |
| `attach_repo_bdd_metrics` | Aggregate snapshot metrics by repository. |
| `resolve_dimension_lists`, `validate_dimensions_available` | Resolve the profile and validate repository dimensions. |
| `are_similar`, `build_neighborhoods` | Compute similarity neighborhoods. |
| `greedy_rank_by_coverage` | Select items by marginal coverage gain. |
| `effective_count`, `derive_entry_budget` | Derive the snapshot budget from repository concentration. |
| `allocate_repo_quotas` | Distribute the budget among repositories. |
| `rank_entries_within_repository` | Rank scenarios for each repository quota. |
| `main` | Run the pipeline and write the artifacts. |

</details>

## License

The generator and documentation are released under the [MIT License](LICENSE).
