"""Portfolio normalization in Python (rules of Prompt/ESG Normalization Agent.md, Portfolio section).

Input: the records of one or more sheets recognised as Portfolio (``templates.records``), from the
Portfolio template, the Data Setup Form ``PORTFOLIO`` sheet or a client layout.
Output: rows in the Portfolio schema order, with ``Normalization_Confidence``, ``Reason_for_Confidence`` and
the four error columns.

Rules applied (in this order):

1. **Every record is kept.** Nothing is dropped; problems go to the error columns of the same row.
2. **Field normalization:** text trimmed; dates to ``YYYY-MM-DD`` (day-first when ambiguous, Excel serials
   accepted, ``INVALID_DATE_FORMAT`` and the source text kept when it cannot be read); MPAN/MPRN kept as text
   (``1.610031269013E12`` / ``1610031269013.0`` -> ``1610031269013``); ``Utility_Type`` -> ``Electricity`` /
   ``Gas``; ``Utility_Supplier_Landlord`` -> ``Utility Supplier`` / ``Landlord / Service Charge``;
   ``Building_Type`` -> one of the values allowed by ``Column Requirements/Portfolio.xlsx`` (from the source
   value, else inferred from the site name / address); UK countries left blank (UK supply).
3. **Supplier transitions:** records with the same MPAN/MPRN that name two or more suppliers (in
   ``Supplier_name`` / ``Current Supplier name`` or the Data Setup Form ``Other Supplier`` columns) give one
   row per supplier. The current- and other-supplier dates are evidence for the timeline: they are put on
   the right supplier, the suppliers are ordered by date, and a missing boundary next to a known one is
   filled (next contract starts the day after the previous one ends). The first start and the last end are
   left blank when unknown. Overlaps, a start after its end, or two different dates for one boundary are
   flagged ``CONFLICTING_CONTRACT_DATES``.
4. **One row per site and utility:** the other records are merged by ``Site_Name`` (``Site_Code`` when the
   name is blank) and ``Utility_Type``. Every value is kept: differing values are joined with ``" / "`` and
   flagged; the merge itself is noted as ``DUPLICATE_RECORD`` with the source rows.
5. **Required fields** (``Column Requirements/Portfolio.xlsx``): Site_Name, Street_Address_Line_1,
   Building_Type, Utility_Type, MPAN_MPRN_or_Reference, Supplier_name, Supplier_Contract_Start_Date and
   Supplier_Contract_End_Date -> ``INCOMPLETE_DATA``. An open-ended contract boundary (the first supplier's
   start or the last supplier's end of an MPAN, or a single contract's end) is allowed to be blank.
"""
from __future__ import annotations

import datetime as dt
import functools
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .templates import norm_header

SCHEMA = (
    "Supply_ID", "Site_Code", "Site_Name", "Street_Address_Line_1", "Street_Address_Line_2", "Building_Type",
    "Town_or_City", "Post_Code", "Country", "Subsidiary_Company", "Utility_Type", "Utility_Supplier_Landlord",
    "MPAN_MPRN_or_Reference", "MPAN_Top_Line", "Supplier_name", "Supplier_Contract_Start_Date",
    "Supplier_Contract_End_Date", "Date_Supply_Held_From", "Date_Supply_Held_To",
    "Normalization_Confidence", "Reason_for_Confidence",
)
ERROR_COLUMNS = ("Error_Code", "Error_Field", "Error_Value", "Error_Message")
OUTPUT_COLUMNS = SCHEMA + ERROR_COLUMNS

DATA_FIELDS = SCHEMA[:-2]
DATE_FIELDS = ("Supplier_Contract_Start_Date", "Supplier_Contract_End_Date", "Date_Supply_Held_From",
               "Date_Supply_Held_To")
START, END = "Supplier_Contract_Start_Date", "Supplier_Contract_End_Date"
REQUIRED = ("Site_Name", "Street_Address_Line_1", "Building_Type", "Utility_Type", "MPAN_MPRN_or_Reference",
            "Supplier_name", START, END)
