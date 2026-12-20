"""Every substance gets only the rows about its own material.

Workbooks with several materials, converted with excel_to_nexus and read back
entry by entry, for both layouts.
"""

import copy
import os
import warnings
from pathlib import Path

import nexusformat.nexus as nx
import numpy as np
import pytest
from openpyxl import load_workbook

from pynanomapper.datamodel.templates.excel_to_nexus import (
    excel_to_nexus,
    excel_to_substances,
)
from pynanomapper.datamodel.templates.template_parser import (
    TemplateDesignerParser,
    generate_uuid,
)
from test_sd_round_trip import DOSE_RESPONSE, PCHEM, fill_table, generate, header

# the substance name users see for rows with a blank Material
UNASSIGNED_MATERIAL = "unassigned"

REAL_WORKBOOK = (
    Path(__file__).parent
    / "resources"
    / "data"
    / "13ba6ee8-8596-4462-9987-1eda31905d27.xlsx"
)


def dose_response(tmp_path, rows, materials=("M1", "M2"), factors=("concentration",),
                  identifiers=None):
    """A filled Results_TABLE workbook; `materials` are the selected ones and
    `identifiers` the (ERM identifier, ID) of the Materials rows."""
    blueprint = copy.deepcopy(DOSE_RESPONSE)
    blueprint["data_sheets"] = ["data_processed"]
    for row in blueprint["question3"]:
        row["results_conditions"] = list(factors)
    path = generate(tmp_path, blueprint)
    book = load_workbook(path)
    for row in book["Test_conditions"].iter_rows():
        if row[0].value == "Select item from Project Materials list":
            for column, material in enumerate(materials, start=1):
                row[column].value = material
    identifiers = identifiers or [(m, m) for m in materials]
    for number, (erm, material_id) in enumerate(identifiers, start=2):
        book["Materials"].cell(row=number, column=2, value=erm)
        book["Materials"].cell(row=number, column=3, value=material_id)
    fill_table(book["Results_TABLE"], rows, first_row=3)
    book.save(path)
    return path


def entries(nxs_path):
    """{material: {endpoint: (values, SD or None, {axis: values})}}"""
    found = {}

    def walk(group, material):
        for child in group.entries.values():
            if isinstance(child, nx.NXentry):
                # "<material>_<uuid>"
                walk(child, child.nxname.rsplit("_", 1)[0])
            elif isinstance(child, nx.NXdata):
                signal, errors = child.nxsignal, child.nxerrors
                found[material][signal.nxname] = (
                    np.asarray(signal.nxvalue, dtype=float).ravel().tolist(),
                    None
                    if errors is None
                    else np.asarray(errors.nxvalue, dtype=float).ravel().tolist(),
                    {
                        axis.nxname: np.asarray(axis.nxvalue).ravel().tolist()
                        for axis in (child.nxaxes or [])
                    },
                )
            elif isinstance(child, nx.NXgroup):
                if material is not None:
                    found.setdefault(material, {})
                walk(child, material)

    walk(nx.nxload(str(nxs_path)), None)
    return found


def converted(path, tmp_path):
    """The NeXus entries and the warning messages of one conversion."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        found = entries(excel_to_nexus(path, tmp_path / "out.nxs"))
    return found, [str(w.message) for w in caught if w.category is UserWarning]


def records(path):
    """{substance: [(endpoint, value, SD, qualifier)]}, routed but not arrayed."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        substances = TemplateDesignerParser(path).to_substances(
            convert_to_arrays=False
        )
    return {
        s.name: [
            (
                e.endpoint,
                e.result.loValue,
                e.result.errorValue,
                e.result.errQualifier,
            )
            for e in s.study[0].effects
        ]
        for s in substances.substance
    }


def row(material, viability, concentration=None, **more):
    cells = {"Material": material, "viability": viability, **more}
    if concentration is not None:
        cells["concentration"] = concentration
    return cells


