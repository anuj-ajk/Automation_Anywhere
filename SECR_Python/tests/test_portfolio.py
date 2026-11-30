"""Template / category recognition and the Python Portfolio normalizer (no DB, S3 or AI needed).

Run:  python -m pytest -q tests/test_portfolio.py
"""
from __future__ import annotations

import csv
import datetime as dt
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from secr import portfolio as pf  # noqa: E402
from secr import templates as tp  # noqa: E402
from secr.loader import NORMALIZED_SPECS  # noqa: E402
from secr.local_normalize import recognize_and_normalize  # noqa: E402

TEMPLATES = Path(__file__).resolve().parents[2] / "Templates"
DSF = TEMPLATES / "Inspired ESG_SECR_DSF_(Company Name)_FY(Year) (1).xlsx"
PORTFOLIO_TEMPLATE = TEMPLATES / "Portfolio_Template.xlsx"
needs_templates = pytest.mark.skipif(not DSF.exists() or not PORTFOLIO_TEMPLATE.exists(),
                                     reason="Templates folder not found")
STAMP = dt.datetime(2026, 11, 30, 12, 0, 0)


# ---------------------------------------------------------------- helpers
def _rec(**kv):
    """A Portfolio record as templates.records() returns it."""
    kv.setdefault("_sheet", "Portfolio")
    return kv


def _by_supplier(rows):
    return {r["Supplier_name"]: r for r in rows}


def _site(**kv):
    base = dict(Site_Name="Leeds Distribution Centre", Street_Address_Line_1="12 Example Road",
                Utility_Type="Gas", Utility_Supplier_Landlord="Utility Supplier")
    base.update(kv)
    return _rec(**base)


def _fill_dsf(tmp_path: Path, rows: list[dict]) -> Path:
    """Copy the Data Setup Form and type ``rows`` ({DSF header: value}) into PORTFOLIO from row 3."""
    from openpyxl import load_workbook

    dst = tmp_path / "dsf.xlsx"
    shutil.copy(DSF, dst)
    wb = load_workbook(dst)
    ws = wb["PORTFOLIO"]
    col = {}
    for i, c in enumerate(ws[2], 1):
        if c.value and c.value not in col:
            col[c.value] = i
    for n, row in enumerate(rows, 3):
        for header, value in row.items():
            ws.cell(n, col[header], value)
    wb.save(dst)
    return dst


def _read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------- recognition
@needs_templates
def test_standard_portfolio_template_is_recognised():
    (det, _), = [x for x in tp.detect_file(PORTFOLIO_TEMPLATE) if not x[0].skipped]
    assert (det.sheet_name, det.category, det.template, det.header_row) == ("Portfolio", "portfolio",
                                                                            tp.TEMPLATE_STANDARD, 1)
    assert det.score == 1.0 and det.confident and det.missing_schema_fields == []


@needs_templates
def test_every_data_setup_form_sheet_is_recognised():
    found = {d.sheet_name: (d.category, d.header_row) for d, _ in tp.detect_file(DSF) if not d.skipped}
    assert found == {
        "PORTFOLIO": ("portfolio", 2), "LANDLORD DATA": ("landlord", 2), "TRANSPORT": ("transport", 2),
        "OTHER FUELS": ("other_fuels", 2), "METRICS": ("metrics", 3),
        "ENERGY EFFICIENCY NARRATIVE": ("energy_efficiency_narrative", 5),
    }
    skipped = {d.sheet_name for d, _ in tp.detect_file(DSF) if d.skipped}
    assert {"START", "ORIGINAL PORTFOLIO", "PORTFOLIO COMPARISON", "LOOKUP"} <= skipped


@needs_templates
def test_category_templates_are_recognised():
    expected = {"Landlord_Template.xlsx": "landlord", "Transport_Template.xlsx": "transport",
                "Other_Fuels_Template.xlsx": "other_fuels", "Metrics_Template.xlsx": "metrics",
                "Invoice_Template.xlsx": "invoice", "HHData_Template (1).xlsx": "half_hourly_data",
                "Energy_Efficiency_Narrative_Template.xlsx": "energy_efficiency_narrative"}
    for name, category in expected.items():
        dets = [d for d, _ in tp.detect_file(TEMPLATES / name) if not d.skipped]
        assert [(d.category, d.header_row) for d in dets] == [(category, 1)], name
        assert dets[0].confident, name