# Fields whose value makes a source row a record (helper / QA columns of the Data Setup Form do not).
RECORD_FIELDS = DATA_FIELDS + ("other_supplier_name", "other_contract_start_date", "other_contract_end_date")

INVALID_CATEGORY = "INVALID_CATEGORY"
INCOMPLETE_DATA = "INCOMPLETE_DATA"
INVALID_DATE_FORMAT = "INVALID_DATE_FORMAT"
INVALID_MAPPING = "INVALID_MAPPING"
DUPLICATE_RECORD = "DUPLICATE_RECORD"
CONFLICTING_CONTRACT_DATES = "CONFLICTING_CONTRACT_DATES"
_LOW_CODES = {INVALID_CATEGORY, INCOMPLETE_DATA, INVALID_DATE_FORMAT, INVALID_MAPPING, CONFLICTING_CONTRACT_DATES}

ELECTRICITY, GAS = "Electricity", "Gas"
UTILITY_SUPPLIER, LANDLORD = "Utility Supplier", "Landlord / Service Charge"

BUILDING_TYPES = (
    "CATERING", "ENTERTAINMENT", "EDUCATION_FURTHER_AND_HIGHER", "EDUCATION_SCHOOLS", "HOSPITAL", "HOTELS",
    "INDUSTRIAL_BUILDINGS", "LOCAL_AUTHORITY_BUILDINGS", "MINISTRY_OF_DEFENCE_MOD_BUILDINGS", "OFFICES",
    "PRIMARY_HEALTH_CARE_GENERAL_PRACTITIONERS_SURGERIES_AND_DENTAL_PRACTICES", "PUBLIC_BUILDINGS",
    "RESIDENTIAL_AND_NURSING_HOMES", "RETAIL", "SPORTS_AND_RECREATION",
)
# First match wins: the specific building types come before the broad ones (offices, retail, industrial).
_BUILDING_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("HOSPITAL", ("hospital", "infirmary")),
    ("PRIMARY_HEALTH_CARE_GENERAL_PRACTITIONERS_SURGERIES_AND_DENTAL_PRACTICES",
     ("surgery", "gp", "dental", "dentist", "dentists", "health centre", "health center", "medical centre",
      "medical center", "clinic", "primary care")),
    ("RESIDENTIAL_AND_NURSING_HOMES", ("care home", "nursing home", "residential home", "residential",
                                       "retirement", "sheltered housing", "hospice")),
    ("EDUCATION_FURTHER_AND_HIGHER", ("university", "college", "campus", "further education",
                                      "higher education")),
    ("EDUCATION_SCHOOLS", ("school", "academy", "nursery", "primary school", "secondary school")),
    ("HOTELS", ("hotel", "hotels", "motel", "hostel", "lodge", "inn")),
    ("CATERING", ("restaurant", "cafe", "café", "canteen", "catering", "kitchen", "pub", "bar", "diner",
                  "takeaway", "bistro", "food court")),
    ("ENTERTAINMENT", ("cinema", "theatre", "theater", "casino", "bingo", "nightclub", "bowling",
                       "entertainment", "concert")),
    ("SPORTS_AND_RECREATION", ("gym", "leisure", "sports", "sport", "stadium", "swimming", "pool", "golf",
                               "fitness", "recreation", "arena", "pavilion")),
    ("MINISTRY_OF_DEFENCE_MOD_BUILDINGS", ("mod", "barracks", "raf", "army", "naval", "defence", "garrison")),
    ("LOCAL_AUTHORITY_BUILDINGS", ("council", "civic centre", "civic center", "town hall", "county hall",
                                   "local authority", "borough")),
    ("PUBLIC_BUILDINGS", ("library", "museum", "court", "courthouse", "police", "fire station",
                          "community centre", "community center", "public building", "station")),
    ("OFFICES", ("office", "offices", "hq", "headquarters", "head office", "chambers", "business centre")),
    ("RETAIL", ("store", "stores", "shop", "shops", "retail", "supermarket", "outlet", "showroom", "branch",
                "mall", "shopping", "pharmacy", "garden centre", "boutique")),
    ("INDUSTRIAL_BUILDINGS", ("warehouse", "distribution", "dc", "depot", "factory", "plant", "works",
                              "industrial", "manufacturing", "mill", "workshop", "logistics", "fulfilment",
                              "fulfillment", "production", "yard", "processing", "laboratory", "lab")),
)
_UK_COUNTRIES = {"uk", "unitedkingdom", "gb", "greatbritain", "england", "scotland", "wales", "northernireland",
                 "britain", "ukgb", "gbr"}
