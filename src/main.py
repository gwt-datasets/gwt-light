#!/usr/bin/env python3

"""Generate a representative lite version of the GivenWhenThenVerified dataset.

The repository-level selection follows the sample coverage idea from:
Nagappan, Zimmermann, Bird - "Diversity in Software Engineering Research"
(ESEC/FSE 2013).

High-level workflow:
1. Treat repositories from ``analysis_results.json`` as the universe.
2. Rank the repositories present in the dataset by greedy coverage gain.
3. Stop when the selected repositories cover a target fraction of the
   coverage that the current dataset can reach.
4. Convert the selected repositories into a lite JSONL by allocating dynamic
   scenario quotas with diminishing returns, so large repositories do not
   dominate the output.
5. Inside each repository, rank scenarios with the same greedy coverage idea
   using scenario-level metadata derived from the JSONL.

The script uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Sequence, Set


DEFAULT_REPO_NUMERIC_DIMS = (
    "total_feature_files",
    "total_language_files",
    "total_commits",
    "total_contributors",
)
DEFAULT_REPO_CATEGORICAL_DIMS = ("language", "has_cicd")

DEFAULT_ENTRY_NUMERIC_DIMS = (
    "feature_content_length",
    "step_definition_count",
    "system_code_file_count",
    "command_count",
)
DEFAULT_ENTRY_CATEGORICAL_DIMS = ("feature_directory",)

BDD_REPO_NUMERIC_DIMS = (
    "scenario_count",
    "unique_feature_files_count",
    "unique_step_definition_files_count",
    "avg_steps_per_scenario",
    "avg_effective_given_per_scenario",
    "avg_effective_when_per_scenario",
    "avg_effective_then_per_scenario",
    "background_ratio_pct",
    "scenario_outline_ratio_pct",
    "docstring_ratio_pct",
    "datatable_ratio_pct",
)
BDD_REPO_CATEGORICAL_DIMS = ("language", "has_cicd")

BDD_ENTRY_NUMERIC_DIMS = (
    "step_count",
    "effective_given_count",
    "effective_when_count",
    "effective_then_count",
    "step_definition_count",
    "system_code_file_count",
)
BDD_ENTRY_CATEGORICAL_DIMS = (
    "feature_directory",
    "has_background",
    "is_scenario_outline",
    "has_docstring",
    "has_datatable",
    "has_examples",
)

PROFILE_DEFAULTS = {
    "generic": {
        "universe_scope": "analysis",
        "repo_numeric_dims": DEFAULT_REPO_NUMERIC_DIMS,
        "repo_categorical_dims": DEFAULT_REPO_CATEGORICAL_DIMS,
        "entry_numeric_dims": DEFAULT_ENTRY_NUMERIC_DIMS,
        "entry_categorical_dims": DEFAULT_ENTRY_CATEGORICAL_DIMS,
    },
    "bdd": {
        "universe_scope": "dataset",
        "repo_numeric_dims": BDD_REPO_NUMERIC_DIMS,
        "repo_categorical_dims": BDD_REPO_CATEGORICAL_DIMS,
        "entry_numeric_dims": BDD_ENTRY_NUMERIC_DIMS,
        "entry_categorical_dims": BDD_ENTRY_CATEGORICAL_DIMS,
    },
}

STEP_PATTERN = re.compile(r"^\s*(Given|When|Then|And|But)\b", re.MULTILINE)
BACKGROUND_PATTERN = re.compile(r"^\s*Background\s*:", re.MULTILINE)
EXAMPLES_PATTERN = re.compile(r"^\s*Examples\s*:", re.MULTILINE)
DOCSTRING_PATTERN = re.compile(r'"""')
DATATABLE_PATTERN = re.compile(r"^\s*\|", re.MULTILINE)
SCENARIO_HEADER_PATTERN = re.compile(
    r"^\s*(Scenario Outline|Scenario)\s*:\s*(.*?)\s*$", re.MULTILINE
)


