"""Rule-based normalization of sheets that follow the standard client templates.

A sheet is first checked against the shipped templates (Portfolio, Landlord, Invoices, Half-Hourly Data,
Transport, Other Fuels, Metrics, Energy Efficiency; the layouts are in ``TEMPLATES``). Only a sheet whose
header row IS one of them is normalized here, with plain Python rules, into the same CSV the AI agent
returns (same columns, same error columns, see ``loader.NORMALIZED_SPECS``). Anything else (another layout,
extra columns, a title row above the header, two templates matching) is NOT touched: ``try_normalize``
says why and the caller sends the sheet to the AI agent as before.

The rules follow ``Agent/ESG Normalisation Agent.md``: dates -> YYYY-MM-DD (day first), numbers keep their
sign, a row is never dropped, and every problem is written on the row itself in ``Error_Code`` /
``Error_Field`` / ``Error_Value`` / ``Error_Message`` (semicolon separated, same order).
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

from .dropdowns import DropdownReference, norm, unit_kind
from .loader import ERROR_COLS, HH_SLOTS, NORMALIZED_SPECS, columns_of
from .logging_setup import module_logger

LOG = module_logger(__name__)

_HH_HEADERS = tuple(f"{s[:2]}:{s[2:]}" if s != "0000" else "24:00" for s in HH_SLOTS)

# Template layouts: category key (as in NORMALIZED_SPECS) -> (label, sheet headers in template order).
# "Notes" is the only column that may be missing; it is never loaded.
TEMPLATES: dict[str, tuple[str, tuple[str, ...]]] = {
    "portfolio": ("Portfolio", (
        "Site Name", "Building Sector", "Building Type", "Address Line 1", "Address Line 2", "Town or City",
        "Post Code", "Country", "Subsidiary Company", "Utility Type", "Supply Source", "MPAN / MPRN",
        "MPAN Top Line", "Supply Held From", "Supply Held To", "Supplier Name", "Contract Start Date",
        "Contract End Date", "Changed Supplier?", "Notes")),
    "landlord": ("Landlord", (
        "Site Name", "Building Sector", "Building Type", "Address Line 1", "Address Line 2", "Town or City",
        "Post Code", "Country", "Subsidiary Company", "Utility Type", "Charge Basis", "Meter Reference",
        "Date From", "Date To", "kWh", "Currency", "Cost inc VAT", "Cost exc VAT", "Floor Area Unit",
        "Floor Area", "Notes")),
    "invoice": ("Invoices", (
        "Site Name", "Utility Type", "MPAN / MPRN", "Supplier Name", "Invoice Number", "Invoice Date",
        "Date From", "Date To", "Read Type", "Consumption Unit", "Consumption", "Currency", "Cost exc VAT",
        "Cost inc VAT", "Notes")),
    "half_hourly_data": ("Half-Hourly Data", ("MPAN / MPRN", "Site Name", "Date", "Unit", *_HH_HEADERS)),
    "other_fuels": ("Other Fuels", (
        "Site or Description", "Country", "Subsidiary Company", "Emission Source", "Fuel or Type", "Date From",
        "Date To", "Unit", "Quantity", "Notes")),
    "transport": ("Transport", (
        "Site or Fleet Name", "Country", "Subsidiary Company", "Transport Category", "Vehicle", "Fuel",
        "Vehicle Class", "Vehicle Registration", "Onsite Charging % (EV/PHEV only)", "Date From", "Date To",
        "Distance Unit", "Business Distance", "Quantity Unit", "Fuel Quantity", "Currency", "Cost", "Notes")),
    "metrics": ("Metrics", (
        "Subsidiary Company", "Metric", "Date From", "Date To", "Unit", "Value", "Metric Scope", "Notes")),
    "energy_efficiency_narrative": ("Energy Efficiency", (
        "Subsidiary Company", "Initiative", "Category", "Year Implemented", "Saving Unit", "Estimated Saving",
        "Notes")),
}


def _key(value: Any) -> str:
    """Header comparison key: lower case letters and digits only ('MPAN / MPRN' == 'MPAN/MPRN')."""
    if isinstance(value, (dt.time, dt.datetime)):
        value = f"{value.hour:02d}:{value.minute:02d}"
    key = re.sub(r"[^a-z0-9]", "", str(value if value is not None else "").lower())
    return "2400" if key == "0000" else key  # the last half hour is headed 24:00 (00:00 is accepted too)


_TEMPLATE_KEYS = {k: {_key(h): h for h in headers} for k, (_label, headers) in TEMPLATES.items()}


# ---------------------------------------------------------------------------------------------- result
@dataclass
class RuleOutcome:
    matched: bool
    reason: str = ""                       # not matched: why (logged, the sheet goes to the AI)
    category: str = ""                     # category key, e.g. "portfolio"
    label: str = ""
    csvs: dict[str, Path] = field(default_factory=dict)
    rows: int = 0
    flagged_rows: int = 0                  # rows with at least one error code (kept, as the agent does)


# ---------------------------------------------------------------------------------------------- reading
_BLANKS = {"", "na", "n/a", "n.a.", "nan", "none", "null", "-", "--"}


def _read(path: Path) -> list[list[Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        ws = wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    return rows


def _blank(v: Any) -> bool:
    return v is None or str(v).strip().lower() in _BLANKS


def detect(rows: list[list[Any]]) -> tuple[str, dict[str, int], str]:
    """(category, {template header: column index}, "") or ("", {}, reason)."""
    if not rows:
        return "", {}, "the sheet is empty"
    header = rows[0]
    if sum(1 for h in header if not _blank(h)) < 3:
        return "", {}, "the first row is not a header row (a title or blank row above the table?)"
    keys = [_key(h) if not _blank(h) else "" for h in header]
    if len({k for k in keys if k}) != len([k for k in keys if k]):
        return "", {}, "duplicate column headings"
    found, why = [], []
    for cat, known in _TEMPLATE_KEYS.items():
        required = {k for k, h in known.items() if h != "Notes"}
        present = {k for k in keys if k}
        missing = required - present
        extra = present - set(known)
        if missing or extra:
            parts = []
            if missing:
                parts.append("missing " + ", ".join(sorted(known[k] for k in missing)[:3]))
            if extra:
                parts.append("extra " + ", ".join(sorted(extra)[:3]))
            why.append((len(missing) + len(extra), f"{TEMPLATES[cat][0]}: " + "; ".join(parts)))
            continue
        found.append(cat)
    # blank-headed columns that hold data cannot be mapped: never lose them silently
    if found:
        for i, k in enumerate(keys):
            if not k and any(not _blank(r[i]) for r in rows[1:] if i < len(r)):
                return "", {}, f"column {i + 1} holds data but has no heading"
    if len(found) == 1:
        cat = found[0]
        known = _TEMPLATE_KEYS[cat]
        return cat, {known[k]: i for i, k in enumerate(keys) if k in known}, ""
    if len(found) > 1:
        return "", {}, "matches more than one template: " + ", ".join(TEMPLATES[c][0] for c in found)
    closest = min(why)[1] if why else "no template"
    return "", {}, f"headings do not match a template (closest: {closest})"


# ---------------------------------------------------------------------------------------------- values
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d %b %Y", "%d %B %Y",
                 "%d-%b-%Y", "%d-%b-%y", "%Y/%m/%d", "%d %b %y")
_NUM_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")


def text(v: Any) -> str:
    """Cell as trimmed text. A whole number stored as a float (1610031269013.0) loses the '.0'."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else format(Decimal(repr(v)), "f")
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip()
    return "" if s.lower() in _BLANKS else s