@pytest.mark.parametrize("factors", [("concentration",), ()])
def test_dose_response_materials_keep_their_own_rows(tmp_path, factors):
    if factors:
        rows = [
            row("M1", "80 ± 1", 1, IC50=11),
            row("M2", 55, 5, IC50=21),
            row("M1", 70, 2, IC50=12),
            row("M2", "45 ± 3", 10, IC50=22),
            row("M2", "35 ± 4", 20, IC50=23),
        ]
    else:
        # one row each: see the note on pyambit 0.0.2 in test_sd_round_trip
        rows = [row("M1", "80 ± 1", IC50=11), row("M2", 55, IC50=21)]
    path = dose_response(tmp_path, rows, factors=factors)

    found, messages = converted(path, tmp_path)

    assert not messages
    assert set(found) == {"M1", "M2"}
    m1, m2 = found["M1"], found["M2"]
    if factors:
        assert m1["viability"][0] == [80, 70]
        np.testing.assert_allclose(m1["viability"][1], [1, np.nan])
        assert m1["viability"][2] == {"concentration": [1, 2]}
        assert m1["IC50"] == ([11, 12], None, {"concentration": [1, 2]})
        assert m2["viability"][0] == [55, 45, 35]
        np.testing.assert_allclose(m2["viability"][1], [np.nan, 3, 4])
        assert m2["viability"][2] == {"concentration": [5, 10, 20]}
        assert m2["IC50"] == ([21, 22, 23], None, {"concentration": [5, 10, 20]})
    else:
        # (without factors pyambit versions differ in the placeholder axis)
        assert m1["viability"][:2] == ([80], [1])
        assert m1["IC50"][:2] == ([11], None)
        assert m2["viability"][:2] == ([55], None)
        assert m2["IC50"][:2] == ([21], None)


def pchem(tmp_path, rows, materials=("M1", "M2"), factors=("temperature",)):
    """A filled pchem workbook; `rows` are (Material ID, temperature, Size)."""
    blueprint = copy.deepcopy(PCHEM)
    blueprint["data_sheets"] = ["data_processed"]
    for entry in blueprint["raw_data_report"]:
        entry["raw_conditions"] = list(factors)
    for entry in blueprint["question3"]:
        entry["results_conditions"] = list(factors)
    path = generate(tmp_path, blueprint)

    book = load_workbook(path)
    for number, material in enumerate(materials, start=2):
        book["Materials"].cell(row=number, column=2, value=material)
        book["Materials"].cell(row=number, column=3, value=material)
        book["SAMPLES"].cell(row=number + 2, column=1, value=material)
    results = book["Results_TABLE"]
    names = header(results, 2)
    for number, (material, temperature, size) in enumerate(rows, start=5):
        results.cell(row=number, column=1, value=material)
        results.cell(row=number, column=names.index("Size") + 1, value=size)
        if factors:
            column = names.index("temperature") + 1
            results.cell(row=number, column=column, value=temperature)
    book.save(path)
    return path


@pytest.mark.parametrize("factors", [("temperature",), ()])
def test_pchem_materials_keep_their_own_rows(tmp_path, factors):
    rows = [("M1", 20, "101 ± 3"), ("M2", 25, 201), ("M1", 37, 105),
            ("M2", 50, "205 ± 7")]
    if not factors:
        rows = rows[:2]
    path = pchem(tmp_path, rows, factors=factors)

    found, messages = converted(path, tmp_path)

    assert not messages
    assert set(found) == {"M1", "M2"}
    size1, sd1, axes1 = found["M1"]["Size"]
    size2, sd2, axes2 = found["M2"]["Size"]
    if factors:
        assert (size1, size2) == ([101, 105], [201, 205])
        np.testing.assert_allclose(sd1, [3, np.nan])
        np.testing.assert_allclose(sd2, [np.nan, 7])
        assert axes1 == {"temperature": [20, 37]}
        assert axes2 == {"temperature": [25, 50]}
    else:
        assert (size1, sd1, size2, sd2) == ([101], [3], [201], None)


def test_blank_and_unknown_materials_are_kept_apart_and_warned(tmp_path):
    path = dose_response(
        tmp_path,
        [
            row("M1", 80, 1),
            row(None, 33, 2),
            row("M9", 60, 3),
            row("  ", "44 ± 2", 4),
            row("M2", 50, 5),
        ],
    )

    found, messages = converted(path, tmp_path)

    assert set(found) == {"M1", "M2", "M9", UNASSIGNED_MATERIAL}
    assert found["M1"]["viability"][0] == [80]
    assert found["M2"]["viability"][0] == [50]
    assert found["M9"]["viability"][0] == [60]
    assert found[UNASSIGNED_MATERIAL]["viability"][0] == [33, 44]
    assert any("'M9'" in m and "no row in the Materials" in m for m in messages)
    assert any(
        "2 value(s) of ['viability'] have a blank Material" in m for m in messages
    )


