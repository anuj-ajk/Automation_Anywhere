"""Template detection + rule-based normalization, and its place in the normalize flow (AI is the fallback).

Run:  python -m pytest -q tests/test_rule_normalizer.py
"""
from __future__ import annotations

import csv
import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from secr import rule_normalizer as rn  # noqa: E402
from secr import status as st  # noqa: E402
from secr import dropdowns as dd  # noqa: E402
from secr.dropdowns import DropdownReference  # noqa: E402
from secr.loader import NORMALIZED_SPECS, columns_of  # noqa: E402


# A small slice of the three dropdown mapping tables (the real ones are read from the DB at run time).
REF = DropdownReference(
    other_fuels=[("Fuel", "Gas oil", "Volume: litres"), ("Fuel", "Gas oil", "Weight: kg"),
                 ("Fuel", "Gas oil", "Weight: tonnes"), ("Fuel", "Natural gas", "Weight: kg"),
                 ("Purchased heat", "District heat & steam", "kWh"), ("Purchased cooling", "", "kWh"),
                 ("Refrigerant", "CFC-113", "Weight - kg")],
    vehicles=[("Company car", "Car"), ("Company car", "Van"), ("Fleet vehicle", "Van"), ("Sea", "Sea vessel"),
              ("Onsite Vehicles", "Other")],
    conversions=[("Car", "Diesel", "Cost", "n/a"), ("Car", "Diesel", "Mileage", "Car - Small"),
                 ("Car", "Diesel", "Mileage", "Car - Large"), ("Car", "Diesel", "Volume litres", "n/a"),
                 ("Car", "BEV", "Cost", "n/a"), ("Car", "BEV", "kWh", "n/a"),
                 ("Car", "BEV", "Mileage", "Electricity: Car - Small"),
                 ("Car", "Hybrid", "Volume litres: petrol", "n/a"), ("Car", "Hybrid", "Volume litres: unknown", "n/a"),
                 ("Car", "Hybrid", "Cost: unknown", "n/a"), ("Car", "Hybrid", "Mileage", "Car - Small"),
                 ("Van", "Diesel", "Volume litres", "n/a"), ("Sea vessel", "Diesel", "Weight tonnes", "n/a"),
                 ("Sea vessel", "Diesel", "Weight kg", "n/a")],
    metric_types=[("TURNOVER", "Turnover"), ("REVENUE", "Revenue"), ("FTE", "Employees (FTE)"),
                  ("FLOOR_AREA", "Floor Area")],
    metric_scopes=[("GLOBAL", "Global (including UK)"), ("UK", "UK company level"),
                   ("GLOBAL_EX_UK", "Global (excluding UK)")])


def _xlsx(path: Path, rows: list[list]) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def _template_rows(cat: str, *data: dict) -> list[list]:
    """Header of the template + data rows given as {header: value}."""
    headers = list(rn.TEMPLATES[cat][1])
    return [headers] + [[d.get(h) for h in headers] for d in data]


def _run(tmp_path, cat, *data, name="s", ref=REF):
    out = rn.try_normalize(_xlsx(tmp_path / f"{name}.xlsx", _template_rows(cat, *data)), tmp_path / "out",
                           dropdowns=ref)
    assert out.matched, out.reason
    with out.csvs[cat].open(encoding="utf-8", newline="") as fh:
        return out, list(csv.DictReader(fh))


# ---------------------------------------------------------------- detection
@pytest.mark.parametrize("cat", sorted(rn.TEMPLATES))
def test_every_template_is_recognised_and_writes_the_agents_columns(tmp_path, cat):
    first = {h: "x" for h in rn.TEMPLATES[cat][1]}
    out, rows = _run(tmp_path, cat, first)
    assert out.category == cat and out.rows == 1
    assert list(rows[0]) == [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]