def to_date(v: Any) -> tuple[str, bool]:
    """(YYYY-MM-DD, ok). ('', True) for a blank; (source text, False) when it cannot be read."""
    if _blank(v):
        return "", True
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d"), True
    if isinstance(v, dt.date):
        return v.strftime("%Y-%m-%d"), True
    if isinstance(v, (int, float)) and not isinstance(v, bool):  # Excel serial day number
        if 20000 <= float(v) <= 80000:
            return (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v))).strftime("%Y-%m-%d"), True
        return str(v), False
    s = str(v).strip()
    s10 = s[:10] if re.match(r"^\d{4}-\d{2}-\d{2}[ T]", s) else s
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(s10, fmt).strftime("%Y-%m-%d"), True
        except ValueError:
            pass
    return s, False


def to_number(v: Any) -> tuple[str, bool]:
    """(number as plain text, ok). The sign is kept; ('', True) for a blank; (source text, False) if not a number."""
    if _blank(v):
        return "", True
    if isinstance(v, bool):
        return str(v), False
    if isinstance(v, int):
        return str(v), True
    if isinstance(v, float):
        d = Decimal(repr(v))
        return format(d, "f"), True
    s = re.sub(r"[,\s]", "", str(v))
    if _NUM_RE.match(s):
        return s, True
    return str(v).strip(), False


# ---------------------------------------------------------------------------------------------- row helper
_LOW = {"INCOMPLETE_DATA", "INVALID_DATE_FORMAT", "INVALID_QUANTITY_FORMAT", "CONFLICTING_CONTRACT_DATES"}


class _Row:
    """One output row: the values plus the issues found. Issues are only added, a row is never dropped."""

    def __init__(self, label: str, source_row: int):
        self.label = label
        self.source_row = source_row
        self.values: dict[str, str] = {}
        self.issues: list[tuple[str, str, str, str]] = []
        self.notes: list[str] = []

    def issue(self, code: str, field_name: str, value: Any, message: str) -> None:
        self.issues.append((code, field_name, "" if value is None else str(value), message))

    def note(self, text_: str) -> None:
        self.notes.append(text_)

    def missing(self, field_name: str, why: str = "") -> None:
        self.issue("INCOMPLETE_DATA", field_name, "", f"{field_name} is missing{why}. Please add it.")

    def date(self, out_col: str, v: Any, field_name: str) -> str:
        s, ok = to_date(v)
        if not ok:
            self.issue("INVALID_DATE_FORMAT", field_name, s,
                       f"We couldn't read '{s}' as a date. Please enter it as DD/MM/YYYY.")
        self.values[out_col] = s
        return s

    def number(self, out_col: str, v: Any, field_name: str) -> str:
        s, ok = to_number(v)
        if not ok:
            self.issue("INVALID_QUANTITY_FORMAT", field_name, s,
                       f"We couldn't read '{s}' as a number. Please enter it without units or symbols.")
        self.values[out_col] = s
        return s

    def finish(self, columns: list[str]) -> dict[str, str]:
        codes = [i[0] for i in self.issues]
        if not self.issues:
            conf = "Medium" if self.notes else "High"
        else:
            conf = "Low" if any(c in _LOW for c in codes) else "Medium"
        reason = f"Rule-based normalization of the standard {self.label} template (row {self.source_row})"
        extra = self.notes + [f"{i[0]} on {i[1]}" for i in self.issues]
        if extra:
            reason += ": " + "; ".join(extra)
        out = {c: self.values.get(c, "") for c in columns}
        out.update({
            "Normalization_Confidence": conf,
            "Reason_for_Confidence": reason,
            "Error_Code": "; ".join(i[0] for i in self.issues),
            "Error_Field": "; ".join(i[1] for i in self.issues),
            "Error_Value": "; ".join(i[2] for i in self.issues),
            "Error_Message": "; ".join(i[3] for i in self.issues),
        })
        return out