_EMPTY = {"", "na", "n/a", "none", "null", "nil", "-", "--", "#n/a", "nan"}
_OPEN_DATES = {"openended", "open", "ongoing", "rolling", "evergreen", "unknown", "tbc", "tba", "notknown",
               "current", "present"}


# ------------------------------------------------------------------ issues and rows
@dataclass
class Issue:
    code: str
    field: str
    value: str
    message: str


@dataclass
class PortfolioRow:
    values: dict[str, str]
    source_rows: list[str]                       # e.g. ["Portfolio!3"]
    issues: list[Issue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # inferences / mappings -> Reason_for_Confidence
    other_supplier: str = ""
    other_start: str = ""
    other_end: str = ""
    order: float = 0
    # (start may be blank, end may be blank): open-ended boundaries that are not INCOMPLETE_DATA
    open_ends: tuple[bool, bool] = (False, True)

    def issue(self, code: str, fld: str, value: Any, message: str) -> None:
        item = Issue(code, fld, "" if value is None else str(value), message)
        if all((i.code, i.field, i.value) != (item.code, item.field, item.value) for i in self.issues):
            self.issues.append(item)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def output(self) -> dict[str, str]:
        out = {c: self.values.get(c, "") for c in DATA_FIELDS}
        codes = {i.code for i in self.issues}
        if codes & _LOW_CODES:
            confidence = "Low"
        elif codes or self.notes:
            confidence = "Medium"
        else:
            confidence = "High"
        reasons = list(self.notes)
        if codes:
            reasons.insert(0, "Issues: " + ", ".join(sorted(codes)))
        out["Normalization_Confidence"] = confidence
        out["Reason_for_Confidence"] = "; ".join(reasons) or "All fields mapped directly from the source"
        out["Error_Code"] = "; ".join(i.code for i in self.issues)
        out["Error_Field"] = "; ".join(i.field for i in self.issues)
        out["Error_Value"] = "; ".join(i.value.replace(";", ",") for i in self.issues)
        out["Error_Message"] = "; ".join(i.message.replace(";", ",") for i in self.issues)
        return out


# ------------------------------------------------------------------ value helpers
def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.strftime("%Y-%m-%d")
    text = re.sub(r"\s+", " ", str(value)).strip()
    return "" if text.lower() in _EMPTY else text


def clean_reference(value: Any) -> str:
    """MPAN / MPRN / top line as text: no '.0', no exponent, no spaces between digit groups."""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    text = clean_text(value)
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".")[0]
    if re.fullmatch(r"\d(\.\d+)?[eE]\+?\d+", text):  # 1.610031269013E+12 from a CSV opened in Excel
        try:
            text = str(int(float(text)))
        except ValueError:
            pass
    compact = re.sub(r"[\s\-]", "", text)
    return compact if compact.isdigit() else text


_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y", "%d.%m.%y",
                 "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%b-%y", "%d %b %y", "%b %d %Y", "%B %d %Y",
                 "%d %b, %Y", "%B %d, %Y", "%b %d, %Y", "%Y%m%d")
_EXCEL_EPOCH = dt.date(1899, 12, 30)


MIN_YEAR, MAX_YEAR = 1950, 2100  # outside: not a plausible contract / supply date (e.g. -5 shown as 1899-12-25)