def test_headers_match_the_shipped_template_files():
    folder = Path(r"D:\Automation_Anywhere\Templates")
    if not folder.exists():
        pytest.skip("Templates folder not available")
    from openpyxl import load_workbook

    found = 0
    for f in folder.glob("*.xlsx"):
        if f.name.startswith("~$"):      # Excel lock file of a template that is open
            continue
        wb = load_workbook(f, read_only=True, data_only=True)
        for ws in wb.worksheets:
            if ws.sheet_state != "visible" or ws.title == "Instructions":
                continue
            header = next(ws.iter_rows(max_row=1, values_only=True))
            cat, _cols, why = rn.detect([list(header)])
            assert cat, f"{f.name}/{ws.title}: {why}"
            found += 1
        wb.close()
    assert found >= 9


def test_header_order_case_and_punctuation_do_not_matter():
    headers = list(reversed(rn.TEMPLATES["metrics"][1]))
    headers = [h.upper().replace(" ", "") for h in headers]
    assert rn.detect([headers])[0] == "metrics"


@pytest.mark.parametrize("rows, why", [
    ([["Site", "Fuel", "Litres"], ["a", "b", 1]], "do not match"),
    ([["Quarterly report"], list(rn.TEMPLATES["metrics"][1]), ["a"] * 8], "not a header row"),
    ([list(rn.TEMPLATES["metrics"][1]) + ["Extra column"], ["x"] * 9], "extra"),
    ([[h for h in rn.TEMPLATES["metrics"][1] if h != "Unit"], ["x"] * 7], "missing"),
    ([list(rn.TEMPLATES["metrics"][1]) + [None], ["x"] * 8 + ["hidden data"]], "no heading"),
])
def test_other_layouts_are_not_matched_so_the_ai_gets_them(rows, why):
    cat, _cols, reason = rn.detect(rows)
    assert cat == "" and why in reason, reason


def test_try_normalize_never_raises(tmp_path):
    bad = tmp_path / "broken.xlsx"
    bad.write_bytes(b"not a workbook")
    out = rn.try_normalize(bad, tmp_path / "out")
    assert not out.matched and "rule error" in out.reason


# ---------------------------------------------------------------- values
def test_dates_and_numbers():
    assert rn.to_date(dt.datetime(2024, 4, 1)) == ("2024-04-01", True)
    assert rn.to_date("01/04/2024") == ("2024-04-01", True)          # day first
    assert rn.to_date("1 Apr 2024") == ("2024-04-01", True)
    assert rn.to_date("2024-04-01 00:00:00") == ("2024-04-01", True)
    assert rn.to_date("") == ("", True)
    assert rn.to_date("31/02/2025") == ("31/02/2025", False)
    assert rn.to_number(-12.5) == ("-12.5", True)                    # negatives are kept
    assert rn.to_number("1,234.5") == ("1234.5", True)
    assert rn.to_number(0.1 + 0.2) == ("0.30000000000000004", True)
    assert rn.to_number("approx 500") == ("approx 500", False)
    assert rn.text(1610031269013.0) == "1610031269013"


# ---------------------------------------------------------------- categories
def test_portfolio_self_generation_dates_and_merge(tmp_path):
    base = {"Site Name": "Leeds", "Address Line 1": "1 Road", "Utility Type": "Electricity",
            "Supply Source": "Utility Supplier", "MPAN / MPRN": 1610031269013, "Supplier Name": "EDF",
            "Contract Start Date": dt.datetime(2024, 4, 1), "Subsidiary Company": "  Acme Ltd "}
    solar = {**base, "Supply Source": "Self-Generation", "MPAN / MPRN": "SOLAR-1", "Supplier Name": None,
             "Contract Start Date": None}
    _, rows = _run(tmp_path, "portfolio", base, dict(base), solar)
    assert len(rows) == 2                                            # the exact repeat is merged
    grid, gen = rows
    assert grid["Utility_Type"] == "Electricity" and grid["Utility_Supplier_Landlord"] == "Utility Supplier"
    assert grid["MPAN_MPRN_or_Reference"] == "1610031269013"
    assert grid["Supplier_Contract_Start_Date"] == "2024-04-01"
    assert grid["Subsidiary_Company"] == "Acme Ltd"                  # only trimmed
    assert grid["Error_Code"] == "" and grid["Normalization_Confidence"] == "High"
    assert gen["Utility_Type"] == "Self-Generation" and gen["Utility_Supplier_Landlord"] == ""
    assert gen["Supplier_name"] == "" and gen["Error_Code"] == ""    # blank supplier is expected here