_UK = {"uk", "u.k.", "gb", "united kingdom", "great britain", "england", "scotland", "wales", "northern ireland"}
_UTILITIES = {"electricity": "Electricity", "gas": "Gas", "natural gas": "Gas"}


def _utility(r: _Row, raw: str, field_name: str) -> str:
    """Electricity / Gas as the load procedures know them; anything else is kept and flagged."""
    if not raw:
        return ""
    mapped = _UTILITIES.get(raw.strip().lower())
    if mapped:
        return mapped
    r.issue("INVALID_MAPPING", field_name, raw,
            f"We couldn't match '{raw}' to Electricity or Gas. Please check the utility type.")
    return raw


def _non_uk(country: str) -> str:
    return "Yes" if country and country.strip().lower() not in _UK else ""


def _is_self_generation(*values: str) -> bool:
    return any("self generat" in re.sub(r"[-_]", " ", v.lower()) for v in values if v)


class _Source:
    """One data row of the sheet, read by template heading."""

    def __init__(self, row: list[Any], cols: dict[str, int]):
        self._row, self._cols = row, cols

    def raw(self, header: str) -> Any:
        i = self._cols.get(header)
        return self._row[i] if i is not None and i < len(self._row) else None

    def text(self, header: str) -> str:
        return text(self.raw(header))


# ---------------------------------------------------------------------------------------------- categories
def _portfolio(rows, cols) -> list[dict[str, str]]:
    label, cat = TEMPLATES["portfolio"][0], "portfolio"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    merged: dict[tuple, dict[str, str]] = {}
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        site, utility_raw, source = s.text("Site Name"), s.text("Utility Type"), s.text("Supply Source")
        self_gen = _is_self_generation(utility_raw, source)
        v = r.values
        v.update({"Site_Name": site, "Street_Address_Line_1": s.text("Address Line 1"),
                  "Street_Address_Line_2": s.text("Address Line 2"), "Building_Type": s.text("Building Type"),
                  "Town_or_City": s.text("Town or City"), "Post_Code": s.text("Post Code"),
                  "Country": s.text("Country"), "Subsidiary_Company": s.text("Subsidiary Company"),
                  "MPAN_MPRN_or_Reference": s.text("MPAN / MPRN")})
        top = s.raw("MPAN Top Line")
        v["MPAN_Top_Line"] = text(top).zfill(8) if isinstance(top, (int, float)) and text(top) else text(top)
        if self_gen:
            v["Utility_Type"] = "Self-Generation"      # never Electricity: it keeps the meter out of grid emissions
            v["Utility_Supplier_Landlord"] = ""
        else:
            v["Utility_Type"] = _utility(r, utility_raw, "Utility Type")
            kind = re.sub(r"\s+", " ", source.lower())
            if kind in ("utility supplier", "supplier", "utility"):
                v["Utility_Supplier_Landlord"] = "Utility Supplier"
            elif kind == "landlord":
                v["Utility_Supplier_Landlord"] = "Landlord"
            else:
                v["Utility_Supplier_Landlord"] = source
                if source:
                    r.issue("INVALID_MAPPING", "Supply Source", source,
                            f"We couldn't match '{source}' to Utility Supplier or Self-Generation. "
                            "Please check the supply source.")
        v["Supplier_name"] = "" if self_gen else s.text("Supplier Name")
        start = r.date("Supplier_Contract_Start_Date", None if self_gen else s.raw("Contract Start Date"),
                       "Contract Start Date")
        end = r.date("Supplier_Contract_End_Date", None if self_gen else s.raw("Contract End Date"),
                     "Contract End Date")
        r.date("Date_Supply_Held_From", s.raw("Supply Held From"), "Supply Held From")
        r.date("Date_Supply_Held_To", s.raw("Supply Held To"), "Supply Held To")
        if re.match(r"^\d{4}-\d{2}-\d{2}$", start) and re.match(r"^\d{4}-\d{2}-\d{2}$", end) and end < start:
            r.issue("CONFLICTING_CONTRACT_DATES", "Contract End Date", end,
                    "The contract ends before it starts. Please check the contract dates.")
        for header, value in (("Site Name", site), ("Address Line 1", v["Street_Address_Line_1"]),
                              ("Utility Type", utility_raw), ("Supply Source", source),
                              ("MPAN / MPRN", v["MPAN_MPRN_or_Reference"])):
            if not value:
                r.missing(header)
        if not self_gen and not v["Supplier_name"]:
            r.missing("Supplier Name")
        out = r.finish(columns)
        # Exact repeats are merged (the agent's Portfolio rule): same site, utility, meter, supplier and dates.
        key = (site.lower(), out["Utility_Type"].lower(), out["MPAN_MPRN_or_Reference"], out["Supplier_name"].lower(),
               out["Supplier_Contract_Start_Date"], out["Supplier_Contract_End_Date"])
        if key in merged:
            first = merged[key]
            for c in columns:
                if c not in ERROR_COLS and not first[c] and out[c]:
                    first[c] = out[c]
        else:
            merged[key] = out
    return list(merged.values())


