"""Standard deviations, from blueprint to NeXus.

Each round trip generates a workbook from a blueprint, fills it in the way a
user would, converts it with excel_to_nexus and reads the NeXus file back.
"""

import copy
import json
import warnings

import nexusformat.nexus as nx
import numpy as np
import pytest
from openpyxl import load_workbook

from pynanomapper.datamodel.templates import blueprint as bp
from pynanomapper.datamodel.templates.excel_to_nexus import (
    excel_to_nexus,
    excel_to_protocol_application,
)
from pynanomapper.datamodel.templates.template_config import (
    parse_sd,
    split_value_sd,
)

DOSE_RESPONSE = {
    "template_name": "SD round trip",
    "template_uuid": "0c6a0b0e-0000-4000-8000-000000000001",
    "template_layout": "dose_response",
    "METHOD": "LDH",
    "EXPERIMENT": "cytotoxicity",
    "PROTOCOL_TOP_CATEGORY": "TOX",
    "PROTOCOL_CATEGORY_CODE": "ENM_0000068_SECTION",
    "provenance_project": "Project",
    "provenance_provider": "Lab",
    "METADATA_SAMPLE_INFO": [{"param_sample_name": "ID", "param_sample_group": "ID"}],
    "METADATA_SAMPLE_PREP": [
        {"param_sampleprep_name": "Medium", "param_sampleprep_group": "MEDIUM"}
    ],
    "METADATA_PARAMETERS": [
        {"param_name": "Instrument", "param_group": "INSTRUMENT"}
    ],
    "conditions": [
        {
            "conditon_name": "concentration",
            "condition_type": "c_concentration",
            "condition_unit": "ug/mL",
        }
    ],
    "data_sheets": ["data_raw", "data_processed", "data_calibration"],
    "raw_data_report": [
        {
            "raw_endpoint": "OD",
            "raw_unit": "au",
            "raw_endpoint_uncertainty": "SD",
            "raw_conditions": ["concentration"],
        },
        {"raw_endpoint": "blank", "raw_unit": "au", "raw_conditions": []},
    ],
    "question3": [
        {
            "result_name": "viability",
            "result_unit": "%",
            "result_endpoint_uncertainty": "SD",
            "results_conditions": ["concentration"],
        },
        {
            "result_name": "IC50",
            "result_unit": "ug/mL",
            "results_conditions": ["concentration"],
        },
    ],
    "calibration_report": [
        {
            "calibration_entry": "standard",
            "calibration_unit": "au",
            "calibration_entry_uncertainty": "SD",
            "calibration_conditions": [],
        }
    ],
}

PCHEM = {
    "template_name": "SD round trip",
    "template_uuid": "0c6a0b0e-0000-4000-8000-000000000002",
    "template_layout": "pchem",
    "METHOD": "DLS",
    "EXPERIMENT": "size",
    "PROTOCOL_TOP_CATEGORY": "P-CHEM",
    "PROTOCOL_CATEGORY_CODE": "PC_GRANULOMETRY_SECTION",
    "provenance_project": "Project",
    "provenance_provider": "Lab",
    "METADATA_SAMPLE_PREP": [
        {"param_sampleprep_name": "Medium", "param_sampleprep_group": "MEDIUM"}
    ],
    "METADATA_PARAMETERS": [
        {"param_name": "Instrument", "param_group": "INSTRUMENT"}
    ],
    "conditions": [
        {
            "conditon_name": "temperature",
            "condition_type": "c_replicate",
            "condition_unit": "C",
        }
    ],
    "raw_data_report": [
        {
            "raw_endpoint": "Intensity",
            "raw_aggregate": "RAW_DATA",
            "raw_unit": "au",
            "raw_endpoint_uncertainty": "SD",
            "raw_conditions": ["temperature"],
        }
    ],
    "question3": [
        {
            "result_name": "Size",
            "result_aggregate": "MEAN",
            "result_unit": "nm",
            "result_endpoint_uncertainty": "SD",
            "results_conditions": ["temperature"],
        },
        {"result_name": "PDI", "result_unit": "", "results_conditions": []},
    ],
}


def generate(tmp_path, blueprint):
    blueprint = copy.deepcopy(blueprint)
    path = tmp_path / "template.xlsx"
    if blueprint["template_layout"] == "pchem":
        bp.pchem_format_2excel(path, blueprint)
    else:
        info, result, raw, conditions, calibration = bp.get_template_frame(blueprint)
        bp.iom_format_2excel(path, info, result, raw, conditions, calibration)
        bp.add_hidden_jsondef(path, blueprint)
    return path


def header(sheet, row=1):
    return [cell.value for cell in sheet[row]]