def test_rows_with_problems_are_kept_and_flagged_in_order(tmp_path):
    bad = {"Site Name": None, "Address Line 1": "1 Road", "Utility Type": "Water", "Supply Source": "Utility Supplier",
           "MPAN / MPRN": "1", "Supplier Name": "EDF", "Contract Start Date": "31/02/2025"}
    out, rows = _run(tmp_path, "portfolio", bad)
    assert out.rows == 1 and out.flagged_rows == 1
    r = rows[0]
    codes, fields = r["Error_Code"].split("; "), r["Error_Field"].split("; ")
    assert len(codes) == len(fields) == len(r["Error_Value"].split("; ")) == len(r["Error_Message"].split("; "))
    assert {"INVALID_MAPPING", "INVALID_DATE_FORMAT", "INCOMPLETE_DATA"} <= set(codes)
    assert r["Normalization_Confidence"] == "Low" and r["Supplier_Contract_Start_Date"] == "31/02/2025"


def test_transport_units_onsite_charging_and_non_uk(tmp_path):
    ev = {"Transport Category": "Company car", "Vehicle": "Car", "Fuel": "BEV", "Vehicle Class": "Car - Small",
          "Date From": dt.datetime(2024, 4, 1), "Date To": dt.datetime(2025, 3, 31), "Distance Unit": "Miles",
          "Business Distance": 1000, "Fuel Quantity": 250, "Cost": 90, "Currency": "GBP",
          "Onsite Charging % (EV/PHEV only)": 0.6, "Country": "Ireland"}
    diesel = {**ev, "Fuel": "Diesel", "Onsite Charging % (EV/PHEV only)": "60%", "Quantity Unit": "litres",
              "Country": None}
    _, rows = _run(tmp_path, "transport", ev, diesel)
    a, b = rows
    assert (a["Measurement_Unit_Type_1"], a["Units_1"], a["Measurement_Unit_1"]) == ("Mileage", "1000", "miles")
    assert (a["Measurement_Unit_Type_3"], a["Units_3"], a["Measurement_Unit_3"]) == ("kWh", "250", "kWh")  # BEV, no unit
    assert a["Vehicle_Class"] == "Electricity: Car - Small"          # the table's class for a battery electric car
    assert (a["Measurement_Unit_Type_4"], a["Units_4"], a["Measurement_Unit_4"]) == ("Cost", "90", "GBP")
    assert a["Onsite_Charging_Percent"] == "60" and a["Non_UK_Data"] == "Yes" and a["Error_Code"] == ""
    assert b["Measurement_Unit_Type_3"] == "Volume litres" and b["Non_UK_Data"] == ""   # the table's spelling
    assert b["Error_Code"] == "INVALID_MAPPING" and b["Error_Field"].startswith("Onsite Charging")  # not an EV


def test_half_hourly_mwh_is_converted_and_missing_slots_stay_blank(tmp_path):
    row = {"MPAN / MPRN": 1610031269013, "Date": dt.datetime(2024, 10, 1), "Unit": "MWh", "00:30": 0.005, "24:00": "2"}
    _, rows = _run(tmp_path, "half_hourly_data", row)
    r = rows[0]
    assert r["MPANCore1"] == "1610031269013" and r["Utility"] == "Electricity" and r["Date"] == "2024-10-01"
    assert r["HH_0030"] == "5" and r["HH_0000"] == "2000" and r["HH_0100"] == "" and r["Error_Code"] == ""


