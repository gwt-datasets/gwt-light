# GWT-Light

> A reduced subset of GWT-Verified with the same snapshot properties, selected to retain diversity across repositories, languages, and BDD scenario structures.

GWT-Light selects complete **Behavior-Driven Development (BDD) snapshots** from [GWT-Verified](https://github.com/gwt-datasets/gwt-verified). It preserves every record's fields and values—including features, step definitions, linked code, commands, and snapshot metadata—and keeps their original input order.

## Quick start

Requires **Python 3.10+**, with no external Python dependencies.

Place these inputs in `data/`:

| File | Contents |
| --- | --- |
| `GWT-Verified.jsonl` | One scenario snapshot per line. |
| `analysis_results.json` | Repository metadata: language, CI/CD, files, commits, and contributors. |

From the repository root:

```bash
make run
```

Or run Python directly:

```bash
python3 src/main.py \
  --metric-profile bdd \
  --dataset-path data/GWT-Verified.jsonl
```

Both use the dataset repository universe and a **95% reachable coverage target**. `make light-dataset` is an alias for `make run`. Override input locations with `make run DATASET_PATH=... ANALYSIS_PATH=...`.

Each snapshot's `repository` must match the basename of a `results[].local_path` in the analysis file. Input and output files are ignored by Git.

### Outputs

| File | Contents |
| --- | --- |
| `output/GWT-Light.jsonl` | Selected snapshots with the original schema and values. |
| `output/GWT-Light-Summary.json` | Configuration, coverage, budget, language distribution, matching diagnostics, and repository quotas. |

Existing outputs are overwritten. JSON formatting may change; field values remain unchanged. The generator selects records without executing their commands or repeating upstream verification.

## How selection works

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

The generator matches each snapshot to its scenario, extracts metrics, selects repositories, and fills their quotas with scenarios that add structural coverage.

| Level | Metrics |
| --- | --- |
| Repository | Language, CI/CD, snapshot count, unique feature and step definition files, average step counts, and percentages using backgrounds, outlines, docstrings, or tables. |
| Scenario | Feature directory, step counts, linked file counts, and presence of backgrounds, outlines, docstrings, tables, or examples. |

`And` and `But` inherit the previous `Given`, `When`, or `Then` phase. For example, `Given → And → When → Then → And` counts as **2 Given, 1 When, and 2 Then** steps. Scenario step counts exclude background steps.

<details>
<summary>Exact BDD dimension names</summary>

| Level / type | Dimensions |
| --- | --- |
| Repository / categorical | `language`, `has_cicd` |
| Repository / numeric | `scenario_count`, `unique_feature_files_count`, `unique_step_definition_files_count`, `avg_steps_per_scenario`, `avg_effective_given_per_scenario`, `avg_effective_when_per_scenario`, `avg_effective_then_per_scenario`, `background_ratio_pct`, `scenario_outline_ratio_pct`, `docstring_ratio_pct`, `datatable_ratio_pct` |
| Scenario / categorical | `feature_directory`, `has_background`, `is_scenario_outline`, `has_docstring`, `has_datatable`, `has_examples` |
| Scenario / numeric | `step_count`, `effective_given_count`, `effective_when_count`, `effective_then_count`, `step_definition_count`, `system_code_file_count` |

Repository averages and percentages are computed over snapshot entries. Unique file counts use distinct nonempty paths.

</details>

### 1. Similarity: which items are alike?

Two items must match in **every configured dimension**. Categorical values, such as language, must be equal. For numeric values $x_d$ and $y_d$ in dimension $d$:

$$
\left|\log_{10}(\max(x_d,1))-\log_{10}(\max(y_d,1))\right|
\leq \theta,
\qquad \theta=0.5
$$

The threshold compares relative scale: **10 and 20 are similar; 10 and 100 are not**. Values below one are clamped to one; missing or nonnumeric values passed through numeric normalization also become one.

### 2. Coverage: which repository adds the most?

Let $U$ be the repository universe, $C$ the candidates present in the input, and $S$ the selected repositories. The neighborhood $N(r)$ contains all repositories similar to repository $r$.

$$
\begin{aligned}
\mathrm{Covered}(S) &= \bigcup_{r\in S}N(r) \\
\mathrm{Reachable} &= \bigcup_{r\in C}N(r)
\end{aligned}
$$

**Covered** means represented by the current selection; **Reachable** means representable using any available candidate. Vertical bars below count the repositories in a set.

$$
\mathrm{coverage}(S)=
\frac{|\mathrm{Covered}(S)|}{|U|},
\qquad
\mathrm{reachableCoverage}(S)=
\frac{|\mathrm{Covered}(S)|}{|\mathrm{Reachable}|}
$$

At each step, choose the repository that adds the most previously uncovered repositories:

$$
\mathrm{gain}(r)=
\left|N(r)\setminus\mathrm{Covered}(S)\right|
$$

Stop when $\mathrm{reachableCoverage}(S)\geq 0.95$. With the BDD dataset universe, all repositories are reachable. In the reference run, **20 selected repositories cover 26 of 27**, or **96.30%**.

### 3. Budget: how many snapshots to keep?

For each selected repository $i$, let $c_i$ be its available snapshot count. Let $m$ be the number of selected repositories and $T=\sum_i c_i$ the total available snapshots.

$$
p_i=\frac{c_i}{T},
\qquad
n_{\mathrm{eff}}=\frac{1}{\sum_i p_i^2},
\qquad
B_{\mathrm{raw}}=
\left\lceil\frac{T\,n_{\mathrm{eff}}}{m}\right\rceil
$$

Here, $p_i$ is the repository's share of snapshots, $n_{\mathrm{eff}}$ is the effective repository count, and $\lceil\cdot\rceil$ rounds up. Equal contributions give $n_{\mathrm{eff}}=m$; concentration in fewer repositories lowers it and produces a smaller budget.

The budget stays between one entry per selected repository and all available entries:

$$
B=\min\!\left(T,\max(m,B_{\mathrm{raw}})\right)
$$

An optional `--max-entries` caps $B$ further. For the reference run, $T=689$, $m=20$, and $n_{\mathrm{eff}}\approx4.9361$ give **171 snapshots**.

### 4. Quotas: how many snapshots per repository?

Start with one snapshot per selected repository, subject to the budget. Assign each remaining slot to the eligible repository with the highest score:

$$
\mathrm{score}_i=
\frac{g_i\sqrt{c_i}}{\sqrt{q_i+1}}
$$

Here, $g_i$ is the repository's gain when selected, $c_i$ its available snapshots, and $q_i$ its current quota. The denominator lowers priority as the quota grows. A repository cannot receive more snapshots than it has.

Within each repository, scenarios use the same coverage-gain rule. Greedy ties follow sorted identifiers. Once no scenario adds coverage, remaining entries favor longer scenario text, more step definition files, more linked code files, then earlier input positions. The generator takes the quota and restores input order before writing.

## Reference results

For the current inputs and `make run` configuration:

| Metric | GWT-Verified | GWT-Light |
| --- | ---: | ---: |
| Snapshots | 713 | 171 |
| Repositories | 27 | 20 |
| Java snapshots | 168 | 44 |
| Node.js snapshots | 177 | 38 |
| Ruby snapshots | 368 | 89 |

This is a **76.02% reduction in entries**, with **96.30% reachable repository coverage**. Scenario matching used 703 exact matches and 10 outline patterns in the input; the output contains 169 exact matches and 2 outline patterns. Full selection details are in `output/GWT-Light-Summary.json`.

## Configuration

| Option | Purpose / default |
| --- | --- |
| `--metric-profile` | `bdd` for scenario structure; `generic` for broader project metrics. |
| `--universe-scope` | `dataset` by default for BDD; `analysis` for generic. |
| `--reachable-coverage-target` | Coverage stopping threshold; default `0.95`. |
| `--numeric-threshold` | Numeric similarity tolerance; default `0.5`. |
| `--max-entries` | Optional cap on the derived budget. |
| `--dataset-path`, `--analysis-path` | Input paths. |
| `--output-path`, `--summary-path` | Output paths. |
| `--repo-numeric-dims`, `--repo-categorical-dims` | Comma-separated repository dimension overrides. |
| `--entry-numeric-dims`, `--entry-categorical-dims` | Comma-separated scenario dimension overrides. |

The standalone CLI defaults to `generic` and the legacy input name `data/GivenWhenThenVerified.jsonl`; use the explicit flags in the quick start. BDD metrics require `--universe-scope dataset` when the analysis file includes repositories absent from the input.

The **generic profile** uses language and CI/CD plus feature-file, source-file, commit, and contributor counts. Its scenario dimensions are feature directory, full feature-text length, step definition count, linked code file count, and command count.

See `python3 src/main.py --help` for options and [src/main.py](src/main.py) for the implementation.

## Reproducibility and limits

- Selection is deterministic for the same inputs, input order, and configuration. Keep both inputs and the summary with experiments.
- Coverage measures similarity under the selected metrics. It does not measure test success, code coverage, or guarantee preservation of every scenario structure. Language proportions are not fixed quotas.
- Scenario matching tries exact names, outline patterns, a single-scenario fallback, fuzzy matching at `0.6`, then the full feature file. Parsing uses English Gherkin patterns; tables include `Examples` rows, and docstrings are detected through triple double quotes.
- If `--max-entries` is below the selected repository count, some repositories receive no snapshots. Summary coverage still describes selection before this trimming.
- Changing inputs or settings changes the results. Stored paths and commands retain their original environment assumptions.

## Source paper

The sampling method is inspired by **Meiyappan Nagappan, Thomas Zimmermann, and Christian Bird. _Diversity in Software Engineering Research_. ESEC/FSE 2013, pp. 466–476.** [Publication](https://www.microsoft.com/en-us/research/publication/diversity-in-software-engineering-research/) · [DOI: 10.1145/2491411.2491415](https://doi.org/10.1145/2491411.2491415).

The paper supplies the sample-coverage foundation. BDD metrics, dynamic budgets, quotas, and scenario ranking are this repository's adaptations. **GWT-Verified is the source dataset.**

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

## License

Generator and documentation: [MIT](LICENSE).