def test_blank_material_goes_to_the_only_substance_with_a_warning(tmp_path):
    path = dose_response(
        tmp_path, [row("M1", 80, 1), row(None, 70, 2)], materials=("M1",)
    )
    found, messages = converted(path, tmp_path)
    assert set(found) == {"M1"}
    assert found["M1"]["viability"][0] == [80, 70]
    assert any("attributed to the only substance, 'M1'" in m for m in messages)


def test_empty_material_column_is_shared_by_every_substance(tmp_path):
    """The column is there but no cell is filled (Py-GC-MS: standards
    quantified in every run): every substance gets every record."""
    path = dose_response(tmp_path, [row(None, 80, 1), row("  ", 70, 2)])
    assert "Material" in header(load_workbook(path)["Results_TABLE"])

    values = {name: [v for _, v, _, _ in rows] for name, rows in records(path).items()}
    assert values == {"M1": [80, 70], "M2": [80, 70]}

    # the same for flat records passed in, as a merging pipeline does
    parser = TemplateDesignerParser(path)
    pa = parser.to_protocol_application(convert_to_arrays=False)
    with pytest.warns(UserWarning, match="No row names a Material"):
        substances = parser.to_substances(pa=pa, convert_to_arrays=False)
    assert [len(s.study[0].effects) for s in substances.substance] == [2, 2]

    found, _ = converted(path, tmp_path)
    assert set(found) == {"M1", "M2"}
    for material in ("M1", "M2"):
        assert found[material]["viability"][0] == [80, 70]


def test_material_named_by_id_only_keeps_its_catalogue_row(tmp_path):
    """Named in the data by "ID", not selected: still the catalogued material,
    with its type, not a minimal substance."""
    path = dose_response(
        tmp_path,
        [row("ERM-1", 80, 1), row("cat-2", 60, 2)],
        materials=("ERM-1",),
        identifiers=[("ERM-1", "cat-1"), ("ERM-2", "cat-2")],
    )
    book = load_workbook(path)
    sheet = book["Materials"]
    sheet.cell(row=3, column=header(sheet).index("type") + 1, value="metal oxide")
    book.save(path)

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        substances = TemplateDesignerParser(path).to_substances(
            convert_to_arrays=False
        )
    types = {s.name: s.substanceType for s in substances.substance}
    assert types == {"cat-1": None, "cat-2": "metal oxide"}
    assert [len(s.study[0].effects) for s in substances.substance] == [1, 1]