def fill_table(sheet, rows, first_row, name_row=1):
    """Write `rows` ({column header: value}) below the header rows of a sheet."""
    columns = header(sheet, name_row)
    for number, values in enumerate(rows, start=first_row):
        for name, value in values.items():
            sheet.cell(row=number, column=columns.index(name) + 1, value=value)


def fill_dose_response(path, tables):
    book = load_workbook(path)
    for row in book["Test_conditions"].iter_rows():
        if row[0].value == "Select item from Project Materials list":
            row[1].value = "M1"
        if row[0].value == "Instrument":
            row[1].value = "plate reader"
    materials = book["Materials"]
    materials["B2"] = "M1"
    materials["C2"] = "M1"
    for sheet_name, rows in tables.items():
        fill_table(book[sheet_name], rows, first_row=3)
    book.save(path)


def fill_pchem(path, rows):
    book = load_workbook(path)
    materials = book["Materials"]
    materials["B2"] = "M1"
    materials["C2"] = "M1"
    book["SAMPLES"]["A4"] = "M1"  # below its three header rows
    results = book["Results_TABLE"]
    # header rows: top label, name, aggregate, unit
    columns = header(results, 2)
    for number, values in enumerate(rows, start=5):
        results.cell(row=number, column=1, value="M1")
        results.cell(row=number, column=2, value="P1")
        for name, value in values.items():
            results.cell(row=number, column=columns.index(name) + 1, value=value)
    setup = book["Experimental_setup"]
    setup.cell(row=5, column=header(setup, 3).index("Instrument") + 1, value="Zetasizer")
    book.save(path)


def signals(nxs_path):
    """{endpoint: (signal values, SD values or None)} of every NXdata."""
    found = {}

    def walk(group):
        for child in group.entries.values():
            if isinstance(child, nx.NXdata):
                signal = child.nxsignal
                errors = child.nxerrors
                found[signal.nxname] = (
                    np.asarray(signal.nxvalue, dtype=float).ravel(),
                    None
                    if errors is None
                    else np.asarray(errors.nxvalue, dtype=float).ravel(),
                )
            elif isinstance(child, nx.NXgroup):
                walk(child)

    walk(nx.nxload(str(nxs_path)))
    return found


def check(found, endpoint, values, errors):
    signal, sd = found[endpoint]
    np.testing.assert_allclose(signal, values)
    if errors is None:
        assert sd is None
    else:
        np.testing.assert_allclose(sd, errors)


@pytest.mark.parametrize(
    "cell, expected",
    [
        ("85.3 ± 4.1", (85.3, 4.1)),
        ("85.3±4.1", (85.3, 4.1)),
        (" -1.5e-3 +/- 2E-4 ", (-0.0015, 0.0002)),
        (85.3, (85.3, None)),
        ("n.d.", ("n.d.", None)),
        ("85.3 ± 4.1 %", ("85.3 ± 4.1 %", None)),
        ("85,3 ± 4,1", ("85,3 ± 4,1", None)),
        ("85.3 ± -4.1", ("85.3 ± -4.1", None)),
    ],
)
def test_split_value_sd(cell, expected):
    assert split_value_sd(cell) == expected


@pytest.mark.parametrize(
    "cell, expected",
    [(4.1, 4.1), ("4.1", 4.1), ("± 4.1", 4.1), ("+/-4.1", 4.1), ("n.d.", None)],
)
def test_parse_sd(cell, expected):
    assert parse_sd(cell) == expected


def test_dose_response_sd_columns(tmp_path):
    book = load_workbook(generate(tmp_path, DOSE_RESPONSE))
    raw = book["Raw_data_TABLE"]
    results = book["Results_TABLE"]
    calibration = book["Calibration_TABLE"]
    assert header(raw) == ["Material", "concentration", "OD", "OD SD", "blank"]
    assert header(raw, 2)[1:] == ["ug/mL", "au", "au", "au"]
    assert header(results) == [
        "Material", "concentration", "viability", "viability SD", "IC50"
    ]
    assert header(results, 2)[2:] == ["%", "%", "ug/mL"]
    assert header(calibration) == ["Sample", "standard", "standard SD"]


def test_no_sd_column_without_declared_uncertainty(tmp_path):
    blueprint = copy.deepcopy(DOSE_RESPONSE)
    for row in blueprint["raw_data_report"]:
        row["raw_endpoint_uncertainty"] = ""
    del blueprint["question3"][0]["result_endpoint_uncertainty"]
    blueprint["calibration_report"][0]["calibration_entry_uncertainty"] = "none"
    book = load_workbook(generate(tmp_path, blueprint))
    assert header(book["Raw_data_TABLE"]) == ["Material", "concentration", "OD", "blank"]
    assert header(book["Results_TABLE"]) == [
        "Material", "concentration", "viability", "IC50"
    ]
    assert header(book["Calibration_TABLE"]) == ["Sample", "standard"]