def test_invoice_vat_other_metrics_and_energy_efficiency(tmp_path):
    inv = {"Site Name": "Leeds", "Utility Type": "Gas", "MPAN / MPRN": "7412098305", "Supplier Name": "BG",
           "Invoice Number": "INV-1", "Invoice Date": dt.datetime(2024, 5, 5), "Date From": dt.datetime(2024, 4, 1),
           "Date To": dt.datetime(2024, 4, 30), "Read Type": "Estimated", "Consumption Unit": "kWh",
           "Consumption": 100, "Currency": "GBP", "Cost exc VAT": 100, "Cost inc VAT": 120}
    _, rows = _run(tmp_path, "invoice", inv, name="inv")
    r = rows[0]
    assert (r["Cost"], r["VAT"], r["EstimatedInvoice"], r["InvoiceDate"], r["PreviousInvoiceDate"]) == (
        "120", "20", "Y", "2024-05-05", "2024-04-01")

    met = {"Metric": "Full-time employees (FTE)", "Date From": "01/04/2024", "Date To": "31/03/2025", "Unit": "FTE",
           "Value": 842.5, "Metric Scope": "UK only"}
    _, rows = _run(tmp_path, "metrics", met, name="met")
    assert rows[0]["Company_Level_Metric_Type"] == "Employees (FTE)" and rows[0]["Metric_Scope"] == "UK company level"

    ee = {"Initiative": "LED", "Category": "Lighting", "Year Implemented": dt.date.today().year + 1,
          "Saving Unit": "kWh", "Estimated Saving": 85000}
    _, rows = _run(tmp_path, "energy_efficiency_narrative", ee, name="ee")
    assert rows[0]["Initiative_Type"] == "Planned" and rows[0]["Impact_on_Business_Operations"] == "85000 kWh"


def test_other_fuels_and_landlord(tmp_path):
    of = {"Site or Description": "Gen", "Emission Source": "Fuel", "Fuel or Type": "Gas oil",
          "Date From": "01/04/2024", "Date To": "31/03/2025", "Unit": "litres", "Quantity": 2400}
    _, rows = _run(tmp_path, "other_fuels", {**of, "Emission Source": "fuel", "Fuel or Type": "GAS OIL"}, name="of")
    assert (rows[0]["Measurement_Unit_Type"], rows[0]["Units"], rows[0]["Error_Code"]) == ("Volume: litres", "2400", "")
    assert rows[0]["Emission_Source"] == "Fuel" and rows[0]["Fuel"] == "Gas oil"    # the table's spelling

    ll = {"Site Name": "Man", "Utility Type": "Electricity", "Charge Basis": "Metered Supply",
          "Date From": "01/04/2024", "Date To": "31/03/2025"}   # no kWh, cost or floor area
    _, rows = _run(tmp_path, "landlord", ll, name="ll")
    assert rows[0]["Error_Code"] == "INCOMPLETE_DATA"


# ---------------------------------------------------------------- dropdown mapping tables
def _tr(**kw):
    base = {"Transport Category": "Company car", "Vehicle": "Car", "Fuel": "Diesel", "Vehicle Class": "Car - Small",
            "Date From": "01/04/2024", "Date To": "31/03/2025", "Distance Unit": "miles", "Business Distance": 100}
    return {**base, **kw}


def _issues(row):
    return list(zip(row["Error_Code"].split("; "), row["Error_Field"].split("; "))) if row["Error_Code"] else []


def test_transport_chain_is_checked_category_vehicle_fuel_class(tmp_path):
    good = _tr(**{"Transport Category": "company CAR"})
    bad_cat = _tr(**{"Transport Category": "Spaceship"})
    bad_vehicle = _tr(Vehicle="Sea vessel")                       # not a vehicle of Company car
    bad_fuel = _tr(Fuel="Coal")                                   # not a fuel of Car
    bad_class = _tr(**{"Vehicle Class": "Car - Huge"})
    no_distance_type = _tr(Vehicle="Van", **{"Vehicle Class": "Van - Average"})   # Van/Diesel has no Mileage row
    _, rows = _run(tmp_path, "transport", good, bad_cat, bad_vehicle, bad_fuel, bad_class, no_distance_type)
    g, c, v, f, k, d = rows
    assert g["Error_Code"] == "" and g["Transport_Category_Emission_Source"] == "Company car"
    assert _issues(c) == [("INVALID_MAPPING", "Transport Category")] and c["Vehicle"] == "Car"   # kept as written
    assert _issues(v) == [("INVALID_MAPPING", "Vehicle")] and v["Vehicle"] == "Sea vessel"
    assert _issues(f) == [("INVALID_MAPPING", "Fuel")] and f["Fuel"] == "Coal"
    assert _issues(k) == [("INVALID_MAPPING", "Vehicle Class")] and k["Vehicle_Class"] == "Car - Huge"
    assert _issues(d) == [("INVALID_MAPPING", "Business Distance")]
    assert all(r["Normalization_Confidence"] != "High" for r in (c, v, f, k, d))