@dataclass(frozen=True)
class RankedSelection:
    item_id: str
    gain: int
    cumulative_coverage_count: int
    cumulative_coverage_score: float
    cumulative_reachable_score: float


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Generate a representative lite JSONL using coverage-driven "
            "repository selection and dynamic per-repository scenario quotas."
        )
    )
    parser.add_argument(
        "--metric-profile",
        choices=tuple(PROFILE_DEFAULTS),
        default="generic",
        help=(
            "Metric preset. 'generic' keeps the repository-oriented defaults, "
            "while 'bdd' uses scenario/step-aware dimensions."
        ),
    )
    parser.add_argument(
        "--dataset-path",
        default="data/GivenWhenThenVerified.jsonl",
        help="Path to the full JSONL dataset.",
    )
    parser.add_argument(
        "--analysis-path",
        default="data/analysis_results.json",
        help="Path to the repository-level analysis metadata.",
    )
    parser.add_argument(
        "--output-path",
        default="output/GWT-Light.jsonl",
        help="Path for the lite JSONL output.",
    )
    parser.add_argument(
        "--summary-path",
        default="output/GWT-Light-Summary.json",
        help="Path for the JSON summary output.",
    )
    parser.add_argument(
        "--universe-scope",
        choices=("analysis", "dataset"),
        default=None,
        help=(
            "Coverage universe. If omitted, the selected metric profile "
            "chooses the default scope."
        ),
    )
    parser.add_argument(
        "--reachable-coverage-target",
        type=float,
        default=0.95,
        help=(
            "Stop adding repositories when the selected sample reaches this "
            "fraction of the coverage reachable by the current dataset."
        ),
    )
    parser.add_argument(
        "--numeric-threshold",
        type=float,
        default=0.5,
        help=(
            "Order-of-magnitude similarity threshold for numeric dimensions, "
            "matching the paper's default."
        ),
    )
    parser.add_argument(
        "--max-entries",
        type=int,
        default=None,
        help=(
            "Optional hard cap for the number of JSONL entries in the lite "
            "dataset. If omitted, the budget is derived dynamically."
        ),
    )
    parser.add_argument(
        "--repo-numeric-dims",
        default=None,
        help="Comma-separated numeric dimensions for repository coverage.",
    )
    parser.add_argument(
        "--repo-categorical-dims",
        default=None,
        help="Comma-separated categorical dimensions for repository coverage.",
    )
    parser.add_argument(
        "--entry-numeric-dims",
        default=None,
        help="Comma-separated numeric dimensions for within-repository ranking.",
    )
    parser.add_argument(
        "--entry-categorical-dims",
        default=None,
        help="Comma-separated categorical dimensions for within-repository ranking.",
    )
    return parser.parse_args()