def strictly(path, **kwargs):
    """to_substances() where any UserWarning is a failure."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        return TemplateDesignerParser(path).to_substances(**kwargs).substance


@pytest.mark.parametrize("text", ["NA", "N/A", "None", "null", "nan"])
def test_material_id_that_looks_like_a_missing_value(tmp_path, text):
    path = dose_response(
        tmp_path, [row(text, 80, 1), row("M2", 60, 2)], materials=(text, "M2")
    )
    book = load_workbook(path)
    sheet = book["Materials"]
    sheet.cell(row=2, column=header(sheet).index("type") + 1, value="metal oxide")
    # a row without identifiers must not be taken for the material "nan"
    sheet.cell(row=4, column=header(sheet).index("Name") + 1, value="spare")
    book.save(path)

    substances = strictly(path, convert_to_arrays=False)

    assert {s.name: s.substanceType for s in substances} == {
        text: "metal oxide",
        "M2": None,
    }
    assert {s.name: [e.result.loValue for e in s.study[0].effects]
            for s in substances} == {text: [80], "M2": [60]}
    found, messages = converted(path, tmp_path)
    assert not messages
    # "/" cannot be part of a NeXus name
    assert set(found) == {text.replace("/", "_"), "M2"}


def test_pchem_material_id_na(tmp_path):
    path = pchem(
        tmp_path, [("NA", 20, 101), ("M2", 25, 201)], materials=("NA", "M2")
    )
    found, messages = converted(path, tmp_path)
    assert not messages
    assert {name: found[name]["Size"][0] for name in found} == {
        "NA": [101],
        "M2": [201],
    }


def test_selected_material_na_gets_the_shared_records(tmp_path):
    path = dose_response(tmp_path, [row(None, 80, 1)], materials=("NA", "M2"))
    values = {name: [v for _, v, _, _ in rows] for name, rows in records(path).items()}
    assert values == {"NA": [80], "M2": [80]}


def test_not_available_note_in_the_materials_sheet_is_not_an_id(tmp_path):
    """Two catalogue rows with "NA" as their ID stay two materials."""
    path = dose_response(
        tmp_path,
        [row("ERM-1", 80, 1), row("ERM-2", 60, 2)],
        materials=("ERM-1", "ERM-2"),
        identifiers=[("ERM-1", "NA"), ("ERM-2", "NA")],
    )
    assert [s.name for s in strictly(path)] == ["ERM-1", "ERM-2"]


def test_na_in_other_columns_is_still_missing(tmp_path):
    path = dose_response(
        tmp_path,
        [row("M1", "NA", 1), row("M1", 70, "NA"), row("M2", 60, 3)],
    )
    parser = TemplateDesignerParser(path)
    for name in ("viability", "concentration"):
        column = parser.pick_column(parser.results, name)
        assert parser.results[column].dtype.kind == "f"

    effects = {s.name: s.study[0].effects for s in strictly(path, convert_to_arrays=False)}

    assert [(e.result.loValue, e.conditions) for e in effects["M1"]] == [(70, {})]
    assert [e.result.loValue for e in effects["M2"]] == [60]


@pytest.mark.parametrize(
    "rows, materials, expected",
    [
        # partly blank; the row with no value at all is not a data row
        (
            [row("M1", 80, 1, IC50=1), row(None, 70, 2, IC50=2),
             row("M2", 60, 3), row(None, None, 4)],
            ("M1", "M2"),
            "1 of 3",
        ),
        # all blank, shared
        ([row(None, 80, 1, IC50=1), row("  ", 70, 2)], ("M1", "M2"), "2 of 2"),
        # one substance, where nothing else would say so
        ([row(None, 80, 1), row(None, 70, 2)], ("M1",), "2 of 2"),
    ],
)
def test_rows_without_a_material_are_counted(tmp_path, rows, materials, expected):
    path = dose_response(tmp_path, rows, materials=materials)
    _, messages = converted(path, tmp_path)
    counted = [m for m in messages if "Every data row needs a Material ID" in m]
    assert len(counted) == 1
    assert counted[0].startswith(f"Results_TABLE: {expected} data row(s)")


def test_pchem_rows_without_a_material_are_counted(tmp_path):
    path = pchem(tmp_path, [("M1", 20, 101), (None, 25, 201)])
    _, messages = converted(path, tmp_path)
    assert any(
        m.startswith("Results_TABLE: 1 of 2 data row(s) have no Material ID")
        for m in messages
    )


def test_dose_zero_stays_with_the_material_and_a_control_has_its_own_name(tmp_path):
    path = dose_response(
        tmp_path,
        [row("M1", 100, 0), row("M1", 80, 1), row("vehicle", 99, 0)],
        materials=("M1",),
    )
    found, _ = converted(path, tmp_path)
    assert found["M1"]["viability"][0] == [100, 80]
    assert found["M1"]["viability"][2] == {"concentration": [0, 1]}
    assert found["vehicle"]["viability"][0] == [99]


def test_material_uuid_is_per_prefix(tmp_path):
    """The same material id gives the same uuid within a prefix, whatever the
    workbook, and another one under another prefix."""
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
    first = dose_response(tmp_path / "a", [row("M1", 80, 1)], materials=("M1",))
    second = dose_response(tmp_path / "b", [row("M1", 55, 5)], materials=("M1",))

    def uuid_of(path, **kwargs):
        return strictly(path, **kwargs)[0].i5uuid

    assert uuid_of(first) == uuid_of(second) == generate_uuid("XLSX", "M1")
    assert uuid_of(first, uuid_prefix="PRJA") == uuid_of(second, uuid_prefix="PRJA")
    assert uuid_of(first, uuid_prefix="PRJA") != uuid_of(first, uuid_prefix="PRJB")


def filled_workbooks():
    folder = os.environ.get("TD_WORKBOOKS")
    if not folder:
        return []
    return sorted(
        p for p in Path(folder).rglob("*.xlsx") if not p.name.startswith("~$")
    )


@pytest.mark.parametrize("path", filled_workbooks(), ids=lambda p: p.name)
def test_workbooks_naming_no_material_share_every_record(path):
    """Optional check on real workbooks: set TD_WORKBOOKS to their folder."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            parser = TemplateDesignerParser(path)
        except Exception as err:
            pytest.skip(f"not a readable Template Designer workbook: {err}")
        pa = parser.to_protocol_application(convert_to_arrays=False)
        if not pa.effects or any(str(e.sampleID or "").strip() for e in pa.effects):
            pytest.skip("no records, or the data names materials")
        substances = parser.to_substances(pa=pa, convert_to_arrays=False).substance
    assert substances
    for substance in substances:
        assert substance.study[0].effects == pa.effects


