"""Recognise the template and data category of an uploaded file, sheet by sheet (no AI).

Every SECR upload is one of these shapes:

* a **category template** from ``Templates/`` (``Portfolio_Template.xlsx``, ``Landlord_Template.xlsx`` ...):
  an ``Instruction`` sheet plus one data sheet whose row 1 holds the schema column names;
* the **Data Setup Form** (``Inspired ESG_SECR_DSF_...xlsx``): one sheet per category, headers in row 2
  (``Site Name``, ``Current Supplier name``, ``Contract Start Date (Current Supplier)`` ...), plus QA / helper
  columns and instruction, lookup and comparison sheets;
* a **client's own layout** (Excel or CSV) whose headers are close to one of the above.

Recognition works on header text only. Each header cell is reduced to lower-case letters and digits
(``"Street Address \\n(Line 1)"`` and ``"Street_Address_Line_1"`` both become ``streetaddressline1``) and
compared with the aliases of every category field below. The header row is the row (within the first
``HEADER_SCAN_ROWS``) where a category matches best.

    score = schema fields of the category found in the row / schema fields of the category

``score >= CONFIDENT_SCORE`` is a confident match; ``UNCERTAIN_SCORE <= score < CONFIDENT_SCORE`` is assigned
with ``INVALID_CATEGORY`` (prompt rule: keep the record in the most likely category and flag it); below
that the sheet is not recognised.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .excel_split import SKIP_SHEET_KEYWORDS
from .logging_setup import module_logger

LOG = module_logger(__name__)

HEADER_SCAN_ROWS = 25
CONFIDENT_SCORE = 0.5
UNCERTAIN_SCORE = 0.25
MIN_MATCHED_FIELDS = 3
SHEET_NAME_BONUS = 0.1  # tie-breaker only: the sheet is called "Portfolio", "TRANSPORT" ...
# Not data: the splitter's list plus 'instruction' (the category templates call that sheet "Instruction").
SKIP_SHEETS = tuple(dict.fromkeys((*SKIP_SHEET_KEYWORDS, "instruction")))

TEMPLATE_STANDARD = "standard_template"  # Templates/<Category>_Template.xlsx
TEMPLATE_DSF = "dsf"                     # Inspired ESG SECR Data Setup Form
TEMPLATE_CUSTOM = "custom"               # client layout recognised from its headers

# Odin category keys (same keys as ai_client.CATEGORY_KEYS / loader.NORMALIZED_SPECS)
PORTFOLIO = "portfolio"
LANDLORD = "landlord"
TRANSPORT = "transport"
OTHER_FUELS = "other_fuels"
METRICS = "metrics"
NARRATIVE = "energy_efficiency_narrative"
INVOICE = "invoice"
HHDATA = "half_hourly_data"

CATEGORY_FILE_NAMES = {
    PORTFOLIO: "Portfolio", LANDLORD: "Landlord", TRANSPORT: "Transport", OTHER_FUELS: "Other_Fuels",
    METRICS: "Metrics", NARRATIVE: "Energy_Efficiency_Narrative", INVOICE: "Invoice", HHDATA: "HHData",
}


def norm_header(value: Any) -> str:
    """'Street Address \\n(Line 1)' -> 'streetaddressline1'."""
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


@dataclass(frozen=True)
class FieldDef:
    name: str                      # output column (schema) or an extra source field (lower-case name)
    aliases: tuple[str, ...]       # normalized header texts
    schema: bool = True            # counts for the score; False = extra source field (e.g. Other Supplier)
    prefix: bool = False           # alias may be followed by more text ("Impact on Business Operations 1 - 3")


def _f(name: str, *aliases: str, schema: bool = True, prefix: bool = False) -> FieldDef:
    return FieldDef(name, tuple(dict.fromkeys([norm_header(name), *map(norm_header, aliases)])), schema, prefix)


_HH_SLOTS = ["0030", "0100", "0130", "0200", "0230", "0300", "0330", "0400", "0430", "0500", "0530", "0600",
             "0630", "0700", "0730", "0800", "0830", "0900", "0930", "1000", "1030", "1100", "1130", "1200",
             "1230", "1300", "1330", "1400", "1430", "1500", "1530", "1600", "1630", "1700", "1730", "1800",
             "1830", "1900", "1930", "2000", "2030", "2100", "2130", "2200", "2230", "2300", "2330", "0000"]

CATEGORY_FIELDS: dict[str, tuple[FieldDef, ...]] = {
    PORTFOLIO: (
        _f("Supply_ID", "Supply ID (internal use)", "Supply Reference ID"),
        _f("Site_Code", "Site Code (if applicable)", "Site Ref", "Site Reference", "Site ID"),
        _f("Site_Name", "Site", "Property Name", "Premises Name", "Location Name"),
        _f("Street_Address_Line_1", "Street Address (Line 1)", "Address Line 1", "Address 1", "Address1",
           "Street Address", "Address"),
        _f("Street_Address_Line_2", "Street Address (Line 2)", "Address Line 2", "Address 2", "Address2"),
        _f("Building_Type", "Building Type", "Site Type", "Property Type"),
        _f("Town_or_City", "Town or City", "Town", "City", "Town/City"),
        _f("Post_Code", "Post Code", "Postcode", "Zip Code", "Zip"),
        _f("Country", "Country (if not in the UK)", "Country if not UK"),
        _f("Subsidiary_Company", "Subsidiary Company (if applicable)", "Subsidiary", "Company"),
        _f("Utility_Type", "Utility Type", "Utility", "Fuel Type", "Commodity", "Supply Type"),
        _f("Utility_Supplier_Landlord", "Utility Supplier / Landlord", "Utility Supplier or Landlord",
           "Supplier / Landlord", "Supplier or Landlord", "Billing Type"),
        _f("MPAN_MPRN_or_Reference", "MPAN / MPRN or Reference", "MPAN/MPRN", "MPAN / MPRN", "MPAN or MPRN",
           "MPAN", "MPRN", "MPAN/MPR", "Meter Reference", "Supply Number", "Meter Point Reference"),
        _f("MPAN_Top_Line", "MPAN Top Line (electricity only)", "MPAN Top Line", "Top Line"),
        _f("Supplier_name", "Supplier name", "Current Supplier name", "Current Supplier", "Supplier"),
        _f("Supplier_Contract_Start_Date", "Supplier Contract Start Date", "Contract Start Date (Current Supplier)",
           "Contract Start Date", "Contract Start"),
        _f("Supplier_Contract_End_Date", "Supplier Contract End Date", "Contract End Date (Current Supplier)",
           "Contract End Date", "Contract End"),
        _f("Date_Supply_Held_From", "Date Supply Held From", "Supply Held From", "Held From"),
        _f("Date_Supply_Held_To", "Date Supply Held To", "Supply Held To", "Held To"),
        # Data Setup Form columns that are not in the output schema but feed the supplier transition logic
        _f("other_supplier_name", "Other Supplier name", "Other Supplier", "Previous Supplier",
           "New Supplier", schema=False),
        _f("other_contract_start_date", "Contract Start Date (Other Supplier)", "Other Supplier Contract Start Date",
           schema=False),
        _f("other_contract_end_date", "Contract End Date (Other Supplier)", "Other Supplier Contract End Date",
           schema=False),
        _f("supplier_change", "Supplier Change In Reporting Period?", "Supplier Change", schema=False),
        _f("county", "County", schema=False),
        _f("exclude_from_secr", "Exclude from SECR", schema=False),
        _f("notes", "Notes", "Comments", schema=False),
    ),
    LANDLORD: (
        _f("Supply_ID", "Supply ID (internal use)"),
        _f("Site_name", "Site Name"),
        _f("MPAN_MPRN_Meter_name", "MPAN / MPRN / Meter Name", "Meter Reference"),
        _f("Fuel_Type", "Fuel Type"),
        _f("Metered_supply_service_charge", "Metered supply / service charge"),
        _f("Date_From", "Date From"),
        _f("Date_To", "Date To"),
        _f("kWh", "Consumption kWh"),
        _f("Cost_inc_VAT", "Cost (inc VAT)"),
        _f("Cost_exc_VAT", "Cost (exc VAT)"),
        _f("Cost_Unit"),
        _f("Floor_area", "Floor area"),
        _f("Floor_area_Unit"),
    ),
    TRANSPORT: (
        _f("Site_Name_or_Reference", "Site Name or Reference"),
        _f("Transport_Category_Emission_Source", "Transport category", "Transport Category Emission Source"),
        _f("Vehicle"),
        _f("Fuel", "Transport Fuel"),
        _f("Measurement_Unit_Type_1", "Measurement Unit Type Business Distance", "Measurement Unit Type"),
        _f("Units_1", "Units Business Distance", "No. Units"),
        _f("Measurement_Unit_1", "Measurement Unit Business Distance"),
        # Optional measurement sets (personal distance / quantity / cost): not counted in the score
        _f("Measurement_Unit_Type_2", "Measurement Unit Type Personal Distance", schema=False),
        _f("Units_2", "Units Personal Distance", schema=False),
        _f("Measurement_Unit_2", "Measurement Unit Personal Distance", schema=False),
        _f("Measurement_Unit_Type_3", "Measurement Unit Type Quantity", schema=False),
        _f("Units_3", "Units Quantity", "Quantity", schema=False),
        _f("Measurement_Unit_3", "Measurement Unit Quantity", schema=False),
        _f("Measurement_Unit_Type_4", "Measurement Unit Type Cost", schema=False),
        _f("Units_4", "Units Cost", schema=False),
        _f("Measurement_Unit_4", "Measurement Unit Cost", schema=False),
        _f("Vehicle_Class", "Vehicle Class"),
        _f("Date_From", "Date From"),
        _f("Date_To", "Date To"),
        _f("Non_UK_Data", "Non-UK Data"),
        _f("Subsidiary_Data", "Subsidiary Data"),
        _f("Job_Type", "Job Type", schema=False),
        _f("Vehicle_Registration", "Vehicle Registration", "Registration", "Reg", schema=False),
    ),
    OTHER_FUELS: (
        _f("Site_Name_or_Reference", "Site Name or Reference"),
        _f("Emission_Source", "Emission Source"),
        _f("Fuel", "Fuel type"),
        _f("Measurement_Unit_Type", "Measurement Unit Type"),
        _f("Date_From", "Date From"),
        _f("Date_To", "Date To"),
        _f("Units", "No. Units"),
        _f("Measurement_Unit", "Measurement Unit"),
        _f("Non_UK_Data", "Non-UK Data"),
        _f("Subsidiary_Data", "Subsidiary Data"),
        _f("Job_Type", "Job Type", schema=False),
    ),
    METRICS: (
        _f("Company_Level_Metric_Type", "Metric Type", "Company Level Metrics"),
        _f("Units", "Number"),
        # Not on the Data Setup Form METRICS sheet: not counted in the score
        _f("Date_From", "Date From", schema=False),
        _f("Date_To", "Date To", schema=False),
        _f("Measurement_Unit", "Measurement Unit", schema=False),
    ),
    NARRATIVE: (
        _f("Reporting_Year", "Reporting Year"),
        _f("Project_Title", "Project Title"),
        _f("Brief_Description", "Brief Description"),
        _f("Impact_on_Business_Operations", "Impact on Business Operations", prefix=True),
        _f("Initiative_Type", "Initiative Type"),
    ),
    INVOICE: (
        _f("Name"), _f("Address1", "Address 1"), _f("Address2", "Address 2"), _f("Town"),
        _f("PostCode", "Post Code"), _f("Utility"), _f("MeasurementUnit", "Measurement Unit"),
        _f("ReferenceNumber", "Reference Number", "Account Number"), _f("Supplier"),
        _f("MPANMPRWaterSPID", "MPAN/MPR/Water SPID", "MPAN MPR Water SPID"), _f("TopLine", "Top Line"),
        _f("EstimatedInvoice", "Estimated Invoice"), _f("Units"), _f("Cost"), _f("VAT"), _f("CCL"),
        _f("InvoiceDate", "Invoice Date"), _f("PreviousInvoiceDate", "Previous Invoice Date"),
        _f("InvoiceTaxDate", "Invoice Tax Date"), _f("InvoiceType", "Invoice Type"),
    ),
    HHDATA: (
        _f("MPANCore1", "MPAN Core", "MPAN"), _f("Utility"), _f("Date"),
        *[_f(f"HH_{s}", s, f"{s[:2]}:{s[2:]}" if s != "0000" else "24:00") for s in _HH_SLOTS],
        _f("TotalKwh", "Total kWh", schema=False),
    ),
}

# A category only wins when at least one of its distinguishing fields is in the header row (Transport and
# Other Fuels share most of their columns; 'Site Name' alone is not a Portfolio).
KEY_FIELDS: dict[str, tuple[str, ...]] = {
    PORTFOLIO: ("MPAN_MPRN_or_Reference", "Supplier_name", "Utility_Type"),
    LANDLORD: ("MPAN_MPRN_Meter_name", "Metered_supply_service_charge", "Floor_area", "Cost_inc_VAT"),
    TRANSPORT: ("Transport_Category_Emission_Source", "Vehicle", "Vehicle_Class"),
    OTHER_FUELS: ("Emission_Source",),
    METRICS: ("Company_Level_Metric_Type",),
    NARRATIVE: ("Project_Title", "Brief_Description", "Impact_on_Business_Operations"),
    INVOICE: ("InvoiceDate", "MPANMPRWaterSPID", "InvoiceType", "VAT", "CCL"),
    HHDATA: ("HH_0030", "HH_1200", "HH_0000", "MPANCore1"),
}

# Words in a sheet name that point to a category (tie-breaker, never enough on their own).
_SHEET_HINTS = {
    PORTFOLIO: ("portfolio",), LANDLORD: ("landlord",), TRANSPORT: ("transport",),
    OTHER_FUELS: ("otherfuel",), METRICS: ("metric",), NARRATIVE: ("energyefficiency", "narrative"),
    INVOICE: ("invoice",), HHDATA: ("hhdata", "halfhour"),
}
# Headers that only the Data Setup Form uses.
_DSF_MARKERS = {"excludefromsecr", "currentsuppliername", "contractstartdatecurrentsupplier",
                "supplierchangeinreportingperiod", "passfail", "qasummary", "supplyidinternaluse"}


@dataclass
class SheetDetection:
    sheet_name: str
    category: str | None              # Odin category key, None = not recognised
    template: str = TEMPLATE_CUSTOM
    header_row: int = 0               # 1-based row number of the header row (0 = none)
    score: float = 0.0
    matched: dict[str, int] = field(default_factory=dict)  # field name -> 0-based column index
    missing_schema_fields: list[str] = field(default_factory=list)
    skipped: str = ""                 # reason the sheet was not looked at (instruction / lookup sheet)

    @property
    def confident(self) -> bool:
        return self.category is not None and self.score >= CONFIDENT_SCORE

    def summary(self) -> dict[str, Any]:
        return {"sheet": self.sheet_name, "category": self.category, "template": self.template,
                "header_row": self.header_row, "score": round(self.score, 3), "confident": self.confident,
                "skipped": self.skipped, "missing_schema_fields": self.missing_schema_fields}


@dataclass
class SheetData:
    name: str
    rows: list[tuple]                  # every row of the sheet, values only


# ------------------------------------------------------------------ reading
def read_sheets(path: Path) -> list[SheetData]:
    """All sheets of an Excel workbook (values, not formulas), or the single table of a CSV / TXT file."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in (".csv", ".txt"):
        return [SheetData(path.stem, _read_csv(path))]
    if suffix not in (".xlsx", ".xlsm"):
        raise ValueError(f"Unsupported file type '{path.suffix}' for {path.name} (expected .xlsx, .xlsm or .csv)")
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        return [SheetData(ws.title, [tuple(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    finally:
        wb.close()


def _read_csv(path: Path) -> list[tuple]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [tuple(r) for r in csv.reader(text.splitlines(), dialect)]


# ------------------------------------------------------------------ matching
def _match_row(row: Iterable[Any], fields: tuple[FieldDef, ...]) -> dict[str, int]:
    """field name -> column index for one candidate header row (first matching column wins)."""
    headers = [norm_header(c) for c in row]
    found: dict[str, int] = {}
    used: set[int] = set()
    # Pass 1: exact matches (so 'Supplier name' never takes the 'Other Supplier name' column); pass 2: prefixes.
    for exact in (True, False):
        for fd in fields:
            if fd.name in found:
                continue
            for idx, h in enumerate(headers):
                if not h or idx in used:
                    continue
                if (h in fd.aliases) if exact else (fd.prefix and any(h.startswith(a) for a in fd.aliases)):
                    found[fd.name] = idx
                    used.add(idx)
                    break
    return found


def _score(found: dict[str, int], fields: tuple[FieldDef, ...]) -> float:
    schema = [f.name for f in fields if f.schema]
    return sum(1 for n in schema if n in found) / len(schema)


def detect_sheet(sheet: SheetData, categories: Iterable[str] | None = None) -> SheetDetection:
    """Find the header row and category of one sheet."""
    if any(k in sheet.name.lower() for k in SKIP_SHEETS):
        return SheetDetection(sheet.name, None, skipped="instruction / lookup sheet")
    cats = list(categories or CATEGORY_FIELDS)
    hint = norm_header(sheet.name)
    best: tuple[float, int, str, int, dict[str, int]] | None = None  # (rank, matched, category, row, found)
    for row_no, row in enumerate(sheet.rows[:HEADER_SCAN_ROWS], 1):
        if not any(c not in (None, "") for c in row):
            continue
        for cat in cats:
            fields = CATEGORY_FIELDS[cat]
            found = _match_row(row, fields)
            n_schema = sum(1 for f in fields if f.schema and f.name in found)
            if n_schema == 0 or not any(k in found for k in KEY_FIELDS.get(cat, ())):
                continue
            score = _score(found, fields)
            rank = score + (SHEET_NAME_BONUS if any(h in hint for h in _SHEET_HINTS.get(cat, ())) else 0)
            if best is None or (rank, n_schema) > (best[0], best[1]):
                best = (rank, n_schema, cat, row_no, found)
    if best is None:
        return SheetDetection(sheet.name, None)
    _, n_schema, cat, row_no, found = best
    fields = CATEGORY_FIELDS[cat]
    score = _score(found, fields)
    if score < UNCERTAIN_SCORE or n_schema < min(MIN_MATCHED_FIELDS, len([f for f in fields if f.schema])):
        return SheetDetection(sheet.name, None, header_row=row_no, score=score, matched=found)
    headers = {norm_header(c) for c in sheet.rows[row_no - 1]}
    schema_names = [f.name for f in fields if f.schema]
    if headers & _DSF_MARKERS:
        template = TEMPLATE_DSF
    elif row_no == 1 and [norm_header(c) for c in sheet.rows[0][:len(schema_names)]] == \
            [norm_header(n) for n in schema_names]:
        template = TEMPLATE_STANDARD
    else:
        template = TEMPLATE_CUSTOM
    return SheetDetection(sheet.name, cat, template, row_no, score, found,
                          [n for n in schema_names if n not in found])


def detect_file(path: Path, categories: Iterable[str] | None = None) -> list[tuple[SheetDetection, SheetData]]:
    """Detect every sheet of a file. Returns (detection, data) pairs in sheet order."""
    out = []
    for sheet in read_sheets(path):
        det = detect_sheet(sheet, categories)
        if det.skipped:
            LOG.info("Sheet '%s' skipped (%s)", sheet.name, det.skipped)
        elif det.category:
            LOG.info("Sheet '%s': %s (%s template, header row %d, score %.2f%s)", sheet.name, det.category,
                     det.template, det.header_row, det.score, "" if det.confident else ", uncertain")
        else:
            LOG.info("Sheet '%s': no category recognised", sheet.name)
        out.append((det, sheet))
    return out


def records(det: SheetDetection, sheet: SheetData, data_fields: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """Rows under the header row as {field: raw value}, plus '_row' (1-based sheet row number).

    A row is a record when at least one of ``data_fields`` (default: every matched field) has a value, so
    the Data Setup Form's pre-numbered empty rows and QA helper columns do not become records.
    """
    if not det.category or not det.header_row:
        return []
    keys = list(data_fields) if data_fields is not None else list(det.matched)
    out = []
    for offset, row in enumerate(sheet.rows[det.header_row:], det.header_row + 1):
        rec = {name: (row[idx] if idx < len(row) else None) for name, idx in det.matched.items()}
        if not any(_has_value(rec.get(k)) for k in keys):
            continue
        rec["_row"] = offset
        out.append(rec)
    return out


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() != ""
    return True