def parse_date(value: Any) -> tuple[str, bool]:
    """Return (YYYY-MM-DD, True), ("", True) for blank / open-ended, or (source text, False) when unreadable."""
    iso, ok = _parse_date(value)
    if ok and iso and not MIN_YEAR <= int(iso[:4]) <= MAX_YEAR:
        return iso, False
    return iso, ok


def _parse_date(value: Any) -> tuple[str, bool]:
    if value is None:
        return "", True
    if isinstance(value, dt.datetime):
        return value.date().isoformat(), True
    if isinstance(value, dt.date):
        return value.isoformat(), True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number.is_integer() and 19000101 <= number <= 21001231:  # 20240930
            return _parse_date(str(int(number)))
        if 1 <= number < 2958466:  # Excel serial date
            return (_EXCEL_EPOCH + dt.timedelta(days=int(number))).isoformat(), True
        return clean_text(value), False
    text = clean_text(value)
    if not text or norm_header(text) in _OPEN_DATES:
        return "", True
    if re.fullmatch(r"\d{4,5}(\.0+)?", text):  # serial number stored as text
        return _parse_date(float(text))
    candidate = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text)          # 1st October 2024
    candidate = re.sub(r"[T ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$", "", candidate).strip()
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(candidate, fmt).date().isoformat(), True
        except ValueError:
            continue
    return text, False


def _shift(iso: str, days: int) -> str:
    return (dt.date.fromisoformat(iso) + dt.timedelta(days=days)).isoformat()


def _is_iso(value: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value or ""))


def map_utility(value: str) -> str | None:
    key = norm_header(value)
    if not key:
        return None
    if key in {"electricity", "elec", "electric", "power", "hh", "nhh", "halfhourly", "nonhalfhourly", "e"} \
            or key.startswith("electric"):
        return ELECTRICITY
    if key in {"gas", "naturalgas", "mainsgas", "g", "ng"} or key.endswith("gas") and "lpg" not in key:
        return GAS
    return None


def map_supplier_landlord(value: str) -> str | None:
    key = norm_header(value)
    if not key:
        return None
    if "landlord" in key or "servicecharge" in key or key in {"ll", "sc"}:
        return LANDLORD
    if "supplier" in key or "utility" in key or key in {"direct", "us"}:
        return UTILITY_SUPPLIER
    return None


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9é]+", " ", text.lower()).strip() + " "


def building_type_from_text(text: str) -> str | None:
    hay = _words(text)
    for code, keywords in _BUILDING_KEYWORDS:
        if any(f" {k} " in hay for k in keywords):
            return code
    return None


def map_building_type(value: str) -> tuple[str | None, bool]:
    """(allowed value, exact) for a source Building_Type, or (None, False)."""
    if not value:
        return None, False
    code = re.sub(r"[^A-Z0-9]+", "_", value.upper()).strip("_")
    if code in BUILDING_TYPES:
        return code, True
    for allowed in BUILDING_TYPES:  # 'Industrial Buildings', 'Education - Schools', 'Hotels'
        if norm_header(allowed) == norm_header(value):
            return allowed, True
    return building_type_from_text(value), False