_CHARGE_BASIS = {"metered supply": "Metered Supply", "metered": "Metered Supply", "service charge": "Service Charge"}


def _landlord(rows, cols) -> list[dict[str, str]]:
    label, cat = TEMPLATES["landlord"][0], "landlord"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    out_rows = []
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        utility_raw, basis = s.text("Utility Type"), s.text("Charge Basis")
        v = r.values
        v.update({"Site_name": s.text("Site Name"), "MPAN_MPRN_Meter_name": s.text("Meter Reference"),
                  "Fuel_Type": _utility(r, utility_raw, "Utility Type")})
        v["Metered_supply_service_charge"] = _CHARGE_BASIS.get(basis.lower(), basis)
        if basis and basis.lower() not in _CHARGE_BASIS:
            r.issue("INVALID_MAPPING", "Charge Basis", basis,
                    f"We couldn't match '{basis}' to Metered Supply or Service Charge. Please check the charge basis.")
        r.date("Date_From", s.raw("Date From"), "Date From")
        r.date("Date_To", s.raw("Date To"), "Date To")
        kwh = r.number("kWh", s.raw("kWh"), "kWh")
        inc = r.number("Cost_inc_VAT", s.raw("Cost inc VAT"), "Cost inc VAT")
        exc = r.number("Cost_exc_VAT", s.raw("Cost exc VAT"), "Cost exc VAT")
        v["Cost_Unit"] = s.text("Currency")
        area = r.number("Floor_area", s.raw("Floor Area"), "Floor Area")
        v["Floor_area_Unit"] = s.text("Floor Area Unit")
        for header, value in (("Site Name", v["Site_name"]), ("Utility Type", utility_raw), ("Charge Basis", basis),
                              ("Date From", v["Date_From"]), ("Date To", v["Date_To"])):
            if not value:
                r.missing(header)
        if not (kwh or inc or exc or area):
            r.issue("INCOMPLETE_DATA", "kWh", "", "Give at least one of kWh, cost or floor area for this row.")
        if (inc or exc) and not v["Cost_Unit"]:
            r.missing("Currency", " although a cost is given")
        if area and not v["Floor_area_Unit"]:
            r.missing("Floor Area Unit", " although a floor area is given")
        out_rows.append(r.finish(columns))
    return out_rows


_READ_TYPES = {"estimated": "Y", "actual": "N", "customer read": "N"}


def _invoice(rows, cols) -> list[dict[str, str]]:
    label, cat = TEMPLATES["invoice"][0], "invoice"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    out_rows = []
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        utility_raw, read = s.text("Utility Type"), s.text("Read Type")
        v = r.values
        v.update({"Name": s.text("Site Name"), "Utility": _utility(r, utility_raw, "Utility Type"),
                  "MeasurementUnit": s.text("Consumption Unit"), "ReferenceNumber": s.text("Invoice Number"),
                  "Supplier": s.text("Supplier Name"), "MPANMPRWaterSPID": s.text("MPAN / MPRN")})
        if read:
            v["EstimatedInvoice"] = _READ_TYPES.get(read.lower(), "")
            if read.lower() not in _READ_TYPES:
                r.issue("INVALID_MAPPING", "Read Type", read,
                        f"We couldn't match '{read}' to Actual, Estimated or Customer read. Please check it.")
        units = r.number("Units", s.raw("Consumption"), "Consumption")
        inc = r.number("Cost", s.raw("Cost inc VAT"), "Cost inc VAT")   # the Energy Manager export's Cost is gross
        exc, ok = to_number(s.raw("Cost exc VAT"))
        if not ok:
            r.issue("INVALID_QUANTITY_FORMAT", "Cost exc VAT", exc,
                    f"We couldn't read '{exc}' as a number. Please enter it without units or symbols.")
        elif exc and inc:
            try:
                v["VAT"] = format(Decimal(inc) - Decimal(exc), "f")
            except InvalidOperation:
                pass
        elif exc and not inc:
            v["Cost"] = exc
            r.note("only the cost excluding VAT was given, so Cost holds that and VAT is blank")
        start = r.date("PreviousInvoiceDate", s.raw("Date From"), "Date From")
        end = r.date("InvoiceDate", s.raw("Invoice Date"), "Invoice Date")
        to_ = s.raw("Date To")
        end_to, ok_to = to_date(to_)
        if not ok_to:
            r.issue("INVALID_DATE_FORMAT", "Date To", end_to,
                    f"We couldn't read '{end_to}' as a date. Please enter it as DD/MM/YYYY.")
        if not end:
            v["InvoiceDate"] = end_to if ok_to else ""
            if end_to and ok_to:
                r.note("no invoice date was given, so the billing period end (Date To) is used as the invoice date")
        for header, value in (("Site Name", v["Name"]), ("Utility Type", utility_raw), ("MPAN / MPRN", v["MPANMPRWaterSPID"]),
                              ("Supplier Name", v["Supplier"]), ("Date From", start), ("Date To", end_to),
                              ("Consumption Unit", v["MeasurementUnit"]), ("Consumption", units)):
            if not value:
                r.missing(header)
        if (inc or exc) and not s.text("Currency"):
            r.missing("Currency", " although a cost is given")
        out_rows.append(r.finish(columns))
    return out_rows