def test_transport_unit_type_comes_from_the_table(tmp_path):
    hybrid = _tr(Fuel="Hybrid", **{"Fuel Quantity": 40, "Quantity Unit": "litres", "Cost": 55, "Currency": "GBP"})
    sea = {"Transport Category": "Sea", "Vehicle": "Sea vessel", "Fuel": "Diesel", "Date From": "01/04/2024",
           "Date To": "31/03/2025", "Fuel Quantity": 3, "Quantity Unit": "Tonnes"}
    litres_for_sea = {**sea, "Quantity Unit": "litres"}           # the table only has weights for a sea vessel
    _, rows = _run(tmp_path, "transport", hybrid, sea, litres_for_sea)
    h, s, bad = rows
    # Hybrid only has fuel-specific variants: 'unknown' is taken and said so
    assert (h["Measurement_Unit_Type_3"], h["Measurement_Unit_Type_4"]) == ("Volume litres: unknown", "Cost: unknown")
    assert h["Normalization_Confidence"] == "Medium" and h["Error_Code"] == ""
    assert (s["Measurement_Unit_Type_3"], s["Measurement_Unit_3"], s["Error_Code"]) == ("Weight tonnes", "tonnes", "")
    assert _issues(bad) == [("INVALID_MAPPING", "Quantity Unit")]


def test_other_fuels_unit_fuel_and_source_are_checked(tmp_path):
    base = {"Emission Source": "Fuel", "Fuel or Type": "Natural gas", "Date From": "01/04/2024",
            "Date To": "31/03/2025", "Unit": "kg", "Quantity": 5}
    litres_of_gas = {**base, "Unit": "litres"}                    # the table only has kg / tonnes for Natural gas
    unknown_fuel = {**base, "Fuel or Type": "Moon dust"}
    unknown_source = {**base, "Emission Source": "Magic"}
    cooling = {**base, "Emission Source": "Purchased cooling", "Fuel or Type": "Purchased cooling", "Unit": "kWh"}
    refrigerant = {**base, "Emission Source": "Refrigerant", "Fuel or Type": "CFC-113"}
    _, rows = _run(tmp_path, "other_fuels", base, litres_of_gas, unknown_fuel, unknown_source, cooling, refrigerant)
    ok, lit, fuel, src, cool, ref_ = rows
    assert ok["Error_Code"] == "" and ok["Measurement_Unit_Type"] == "Weight: kg"
    assert _issues(lit) == [("INVALID_MAPPING", "Unit")] and lit["Measurement_Unit"] == "litres"
    assert _issues(fuel) == [("INVALID_MAPPING", "Fuel or Type")]
    assert _issues(src) == [("INVALID_MAPPING", "Emission Source")]
    assert cool["Error_Code"] == "" and cool["Fuel"] == "" and cool["Measurement_Unit_Type"] == "kWh"
    assert ref_["Error_Code"] == "" and ref_["Measurement_Unit_Type"] == "Weight - kg"   # as the table writes it


def test_transport_and_other_fuels_need_the_dropdown_tables(tmp_path):
    for cat, row in (("transport", _tr()), ("other_fuels", {"Emission Source": "Fuel"}), ("metrics", METRIC)):
        out = rn.try_normalize(_xlsx(tmp_path / f"{cat}.xlsx", _template_rows(cat, row)), tmp_path / "out")
        assert not out.matched and "dropdown mapping tables" in out.reason
    # the other templates do not depend on them
    out = rn.try_normalize(_xlsx(tmp_path / "p.xlsx", _template_rows("landlord", {"Site Name": "x"})), tmp_path / "out")
    assert out.matched


