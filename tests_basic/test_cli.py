from __future__ import annotations

from pylinac.cli import (
    AcquisitionGroup,
    _flatten_dict,
    _parse_group_selection,
    _render_template,
    _split_outpattern,
)


def _make_group() -> AcquisitionGroup:
    return AcquisitionGroup(
        group_id="G0001",
        series_instance_uid="1",
        study_instance_uid="2",
        series_number="3",
        modality="CT",
        station_name="Unit A",
        protocol_name="Head Protocol",
        study_description="Study",
        series_description="Series 1",
        acquisition_date="2024-01-02",
        acquisition_time="13-14-15",
        patient_id="P 01",
        patient_name="Jane Doe",
        num_files=42,
        folder_hint="/tmp/in",
        representative_file="/tmp/in/file.dcm",
        input_path="/tmp/in",
    )


def test_render_template_sanitizes_components() -> None:
    rendered = _render_template(
        "{patient_id}/{acquisition_date}/{protocol_name}",
        _make_group(),
    )
    assert rendered == "P 01/2024-01-02/Head Protocol"


def test_split_outpattern_returns_folder_and_basename() -> None:
    subfolder, basename = _split_outpattern(
        "analysis_results/{protocol_name}_{acquisition_date}-{acquisition_time}"
    )
    assert subfolder == "analysis_results"
    assert basename == "{protocol_name}_{acquisition_date}-{acquisition_time}"


def test_flatten_dict_serializes_lists() -> None:
    flattened = _flatten_dict(
        {
            "origin_slice": 4,
            "nested": {"value": 5},
            "items": [1, 2, 3],
        }
    )
    assert flattened == {
        "origin_slice": 4,
        "nested.value": 5,
        "items": "[1, 2, 3]",
    }


def test_parse_group_selection_by_id_and_index() -> None:
    groups = [
        _make_group(),
        AcquisitionGroup(
            **{**_make_group().__dict__, "group_id": "G0002", "protocol_name": "Pelvis"}
        ),
    ]
    selected = _parse_group_selection("1,g0002", groups)
    assert [group.group_id for group in selected] == ["G0001", "G0002"]