def test_custom_csv_headers_and_header_row_are_found(tmp_path):
    path = tmp_path / "client.csv"
    path.write_text("Client portfolio export\n\nSite,Address 1,Utility,MPAN/MPRN,Supplier,Contract Start,"
                    "Contract End\nShop 1,1 Road,Electricity,1200012345678,EDF,01/04/2024,31/03/2025\n",
                    encoding="utf-8")
    (det, sheet), = tp.detect_file(path)
    assert (det.category, det.template, det.header_row) == ("portfolio", tp.TEMPLATE_CUSTOM, 3)
    recs = tp.records(det, sheet, pf.RECORD_FIELDS)
    assert len(recs) == 1 and recs[0]["Supplier_name"] == "EDF" and recs[0]["_row"] == 4


def test_unrelated_sheet_is_not_recognised():
    det = tp.detect_sheet(tp.SheetData("Data", [("Colour", "Size"), ("red", 1)]))
    assert det.category is None


# ---------------------------------------------------------------- supplier transitions
def test_prompt_example_other_supplier_dates_go_to_the_other_supplier():
    """Prompt example: MPRN 1610031269013, dates only in the Other Supplier columns of the two rows."""
    rows = pf.normalize_portfolio([
        _site(_row=3, MPAN_MPRN_or_Reference=1610031269013, Supplier_name="Southern Electric",
              other_contract_start_date=dt.datetime(2024, 10, 1)),
        _site(_row=4, MPAN_MPRN_or_Reference="1610031269013", Supplier_name="Smartest Energy",
              other_contract_end_date="30/09/2024"),
    ])
    assert [(r["Supplier_name"], r["Supplier_Contract_Start_Date"], r["Supplier_Contract_End_Date"])
            for r in rows] == [("Southern Electric", "", "2024-09-30"), ("Smartest Energy", "2024-10-01", "")]
    assert all(r["MPAN_MPRN_or_Reference"] == "1610031269013" for r in rows)
    assert all(r["Error_Code"] == "" for r in rows)  # open-ended outer boundaries are not INCOMPLETE_DATA


def test_named_other_supplier_on_one_row_gives_two_rows():
    rows = pf.normalize_portfolio([
        _site(_row=3, MPAN_MPRN_or_Reference="1610031269013", Supplier_name="Smartest Energy",
              Supplier_Contract_Start_Date="2024-10-01", Supplier_Contract_End_Date="2025-09-30",
              other_supplier_name="Southern Electric", other_contract_end_date="2024-09-30"),
    ])
    s = _by_supplier(rows)
    assert list(s) == ["Southern Electric", "Smartest Energy"]  # chronological
    assert s["Southern Electric"]["Supplier_Contract_End_Date"] == "2024-09-30"
    assert s["Southern Electric"]["Site_Name"] == "Leeds Distribution Centre"  # built from the same row
    assert (s["Smartest Energy"]["Supplier_Contract_Start_Date"],
            s["Smartest Energy"]["Supplier_Contract_End_Date"]) == ("2024-10-01", "2025-09-30")


def test_next_contract_starts_the_day_after_and_overlaps_are_flagged():
    rows = pf.normalize_portfolio([
        _site(_row=3, MPAN_MPRN_or_Reference="99", Supplier_name="A", Supplier_Contract_End_Date="29/02/2024"),
        _site(_row=4, MPAN_MPRN_or_Reference="99", Supplier_name="B", Supplier_Contract_End_Date="2025-02-28"),
    ])
    assert _by_supplier(rows)["B"]["Supplier_Contract_Start_Date"] == "2024-03-01"

    rows = pf.normalize_portfolio([
        _site(_row=3, MPAN_MPRN_or_Reference="99", Supplier_name="A", Supplier_Contract_End_Date="2024-10-15"),
        _site(_row=4, MPAN_MPRN_or_Reference="99", Supplier_name="B", Supplier_Contract_Start_Date="2024-10-01"),
    ])
    assert all("CONFLICTING_CONTRACT_DATES" in r["Error_Code"] for r in rows)
    assert all(r["Normalization_Confidence"] == "Low" for r in rows)