def _seed_reference():
    """The real tables from the seed files (identical in esgdb/seed and Factor_Normalizer/Dropdown Seed)."""
    import re

    for folder in (Path(r"D:\AppsmithSECR\esgdb\seed"), Path(r"D:\Automation_Anywhere\Factor_Normalizer\Dropdown Seed")):
        if (folder / "DropdownOtherFuelMapping.sql").exists():
            break
    else:
        pytest.skip("dropdown seed files not available")
    token = re.compile(r"'((?:[^']|\'\')*)'|_utf8mb4 X'([0-9A-Fa-f]*)'|NULL|-?\d+")

    def rows(name, start=r"^\t\(\d+,"):
        out = []
        for line in (folder / f"{name}.sql").read_text(encoding="utf-8").splitlines():
            if re.match(start, line):
                out.append([m.group(1) if m.group(1) is not None else
                            (bytes.fromhex(m.group(2)).decode() if m.group(2) is not None else None)
                            for m in token.finditer(line)])
        return out

    metric_types = [(r[1], r[2]) for r in rows("RefMetricType")]
    metric_scopes = [(r[0], r[1]) for r in rows("RefMetricScope", r"^\t\('")]
    return DropdownReference(
        [(r[1], r[2], r[3]) for r in rows("DropdownOtherFuelMapping")],
        [(r[1], r[2]) for r in rows("DropdownTransportVehicleMapping")],
        [(r[1], r[2], r[3], r[4]) for r in rows("DropdownTransportConversionMapping")],
        metric_types, metric_scopes)


def test_every_real_dropdown_combination_validates_cleanly(tmp_path):
    """Each row of the real tables, written the way a client would pick it, must come out without an issue."""
    ref = _seed_reference()
    assert len(ref.other_fuels) > 200 and len(ref.conversions) > 100
    of_rows, seen = [], set()
    for s, f, t in ref.other_fuels:
        unit = {"litres": "litres", "kg": "kg", "tonnes": "tonnes", "kwh": "kWh"}[dd.other_fuel_kind(t)]
        if (s, f, unit) not in seen:
            seen.add((s, f, unit))
            of_rows.append({"Emission Source": s, "Fuel or Type": f or s, "Date From": "01/04/2024",
                            "Date To": "31/03/2025", "Unit": unit, "Quantity": 1})
    _, rows = _run(tmp_path, "other_fuels", *of_rows, ref=ref, name="allof")
    assert [r for r in rows if r["Error_Code"]] == []

    tr_rows = []
    for cat, veh in ref.vehicles:
        for v, f, t, c in ref.conversions:
            if v != veh:
                continue
            kind = dd.transport_kind(t)[0]
            row = {"Transport Category": cat, "Vehicle": v, "Fuel": f, "Date From": "01/04/2024",
                   "Date To": "31/03/2025"}
            if kind == "distance":
                row.update({"Business Distance": 1, "Distance Unit": "miles", "Vehicle Class": c.split(": ")[-1]})
            elif kind == "cost":
                row.update({"Cost": 1, "Currency": "GBP"})
            else:
                row.update({"Fuel Quantity": 1, "Quantity Unit": {"litres": "litres", "kwh": "kWh", "kg": "kg",
                                                                   "tonnes": "tonnes"}[kind]})
            tr_rows.append(row)
    _, rows = _run(tmp_path, "transport", *tr_rows, ref=ref, name="alltr")
    assert [(r["Vehicle"], r["Fuel"], r["Error_Field"]) for r in rows if r["Error_Code"]] == []