def parse_dimension_list(raw: str) -> List[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def clamp_positive_number(value: object) -> float:
    if value is None:
        return 1.0
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 1.0
    return max(numeric, 1.0)


def safe_parent(path_value: object) -> str:
    path_text = str(path_value or "").strip()
    if not path_text:
        return "."
    parent = str(PurePosixPath(path_text).parent)
    return parent or "."


def normalized_text(value: object) -> str:
    return " ".join(str(value or "").split())


def build_outline_name_pattern(name: str) -> re.Pattern[str]:
    pieces: List[str] = []
    last_end = 0
    for match in re.finditer(r"<[^>]+>", name):
        pieces.append(re.escape(name[last_end : match.start()]))
        pieces.append(r".+?")
        last_end = match.end()
    pieces.append(re.escape(name[last_end:]))
    return re.compile(rf"^{''.join(pieces)}$")


def parse_feature_sections(feature_content: str) -> Dict[str, object]:
    lines = feature_content.splitlines()
    background_start = None
    scenario_headers: List[dict] = []

    for index, line in enumerate(lines):
        if background_start is None and BACKGROUND_PATTERN.match(line):
            background_start = index
            continue

        scenario_match = SCENARIO_HEADER_PATTERN.match(line)
        if scenario_match:
            scenario_headers.append(
                {
                    "index": index,
                    "kind": scenario_match.group(1),
                    "name": scenario_match.group(2).strip(),
                }
            )

    background_text = ""
    if background_start is not None:
        next_index = (
            scenario_headers[0]["index"] if scenario_headers else len(lines)
        )
        background_text = "\n".join(lines[background_start:next_index]).strip()

    scenarios: List[dict] = []
    for position, header in enumerate(scenario_headers):
        start_index = header["index"]
        end_index = (
            scenario_headers[position + 1]["index"]
            if position + 1 < len(scenario_headers)
            else len(lines)
        )
        scenarios.append(
            {
                "kind": header["kind"],
                "name": header["name"],
                "text": "\n".join(lines[start_index:end_index]).strip(),
            }
        )

    return {
        "background_text": background_text,
        "scenarios": scenarios,
    }


def select_scenario_block(feature_content: object, scenario_name: object) -> Dict[str, object]:
    content = str(feature_content or "")
    target_name = normalized_text(scenario_name)
    parsed = parse_feature_sections(content)
    scenarios = parsed["scenarios"]

    if not scenarios:
        return {
            "selected_text": content,
            "background_text": parsed["background_text"],
            "scenario_kind": "Unknown",
            "match_mode": "feature_fallback_no_scenarios",
        }

    for scenario in scenarios:
        if normalized_text(scenario["name"]) == target_name:
            return {
                "selected_text": scenario["text"],
                "background_text": parsed["background_text"],
                "scenario_kind": scenario["kind"],
                "match_mode": "exact",
            }

    for scenario in scenarios:
        pattern = build_outline_name_pattern(normalized_text(scenario["name"]))
        if pattern.match(target_name):
            return {
                "selected_text": scenario["text"],
                "background_text": parsed["background_text"],
                "scenario_kind": scenario["kind"],
                "match_mode": "outline_pattern",
            }

    if len(scenarios) == 1:
        scenario = scenarios[0]
        return {
            "selected_text": scenario["text"],
            "background_text": parsed["background_text"],
            "scenario_kind": scenario["kind"],
            "match_mode": "single_scenario_fallback",
        }

    scored = [
        (
            difflib.SequenceMatcher(
                None, target_name, normalized_text(scenario["name"])
            ).ratio(),
            scenario,
        )
        for scenario in scenarios
    ]
    best_score, best_scenario = max(scored, key=lambda item: item[0])
    if best_score >= 0.6:
        return {
            "selected_text": best_scenario["text"],
            "background_text": parsed["background_text"],
            "scenario_kind": best_scenario["kind"],
            "match_mode": "fuzzy",
        }

    return {
        "selected_text": content,
        "background_text": parsed["background_text"],
        "scenario_kind": "Unknown",
        "match_mode": "feature_fallback_ambiguous",
    }


def extract_effective_step_metrics(text: object) -> Dict[str, object]:
    content = str(text or "")
    step_keywords = STEP_PATTERN.findall(content)
    effective_counts = Counter()
    current_phase = None

    for keyword in step_keywords:
        if keyword in {"Given", "When", "Then"}:
            current_phase = keyword
            effective_counts[keyword] += 1
            continue

        if keyword in {"And", "But"} and current_phase is not None:
            effective_counts[current_phase] += 1

    return {
        "step_count": len(step_keywords),
        "effective_given_count": effective_counts.get("Given", 0),
        "effective_when_count": effective_counts.get("When", 0),
        "effective_then_count": effective_counts.get("Then", 0),
    }


def extract_bdd_entry_metrics(
    feature_content: object, scenario_name: object
) -> Dict[str, object]:
    selected = select_scenario_block(feature_content, scenario_name)
    scenario_text = str(selected["selected_text"] or "")
    background_text = str(selected["background_text"] or "")
    scenario_metrics = extract_effective_step_metrics(scenario_text)

    return {
        **scenario_metrics,
        "has_background": bool(background_text),
        "is_scenario_outline": selected["scenario_kind"] == "Scenario Outline",
        "has_examples": bool(EXAMPLES_PATTERN.search(scenario_text)),
        "has_docstring": bool(DOCSTRING_PATTERN.search(scenario_text)),
        "has_datatable": bool(DATATABLE_PATTERN.search(scenario_text)),
        "scenario_text_length": len(scenario_text),
        "scenario_match_mode": selected["match_mode"],
    }


def ratio_pct(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return 100.0 * numerator / denominator


def load_analysis(path: Path) -> Dict[str, dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    repositories: Dict[str, dict] = {}

    for result in payload.get("results", []):
        repo_id = Path(result["local_path"]).name
        github = result.get("github", {})
        cicd = result.get("cicd", {})
        repositories[repo_id] = {
            "repository_id": repo_id,
            "repository": result.get("repository", repo_id),
            "language": result.get("language"),
            "has_cicd": bool(cicd.get("has_cicd")),
            "total_feature_files": clamp_positive_number(result.get("total_feature_files")),
            "total_language_files": clamp_positive_number(result.get("total_language_files")),
            "total_commits": clamp_positive_number(github.get("total_commits")),
            "total_contributors": clamp_positive_number(
                github.get("total_contributors")
            ),
        }

    return repositories


def load_dataset(path: Path, analysis_by_repo: Dict[str, dict]) -> List[dict]:
    entries: List[dict] = []

    with path.open(encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            raw = line.strip()
            if not raw:
                continue

            entry = json.loads(raw)
            repo_id = entry["repository"]
            if repo_id not in analysis_by_repo:
                raise KeyError(
                    f"Repository '{repo_id}' from dataset was not found in "
                    f"{path.parent / 'analysis_results.json'}"
                )

            bdd_metrics = extract_bdd_entry_metrics(
                entry.get("feature_content", ""),
                entry.get("scenario_name", ""),
            )
            step_definition_paths = sorted(
                {
                    item.get("path", "")
                    for item in entry.get("step_definitions_files", [])
                    if item.get("path")
                }
            )
            entries.append(
                {
                    "entry_id": f"entry-{index:05d}",
                    "source_index": index,
                    "repository_id": repo_id,
                    "feature_file": str(entry.get("feature_file", "")).strip(),
                    "feature_directory": safe_parent(entry.get("feature_file")),
                    "feature_content_length": clamp_positive_number(
                        len(entry.get("feature_content", ""))
                    ),
                    "step_definition_count": clamp_positive_number(
                        len(entry.get("step_definitions_files", []))
                    ),
                    "system_code_file_count": clamp_positive_number(
                        len(entry.get("system_code_files", []))
                    ),
                    "command_count": clamp_positive_number(len(entry.get("commands", []))),
                    "step_definition_paths": step_definition_paths,
                    **bdd_metrics,
                    "raw": entry,
                }
            )

    return entries


def attach_repo_bdd_metrics(
    analysis_by_repo: Dict[str, dict], entries_by_repo: Dict[str, List[dict]]
) -> Dict[str, dict]:
    for repo_id, entries in entries_by_repo.items():
        scenario_count = len(entries)
        step_counts = [int(entry["step_count"]) for entry in entries]
        effective_given_counts = [
            int(entry["effective_given_count"]) for entry in entries
        ]
        effective_when_counts = [
            int(entry["effective_when_count"]) for entry in entries
        ]
        effective_then_counts = [
            int(entry["effective_then_count"]) for entry in entries
        ]
        unique_feature_files_count = len(
            {entry["feature_file"] for entry in entries if entry["feature_file"]}
        )
        unique_step_definition_files_count = len(
            {
                step_path
                for entry in entries
                for step_path in entry["step_definition_paths"]
                if step_path
            }
        )

        has_background_count = sum(bool(entry["has_background"]) for entry in entries)
        is_outline_count = sum(bool(entry["is_scenario_outline"]) for entry in entries)
        has_docstring_count = sum(bool(entry["has_docstring"]) for entry in entries)
        has_datatable_count = sum(bool(entry["has_datatable"]) for entry in entries)

        analysis_by_repo[repo_id].update(
            {
                "scenario_count": scenario_count,
                "unique_feature_files_count": unique_feature_files_count,
                "unique_step_definition_files_count": unique_step_definition_files_count,
                "avg_steps_per_scenario": sum(step_counts) / scenario_count,
                "avg_effective_given_per_scenario": sum(effective_given_counts)
                / scenario_count,
                "avg_effective_when_per_scenario": sum(effective_when_counts)
                / scenario_count,
                "avg_effective_then_per_scenario": sum(effective_then_counts)
                / scenario_count,
                "background_ratio_pct": ratio_pct(has_background_count, scenario_count),
                "scenario_outline_ratio_pct": ratio_pct(
                    is_outline_count, scenario_count
                ),
                "docstring_ratio_pct": ratio_pct(has_docstring_count, scenario_count),
                "datatable_ratio_pct": ratio_pct(has_datatable_count, scenario_count),
            }
        )

    return analysis_by_repo


def resolve_dimension_lists(
    args: argparse.Namespace,
) -> tuple[str, List[str], List[str], List[str], List[str], str]:
    profile_defaults = PROFILE_DEFAULTS[args.metric_profile]
    universe_scope = args.universe_scope or profile_defaults["universe_scope"]
    repo_numeric_dims = (
        parse_dimension_list(args.repo_numeric_dims)
        if args.repo_numeric_dims
        else list(profile_defaults["repo_numeric_dims"])
    )
    repo_categorical_dims = (
        parse_dimension_list(args.repo_categorical_dims)
        if args.repo_categorical_dims
        else list(profile_defaults["repo_categorical_dims"])
    )
    entry_numeric_dims = (
        parse_dimension_list(args.entry_numeric_dims)
        if args.entry_numeric_dims
        else list(profile_defaults["entry_numeric_dims"])
    )
    entry_categorical_dims = (
        parse_dimension_list(args.entry_categorical_dims)
        if args.entry_categorical_dims
        else list(profile_defaults["entry_categorical_dims"])
    )
    return (
        args.metric_profile,
        repo_numeric_dims,
        repo_categorical_dims,
        entry_numeric_dims,
        entry_categorical_dims,
        universe_scope,
    )


def validate_dimensions_available(
    items: Sequence[dict],
    numeric_dims: Sequence[str],
    categorical_dims: Sequence[str],
    context: str,
) -> None:
    missing_dimensions = set()
    for item in items:
        for dimension in (*numeric_dims, *categorical_dims):
            if dimension not in item:
                missing_dimensions.add(dimension)

    if missing_dimensions:
        missing_text = ", ".join(sorted(missing_dimensions))
        raise SystemExit(
            f"Missing dimensions for {context}: {missing_text}. "
            "Try a different metric profile or universe scope."
        )


def numeric_similar(left: object, right: object, threshold: float) -> bool:
    left_value = clamp_positive_number(left)
    right_value = clamp_positive_number(right)
    distance = abs(math.log10(left_value) - math.log10(right_value))
    return distance <= threshold


def categorical_similar(left: object, right: object) -> bool:
    return left == right


def are_similar(
    left: dict,
    right: dict,
    numeric_dims: Sequence[str],
    categorical_dims: Sequence[str],
    threshold: float,
) -> bool:
    for dimension in categorical_dims:
        if not categorical_similar(left.get(dimension), right.get(dimension)):
            return False

    for dimension in numeric_dims:
        if not numeric_similar(left.get(dimension), right.get(dimension), threshold):
            return False

    return True


def build_neighborhoods(
    universe: Sequence[dict],
    numeric_dims: Sequence[str],
    categorical_dims: Sequence[str],
    threshold: float,
    id_field: str,
) -> Dict[str, Set[str]]:
    neighborhoods: Dict[str, Set[str]] = {}

    for item in universe:
        item_id = item[id_field]
        similar_ids: Set[str] = set()
        for other in universe:
            if are_similar(item, other, numeric_dims, categorical_dims, threshold):
                similar_ids.add(other[id_field])
        neighborhoods[item_id] = similar_ids

    return neighborhoods


def compute_reachable_set(
    candidate_ids: Iterable[str], neighborhoods: Dict[str, Set[str]]
) -> Set[str]:
    reachable: Set[str] = set()
    for candidate_id in candidate_ids:
        reachable.update(neighborhoods[candidate_id])
    return reachable


def greedy_rank_by_coverage(
    candidate_ids: Iterable[str],
    neighborhoods: Dict[str, Set[str]],
    universe_size: int,
    coverage_target: float | None = None,
) -> tuple[List[RankedSelection], Set[str], Set[str]]:
    remaining = set(candidate_ids)
    reachable = compute_reachable_set(remaining, neighborhoods)
    current_coverage: Set[str] = set()
    ranking: List[RankedSelection] = []

    while remaining:
        best_id = None
        best_new: Set[str] = set()

        for candidate_id in sorted(remaining):
            new_items = neighborhoods[candidate_id] - current_coverage
            if len(new_items) > len(best_new):
                best_id = candidate_id
                best_new = new_items

        if best_id is None or not best_new:
            break

        current_coverage.update(best_new)
        cumulative_score = len(current_coverage) / universe_size if universe_size else 0.0
        reachable_score = (
            len(current_coverage) / len(reachable) if reachable else 0.0
        )
        ranking.append(
            RankedSelection(
                item_id=best_id,
                gain=len(best_new),
                cumulative_coverage_count=len(current_coverage),
                cumulative_coverage_score=cumulative_score,
                cumulative_reachable_score=reachable_score,
            )
        )
        remaining.remove(best_id)

        if coverage_target is not None and reachable_score >= coverage_target:
            break

    return ranking, current_coverage, reachable


def effective_count(values: Sequence[int]) -> float:
    total = sum(values)
    if total <= 0:
        return 0.0
    shares = [value / total for value in values]
    return 1.0 / sum(share * share for share in shares)


def derive_entry_budget(
    selected_repo_ids: Sequence[str],
    entries_by_repo: Dict[str, List[dict]],
    max_entries: int | None,
) -> int:
    available_counts = [len(entries_by_repo[repo_id]) for repo_id in selected_repo_ids]
    total_available = sum(available_counts)
    if total_available == 0:
        return 0

    dynamic_budget = math.ceil(
        total_available * effective_count(available_counts) / len(available_counts)
    )
    dynamic_budget = max(dynamic_budget, len(selected_repo_ids))
    dynamic_budget = min(dynamic_budget, total_available)

    if max_entries is not None:
        dynamic_budget = min(dynamic_budget, max_entries)

    return dynamic_budget


def allocate_repo_quotas(
    selected_repositories: Sequence[RankedSelection],
    entries_by_repo: Dict[str, List[dict]],
    budget: int,
) -> Dict[str, int]:
    trimmed_selection = list(selected_repositories[:budget]) if budget else []
    quotas = {selection.item_id: 1 for selection in trimmed_selection}
    remaining_budget = budget - sum(quotas.values())

    if remaining_budget <= 0:
        return quotas

    base_weights = {
        selection.item_id: selection.gain
        * math.sqrt(len(entries_by_repo[selection.item_id]))
        for selection in trimmed_selection
    }

    while remaining_budget > 0:
        best_repo_id = None
        best_score = -1.0

        for selection in trimmed_selection:
            repo_id = selection.item_id
            current_quota = quotas[repo_id]
            available = len(entries_by_repo[repo_id])
            if current_quota >= available:
                continue

            score = base_weights[repo_id] / math.sqrt(current_quota + 1)
            if score > best_score:
                best_repo_id = repo_id
                best_score = score

        if best_repo_id is None:
            break

        quotas[best_repo_id] += 1
        remaining_budget -= 1

    return quotas


def rank_entries_within_repository(
    entries: Sequence[dict],
    numeric_dims: Sequence[str],
    categorical_dims: Sequence[str],
    threshold: float,
) -> List[dict]:
    if len(entries) <= 1:
        return list(entries)

    neighborhoods = build_neighborhoods(
        universe=entries,
        numeric_dims=numeric_dims,
        categorical_dims=categorical_dims,
        threshold=threshold,
        id_field="entry_id",
    )
    ranking, _, _ = greedy_rank_by_coverage(
        candidate_ids=[entry["entry_id"] for entry in entries],
        neighborhoods=neighborhoods,
        universe_size=len(entries),
    )
    ranked_ids = [selection.item_id for selection in ranking]
    ranked_set = set(ranked_ids)

    leftovers = sorted(
        (entry for entry in entries if entry["entry_id"] not in ranked_set),
        key=lambda entry: (
            -entry.get("scenario_text_length", entry["feature_content_length"]),
            -entry["step_definition_count"],
            -entry["system_code_file_count"],
            entry["source_index"],
        ),
    )

    order = ranked_ids + [entry["entry_id"] for entry in leftovers]
    by_id = {entry["entry_id"]: entry for entry in entries}
    return [by_id[entry_id] for entry_id in order]


def counter_to_sorted_dict(counter: Counter) -> Dict[str, int]:
    return {key: counter[key] for key in sorted(counter)}


def main() -> None:
    args = parse_args()

    (
        metric_profile,
        repo_numeric_dims,
        repo_categorical_dims,
        entry_numeric_dims,
        entry_categorical_dims,
        universe_scope,
    ) = resolve_dimension_lists(args)

    analysis_path = Path(args.analysis_path)
    dataset_path = Path(args.dataset_path)
    output_path = Path(args.output_path)
    summary_path = Path(args.summary_path)

    analysis_by_repo = load_analysis(analysis_path)
    dataset_entries = load_dataset(dataset_path, analysis_by_repo)

    entries_by_repo: Dict[str, List[dict]] = defaultdict(list)
    for entry in dataset_entries:
        entries_by_repo[entry["repository_id"]].append(entry)

    analysis_by_repo = attach_repo_bdd_metrics(analysis_by_repo, entries_by_repo)
    dataset_repo_ids = sorted(entries_by_repo)
    if not dataset_repo_ids:
        raise SystemExit("The dataset JSONL is empty.")

    if universe_scope == "analysis":
        universe_repositories = [
            repository for _, repository in sorted(analysis_by_repo.items())
        ]
    else:
        universe_repositories = [
            analysis_by_repo[repo_id] for repo_id in dataset_repo_ids
        ]

    validate_dimensions_available(
        items=universe_repositories,
        numeric_dims=repo_numeric_dims,
        categorical_dims=repo_categorical_dims,
        context=f"repository universe ({universe_scope})",
    )

    neighborhoods = build_neighborhoods(
        universe=universe_repositories,
        numeric_dims=repo_numeric_dims,
        categorical_dims=repo_categorical_dims,
        threshold=args.numeric_threshold,
        id_field="repository_id",
    )

    selected_repo_ranking, covered_set, reachable_set = greedy_rank_by_coverage(
        candidate_ids=dataset_repo_ids,
        neighborhoods=neighborhoods,
        universe_size=len(universe_repositories),
        coverage_target=args.reachable_coverage_target,
    )

    if not selected_repo_ranking:
        raise SystemExit("No repositories increased coverage under the current setup.")

    selected_repo_ids = [selection.item_id for selection in selected_repo_ranking]
    budget = derive_entry_budget(
        selected_repo_ids=selected_repo_ids,
        entries_by_repo=entries_by_repo,
        max_entries=args.max_entries,
    )
    quotas = allocate_repo_quotas(
        selected_repositories=selected_repo_ranking,
        entries_by_repo=entries_by_repo,
        budget=budget,
    )

    selected_entries: List[dict] = []
    repo_quota_counter: Counter = Counter()
    for selection in selected_repo_ranking:
        repo_id = selection.item_id
        quota = quotas.get(repo_id, 0)
        if quota <= 0:
            continue

        ranked_entries = rank_entries_within_repository(
            entries=entries_by_repo[repo_id],
            numeric_dims=entry_numeric_dims,
            categorical_dims=entry_categorical_dims,
            threshold=args.numeric_threshold,
        )
        chosen_entries = ranked_entries[:quota]
        selected_entries.extend(chosen_entries)
        repo_quota_counter[repo_id] = len(chosen_entries)

    selected_entries.sort(key=lambda entry: entry["source_index"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for entry in selected_entries:
            handle.write(json.dumps(entry["raw"], ensure_ascii=False) + "\n")

    language_before = Counter(
        analysis_by_repo[entry["repository_id"]]["language"] for entry in dataset_entries
    )
    language_after = Counter(
        analysis_by_repo[entry["repository_id"]]["language"] for entry in selected_entries
    )
    scenario_match_modes_before = Counter(
        entry.get("scenario_match_mode", "unknown") for entry in dataset_entries
    )
    scenario_match_modes_after = Counter(
        entry.get("scenario_match_mode", "unknown") for entry in selected_entries
    )

    selected_repo_info = []
    for selection in selected_repo_ranking:
        repo_id = selection.item_id
        metrics = analysis_by_repo[repo_id]
        selected_repo_info.append(
            {
                "repository_id": repo_id,
                "repository": metrics["repository"],
                "language": metrics["language"],
                "coverage_gain": selection.gain,
                "cumulative_coverage_count": selection.cumulative_coverage_count,
                "cumulative_coverage_score": round(
                    selection.cumulative_coverage_score, 6
                ),
                "cumulative_reachable_score": round(
                    selection.cumulative_reachable_score, 6
                ),
                "available_entries": len(entries_by_repo[repo_id]),
                "selected_entries": repo_quota_counter.get(repo_id, 0),
                "total_feature_files": int(metrics["total_feature_files"]),
                "total_language_files": int(metrics["total_language_files"]),
                "total_commits": int(metrics["total_commits"]),
                "total_contributors": int(metrics["total_contributors"]),
                "has_cicd": metrics["has_cicd"],
                "selection_features": {
                    dimension: metrics.get(dimension)
                    for dimension in (*repo_categorical_dims, *repo_numeric_dims)
                },
            }
        )

    summary = {
        "inputs": {
            "dataset_path": str(dataset_path),
            "analysis_path": str(analysis_path),
            "universe_scope": universe_scope,
        },
        "configuration": {
            "paper_reference": "Nagappan, Zimmermann, Bird (ESEC/FSE 2013)",
            "metric_profile": metric_profile,
            "reachable_coverage_target": args.reachable_coverage_target,
            "numeric_threshold": args.numeric_threshold,
            "repo_numeric_dims": repo_numeric_dims,
            "repo_categorical_dims": repo_categorical_dims,
            "entry_numeric_dims": entry_numeric_dims,
            "entry_categorical_dims": entry_categorical_dims,
            "max_entries": args.max_entries,
            "budget_strategy": (
                "dynamic budget derived from the effective number of selected "
                "repositories; per-repository quotas allocated with diminishing "
                "returns based on coverage gain and repository size"
            ),
        },
        "coverage": {
            "universe_repositories": len(universe_repositories),
            "dataset_repositories": len(dataset_repo_ids),
            "dataset_entries": len(dataset_entries),
            "reachable_coverage_count": len(reachable_set),
            "reachable_coverage_score": round(
                len(reachable_set) / len(universe_repositories), 6
            ),
            "selected_coverage_count": len(covered_set),
            "selected_coverage_score": round(
                len(covered_set) / len(universe_repositories), 6
            ),
            "selected_reachable_score": round(
                len(covered_set) / len(reachable_set), 6
            )
            if reachable_set
            else 0.0,
        },
        "selection": {
            "selected_repositories": len(repo_quota_counter),
            "entry_budget": budget,
            "selected_entries": len(selected_entries),
        },
        "distributions": {
            "languages_before": counter_to_sorted_dict(language_before),
            "languages_after": counter_to_sorted_dict(language_after),
            "entries_per_repository_after": counter_to_sorted_dict(repo_quota_counter),
            "scenario_match_modes_before": counter_to_sorted_dict(
                scenario_match_modes_before
            ),
            "scenario_match_modes_after": counter_to_sorted_dict(
                scenario_match_modes_after
            ),
        },
        "selected_repositories": selected_repo_info,
    }

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "selected_repositories": len(repo_quota_counter),
                "selected_entries": len(selected_entries),
                "selected_coverage_score": round(
                    len(covered_set) / len(universe_repositories), 6
                ),
                "selected_reachable_score": round(
                    len(covered_set) / len(reachable_set), 6
                )
                if reachable_set
                else 0.0,
                "output_path": str(output_path),
                "summary_path": str(summary_path),
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