def _half_hourly(rows, cols) -> list[dict[str, str]]:
    label, cat = TEMPLATES["half_hourly_data"][0], "half_hourly_data"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    out_rows = []
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        unit = s.text("Unit")
        r.values.update({"MPANCore1": s.text("MPAN / MPRN"), "Utility": "Electricity"})
        r.date("Date", s.raw("Date"), "Date")
        factor = Decimal(1)
        if unit.lower() == "mwh":
            factor = Decimal(1000)
            r.note("values are in MWh and were converted to kWh")
        elif unit and unit.lower() != "kwh":      # a blank Unit is kWh: it is not required and not an error
            if unit:
                r.issue("INVALID_MAPPING", "Unit", unit, f"We couldn't match '{unit}' to kWh or MWh. Please check the unit.")
        any_value = False
        for slot, header in zip(HH_SLOTS, _HH_HEADERS):
            num = r.number(f"HH_{slot}", s.raw(header), header)
            if num:
                any_value = True
                if factor != 1 and _NUM_RE.match(num):
                    r.values[f"HH_{slot}"] = format((Decimal(num) * factor).normalize(), "f")
        for header, value in (("MPAN / MPRN", r.values["MPANCore1"]), ("Date", r.values["Date"])):
            if not value:
                r.missing(header)
        if not any_value:
            r.issue("INCOMPLETE_DATA", "00:30", "", "There are no half-hour readings on this row.")
        out_rows.append(r.finish(columns))
    return out_rows


_OF_UNIT_NAMES = {"litres": "litres", "kg": "kg", "tonnes": "tonnes", "kwh": "kWh", "gj": "GJ"}
# Used only to fill the unit type of a row whose fuel could not be matched (the row is flagged anyway).
_OF_GENERIC_TYPES = {"litres": "Volume: litres", "kg": "Weight: kg", "tonnes": "Weight: tonnes", "kwh": "kWh"}


def _other_fuels(rows, cols, ref: DropdownReference) -> list[dict[str, str]]:
    """Emission source, fuel and unit are checked against DropdownOtherFuelMapping."""
    label, cat = TEMPLATES["other_fuels"][0], "other_fuels"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    out_rows = []
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        source, fuel_raw, unit = s.text("Emission Source"), s.text("Fuel or Type"), s.text("Unit")
        v = r.values
        v.update({"Site_Name_or_Reference": s.text("Site or Description"), "Fuel": fuel_raw,
                  "Subsidiary_Company": s.text("Subsidiary Company"), "Non_UK_Data": _non_uk(s.text("Country"))})
        canon = ref.emission_source(source)
        v["Emission_Source"] = canon or source
        info = None
        if source and not canon:
            r.issue("INVALID_MAPPING", "Emission Source", source,
                    f"We couldn't match '{source}' to an approved emission source "
                    f"({ref.names(s_ for s_, _f, _t in ref.other_fuels)}). Please check it.")
        elif canon:
            if ref.fuel_less_source(canon) and norm(fuel_raw) in ("", norm(canon)):
                info, v["Fuel"] = ref.other_fuel(canon, ""), ""      # the table lists no fuel for this source
            else:
                info = ref.other_fuel(canon, fuel_raw)
                if info:
                    v["Fuel"] = info[0]
                elif fuel_raw:
                    r.issue("INVALID_MAPPING", "Fuel or Type", fuel_raw,
                            f"We couldn't confirm '{fuel_raw}' as an approved option for {canon}. "
                            "Please choose it from the drop-down list.")
        kind = unit_kind(unit)
        v["Measurement_Unit"] = _OF_UNIT_NAMES.get(kind, unit)
        v["Measurement_Unit_Type"] = _OF_GENERIC_TYPES.get(kind, "")
        if info and kind in info[1]:
            v["Measurement_Unit_Type"] = info[1][kind]
        elif unit and info:
            r.issue("INVALID_MAPPING", "Unit", unit,
                    f"'{unit}' is not an approved unit for {v['Fuel'] or canon}. "
                    f"Approved: {', '.join(sorted(_OF_UNIT_NAMES.get(k, k) for k in info[1]))}.")
        elif unit and kind not in _OF_UNIT_NAMES:
            r.issue("INVALID_MAPPING", "Unit", unit, f"We couldn't match '{unit}' to litres, kg, tonnes or kWh.")
        r.date("Date_From", s.raw("Date From"), "Date From")
        r.date("Date_To", s.raw("Date To"), "Date To")
        qty = r.number("Units", s.raw("Quantity"), "Quantity")
        needs_fuel = not (canon and ref.fuel_less_source(canon))
        for header, value in (("Emission Source", source), ("Fuel or Type", fuel_raw if needs_fuel else "-"),
                              ("Date From", v["Date_From"]), ("Date To", v["Date_To"]), ("Unit", unit),
                              ("Quantity", qty)):
            if not value:
                r.missing(header)
        out_rows.append(r.finish(columns))
    return out_rows