# ------------------------------------------------------------------ main entry
def normalize_portfolio(records: Iterable[dict[str, Any]], *, uncertain_category: bool = False,
                        consolidate_sites: bool = True) -> list[dict[str, str]]:
    """Normalize Portfolio records. Each record: {field: raw value, '_row': sheet row, '_sheet': sheet name}.

    ``uncertain_category``: the sheet was assigned to Portfolio with a low score -> INVALID_CATEGORY on
    every row. ``consolidate_sites=False`` keeps one row per record (no site/utility merge).
    Returns the output rows (dicts in ``OUTPUT_COLUMNS`` order).
    """
    rows = [_parse_record(rec, n, uncertain_category) for n, rec in enumerate(records)]
    out: list[PortfolioRow] = []

    # Supplier transitions: same MPAN (or one record on its own when it has no MPAN), 2+ suppliers.
    groups: dict[str, list[PortfolioRow]] = {}
    for r in rows:
        mpan = r.values.get("MPAN_MPRN_or_Reference", "")
        groups.setdefault(f"mpan:{mpan.lower()}" if mpan else f"row:{r.order}", []).append(r)
    consumed: set[int] = set()
    for members in groups.values():
        if len(_suppliers(members)) >= 2:
            out.extend(_resolve_transition(members))
            consumed.update(r.order for r in members)

    # One row per site + utility for everything else.
    rest = [r for r in rows if r.order not in consumed]
    if consolidate_sites:
        site_groups: dict[str, list[PortfolioRow]] = {}
        for r in rest:
            site = (r.values.get("Site_Name") or r.values.get("Site_Code") or "").lower()
            key = f"{site}|{r.values.get('Utility_Type', '').lower()}" if site else f"row:{r.order}"
            site_groups.setdefault(key, []).append(r)
        for members in site_groups.values():
            out.append(_merge(members, "Site_Name|Utility_Type") if len(members) > 1 else members[0])
    else:
        out.extend(rest)

    out.sort(key=lambda r: r.order)
    for r in out:
        _finish(r)
    return [r.output() for r in out]


# ------------------------------------------------------------------ steps
def _parse_record(rec: dict[str, Any], order: int, uncertain: bool) -> PortfolioRow:
    where = f"{rec.get('_sheet') or 'sheet'}!{rec.get('_row', order + 1)}"
    row = PortfolioRow(values={}, source_rows=[where], order=order)
    for name in DATA_FIELDS:
        raw = rec.get(name)
        if name in DATE_FIELDS:
            value, ok = parse_date(raw)
            if not ok:
                row.issue(INVALID_DATE_FORMAT, name, value,
                          f"{name} '{value}' is not a readable date between {MIN_YEAR} and {MAX_YEAR} (row {where})")
            row.values[name] = value
        elif name in ("MPAN_MPRN_or_Reference", "MPAN_Top_Line", "Supply_ID", "Site_Code"):
            row.values[name] = clean_reference(raw)
        else:
            row.values[name] = clean_text(raw)

    row.other_supplier = clean_text(rec.get("other_supplier_name"))
    for attr, key in (("other_start", "other_contract_start_date"), ("other_end", "other_contract_end_date")):
        value, ok = parse_date(rec.get(key))
        if not ok:
            row.issue(INVALID_DATE_FORMAT, key, value, f"Other supplier date '{value}' is not a readable date")
            value = ""
        setattr(row, attr, value)

    v = row.values
    if v["Utility_Type"]:
        mapped = map_utility(v["Utility_Type"])
        if mapped is None:
            row.issue(INVALID_MAPPING, "Utility_Type", v["Utility_Type"],
                      "Utility_Type must be Electricity or Gas; source value kept")
        elif mapped != v["Utility_Type"]:
            row.note(f"Utility_Type '{v['Utility_Type']}' mapped to {mapped}")
            v["Utility_Type"] = mapped
    if v["Utility_Supplier_Landlord"]:
        mapped = map_supplier_landlord(v["Utility_Supplier_Landlord"])
        if mapped is None:
            row.issue(INVALID_MAPPING, "Utility_Supplier_Landlord", v["Utility_Supplier_Landlord"],
                      "Expected 'Utility Supplier' or 'Landlord / Service Charge'; source value kept")
        elif mapped != v["Utility_Supplier_Landlord"]:
            v["Utility_Supplier_Landlord"] = mapped
    if v["Country"] and norm_header(v["Country"]) in _UK_COUNTRIES:
        row.note(f"Country '{v['Country']}' is in the UK: left blank")
        v["Country"] = ""
    if v["Post_Code"]:
        v["Post_Code"] = v["Post_Code"].upper()
    if uncertain:
        row.issue(INVALID_CATEGORY, "Category", "Portfolio",
                  "Sheet headers only partly match the Portfolio template; assigned to Portfolio as best effort")
    return row


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", name).strip().lower()