def test_transition_rows_are_not_merged_by_site():
    rows = pf.normalize_portfolio([
        _site(_row=3, MPAN_MPRN_or_Reference="99", Supplier_name="A", Supplier_Contract_End_Date="2024-09-30"),
        _site(_row=4, MPAN_MPRN_or_Reference="99", Supplier_name="B"),
    ])
    assert len(rows) == 2 and "DUPLICATE_RECORD" not in rows[0]["Error_Code"] + rows[1]["Error_Code"]


# ---------------------------------------------------------------- consolidation and retention
def test_same_site_and_utility_is_merged_keeping_every_value():
    rows = pf.normalize_portfolio([
        _site(_row=3, MPAN_MPRN_or_Reference="111", Supplier_name="EDF", Supplier_Contract_Start_Date="2024-04-01"),
        _site(_row=4, Site_Name="LEEDS DISTRIBUTION CENTRE", MPAN_MPRN_or_Reference="222", Supplier_name="EDF",
              Supplier_Contract_Start_Date="2024-04-01", Post_Code="ls1 1aa"),
        _site(_row=5, Utility_Type="Electricity", MPAN_MPRN_or_Reference="1200012345678", Supplier_name="EDF",
              Supplier_Contract_Start_Date="2024-04-01"),
    ])
    assert len(rows) == 2  # gas (merged) + electricity
    gas = next(r for r in rows if r["Utility_Type"] == "Gas")
    assert gas["MPAN_MPRN_or_Reference"] == "111 / 222" and gas["Post_Code"] == "LS1 1AA"
    assert "DUPLICATE_RECORD" in gas["Error_Code"] and "Portfolio!3, Portfolio!4" in gas["Error_Value"]


def test_merging_can_be_switched_off():
    recs = [_site(_row=n, MPAN_MPRN_or_Reference=str(n), Supplier_name="EDF") for n in (3, 4)]
    assert len(pf.normalize_portfolio(recs, consolidate_sites=False)) == 2


def test_incomplete_and_invalid_records_are_kept_and_flagged():
    rows = pf.normalize_portfolio([
        _rec(_row=3, Site_Name="Unit 9", Utility_Type="Steam", Supplier_Contract_Start_Date="31/13/2024"),
        _rec(_row=4, Site_Code="S-77"),
    ])
    assert len(rows) == 2
    first = rows[0]
    codes = first["Error_Code"].split("; ")
    assert {"INVALID_MAPPING", "INVALID_DATE_FORMAT", "INCOMPLETE_DATA"} <= set(codes)
    assert first["Utility_Type"] == "Steam"                                # source value kept
    assert first["Supplier_Contract_Start_Date"] == "31/13/2024"           # source value kept
    assert len(codes) == len(first["Error_Field"].split("; ")) == len(first["Error_Message"].split("; "))
    assert first["Normalization_Confidence"] == "Low"
    assert "Site_Name" in rows[1]["Error_Field"] and rows[1]["Site_Code"] == "S-77"


def test_field_normalization():
    (row,) = pf.normalize_portfolio([
        _rec(_row=3, Site_Name="Head Office", Street_Address_Line_1="1 High St", Utility_Type="elec",
             Utility_Supplier_Landlord="landlord", MPAN_MPRN_or_Reference=1200012345678.0, MPAN_Top_Line=801100,
             Supplier_name="EDF", Supplier_Contract_Start_Date=45383, Supplier_Contract_End_Date="31 Mar 2025",
             Country="United Kingdom"),
    ])
    assert row["Utility_Type"] == "Electricity" and row["Utility_Supplier_Landlord"] == "Landlord / Service Charge"
    assert row["MPAN_MPRN_or_Reference"] == "1200012345678" and row["MPAN_Top_Line"] == "00801100"
    assert (row["Supplier_Contract_Start_Date"], row["Supplier_Contract_End_Date"]) == ("2024-04-01", "2025-03-31")
    assert row["Country"] == "" and row["Building_Type"] == "OFFICES"
    assert row["Error_Code"] == "" and row["Normalization_Confidence"] == "Medium"  # inferred values