def _percent(r: _Row, raw: Any, fuel: str) -> str:
    """Onsite charging share as 0-100. Excel keeps a percentage as a fraction (0.6 = 60%): 0 to 1 is x 100."""
    if _blank(raw):
        return ""
    if isinstance(raw, str) and raw.strip().endswith("%"):
        num, ok = to_number(raw.strip()[:-1])
        value = Decimal(num) if ok and num else None
    else:
        num, ok = to_number(raw)
        value = Decimal(num) * 100 if ok and num and Decimal(num) <= 1 else (Decimal(num) if ok and num else None)
    if value is None or not (0 <= value <= 100):
        r.issue("INVALID_QUANTITY_FORMAT", "Onsite Charging % (EV/PHEV only)", str(raw).strip(),
                "Onsite charging must be a number from 0 to 100. Please check it.")
        return str(raw).strip()
    if fuel.upper() not in ("BEV", "PHEV"):
        r.issue("INVALID_MAPPING", "Onsite Charging % (EV/PHEV only)", str(raw).strip(),
                "Onsite charging only applies to battery electric (BEV) or plug-in hybrid (PHEV) vehicles.")
    return format(value.normalize(), "f")


_TR_UNIT_NAMES = {"litres": "litres", "kwh": "kWh", "kg": "kg", "tonnes": "tonnes"}
# Used only when the table has no unit type for the row (the row is flagged) or the vehicle/fuel is not valid.
_TR_GENERIC_TYPES = {"distance": "Mileage", "cost": "Cost", "litres": "Volume litres", "kwh": "kWh",
                     "kg": "Weight kg", "tonnes": "Weight tonnes"}


def _unit_type(r: _Row, ref: DropdownReference, vehicle, fuel, kind: str, field_name: str, shown: str) -> str:
    """The table's unit type for the measure, flagged when this vehicle + fuel has none."""
    if vehicle and fuel:
        picked = ref.pick_unit_type(vehicle, fuel, kind)
        if picked:
            if picked[1]:
                r.note(f"'{picked[0]}' is the only {kind} option the table has for {vehicle} / {fuel}")
            return picked[0]
        r.issue("INVALID_MAPPING", field_name, shown,
                f"{vehicle} with fuel {fuel} cannot be reported with this measure. "
                "Please use one of the measures the drop-down offers for this vehicle and fuel.")
    return _TR_GENERIC_TYPES[kind]


