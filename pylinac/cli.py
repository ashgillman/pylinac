"""Command-line interface for pylinac."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import traceback
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pydicom

from . import CatPhan503, CatPhan504, CatPhan600, CatPhan604, CatPhan700

PHANTOM_MODELS = {
    "catphan503": CatPhan503,
    "catphan504": CatPhan504,
    "catphan600": CatPhan600,
    "catphan604": CatPhan604,
    "catphan700": CatPhan700,
}

ILLEGAL_PATH_CHARS = r'<>:"/\\|?*\x00-\x1f'
DEFAULT_SUBFOLDER_PATTERN = "{patient_id}/{acquisition_date}"
DEFAULT_BASENAME_PATTERN = (
    "{patient_id}__{acquisition_date}__{acquisition_time}"
    "__Series{series_number}__{protocol_name}"
)
DEFAULT_MODALITIES = ("CT", "CBCT", "OT", "MISSING")


@dataclass
class AcquisitionGroup:
    """Grouped DICOM series metadata for batch analysis."""

    group_id: str
    series_instance_uid: str
    study_instance_uid: str
    series_number: str
    modality: str
    station_name: str
    protocol_name: str
    study_description: str
    series_description: str
    acquisition_date: str
    acquisition_time: str
    patient_id: str
    patient_name: str
    num_files: int
    folder_hint: str
    representative_file: str
    input_path: str


def _sanitize_component(text: str, replacement: str = "_") -> str:
    text = str(text or "").strip()
    if not text:
        return "MISSING"
    text = re.sub(f"[{ILLEGAL_PATH_CHARS}]", replacement, text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(" .")
    return text or "MISSING"


def _safe_get(dataset: pydicom.Dataset, key: str, default: str = "") -> str:
    try:
        value = dataset.get(key, default)
        if value is None:
            return default
        return str(value).strip()
    except Exception:
        return default


def _normalize_date(value: str) -> str:
    value = (value or "").strip()
    if len(value) == 8 and value.isdigit():
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}"
    return value or "MISSING"


def _normalize_time(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return "MISSING"
    value = value.split(".")[0]
    if len(value) >= 6 and value[:6].isdigit():
        return f"{value[:2]}-{value[2:4]}-{value[4:6]}"
    return _sanitize_component(value)


def _iter_files(root: Path):
    for dirpath, _, filenames in os.walk(root):
        for filename in filenames:
            yield Path(dirpath) / filename


def _group_key_from_dataset(dataset: pydicom.Dataset, path: Path) -> tuple[str, str]:
    series_uid = _safe_get(dataset, "SeriesInstanceUID")
    if series_uid:
        return ("series_uid", series_uid)

    synthetic = "|".join(
        [
            _safe_get(dataset, "StudyInstanceUID"),
            _safe_get(dataset, "SeriesNumber"),
            _safe_get(dataset, "AcquisitionDate"),
            _safe_get(dataset, "AcquisitionTime"),
            _safe_get(dataset, "SeriesDescription"),
            str(path.parent),
        ]
    )
    return ("synthetic", synthetic)


def _scan_acquisitions(root: Path, logger) -> list[AcquisitionGroup]:
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    n_files = 0
    n_dicom = 0

    for path in _iter_files(root):
        n_files += 1
        try:
            dataset = pydicom.dcmread(
                str(path),
                stop_before_pixels=True,
                force=True,
                specific_tags=[
                    "SeriesInstanceUID",
                    "StudyInstanceUID",
                    "SeriesNumber",
                    "Modality",
                    "StationName",
                    "ProtocolName",
                    "StudyDescription",
                    "SeriesDescription",
                    "AcquisitionDate",
                    "AcquisitionTime",
                    "PatientID",
                    "PatientName",
                    "SOPInstanceUID",
                ],
            )
            if "SOPInstanceUID" not in dataset:
                continue
            n_dicom += 1
        except Exception:
            continue

        key = _group_key_from_dataset(dataset, path)
        if key not in groups:
            groups[key] = {
                "series_instance_uid": _safe_get(
                    dataset, "SeriesInstanceUID", "MISSING"
                ),
                "study_instance_uid": _safe_get(
                    dataset, "StudyInstanceUID", "MISSING"
                ),
                "series_number": _safe_get(dataset, "SeriesNumber", "MISSING"),
                "modality": _safe_get(dataset, "Modality", "MISSING"),
                "station_name": _safe_get(dataset, "StationName", "MISSING"),
                "protocol_name": _safe_get(dataset, "ProtocolName", "MISSING"),
                "study_description": _safe_get(
                    dataset, "StudyDescription", "MISSING"
                ),
                "series_description": _safe_get(
                    dataset, "SeriesDescription", "MISSING"
                ),
                "acquisition_date": _normalize_date(
                    _safe_get(dataset, "AcquisitionDate", "")
                ),
                "acquisition_time": _normalize_time(
                    _safe_get(dataset, "AcquisitionTime", "")
                ),
                "patient_id": _safe_get(dataset, "PatientID", "MISSING"),
                "patient_name": _safe_get(dataset, "PatientName", "MISSING"),
                "num_files": 0,
                "folder_hint": str(path.parent),
                "representative_file": str(path),
                "input_path": str(path.parent),
            }

        groups[key]["num_files"] += 1

    logger(
        f"Scanned {n_files} files. Found {n_dicom} DICOM files in "
        f"{len(groups)} grouped acquisitions."
    )
    sorted_groups = sorted(
        groups.values(),
        key=lambda group: (
            group["patient_id"],
            group["acquisition_date"],
            group["acquisition_time"],
            group["series_number"],
            group["series_description"],
        ),
    )
    return [
        AcquisitionGroup(group_id=f"G{idx:04d}", **group)
        for idx, group in enumerate(sorted_groups, start=1)
    ]


def _flatten_dict(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, value in data.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flattened.update(_flatten_dict(value, prefix=full_key))
        elif isinstance(value, list):
            flattened[full_key] = json.dumps(value, default=str, sort_keys=True)
        else:
            flattened[full_key] = value
    return flattened


def _render_template(template: str, group: AcquisitionGroup) -> str:
    context = {
        "group_id": group.group_id,
        "patient_id": _sanitize_component(group.patient_id),
        "patient_name": _sanitize_component(group.patient_name),
        "acquisition_date": _sanitize_component(group.acquisition_date),
        "acquisition_time": _sanitize_component(group.acquisition_time),
        "series_number": _sanitize_component(group.series_number),
        "series_description": _sanitize_component(group.series_description),
        "protocol_name": _sanitize_component(group.protocol_name),
        "station_name": _sanitize_component(group.station_name),
        "study_description": _sanitize_component(group.study_description),
        "modality": _sanitize_component(group.modality),
    }

    def replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key not in context:
            raise KeyError(f"Unknown template field: {key}")
        return context[key]

    rendered = re.sub(r"\{([^{}]+)\}", replace, template.strip())
    parts = [
        _sanitize_component(part)
        for part in re.split(r"[\\/]+", rendered)
        if part.strip()
    ]
    if not parts:
        raise ValueError("Template rendered to an empty path.")
    return str(Path(*parts))


def _split_outpattern(outpattern: str) -> tuple[str, str]:
    path = Path(outpattern.strip())
    if path.name in {"", "."}:
        raise ValueError("Output pattern must include a filename component.")
    parent = str(path.parent)
    return (parent if parent not in {"", "."} else ".", path.name)


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _format_group_line(group: AcquisitionGroup) -> str:
    return (
        f"{group.group_id} | files={group.num_files} | modality={group.modality} | "
        f"patient={group.patient_id} | date={group.acquisition_date} "
        f"{group.acquisition_time} | series={group.series_number} | "
        f"protocol={group.protocol_name} | path={group.input_path}"
    )


def _parse_group_selection(
    raw: str, groups: list[AcquisitionGroup]
) -> list[AcquisitionGroup]:
    selected: list[AcquisitionGroup] = []
    lookup = {group.group_id.lower(): group for group in groups}
    tokens = [token.strip().lower() for token in raw.split(",") if token.strip()]
    if not tokens or tokens == ["all"]:
        return groups
    for token in tokens:
        if token in lookup:
            selected.append(lookup[token])
            continue
        if token.isdigit():
            index = int(token)
            if 1 <= index <= len(groups):
                selected.append(groups[index - 1])
                continue
        raise ValueError(
            f"Unknown group selection '{token}'. Use comma-separated group ids or indices."
        )

    deduped: list[AcquisitionGroup] = []
    seen: set[str] = set()
    for group in selected:
        if group.group_id not in seen:
            deduped.append(group)
            seen.add(group.group_id)
    return deduped


def _prompt(message: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default not in (None, "") else ""
    response = input(f"{message}{suffix}: ").strip()
    return response or (default or "")


def _prompt_yes_no(message: str, default: bool) -> bool:
    default_label = "Y/n" if default else "y/N"
    response = input(f"{message} [{default_label}]: ").strip().lower()
    if not response:
        return default
    if response in {"y", "yes"}:
        return True
    if response in {"n", "no"}:
        return False
    raise ValueError("Enter y/yes or n/no.")


def _resolve_formats(args: argparse.Namespace) -> tuple[bool, bool, bool]:
    save_pdf = bool(args.pdf)
    save_csv = bool(args.csv)
    save_json = bool(args.json)
    if not any((save_pdf, save_csv, save_json)):
        save_pdf = True
    return save_pdf, save_csv, save_json


def _configure_interactive_args(args: argparse.Namespace) -> None:
    if not args.phantom:
        args.phantom = _prompt("Phantom model", default="catphan503").lower()
    if args.phantom not in PHANTOM_MODELS:
        raise ValueError(
            f"Unknown phantom '{args.phantom}'. Choose from {', '.join(PHANTOM_MODELS)}."
        )
    if not args.input_root:
        args.input_root = _prompt("Input DICOM root")
    if not any((args.pdf, args.csv, args.json)):
        args.pdf = _prompt_yes_no("Save PDF output", True)
        args.csv = _prompt_yes_no("Save CSV output", False)
        args.json = _prompt_yes_no("Save JSON output", True)
    if args.outpattern is None:
        args.outpattern = _prompt(
            "Output path pattern relative to output root",
            default=(
                "{patient_id}/{acquisition_date}/"
                "{patient_id}__{acquisition_date}__{acquisition_time}"
                "__Series{series_number}__{protocol_name}"
            ),
        )
    if not args.output_root:
        default_output_root = args.input_root if args.outpattern else "analysis_results"
        args.output_root = _prompt("Output root", default=default_output_root)
    if args.origin_slice is None:
        origin_slice = _prompt("Origin slice (blank for auto)", default="")
        args.origin_slice = int(origin_slice) if origin_slice else None
    if args.phantom_roll is None:
        phantom_roll = _prompt("Phantom roll (blank for auto)", default="")
        args.phantom_roll = float(phantom_roll) if phantom_roll else None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pylinac")
    subparsers = parser.add_subparsers(dest="command")

    catphan = subparsers.add_parser(
        "catphan",
        help="Analyze CatPhan acquisitions from a DICOM root.",
    )
    catphan.add_argument(
        "--phantom",
        choices=sorted(PHANTOM_MODELS),
        help="CatPhan phantom model to analyze.",
    )
    catphan.add_argument(
        "--input-root",
        help="Root directory containing DICOM acquisitions to scan.",
    )
    catphan.add_argument(
        "--output-root",
        help="Root directory where analysis outputs are written.",
    )
    catphan.add_argument(
        "--interactive",
        action="store_true",
        help="Prompt for omitted options and let you pick groups after scanning.",
    )
    catphan.add_argument(
        "--origin-slice",
        type=int,
        help="Override the CatPhan origin slice. Default is auto-detect.",
    )
    catphan.add_argument(
        "--phantom-roll",
        type=float,
        help="Override the CatPhan phantom roll in degrees. Default is auto-detect.",
    )
    catphan.add_argument(
        "--min-files",
        type=int,
        default=30,
        help="Minimum number of DICOM files required to keep a grouped acquisition.",
    )
    catphan.add_argument(
        "--include-modality",
        action="append",
        dest="modalities",
        default=None,
        help="Include only groups with this modality. Repeat to allow multiple values.",
    )
    catphan.add_argument(
        "--outpattern",
        help=(
            "Relative output path stem under the output root. "
            "Example: analysis_results/{protocol_name}_{acquisition_date}-{acquisition_time}"
        ),
    )
    catphan.add_argument(
        "--group",
        action="append",
        default=None,
        help="Analyze only this group id. Repeat to select multiple groups.",
    )
    catphan.add_argument("--pdf", action="store_true", help="Write PDF output.")
    catphan.add_argument("--csv", action="store_true", help="Write CSV output.")
    catphan.add_argument("--json", action="store_true", help="Write JSON output.")
    catphan.add_argument(
        "--debug",
        action="store_true",
        help="Print full tracebacks for failures.",
    )
    catphan.add_argument(
        "--manifest",
        action="store_true",
        help="Write an analysis manifest CSV to the output root.",
    )
    return parser


def _analyze_group(
    group: AcquisitionGroup,
    output_dir: Path,
    phantom_key: str,
    origin_slice: int | None,
    phantom_roll: float | None,
    save_pdf: bool,
    save_csv: bool,
    save_json: bool,
    subfolder_pattern: str,
    basename_pattern: str,
    logger,
) -> dict[str, str]:
    input_path = Path(group.input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")

    subfolder = _render_template(subfolder_pattern, group)
    basename = _render_template(basename_pattern, group)
    series_dir = output_dir / subfolder
    series_dir.mkdir(parents=True, exist_ok=True)

    pdf_path = series_dir / f"{basename}.pdf"
    csv_path = series_dir / f"{basename}.csv"
    json_path = series_dir / f"{basename}.json"

    logger(f"Analyzing {group.group_id}: {input_path}")
    phantom_class = PHANTOM_MODELS[phantom_key]
    catphan = phantom_class(str(input_path))
    catphan.analyze(origin_slice=origin_slice, phantom_roll=phantom_roll)
    results = catphan.results_data(as_dict=True)

    metadata = {
        "group_id": group.group_id,
        "input_path": group.input_path,
        "patient_id": group.patient_id,
        "patient_name": group.patient_name,
        "acquisition_date": group.acquisition_date,
        "acquisition_time": group.acquisition_time,
        "series_number": group.series_number,
        "series_description": group.series_description,
        "protocol_name": group.protocol_name,
        "station_name": group.station_name,
        "phantom_model": phantom_class.__name__,
        "num_files": group.num_files,
        "requested_origin_slice": origin_slice,
        "requested_phantom_roll": phantom_roll,
        "resolved_origin_slice": results.get("origin_slice"),
        "resolved_phantom_roll": results.get("catphan_roll_deg"),
    }

    outputs = {"pdf": "", "csv": "", "json": ""}
    if save_pdf:
        catphan.publish_pdf(str(pdf_path), metadata=metadata)
        outputs["pdf"] = str(pdf_path)
    if save_csv:
        row = {**metadata, **_flatten_dict(results)}
        _write_csv(csv_path, [row])
        outputs["csv"] = str(csv_path)
    if save_json:
        with json_path.open("w", encoding="utf-8") as stream:
            json.dump(
                {"metadata": metadata, "results": results},
                stream,
                indent=2,
                sort_keys=True,
                default=str,
            )
        outputs["json"] = str(json_path)
    return outputs


def _run_catphan(args: argparse.Namespace) -> int:
    if args.interactive:
        _configure_interactive_args(args)

    if not args.phantom:
        raise ValueError("--phantom is required unless --interactive is used.")
    if not args.input_root:
        raise ValueError("--input-root is required unless --interactive is used.")
    if not args.output_root:
        args.output_root = args.input_root if args.outpattern else None
    if not args.output_root:
        raise ValueError(
            "--output-root is required unless --interactive is used or --outpattern is set."
        )

    input_root = Path(args.input_root).expanduser()
    output_root = Path(args.output_root).expanduser()
    if not input_root.is_dir():
        raise ValueError(f"Input root is not a directory: {input_root}")
    output_root.mkdir(parents=True, exist_ok=True)

    if args.outpattern:
        subfolder_pattern, basename_pattern = _split_outpattern(args.outpattern)
    else:
        subfolder_pattern = DEFAULT_SUBFOLDER_PATTERN
        basename_pattern = DEFAULT_BASENAME_PATTERN

    reference_group = AcquisitionGroup(
        group_id="G0000",
        series_instance_uid="1",
        study_instance_uid="1",
        series_number="1",
        modality="CT",
        station_name="Station",
        protocol_name="Protocol",
        study_description="Study",
        series_description="Series",
        acquisition_date="2024-01-01",
        acquisition_time="12-00-00",
        patient_id="PID",
        patient_name="PNAME",
        num_files=100,
        folder_hint="X",
        representative_file="X",
        input_path="X",
    )
    _render_template(subfolder_pattern, reference_group)
    _render_template(basename_pattern, reference_group)

    save_pdf, save_csv, save_json = _resolve_formats(args)
    modalities = tuple(args.modalities or DEFAULT_MODALITIES)
    groups = [
        group
        for group in _scan_acquisitions(input_root, print)
        if group.num_files >= max(1, args.min_files) and group.modality in modalities
    ]
    if not groups:
        raise ValueError("No matching acquisitions found after filtering.")

    print(f"Found {len(groups)} groups after filtering.")
    for index, group in enumerate(groups, start=1):
        print(f"{index:>3}. {_format_group_line(group)}")

    selected_groups = groups
    if args.group:
        requested_ids = {group_id.lower() for group_id in args.group}
        selected_groups = [
            group for group in groups if group.group_id.lower() in requested_ids
        ]
        if not selected_groups:
            raise ValueError("No groups matched the requested --group values.")
    elif args.interactive:
        selection = _prompt(
            "Select groups by id or index (comma-separated, or 'all')",
            default="all",
        )
        selected_groups = _parse_group_selection(selection, groups)

    print(
        f"Analyzing {len(selected_groups)} group(s) with phantom '{args.phantom}' "
        f"and output root '{output_root}'."
    )

    manifest_rows: list[dict[str, Any]] = []
    failures = 0
    for group in selected_groups:
        try:
            outputs = _analyze_group(
                group=group,
                output_dir=output_root,
                phantom_key=args.phantom,
                origin_slice=args.origin_slice,
                phantom_roll=args.phantom_roll,
                save_pdf=save_pdf,
                save_csv=save_csv,
                save_json=save_json,
                subfolder_pattern=subfolder_pattern,
                basename_pattern=basename_pattern,
                logger=print,
            )
            row = asdict(group)
            row.update(outputs)
            row["phantom_model"] = args.phantom
            row["origin_slice_requested"] = args.origin_slice
            row["phantom_roll_requested"] = args.phantom_roll
            row["status"] = "OK"
            manifest_rows.append(row)
        except Exception as error:
            failures += 1
            row = asdict(group)
            row["phantom_model"] = args.phantom
            row["origin_slice_requested"] = args.origin_slice
            row["phantom_roll_requested"] = args.phantom_roll
            row["status"] = f"FAILED: {error}"
            manifest_rows.append(row)
            print(f"FAILED {group.group_id}: {error}", file=sys.stderr)
            if args.debug:
                traceback.print_exc()

    if args.manifest:
        manifest_path = output_root / "analysis_manifest.csv"
        _write_csv(manifest_path, manifest_rows)
        print(f"Manifest saved: {manifest_path}")

    if failures:
        print(
            f"Completed with failures: {len(selected_groups) - failures} succeeded, "
            f"{failures} failed.",
            file=sys.stderr,
        )
        return 1

    print(f"Completed successfully: {len(selected_groups)} group(s) analyzed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the pylinac command-line interface."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "catphan":
        try:
            return _run_catphan(args)
        except Exception as error:
            if getattr(args, "debug", False):
                traceback.print_exc()
            parser.error(str(error))
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