def test_declared_endpoint_keeps_the_sd_name(tmp_path):
    """A blueprint that already lists "viability SD" as an endpoint of its own
    gets no second column of that name, and it is converted as before."""
    blueprint = copy.deepcopy(DOSE_RESPONSE)
    blueprint["question3"].append(
        {
            "result_name": "viability SD",
            "result_unit": "%",
            "results_conditions": ["concentration"],
        }
    )
    path = generate(tmp_path, blueprint)
    assert header(load_workbook(path)["Results_TABLE"]) == [
        "Material", "concentration", "viability", "IC50", "viability SD"
    ]
    fill_dose_response(
        path,
        {
            "Results_TABLE": [
                {
                    "Material": "M1",
                    "concentration": 1,
                    "viability": 90,
                    "viability SD": 2,
                }
            ]
        },
    )
    effects = {e.endpoint: e for e in excel_to_protocol_application(path).effects}
    assert effects["viability"].signal.errorValue is None
    assert list(effects["viability SD"].signal.values.ravel()) == [2]


@pytest.mark.parametrize("factors", [["concentration"], []])
def test_dose_response_round_trip(tmp_path, factors):
    blueprint = copy.deepcopy(DOSE_RESPONSE)
    blueprint["data_sheets"] = ["data_raw", "data_processed"]
    for row in blueprint["raw_data_report"]:
        row["raw_conditions"] = factors
    for row in blueprint["question3"]:
        row["results_conditions"] = factors
    path = generate(tmp_path, blueprint)

    # Without factors, one row only: pyambit 0.0.2 from PyPI has no array
    # dimension to keep a second one on (values and SD alike).
    count = 2 if factors else 1

    def rows(*cells):
        result = []
        for number, values in enumerate(cells[:count], start=1):
            row = {"Material": "M1", **values}
            if factors:
                row["concentration"] = number
            result.append(row)
        return result

    fill_dose_response(
        path,
        {
            # SD column
            "Raw_data_TABLE": rows(
                {"OD": 0.5, "OD SD": 0.01, "blank": 0.1},
                {"OD": 0.7, "OD SD": "± 0.02", "blank": 0.1},
            ),
            # SD in the value cell, also for an endpoint without SD column;
            # the second row has none
            "Results_TABLE": rows(
                {"viability": "85.3 ± 4.1", "IC50": "12 +/- 3"},
                {"viability": 90.1, "IC50": 14},
            ),
        },
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        output = excel_to_nexus(path, tmp_path / "out.nxs")
    assert not [w for w in caught if "SD" in str(w.message)]

    found = signals(output)
    check(found, "OD", [0.5, 0.7][:count], [0.01, 0.02][:count])
    check(found, "blank", [0.1, 0.1][:count], None)
    check(found, "viability", [85.3, 90.1][:count], [4.1, np.nan][:count])
    check(found, "IC50", [12, 14][:count], [3, np.nan][:count])

    effects = {
        e.endpoint: e for e in excel_to_protocol_application(path).effects
    }
    assert effects["OD"].signal.errQualifier == "SD"
    assert effects["viability"].signal.errQualifier == "SD"
    assert effects["blank"].signal.errQualifier is None


def test_sd_only_in_a_later_row_keeps_the_qualifier(tmp_path):
    path = generate(tmp_path, DOSE_RESPONSE)
    fill_dose_response(
        path,
        {
            "Results_TABLE": [
                {"Material": "M1", "concentration": 1, "viability": 90.1},
                {"Material": "M1", "concentration": 2, "viability": "85.3 ± 4.1"},
            ]
        },
    )
    (effect,) = excel_to_protocol_application(path).effects
    assert effect.signal.errQualifier == "SD"
    np.testing.assert_allclose(effect.signal.errorValue, [np.nan, 4.1])


def test_workbook_generated_without_sd_column_still_converts(tmp_path):
    """Filled files from the older generator have no SD column, although the
    blueprint embedded in them declares SD."""
    path = generate(tmp_path, DOSE_RESPONSE)
    book = load_workbook(path)
    sheet = book["Results_TABLE"]
    sheet.delete_cols(header(sheet).index("viability SD") + 1)
    book.save(path)
    fill_dose_response(
        path,
        {
            "Results_TABLE": [
                {"Material": "M1", "concentration": 1, "viability": 90, "IC50": 5},
            ]
        },
    )
    effects = {e.endpoint: e for e in excel_to_protocol_application(path).effects}
    assert list(effects["viability"].signal.values.ravel()) == [90]
    assert effects["viability"].signal.errorValue is None
    assert effects["viability"].signal.errQualifier is None
    assert list(effects["IC50"].signal.values.ravel()) == [5]


def test_unreadable_and_conflicting_sd_warn(tmp_path):
    path = generate(tmp_path, DOSE_RESPONSE)
    fill_dose_response(
        path,
        {
            "Results_TABLE": [
                {"Material": "M1", "concentration": 1, "viability": "80 ± 4 %"},
                {
                    "Material": "M1",
                    "concentration": 2,
                    "viability": "85 ± 4",
                    "viability SD": 5,
                },
                {
                    "Material": "M1",
                    "concentration": 3,
                    "viability": 90,
                    "viability SD": "high",
                },
            ]
        },
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        (effect,) = excel_to_protocol_application(path).effects
    messages = " | ".join(str(w.message) for w in caught)
    assert "cannot read '80 ± 4 %'" in messages
    assert "differs from 5.0" in messages
    assert "'high' is not a number" in messages
    np.testing.assert_allclose(effect.signal.values.ravel(), [85, 90])
    np.testing.assert_allclose(effect.signal.errorValue.ravel(), [5, np.nan])


def test_nmparser_config_maps_sd_columns():
    config = bp.get_nmparser_config(copy.deepcopy(DOSE_RESPONSE))
    effects = {
        e["ENDPOINT"]: e for e in config["PROTOCOL_APPLICATIONS"][0]["EFFECTS"]
    }

    def columns(endpoint):
        effect = effects[endpoint]
        return (
            effect["VALUE"]["COLUMN_INDEX"],
            effect.get("ERR_VALUE", {}).get("COLUMN_INDEX"),
        )

    # Material, concentration, then each value with its SD column
    assert columns("OD") == ("C", "D")
    assert columns("BLANK") == ("E", None)
    assert columns("VIABILITY") == ("C", "D")
    assert columns("IC50") == ("E", None)


def test_data_entry_sd_goes_to_the_sd_column(tmp_path):
    path = generate(tmp_path, DOSE_RESPONSE)
    bp.write_customization_to_excel(
        path,
        DOSE_RESPONSE,
        {"de_results": [{"ep__viability": 90, "ep__viability__err": 2}]},
    )
    sheet = load_workbook(path)["Results_TABLE"]
    row = dict(zip(header(sheet), header(sheet, 3)))
    assert (row["viability"], row["viability SD"]) == (90, 2)


def test_pchem_sd_columns(tmp_path):
    sheet = load_workbook(generate(tmp_path, PCHEM))["Results_TABLE"]
    names = header(sheet, 2)
    assert names[2:] == [
        "temperature", "Intensity", "Intensity SD", "Size", "Size SD", "PDI"
    ]
    size = names.index("Size")
    for row in (3, 4):  # aggregate and unit
        assert header(sheet, row)[size + 1] == header(sheet, row)[size]


def test_pchem_round_trip(tmp_path):
    path = generate(tmp_path, PCHEM)
    fill_pchem(
        path,
        [
            {
                "temperature": 20,
                "Intensity": 1000,
                "Intensity SD": 10,
                "Size": "101 ± 3",
                "PDI": 0.1,
            },
            {
                "temperature": 37,
                "Intensity": "1100 ± 12",
                "Size": 105,
                "Size SD": 4,
                "PDI": 0.2,
            },
        ],
    )
    pa = excel_to_protocol_application(path)
    # (by value: pyambit versions differ in how they spell the parameter key)
    assert list(pa.parameters.values()) == ["Zetasizer"]

    found = signals(excel_to_nexus(path, tmp_path / "out.nxs"))
    check(found, "Intensity", [1000, 1100], [10, 12])
    check(found, "Size", [101, 105], [3, 4])
    check(found, "PDI", [0.1, 0.2], None)


def test_legacy_measuring_conditions_sheet_is_still_read(tmp_path):
    """Older pchem workbooks: Measuring_conditions with three header rows."""
    path = generate(tmp_path, PCHEM)
    fill_pchem(path, [{"temperature": 20, "Size": 101, "Size SD": 3}])
    book = load_workbook(path)
    setup = book["Experimental_setup"]
    setup.title = "Measuring_conditions"
    for merged in list(setup.merged_cells.ranges):
        setup.unmerge_cells(str(merged))
    setup.delete_rows(4)  # the unit row
    book.save(path)

    pa = excel_to_protocol_application(path)
    assert list(pa.parameters.values()) == ["Zetasizer"]
    (size,) = [e for e in pa.effects if e.endpoint == "Size"]
    np.testing.assert_allclose(size.signal.errorValue.ravel(), [3])