def _transport(rows, cols, ref: DropdownReference) -> list[dict[str, str]]:
    """Category -> vehicle -> fuel -> unit type / vehicle class are checked against DropdownTransportVehicleMapping
    and DropdownTransportConversionMapping, in that order (each step needs the one before)."""
    label, cat = TEMPLATES["transport"][0], "transport"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    out_rows = []
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        cat_raw, veh_raw, fuel_raw = s.text("Transport Category"), s.text("Vehicle"), s.text("Fuel")
        class_raw = s.text("Vehicle Class")
        v = r.values
        category = ref.category(cat_raw)
        vehicle = ref.vehicle(category, veh_raw) if category else None
        fuel = ref.fuel(vehicle, fuel_raw) if vehicle else None
        v.update({"Site_Name_or_Reference": s.text("Site or Fleet Name"),
                  "Transport_Category_Emission_Source": category or cat_raw, "Vehicle": vehicle or veh_raw,
                  "Fuel": fuel or fuel_raw, "Vehicle_Class": class_raw, "Non_UK_Data": _non_uk(s.text("Country")),
                  "Subsidiary_Company": s.text("Subsidiary Company"),
                  "Vehicle_Registration": s.text("Vehicle Registration")})
        if cat_raw and not category:
            r.issue("INVALID_MAPPING", "Transport Category", cat_raw,
                    f"We couldn't match '{cat_raw}' to an approved transport category "
                    f"({ref.names(c for c, _v in ref.vehicles)}). Please check it.")
        elif category and veh_raw and not vehicle:
            r.issue("INVALID_MAPPING", "Vehicle", veh_raw,
                    f"'{veh_raw}' is not an approved vehicle for {category} "
                    f"({ref.names(v_ for c, v_ in ref.vehicles if norm(c) == norm(category))}).")
        elif vehicle and fuel_raw and not fuel:
            r.issue("INVALID_MAPPING", "Fuel", fuel_raw,
                    f"'{fuel_raw}' is not an approved fuel for {vehicle} "
                    f"({ref.names(f for v_, f, _t, _c in ref.conversions if norm(v_) == norm(vehicle))}).")
        r.date("Date_From", s.raw("Date From"), "Date From")
        r.date("Date_To", s.raw("Date To"), "Date To")
        v["Onsite_Charging_Percent"] = _percent(r, s.raw("Onsite Charging % (EV/PHEV only)"), fuel or fuel_raw)
        # Unit columns as Review Data reads them: 1 = business distance, 3 = quantity, 4 = cost (2 is not used).
        dist = r.number("Units_1", s.raw("Business Distance"), "Business Distance")
        d_unit = s.text("Distance Unit")
        if dist:
            v["Measurement_Unit_Type_1"] = _unit_type(r, ref, vehicle, fuel, "distance", "Business Distance", dist)
            v["Measurement_Unit_1"] = unit_kind(d_unit)
            if not d_unit:
                r.missing("Distance Unit", " although a distance is given")
            elif unit_kind(d_unit) not in ("miles", "km"):
                r.issue("INVALID_MAPPING", "Distance Unit", d_unit, f"We couldn't match '{d_unit}' to miles or km.")
            if not class_raw:
                r.missing("Vehicle Class", " although a distance is given")
            elif vehicle and fuel and ref.vehicle_classes(vehicle, fuel):
                match = ref.match_class(vehicle, fuel, class_raw)
                if match is None:
                    r.issue("INVALID_MAPPING", "Vehicle Class", class_raw,
                            f"'{class_raw}' is not an approved vehicle class for {vehicle} with fuel {fuel} "
                            f"({ref.names(ref.vehicle_classes(vehicle, fuel))}).")
                else:
                    v["Vehicle_Class"] = match[0]
                    if match[1]:
                        r.note(f"'{class_raw}' fits more than one table class for {vehicle} / {fuel}")
        qty = r.number("Units_3", s.raw("Fuel Quantity"), "Fuel Quantity")
        q_unit = s.text("Quantity Unit")
        if qty:
            if not q_unit:  # agent rule: no unit = kWh for BEV, litres for anything else
                q_unit = "kWh" if norm(fuel or fuel_raw) == "bev" else "litres"
                r.note(f"no quantity unit was given, so {q_unit} is assumed")
            kind = unit_kind(q_unit)
            v["Measurement_Unit_3"] = _TR_UNIT_NAMES.get(kind, q_unit)
            if kind in _TR_UNIT_NAMES:
                v["Measurement_Unit_Type_3"] = _unit_type(r, ref, vehicle, fuel, kind, "Quantity Unit", q_unit)
            else:
                r.issue("INVALID_MAPPING", "Quantity Unit", q_unit,
                        f"We couldn't match '{q_unit}' to litres, kWh, kg or tonnes.")
        cost = r.number("Units_4", s.raw("Cost"), "Cost")
        if cost:
            v["Measurement_Unit_Type_4"] = _unit_type(r, ref, vehicle, fuel, "cost", "Cost", cost)
            v["Measurement_Unit_4"] = s.text("Currency")
            if not v["Measurement_Unit_4"]:
                r.missing("Currency", " although a cost is given")
        for header, value in (("Transport Category", cat_raw), ("Vehicle", veh_raw), ("Fuel", fuel_raw),
                              ("Date From", v["Date_From"]), ("Date To", v["Date_To"])):
            if not value:
                r.missing(header)
        if not (dist or qty or cost):
            r.issue("INCOMPLETE_DATA", "Business Distance", "",
                    "Give at least one of business distance, fuel quantity or cost for this row.")
        out_rows.append(r.finish(columns))
    return out_rows


# Wordings the agent prompt maps to a scope (by RefMetricScope code); the name written is the table's.
_SCOPE_ALIASES = {
    "GLOBAL": ("global", "group", "total", "worldwide", "all operations"),
    "UK": ("uk only", "united kingdom", "uk company"),
    "GLOBAL_EX_UK": ("non-uk", "non uk", "outside uk", "international", "rest of world"),
}
_SCOPE_ALIAS_LOOKUP = {a: code for code, aliases in _SCOPE_ALIASES.items() for a in aliases}
# Wordings the agent prompt maps to a standard metric type (by RefMetricType code).
_METRIC_ALIASES = {"full-time employees (fte)": "FTE", "full-time employees": "FTE", "headcount (fte)": "FTE",
                   "headcount": "FTE", "sales": "TURNOVER"}


def _metrics(rows, cols, ref: DropdownReference) -> list[dict[str, str]]:
    """Metric type and scope are checked against RefMetricType (standard types) and RefMetricScope."""
    label, cat = TEMPLATES["metrics"][0], "metrics"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    out_rows = []
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        metric, scope = s.text("Metric"), s.text("Metric Scope")
        v = r.values
        v["Subsidiary_Company"] = s.text("Subsidiary Company")
        matched = ref.metric_type(metric)
        if not matched and metric:
            alias = _METRIC_ALIASES.get(norm(metric))
            matched = ref.metric_type(alias) if alias else None
        v["Company_Level_Metric_Type"] = matched or metric
        if matched and matched != metric:
            r.note(f"'{metric}' is written as '{matched}'")
        elif metric and not matched:
            # Not an error (agent prompt): the load flags UNKNOWN_METRIC_TYPE and the analyst picks or adds the type.
            r.note(f"'{metric}' is not a standard metric type; the analyst confirms it in Review Data")
        v["Measurement_Unit"] = s.text("Unit")
        r.date("Date_From", s.raw("Date From"), "Date From")
        r.date("Date_To", s.raw("Date To"), "Date To")
        value = r.number("Units", s.raw("Value"), "Value")
        found = ref.metric_scope(scope) if scope else None
        if scope and not found and norm(scope) in _SCOPE_ALIAS_LOOKUP:
            found = ref.metric_scope_by_code(_SCOPE_ALIAS_LOOKUP[norm(scope)])
        v["Metric_Scope"] = found or scope        # blank stays blank: it is loaded as Global (including UK)
        if scope and not found:
            r.issue("INVALID_MAPPING", "Metric Scope", scope,
                    f"We couldn't match '{scope}' to an approved scope "
                    f"({', '.join(nm for _c, nm in ref.metric_scopes)}). Please check it.")
        for header, val in (("Metric", metric), ("Date From", v["Date_From"]), ("Date To", v["Date_To"]),
                            ("Unit", v["Measurement_Unit"]), ("Value", value)):
            if not val:
                r.missing(header)
        out_rows.append(r.finish(columns))
    return out_rows