def _suppliers(members: list[PortfolioRow]) -> list[str]:
    names: dict[str, str] = {}
    for r in members:
        for name in (r.values.get("Supplier_name", ""), r.other_supplier):
            if name and _key(name) not in names:
                names[_key(name)] = name
    return list(names.values())


@dataclass
class _Period:
    name: str
    base: PortfolioRow | None = None
    others: list[PortfolioRow] = field(default_factory=list)
    starts: list[tuple[str, str]] = field(default_factory=list)  # (date, where it came from)
    ends: list[tuple[str, str]] = field(default_factory=list)
    first_seen: int = 0


def _resolve_transition(members: list[PortfolioRow]) -> list[PortfolioRow]:
    """One row per supplier of one MPAN, with the contract dates put on the right supplier."""
    names = _suppliers(members)
    periods = {_key(n): _Period(n, first_seen=i) for i, n in enumerate(names)}
    unplaced: list[tuple[str, str, str]] = []  # (kind 'start'/'end', date, where)

    for r in members:  # first the rows that name the supplier as the current one
        current = _key(r.values.get("Supplier_name", ""))
        if current:
            p = periods[current]
            if p.base is None:
                p.base = r
            else:
                p.others.append(r)
    for r in members:
        current = _key(r.values.get("Supplier_name", ""))
        where = r.source_rows[0]
        if current:
            p = periods[current]
            if r.values.get(START):
                p.starts.append((r.values[START], f"current supplier dates on {where}"))
            if r.values.get(END):
                p.ends.append((r.values[END], f"current supplier dates on {where}"))
        else:
            for kind in ("start", "end"):
                val = r.values.get(START if kind == "start" else END)
                if val:
                    unplaced.append((kind, val, where))
        # 'Other Supplier' columns: dates of a supplier other than this row's current one.
        if r.other_supplier or r.other_start or r.other_end:
            target = _key(r.other_supplier) if r.other_supplier else None
            if target is None:
                candidates = [k for k in periods if k != current]
                target = candidates[0] if len(candidates) == 1 else None
            if target is None:
                unplaced.extend([("start", r.other_start, where)] * bool(r.other_start)
                                + [("end", r.other_end, where)] * bool(r.other_end))
            else:
                p = periods[target]
                if p.base is None:
                    p.base = r  # supplier named only in the Other Supplier columns: its row is built from r
                if r.other_start:
                    p.starts.append((r.other_start, f"other supplier dates on {where}"))
                if r.other_end:
                    p.ends.append((r.other_end, f"other supplier dates on {where}"))

    rows: list[PortfolioRow] = []
    for p in periods.values():
        base = p.base or members[0]
        merged = _merge([base, *p.others], "MPAN_MPRN_or_Reference|Supplier_name", skip=(START, END)) \
            if p.others else _copy(base)
        merged.values["Supplier_name"] = p.name
        merged.values[START] = merged.values[END] = ""
        if base.values.get("Supplier_name") and _key(base.values["Supplier_name"]) != _key(p.name):
            merged.note(f"Row for {p.name} built from {base.source_rows[0]} (named there as the other supplier)")
        for attr, items in ((START, p.starts), (END, p.ends)):
            dates = list(dict.fromkeys(d for d, _ in items if _is_iso(d)))
            if len(dates) > 1:
                merged.issue(CONFLICTING_CONTRACT_DATES, attr, " / ".join(dates),
                             f"{p.name} has more than one {attr} in the source; earliest kept")
                dates.sort()
            if dates:
                merged.values[attr] = dates[0]
                if any("other supplier dates" in src for d, src in items if d == dates[0]):
                    merged.note(f"{attr} taken from the Other Supplier columns")
        rows.append(merged)

    rows.sort(key=functools.cmp_to_key(_chronological))
    if all(not (r.values[START] or r.values[END]) for r in rows):
        for r in rows:
            r.note("Supplier order taken from the source row order (no contract dates)")

    # Dates of the Other Supplier columns that could not be tied to a supplier fill open boundaries.
    for kind, date, where in unplaced:
        for a, b in zip(rows, rows[1:]):
            if kind == "end" and not a.values[END]:
                a.values[END] = date
                a.note(f"{END} placed from unnamed supplier dates on {where}")
                break
            if kind == "start" and not b.values[START]:
                b.values[START] = date
                b.note(f"{START} placed from unnamed supplier dates on {where}")
                break

    # Consecutive contracts: the next starts the day after the previous ends.
    for a, b in zip(rows, rows[1:]):
        a_end, b_start = a.values[END], b.values[START]
        if _is_iso(a_end) and not b_start:
            b.values[START] = _shift(a_end, 1)
            b.note(f"{START} set to the day after {a.values['Supplier_name']}'s contract ends")
        elif _is_iso(b_start) and not a_end:
            a.values[END] = _shift(b_start, -1)
            a.note(f"{END} set to the day before {b.values['Supplier_name']}'s contract starts")
        elif _is_iso(a_end) and _is_iso(b_start) and b_start <= a_end:
            msg = (f"{a.values['Supplier_name']} ends {a_end} but {b.values['Supplier_name']} starts {b_start} "
                   f"(contracts overlap)")
            a.issue(CONFLICTING_CONTRACT_DATES, END, a_end, msg)
            b.issue(CONFLICTING_CONTRACT_DATES, START, b_start, msg)
    for r in rows:
        s, e = r.values[START], r.values[END]
        if _is_iso(s) and _is_iso(e) and s > e:
            r.issue(CONFLICTING_CONTRACT_DATES, f"{START}|{END}", f"{s} / {e}",
                    f"Contract of {r.values['Supplier_name']} starts after it ends")
        r.note(f"Supplier transition on {r.values.get('MPAN_MPRN_or_Reference') or 'this supply'}: "
               f"{len(rows)} supplier period(s)")
    for n, r in enumerate(rows):
        r.order = min(m.order for m in members) + n / 1000  # keep the group together, in time order
        r.open_ends = (n == 0, n == len(rows) - 1)
    return rows