def test_the_templates_own_dropdown_lists_are_all_in_the_tables():
    """Every category / vehicle / fuel the Lists sheet of the template offers exists in the mapping tables."""
    folder = Path(r"D:\Automation_Anywhere\Templates")
    if not (folder / "Transport_Template.xlsx").exists():
        pytest.skip("Templates folder not available")
    from openpyxl import load_workbook

    ref = _seed_reference()
    ws = load_workbook(folder / "Transport_Template.xlsx", read_only=True, data_only=True)["Lists"]
    cols = {}
    for row in ws.iter_rows(values_only=True):
        for i, v in enumerate(row):
            if v not in (None, ""):
                cols.setdefault(i, []).append(str(v))
    lists = {c[0]: c[1:] for c in cols.values()}
    categories = {"TR_Company_car": "Company car", "TR_Fleet_vehicle": "Fleet vehicle", "TR_Grey_fleet": "Grey fleet",
                  "TR_Air": "Air", "TR_Sea": "Sea", "TR_Onsite_vehicles": "Onsite Vehicles"}
    for name, category in categories.items():
        assert ref.category(category) == category, category
        for vehicle in lists[name]:
            assert ref.vehicle(category, vehicle), (category, vehicle)
    vehicle_fuels = {"TF_Car": "Car", "TF_Van": "Van", "TF_HGV": "HGV", "TF_Motorbike": "Motorbike",
                     "TF_Road_all": "Road all", "TF_Air_plane": "Air plane", "TF_Sea_vessel": "Sea vessel",
                     "TF_Other": "Other"}
    # Known gap in the tables (checked 2026-12-21): the template offers Biodiesel HVO for these vehicles but
    # DropdownTransportConversionMapping has no row for it, so such a row is flagged INVALID_MAPPING. When the rows
    # are added this set must shrink; any other combination missing from the tables fails the test.
    known_gaps = {("Car", "Biodiesel HVO"), ("Van", "Biodiesel HVO"), ("HGV", "Biodiesel HVO")}
    missing = {(vehicle, fuel) for name, vehicle in vehicle_fuels.items() for fuel in lists[name]
               if not ref.fuel(vehicle, fuel)}
    assert missing == known_gaps, missing ^ known_gaps


# ---------------------------------------------------------------- the flow: rules first, AI as the fallback
def _flow_with(tmp_path, sheets: dict[str, list[list]], rule_based=True, tables=True):
    import requests_stub  # noqa: F401
    from openpyxl import Workbook
    from test_pipeline import CountingAI, FakeDb, FakeStorage, _metrics_csv
    from secr.logging_setup import get_logger
    from secr.loader import StagingLoader
    from secr.normalize import NormalizeFlow

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    src = tmp_path / "src.xlsx"
    wb.save(src)
    ai = CountingAI(str(_metrics_csv(tmp_path / "m.csv")), answer_after=1, delay=0)
    db = FakeDb({})
    flow = NormalizeFlow(db, FakeStorage(src), ai, StagingLoader("tester", True, 5, 1000, get_logger()),
                         poll_interval=0, max_poll_attempts=3, sleep=lambda s: None)
    flow.rule_based = rule_based
    if tables:                       # the fake DB cannot be queried: hand over the reference tables
        flow._dropdowns = REF
    return ai, db, flow


def _run_flow(tmp_path, flow, file_id=77):
    from test_pipeline import _row
    from secr.logging_setup import get_logger
    from secr.models import BatchContext

    ctx = BatchContext("40", "5", "ACME", "2024-04-01", "2025-03-31", tmp_path / "w")
    return flow.run_file(ctx, _row("40", file_id), get_logger())


METRIC = {"Metric": "Turnover", "Date From": "01/04/2024", "Date To": "31/03/2025", "Unit": "GBP", "Value": 5}


def test_template_file_is_loaded_without_calling_the_ai(tmp_path):
    ai, db, flow = _flow_with(tmp_path, {"Metrics": _template_rows("metrics", METRIC, {**METRIC, "Value": 6})})
    out = _run_flow(tmp_path, flow)
    assert out.status == st.COMPLETED, out
    assert ai.created == 0
    assert db.inserted["Staging_Metrics"] == 2 and db.categories["77"] == ["Metrics"]


def test_other_layout_still_goes_to_the_ai_and_both_load(tmp_path):
    ai, db, flow = _flow_with(tmp_path, {"Metrics": _template_rows("metrics", METRIC),
                                         "Free form": [["a", "b"], [1, 2]]})
    out = _run_flow(tmp_path, flow)
    assert out.status == st.COMPLETED, out
    assert ai.created == 1                                       # only the free-form sheet
    assert db.inserted["Staging_Metrics"] == 1 + 1               # rule row + the fake AI's row


def test_rules_can_be_switched_off(tmp_path):
    ai, db, flow = _flow_with(tmp_path, {"Metrics": _template_rows("metrics", METRIC)}, rule_based=False)
    out = _run_flow(tmp_path, flow)
    assert out.status == st.COMPLETED and ai.created == 1