def _energy_efficiency(rows, cols, today: dt.date) -> list[dict[str, str]]:
    label, cat = TEMPLATES["energy_efficiency_narrative"][0], "energy_efficiency_narrative"
    columns = [c for c in columns_of(NORMALIZED_SPECS[cat]) if c != "FileId"]
    out_rows = []
    for n, raw in rows:
        s, r = _Source(raw, cols), _Row(label, n)
        year, title, category = s.text("Year Implemented"), s.text("Initiative"), s.text("Category")
        saving, unit, notes = s.text("Estimated Saving"), s.text("Saving Unit"), s.text("Notes")
        v = r.values
        v.update({"Reporting_Year": year, "Project_Title": title, "Subsidiary_Company": s.text("Subsidiary Company")})
        v["Brief_Description"] = "; ".join(p for p in (f"Category: {category}" if category else "", notes) if p)
        _num, ok = to_number(saving)
        if not ok:
            r.issue("INVALID_QUANTITY_FORMAT", "Estimated Saving", saving,
                    f"We couldn't read '{saving}' as a number. Please enter it without units or symbols.")
        v["Impact_on_Business_Operations"] = f"{_num} {unit}".strip() if saving else ""
        if re.fullmatch(r"\d{4}", year):
            v["Initiative_Type"] = "Planned" if int(year) > today.year else "Implemented"
            r.note(f"initiative type is {v['Initiative_Type']} because {year} is "
                   f"{'after' if int(year) > today.year else 'not after'} {today.year}")
        elif year:
            r.issue("INVALID_DATE_FORMAT", "Year Implemented", year, "Please enter the year as four digits, e.g. 2025.")
        for header, value in (("Initiative", title), ("Category", category), ("Year Implemented", year)):
            if not value:
                r.missing(header)
        if saving and not unit:
            r.missing("Saving Unit", " although a saving is given")
        out_rows.append(r.finish(columns))
    return out_rows


_BUILDERS: dict[str, Callable[..., list[dict[str, str]]]] = {
    "portfolio": _portfolio, "landlord": _landlord, "invoice": _invoice, "half_hourly_data": _half_hourly,
    "other_fuels": _other_fuels, "transport": _transport, "metrics": _metrics,
    "energy_efficiency_narrative": _energy_efficiency,
}


# ---------------------------------------------------------------------------------------------- entry point
def try_normalize(sheet_file: Path, out_dir: Path, today: dt.date | None = None,
                  dropdowns: DropdownReference | None = None) -> RuleOutcome:
    """Normalize one single-sheet workbook with the rules, or say why it is not a template.

    ``dropdowns``: the dropdown mapping tables. Transport, Other Fuels and Metrics are checked against them; without
    them (not readable) those templates are not normalized here, so no row goes unchecked.
    Never raises: an unexpected error is reported as "not matched" so the caller falls back to the AI.
    The CSV is written to ``out_dir/<sheet file name>_<category>.csv`` and has no FileId column
    (the loader adds it, as it does for the AI's CSV).
    """
    try:
        rows = _read(sheet_file)
        category, cols, reason = detect(rows)
        if not category:
            return RuleOutcome(False, reason)
        label = TEMPLATES[category][0]
        data = [(i + 2, r) for i, r in enumerate(rows[1:]) if any(not _blank(c) for c in r)]
        if not data:
            return RuleOutcome(False, "the template has no data rows")
        builder = _BUILDERS[category]
        if category in ("transport", "other_fuels", "metrics"):
            if dropdowns is None:
                return RuleOutcome(False, f"the {label} template is checked against the dropdown mapping tables, "
                                          "which could not be read")
            built = builder(data, cols, dropdowns)
        elif category == "energy_efficiency_narrative":
            built = builder(data, cols, today or dt.date.today())
        else:
            built = builder(data, cols)
        columns = [c for c in columns_of(NORMALIZED_SPECS[category]) if c != "FileId"]
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{sheet_file.stem}_{category}.csv"
        with target.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns)
            writer.writeheader()
            writer.writerows(built)
        flagged = sum(1 for b in built if b["Error_Code"])
        LOG.info("Rule-based normalization: '%s' is the %s template -> %d row(s), %d with issues",
                 sheet_file.name, label, len(built), flagged)
        return RuleOutcome(True, "", category, label, {category: target}, len(built), flagged)
    except Exception as exc:  # anything unexpected: the AI handles the sheet
        LOG.warning("Rule-based normalization failed for %s (%s: %s); the AI will handle it", sheet_file.name,
                    type(exc).__name__, exc)
        return RuleOutcome(False, f"rule error: {type(exc).__name__}: {exc}")