def _chronological(x: PortfolioRow, y: PortfolioRow) -> int:
    """Order two supplier periods of one MPAN from the dates they have (supplier-switch semantics)."""
    xs, xe, ys, ye = (r.values.get(k, "") for r in (x, y) for k in (START, END))
    xs, xe, ys, ye = (d if _is_iso(d) else "" for d in (xs, xe, ys, ye))
    if xs and ys and xs != ys:
        return -1 if xs < ys else 1
    if xe and ye and xe != ye:
        return -1 if xe < ye else 1
    if xe and ys and not (xs and ye):  # one contract ends, the other starts: the ending one came first
        return -1
    if xs and ye and not (xe and ys):  # mirror of the rule above (an overlap is flagged afterwards)
        return 1
    return -1 if x.order < y.order else (1 if x.order > y.order else 0)


def _copy(r: PortfolioRow) -> PortfolioRow:
    return PortfolioRow(values=dict(r.values), source_rows=list(r.source_rows), issues=list(r.issues),
                        notes=list(r.notes), other_supplier=r.other_supplier, other_start=r.other_start,
                        other_end=r.other_end, order=r.order, open_ends=r.open_ends)


def _merge(members: list[PortfolioRow], key_label: str, skip: tuple[str, ...] = ()) -> PortfolioRow:
    """Merge records of one key: one value per field, every differing value kept and flagged."""
    out = _copy(members[0])
    out.source_rows = [w for m in members for w in m.source_rows]
    out.order = min(m.order for m in members)
    for m in members[1:]:
        for i in m.issues:
            out.issue(i.code, i.field, i.value, i.message)
        for n in m.notes:
            out.note(n)
    for name in DATA_FIELDS:
        if name in skip:
            continue
        values = [m.values.get(name, "") for m in members]
        seen: dict[str, str] = {}  # case-insensitive, first spelling kept
        for v in values:
            if v and _key(v) not in seen:
                seen[_key(v)] = v
        distinct = list(seen.values())
        if not distinct:
            out.values[name] = ""
        elif len(distinct) == 1:
            out.values[name] = distinct[0]
        elif name in DATE_FIELDS:
            distinct.sort(key=lambda d: not _is_iso(d))  # a readable date is kept before an unreadable one
            out.values[name] = distinct[0]
            code = CONFLICTING_CONTRACT_DATES if name in (START, END) else DUPLICATE_RECORD
            out.issue(code, name, " / ".join(distinct),
                      f"Merged records disagree on {name}; first value kept, all values listed here")
        else:
            out.values[name] = " / ".join(distinct)
            out.issue(DUPLICATE_RECORD, name, " / ".join(distinct),
                      f"Merged records disagree on {name}; all values kept in the field")
    out.issue(DUPLICATE_RECORD, key_label, ", ".join(out.source_rows),
              f"{len(members)} source records with the same {key_label.replace('|', ' and ')} merged into one row")
    return out