def test_rows_may_name_the_erm_identifier_or_the_id(tmp_path):
    path = dose_response(
        tmp_path,
        [row("ERM-1", 80, 1), row("cat-1", 70, 2), row("cat-2", 60, 3)],
        materials=("ERM-1", "ERM-2"),
        identifiers=[("ERM-1", "cat-1"), ("ERM-2", "cat-2")],
    )
    values = {name: [v for _, v, _, _ in rows] for name, rows in records(path).items()}
    assert values == {"cat-1": [80, 70], "cat-2": [60]}


def test_numeric_materials_with_a_blank_cell(tmp_path):
    """The blank turns the column into floats; 1.0 is still material 1."""
    path = dose_response(
        tmp_path,
        [row(1, 80, 1), row(None, 70, 2), row(2, 60, 3)],
        materials=(1, 2),
    )
    values = {name: [v for _, v, _, _ in rows] for name, rows in records(path).items()}
    assert values == {"1": [80], "2": [60], UNASSIGNED_MATERIAL: [70]}


def test_only_rows_with_an_sd_get_the_qualifier(tmp_path):
    path = dose_response(
        tmp_path, [row("M1", 80, 1), row("M1", "70 ± 2", 2), row("M2", 60, 3)]
    )
    found = records(path)
    assert found["M1"] == [
        ("viability", 80, None, None),
        ("viability", 70, 2, "SD"),
    ]
    assert found["M2"] == [("viability", 60, None, None)]

    qualifiers = {
        s.name: s.study[0].effects[0].signal.errQualifier
        for s in excel_to_substances(path).substance
    }
    assert qualifiers == {"M1": "SD", "M2": None}


def test_selected_material_without_rows_gets_none(tmp_path):
    path = dose_response(tmp_path, [row("M1", 80, 1)])
    found, _ = converted(path, tmp_path)
    assert found["M1"]["viability"][0] == [80]
    assert found.get("M2", {}) == {}


def test_arrays_passed_in_cannot_be_split_and_say_so(tmp_path):
    path = dose_response(tmp_path, [row("M1", 80, 1), row("M2", 60, 2)])
    parser = TemplateDesignerParser(path)
    with pytest.warns(UserWarning, match="cannot be split by material"):
        parser.to_substances(pa=parser.to_protocol_application())


def sheet_values(path, sheet_name, endpoint):
    """{material: sorted values} straight from the cells of one column."""
    sheet = load_workbook(path, data_only=True)[sheet_name]
    columns = header(sheet)
    material, value = columns.index("Material"), columns.index(endpoint)
    result = {}
    for cells in sheet.iter_rows(min_row=3, values_only=True):
        if cells[value] is not None:
            result.setdefault(str(cells[material]).strip(), []).append(cells[value])
    return {name: sorted(values) for name, values in result.items()}


@pytest.mark.parametrize(
    "sheet_name, tag, key",
    [
        ("Raw_data_TABLE", "raw_data_report", "raw_endpoint"),
        ("Results_TABLE", "question3", "result_name"),
    ],
)
def test_real_workbook_with_two_materials(tmp_path, sheet_name, tag, key):
    parser = TemplateDesignerParser(REAL_WORKBOOK)
    found, _ = converted(REAL_WORKBOOK, tmp_path)
    routed = records(REAL_WORKBOOK)
    compared = 0
    for endpoint in (entry[key] for entry in parser.template_json[tag]):
        expected = sheet_values(REAL_WORKBOOK, sheet_name, endpoint)
        if not expected:
            continue
        assert len(expected) == 2, "the fixture should report two materials"
        for material, values in expected.items():
            own = sorted(v for e, v, _, _ in routed[material] if e == endpoint)
            np.testing.assert_allclose(own, values)
            signal = [v for v in found[material][endpoint][0] if np.isfinite(v)]
            np.testing.assert_allclose(sorted(signal), values)
        compared += 1
    assert compared