@pytest.mark.parametrize("source,expected", [
    ("Warehouse", "INDUSTRIAL_BUILDINGS"), ("Office", "OFFICES"), ("retail", "RETAIL"),
    ("Hotels", "HOTELS"), ("EDUCATION_SCHOOLS", "EDUCATION_SCHOOLS"), ("Care home", "RESIDENTIAL_AND_NURSING_HOMES"),
])
def test_building_type_mapping(source, expected):
    assert pf.map_building_type(source)[0] == expected


def test_unmappable_building_type_is_kept_and_flagged():
    (row,) = pf.normalize_portfolio([_site(_row=3, Building_Type="Spaceport", MPAN_MPRN_or_Reference="1",
                                           Supplier_name="EDF", Supplier_Contract_Start_Date="2024-04-01")])
    assert row["Building_Type"] == "Spaceport" and row["Error_Code"] == "INVALID_MAPPING"


def test_uncertain_category_is_flagged_on_every_row():
    rows = pf.normalize_portfolio([_site(_row=3, MPAN_MPRN_or_Reference="1")], uncertain_category=True)
    assert "INVALID_CATEGORY" in rows[0]["Error_Code"]


# ---------------------------------------------------------------- file in, CSV out
def test_output_columns_match_the_schema_and_the_staging_load():
    assert pf.OUTPUT_COLUMNS[:21] == pf.SCHEMA
    assert pf.OUTPUT_COLUMNS[21:] == ("Error_Code", "Error_Field", "Error_Value", "Error_Message")
    load_columns = [c for c, _ in NORMALIZED_SPECS["portfolio"].columns if c != "FileId"]
    assert load_columns == list(pf.OUTPUT_COLUMNS)


@needs_templates
def test_local_file_skips_s3_and_writes_one_csv(tmp_path):
    src = _fill_dsf(tmp_path, [
        {"Site Name": "Leeds DC", "Street Address \n(Line 1)": "12 Example Road", "Utility Type": "Gas",
         "MPAN / MPRN or Reference": 1610031269013, "Current Supplier name": "Southern Electric",
         "Contract Start Date (Other Supplier)": dt.datetime(2024, 10, 1)},
        {"Site Name": "Leeds DC", "Street Address \n(Line 1)": "12 Example Road", "Utility Type": "Gas",
         "MPAN / MPRN or Reference": "1610031269013", "Current Supplier name": "Smartest Energy",
         "Contract End Date (Other Supplier)": "30/09/2024"},
    ])

    class NoS3:
        def download(self, *a):
            raise AssertionError("S3 must not be called for a local file")

    result = recognize_and_normalize(src, tmp_path / "out", local_file=True, storage=NoS3(), timestamp=STAMP)
    out = result.outputs["portfolio"]
    assert out.csv_path.name == "Portfolio_ESG_Normalized_Data_20261130_120000.csv"
    assert (out.records_in, out.rows_out) == (2, 2)
    rows = _read(out.csv_path)
    assert list(rows[0]) == list(pf.OUTPUT_COLUMNS)
    assert [(r["Supplier_name"], r["Supplier_Contract_Start_Date"], r["Supplier_Contract_End_Date"])
            for r in rows] == [("Southern Electric", "", "2024-09-30"), ("Smartest Energy", "2024-10-01", "")]
    assert set(result.summary()["left_for_ai"]) == {"LANDLORD DATA", "TRANSPORT", "OTHER FUELS", "METRICS",
                                                    "ENERGY EFFICIENCY NARRATIVE"}