def _finish(r: PortfolioRow) -> None:
    v = r.values
    start_open, end_open = r.open_ends

    # Utility type from the reference when it is missing: 13-digit MPAN core / top line = electricity.
    ref = v.get("MPAN_MPRN_or_Reference", "")
    if not v.get("Utility_Type"):
        if v.get("MPAN_Top_Line") or (ref.isdigit() and len(ref) in (13, 21)):
            v["Utility_Type"] = ELECTRICITY
            r.note("Utility_Type inferred as Electricity from the MPAN")
        elif ref.isdigit() and 6 <= len(ref) <= 10:
            v["Utility_Type"] = GAS
            r.note("Utility_Type inferred as Gas from the MPRN length")

    # MPAN top line: 8 digits (leading zeros lost in Excel), taken from a full 21-digit MPAN when missing.
    top = v.get("MPAN_Top_Line", "")
    if top.isdigit() and len(top) < 8:
        v["MPAN_Top_Line"] = top.zfill(8)
        r.note("MPAN_Top_Line padded to 8 digits")
    if not top and ref.isdigit() and len(ref) == 21:
        v["MPAN_Top_Line"] = ref[:8]
        r.note("MPAN_Top_Line taken from the first 8 digits of the full MPAN")
    if v.get("MPAN_Top_Line") and v.get("Utility_Type") == GAS:
        r.issue(INVALID_MAPPING, "MPAN_Top_Line", v["MPAN_Top_Line"], "MPAN top line given for a gas supply")

    # Building type: allowed value from the source, else from the site name / address.
    source_bt = v.get("Building_Type", "")
    mapped, exact = map_building_type(source_bt)
    if mapped:
        if not exact:
            r.note(f"Building_Type '{source_bt}' mapped to {mapped}")
        v["Building_Type"] = mapped
    elif source_bt:
        r.issue(INVALID_MAPPING, "Building_Type", source_bt,
                "Building_Type is not one of the allowed values; source value kept")
    else:
        inferred = building_type_from_text(v.get("Site_Name", "")) or building_type_from_text(
            " ".join(v.get(k, "") for k in ("Street_Address_Line_1", "Street_Address_Line_2")))
        if inferred:
            v["Building_Type"] = inferred
            r.note(f"Building_Type inferred as {inferred} from the site name / address")

    for name in REQUIRED:
        if v.get(name):
            continue
        if name == START and start_open:
            r.note("Supplier_Contract_Start_Date blank: open-ended start of the first supplier period")
            continue
        if name == END and end_open:
            r.note("Supplier_Contract_End_Date blank: open-ended or unknown contract end")
            continue
        r.issue(INCOMPLETE_DATA, name, "", f"Required field {name} is missing")