def test_transport_sheet_uses_the_tables_when_readable_else_goes_to_the_ai(tmp_path, monkeypatch):
    sheet = {"Transport": _template_rows("transport", _tr())}
    # the fake DB cannot be queried: the dropdown tables are unreadable, so the AI gets the sheet
    ai, db, flow = _flow_with(tmp_path, sheet, tables=False)
    assert _run_flow(tmp_path, flow).status == st.COMPLETED
    assert ai.created == 1 and "Staging_Transport" not in db.inserted

    # readable: the rules load it and the AI is not called (the tables are read once per run, not per file)
    reads = []
    monkeypatch.setattr(DropdownReference, "from_session", classmethod(lambda cls, s: reads.append(1) or REF))
    (tmp_path / "ok").mkdir()
    ai, db, flow = _flow_with(tmp_path / "ok", sheet, tables=False)
    assert _run_flow(tmp_path / "ok", flow, 77).status == st.COMPLETED
    assert _run_flow(tmp_path / "ok", flow, 78).status == st.COMPLETED
    assert ai.created == 0 and db.inserted["Staging_Transport"] == 2 and len(reads) == 1


def test_metric_type_and_scope_are_checked_against_the_ref_tables(tmp_path):
    base = {"Date From": "01/04/2024", "Date To": "31/03/2025", "Unit": "GBP", "Value": 5}
    rows_in = [
        {**base, "Metric": "turnover"},                                   # any case -> the table's name
        {**base, "Metric": "FTE"},                                        # by code
        {**base, "Metric": "Headcount (FTE)"},                            # wording the agent prompt maps
        {**base, "Metric": "Number of stores"},                           # not standard: kept, no error
        {**base, "Metric": "Revenue", "Metric Scope": "global (excluding uk)"},
        {**base, "Metric": "Revenue", "Metric Scope": "GLOBAL_EX_UK"},    # by code
        {**base, "Metric": "Revenue", "Metric Scope": "Outside UK"},      # wording -> table name
        {**base, "Metric": "Revenue", "Metric Scope": "Galactic"},        # fits none
    ]
    _, rows = _run(tmp_path, "metrics", *rows_in)
    assert [r["Company_Level_Metric_Type"] for r in rows[:4]] == ["Turnover", "Employees (FTE)", "Employees (FTE)",
                                                                  "Number of stores"]
    assert all(r["Error_Code"] == "" for r in rows[:7])
    assert rows[3]["Normalization_Confidence"] == "Medium"
    assert [r["Metric_Scope"] for r in rows[4:7]] == ["Global (excluding UK)"] * 3 and rows[0]["Metric_Scope"] == ""
    assert _issues(rows[7]) == [("INVALID_MAPPING", "Metric Scope")] and rows[7]["Metric_Scope"] == "Galactic"


def test_every_metric_in_the_template_list_is_a_standard_type():
    folder = Path(r"D:\Automation_Anywhere\Templates")
    if not (folder / "Metrics_Template.xlsx").exists():
        pytest.skip("Templates folder not available")
    from openpyxl import load_workbook

    ref = _seed_reference()
    ws = load_workbook(folder / "Metrics_Template.xlsx", read_only=True, data_only=True)["Lists"]
    col = [str(r[6]) for r in ws.iter_rows(values_only=True) if r[6] not in (None, "")]
    assert col[0] == "MetricTypes"
    # "Other" is the template's free-text option, not a type. Known gap (checked 2026-12-21): the template offers
    # "Units produced" and "EBITDA" but RefMetricType has no such standard type, so they load as UNKNOWN_METRIC_TYPE
    # for the analyst to resolve. Any other metric missing from the table fails this test.
    assert {m for m in col[1:] if m != "Other" and not ref.metric_type(m)} == {"Units produced", "EBITDA"}


def test_half_hourly_blank_unit_is_kwh_and_not_an_error(tmp_path):
    row = {"MPAN / MPRN": "1610031269013", "Date": "01/10/2024", "00:30": 5}
    _, rows = _run(tmp_path, "half_hourly_data", row)
    assert rows[0]["Error_Code"] == "" and rows[0]["HH_0030"] == "5"