@needs_templates
def test_s3_mode_downloads_first(tmp_path):
    calls = []

    class FakeS3:
        def download(self, storage_path, destination):
            calls.append(storage_path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(PORTFOLIO_TEMPLATE, destination)
            return destination

    result = recognize_and_normalize("uploads/42/Portfolio_Template.xlsx", tmp_path, storage=FakeS3())
    assert calls == ["uploads/42/Portfolio_Template.xlsx"] and not result.local_file
    assert result.local_path.parent == tmp_path / "src"
    out = result.outputs["portfolio"]  # the empty template: recognised, header-only CSV
    assert (out.records_in, out.rows_out) == (0, 0)
    assert _read(out.csv_path) == []


def test_missing_local_file_and_missing_storage_are_clear_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        recognize_and_normalize(tmp_path / "nope.xlsx", tmp_path, local_file=True)
    with pytest.raises(ValueError, match="local_file"):
        recognize_and_normalize("k/file.xlsx", tmp_path)


def test_aa_normalize_file_local(tmp_path):
    import json

    import aa_entry

    src = tmp_path / "p.csv"
    src.write_text("Site_Name,Street_Address_Line_1,Utility_Type,MPAN_MPRN_or_Reference,Supplier_name\n"
                   "Shop 1,1 Road,Gas,1234567,British Gas\n", encoding="utf-8")
    out = json.loads(aa_entry.normalize_file({"file": str(src), "local_file": "true",
                                              "output_dir": str(tmp_path / "o"), "log_dir": str(tmp_path / "l")}))
    assert out["status"] == "SUCCESS", out
    assert out["result"]["outputs"]["portfolio"]["rows_out"] == 1


# ---------------------------------------------------------------- inside the batch pipeline
def test_pipeline_normalizes_portfolio_in_python_and_sends_the_rest_to_ai(tmp_path):
    from openpyxl import Workbook
    from test_pipeline import FakeDb, FakeStorage, SheetAI, _ctx, _metrics_csv, _row

    import requests_stub  # noqa: F401
    from secr import status as st
    from secr.logging_setup import get_logger
    from secr.loader import StagingLoader
    from secr.normalize import NormalizeFlow

    wb = Workbook()
    ws = wb.active
    ws.title = "Portfolio"
    ws.append(list(pf.SCHEMA[:19]))
    ws.append(["", "", "Shop 1", "1 Road", "", "", "", "", "", "", "Gas", "Utility Supplier", "1234567", "",
               "British Gas", "2024-04-01", "", "", ""])
    wb.create_sheet("Metrics").append(["Company_Level_Metric_Type", "Units"])
    src = tmp_path / "upload.xlsx"
    wb.save(src)

    db = FakeDb({})
    ai = SheetAI(str(_metrics_csv(tmp_path / "m.csv")))
    flow = NormalizeFlow(db, FakeStorage(src), ai, StagingLoader("t", True, 5, 1000, get_logger()),
                         poll_interval=0, max_poll_attempts=5)
    flow.python_categories = ("portfolio",)
    out = flow.run_file(_ctx(tmp_path), _row("52", 88, name="upload.xlsx"), get_logger())

    assert out.status == st.COMPLETED, out.detail
    assert ai.created == ["Sheet_Metrics.xlsx"]                 # the Portfolio sheet never went to the AI
    assert db.inserted == {"Staging_Portfolio": 1, "Staging_Metrics": 1}
    assert "Portfolio" in db.categories["88"]


# ---------------------------------------------------------------- fallback to the AI agent
def _pipeline(tmp_path, loader_cls=None, fallback=True, ai_cls=None):
    from openpyxl import Workbook
    from test_pipeline import FakeDb, FakeStorage, SheetAI, _metrics_csv

    import requests_stub  # noqa: F401
    from secr.logging_setup import get_logger
    from secr.loader import StagingLoader
    from secr.normalize import NormalizeFlow

    wb = Workbook()
    ws = wb.active
    ws.title = "Portfolio"
    ws.append(list(pf.SCHEMA[:19]))
    ws.append(["", "", "Shop 1", "1 Road", "", "", "", "", "", "", "Gas", "Utility Supplier", "1234567", "",
               "British Gas", "2024-04-01", "", "", ""])
    wb.create_sheet("Metrics").append(["Company_Level_Metric_Type", "Units"])
    src = tmp_path / "upload.xlsx"
    wb.save(src)
    db = FakeDb({})
    ai = (ai_cls or SheetAI)(str(_metrics_csv(tmp_path / "m.csv")))
    flow = NormalizeFlow(db, FakeStorage(src), ai, (loader_cls or StagingLoader)("t", True, 5, 1000, get_logger()),
                         poll_interval=0, max_poll_attempts=2)
    flow.python_categories = ("portfolio",)
    flow.python_fallback_to_ai = fallback
    return db, ai, flow


def _run(tmp_path, flow):
    from test_pipeline import _ctx, _row

    from secr.logging_setup import get_logger

    return flow.run_file(_ctx(tmp_path), _row("52", 88, name="upload.xlsx"), get_logger())


def _failing_python_loader():
    from secr.loader import LoadError, StagingLoader

    class Loader(StagingLoader):
        def load(self, session, spec, raw_csv, *a, **kw):
            if raw_csv.name.startswith("py"):  # the CSV the Python normalizer wrote
                session.bulk_insert(spec.staging_table, ["x"], [(1,)])  # half-loaded before the failure
                raise LoadError("Error in LoadPortfolioData: bad date")
            return super().load(session, spec, raw_csv, *a, **kw)
    return Loader


def test_normalizer_error_sends_the_sheet_to_the_ai(tmp_path, monkeypatch):
    from secr import local_normalize
    from secr import status as st

    def boom(*a, **kw):
        raise RuntimeError("normalizer crashed")

    monkeypatch.setattr(local_normalize, "normalize_sheets", boom)
    db, ai, flow = _pipeline(tmp_path)
    out = _run(tmp_path, flow)
    assert out.status == st.COMPLETED, out.detail
    assert sorted(ai.created) == ["Sheet_Metrics.xlsx", "Sheet_Portfolio.xlsx"]  # one AI round for both


def test_failed_load_of_the_python_csv_falls_back_to_the_ai_without_duplicates(tmp_path):
    from secr import status as st

    db, ai, flow = _pipeline(tmp_path, loader_cls=_failing_python_loader())
    out = _run(tmp_path, flow)
    assert out.status == st.COMPLETED, out.detail
    assert sorted(ai.created) == ["Sheet_Metrics.xlsx", "Sheet_Portfolio.xlsx"]
    assert ("Staging_Portfolio", "88") in db.deleted  # the half-loaded rows are removed before the AI load
    assert db.inserted["Staging_Metrics"] == 2  # the fake AI answers 'metrics' for both sheets


def test_without_fallback_a_python_failure_fails_the_sheet(tmp_path):
    from secr import status as st

    db, ai, flow = _pipeline(tmp_path, loader_cls=_failing_python_loader(), fallback=False)
    out = _run(tmp_path, flow)
    assert out.status == st.PARTIAL_FAILURE
    assert ai.created == ["Sheet_Metrics.xlsx"]  # the Portfolio sheet never went to the AI
    assert "LoadPortfolioData" in out.detail


def test_python_and_ai_both_failing_reports_both(tmp_path, monkeypatch):
    from test_pipeline import SheetAI

    from secr import local_normalize
    from secr import status as st

    class NoAnswer(SheetAI):
        def get_csv_links(self, chat_id):
            return None if "Portfolio" in chat_id else super().get_csv_links(chat_id)

    monkeypatch.setattr(local_normalize, "normalize_sheets",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("normalizer crashed")))
    db, ai, flow = _pipeline(tmp_path, ai_cls=NoAnswer)
    out = _run(tmp_path, flow)
    assert out.status == st.PARTIAL_FAILURE
    assert "Python normalization failed (RuntimeError: normalizer crashed), AI fallback: timed out" in out.detail
