"""
GHG Conversion Factors 2025 - Cleaning Pipeline
================================================
Reproduces all transformation steps from the raw UK Government GHG flat-format
file to the cleaned version (ghg-conversion-factors-2025-flat-format_clean.xlsx).

Inputs
------
  1. ghg-conversion-factors-2025-flat-format__1_.xlsx  - raw DESNZ flat file
  2. Fuel_Properties_Normalized.xlsx                   - Gross CV lookup for
                                                         bioenergy/biomass fuels
                                                         without a kWh row

Output
------
  ghg-conversion-factors-2025-flat-format_clean_output.xlsx

Steps performed (in order)
---------------------------
  1. Load raw data (header on row 6)
  2. Add 'Error Types'
  3. Add 'Manual kWh Conversion Factor 2025'
  4. Add 'Basic Logic - kWh Conversion Factor'
  5. Build internal fuel-type kgCO2e/kWh lookup
  6. Add 'kgCO2e/kWh Factor per Fuel Type'
  7. Add 'Convert Vehicle Unit to kWh'
  8. Add 'Applied kWh Conversion Factor 2025'
  9. Add 'Status'
 10. Write output workbook
"""

import json
from collections import Counter
from pathlib import Path
from typing import Optional

import numpy as np
import openpyxl
import pandas as pd

from header_detection_algorithms import HeaderDetectionAlgorithms
from lookup_ref_config import KWH_PER_GJ
from ghg_logging import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
# FACTOR_YEAR, SHEET_NAME, and GHG_CF_COL are runtime values derived from
# dArgs inside main_pipeline and passed explicitly to each sub-function.
# EXPECTED_COLS is built dynamically from ghg_cf_col for the same reason.

ALLOWED_GHG_UNITS  = {"kg CO2e", "kWh (Net CV)", "kWh (net)"}
NCV_GHG_UNITS      = {"kWh (Net CV)", "kWh (net)"}
EV_ELECTRICITY_LEVEL1 = "UK electricity for EVs"
VEHICLE_LEVEL1     = {"Passenger vehicles", "Delivery vehicles", EV_ELECTRICITY_LEVEL1}
VEHICLE_UOMS       = {"km", "miles", "tonne.km"}
NO_FACTOR_UOMS     = {"GJ"}
LEAVE_BLANK_UOMS   = {"km", "miles", "tonne.km"}

EXPLICIT_NO_FACTOR_FUELS = {
    "processed fuel oils - residual oil",
    "processed fuel oils - distillate oil",
    "refinery miscellaneous",
    "marine gas oil",
    "marine fuel oil",
}

COLUMN_TEXT_TO_FUEL_L3 = {
    "Diesel":        "diesel (average biofuel blend)",
    "Petrol":        "petrol (average biofuel blend)",
    "CNG":           "cng",
    "LPG":           "lpg",
    "0% Laden":      "diesel (average biofuel blend)",
    "50% Laden":     "diesel (average biofuel blend)",
    "100% Laden":    "diesel (average biofuel blend)",
    "Average laden": "diesel (average biofuel blend)",
}

FUEL_PROPS_MAP = {
    "butane":                                          "butane",
    "cng":                                             "cng",
    "lng":                                             "lng",
    "lpg":                                             "lpg",
    "natural gas":                                     "natural gas",
    "natural gas (100% mineral blend)":                "natural gas (100% mineral blend)",
    "other petroleum gas":                             "other petroleum gas",
    "propane":                                         "propane",
    "aviation spirit":                                 "aviation spirit",
    "aviation turbine fuel":                           "aviation turbine fuel",
    "burning oil":                                     "burning oil",
    "diesel (average biofuel blend)":                  "diesel (average biofuel blend)",
    "diesel (100% mineral diesel)":                    "diesel (100% mineral diesel)",
    "fuel oil":                                        "fuel oil",
    "gas oil":                                         "gas oil",
    "lubricants":                                      "lubricants",
    "naphtha":                                         "naphtha",
    "petrol (average biofuel blend)":                  "petrol (average biofuel blend)",
    "petrol (100% mineral petrol)":                    "petrol (100% mineral petrol)",
    "waste oils":                                      "waste oils",
    "coal (industrial)":                               "coal (industrial)",
    "coal (electricity generation)":                   "coal (electricity generation)",
    "coal (domestic)":                                 "coal (domestic)",
    "coking coal":                                     "coking coal",
    "petroleum coke":                                  "petroleum coke",
    "coal (electricity generation - home produced coal only)":
                                                       "coal (electricity generation - home produced coal only)",
    "bioethanol":                                      "bioethanol",
    "biodiesel me":                                    "biodiesel (me)",
    "biodiesel me (from used cooking oil)":            "biodiesel (me)",
    "biodiesel me (from tallow)":                      "biodiesel (me)",
    "biodiesel hvo":                                   "biodiesel (btl or hvo)",
    "biomethane (compressed)":                         None,
    "biomethane (liquified)":                          "biomethane",
    "biopropane":                                      None,
    "development diesel":                              None,
    "development petrol":                              None,
    "off road biodiesel":                              None,
    "methanol (bio)":                                  None,
    "avtur (renewable)":                               None,
    "wood logs":                                       "wood logs",
    "wood chips":                                      "wood chips",
    "wood pellets":                                    "wood pellets",
    "grass/straw":                                     "grasses/straw",
    "biogas":                                          "biogas",
    "landfill gas":                                    "landfill gas",
}

_DIRECT_FUEL_ENTRIES = {
    "Diesel":                    ("Diesel (average biofuel blend)", 0.24411),
    "Petrol":                    ("Petrol (average biofuel blend)", 0.21956),
    "CNG":                       ("CNG",                            0.18296),
    "LPG":                       ("LPG",                            0.2145),
    "0% Laden":                  ("Diesel (average biofuel blend)", 0.24411),
    "50% Laden":                 ("Diesel (average biofuel blend)", 0.24411),
    "100% Laden":                ("Diesel (average biofuel blend)", 0.24411),
    "Average laden":             ("Diesel (average biofuel blend)", 0.24411),
}

_PETROL_SHARE = 0.8713
_DIESEL_SHARE = 0.1281
_PHEV_PETROL_SHARE = 0.8713
_PHEV_DIESEL_SHARE = 0.1281


# ===========================================================================
# Sub-functions
# ===========================================================================

def detect_header_row(raw_file: str, sheet_name: str, max_rows: int = 20) -> int:
    """Detect the consensus header row using all available algorithms."""
    wb = openpyxl.load_workbook(raw_file, data_only=True)
    ws = wb[sheet_name]
    detector = HeaderDetectionAlgorithms(ws, max_rows_to_check=max_rows)
    results = detector.run_all_algorithms()
    consensus_row = Counter(
        [row for row, score in results.values() if row is not None]
    ).most_common(1)[0][0]
    wb.close()
    return consensus_row


def load_raw_data(raw_file: str, sheet_name: str, consensus_row: int, ghg_cf_col: str) -> pd.DataFrame:
    """Load and filter the raw GHG flat-format Excel file."""
    expected_cols = [
        "ID", "Scope", "Level 1", "Level 2", "Level 3", "Level 4",
        "Column Text", "UOM", "GHG/Unit", ghg_cf_col,
    ]
    raw = pd.read_excel(
        raw_file,
        sheet_name=sheet_name,
        header=consensus_row - 1,
        dtype=str,
    )
    raw = raw[expected_cols].copy()
    raw[ghg_cf_col] = pd.to_numeric(raw[ghg_cf_col], errors="coerce")
    raw["Column Text"] = canonical_case(raw["Column Text"], "Column Text")

    _raw_units = raw["GHG/Unit"].dropna().unique().tolist()
    logger.debug("Unique GHG/Unit values in raw file (%d): %s", len(_raw_units), _raw_units)

    raw = raw[raw["GHG/Unit"].str.strip().isin(ALLOWED_GHG_UNITS)].reset_index(drop=True)
    logger.info("Rows after GHG/Unit filter: %d", len(raw))
    logger.debug("GHG/Unit counts:\n%s", raw["GHG/Unit"].str.strip().value_counts().to_string())
    return raw


def canonical_case(values: pd.Series, column: str) -> pd.Series:
    """
    Give values that differ only in letter case one spelling, the most common.
    DESNZ writes "Average Laden" on the HGV kWh (Net CV) rows but "Average laden"
    on the kg CO2e rows; the lookups match exactly, so without this the HGV
    average-laden NCV rows found no km / Gross CV reference.
    """
    stripped = values.str.strip()
    present = stripped.dropna()
    spelling = present.groupby(present.str.lower()).agg(lambda s: s.value_counts().index[0])
    canon = stripped.str.lower().map(spelling).where(stripped.notna(), stripped)
    for old, new in sorted(set(zip(stripped[canon != stripped].dropna(), canon[canon != stripped].dropna()))):
        logger.info("%s: '%s' spelt as '%s' (%d rows)", column, old, new, int((stripped == old).sum()))
    return canon


def build_km_co2e_ref(raw: pd.DataFrame, ghg_cf_col: str) -> dict:
    """Build kgCO2e/km reference keyed by (Level2, Level3, ColumnText, UOM)."""
    return (
        raw[
            (raw["GHG/Unit"].str.strip() == "kg CO2e")
            & (raw["UOM"].str.strip().isin({"km", "miles", "tonne.km"}))
        ]
        .copy()
        .assign(
            _k=lambda r: list(zip(
                r["Level 2"].fillna("").str.strip(),
                r["Level 3"].fillna("").str.strip(),
                r["Column Text"].fillna("").str.strip(),
                r["UOM"].fillna("").str.strip(),
            ))
        )
        .groupby("_k")[ghg_cf_col]
        .first()
        .to_dict()
    )


def build_gcv_fuel_ref(raw_file: str, sheet_name: str, consensus_row: int, ghg_cf_col: str) -> tuple[dict, float]:
    """
    Build kgCO2e/kWh (Gross CV) fuel lookup from the Fuels section.
    Also returns the UK electricity BEV factor.
    Returns (gcv_fuel_ref, bev_gcv_ef).
    """
    expected_cols = [
        "ID", "Scope", "Level 1", "Level 2", "Level 3", "Level 4",
        "Column Text", "UOM", "GHG/Unit", ghg_cf_col,
    ]
    raw_full = pd.read_excel(
        raw_file, sheet_name=sheet_name, header=consensus_row - 1, dtype=str
    )[expected_cols].copy()
    raw_full[ghg_cf_col] = pd.to_numeric(raw_full[ghg_cf_col], errors="coerce")

    gcv_fuel_ref = (
        raw_full[
            (raw_full["Level 1"].str.strip() == "Fuels")
            & (raw_full["UOM"].str.strip() == "kWh (Gross CV)")
            & (raw_full["GHG/Unit"].str.strip() == "kg CO2e")
        ]
        .assign(_k=lambda r: r["Level 3"].str.strip().str.lower())
        .groupby("_k")[ghg_cf_col]
        .first()
        .to_dict()
    )

    _elec_kwh = raw_full[
        (raw_full["Level 1"].str.strip() == "UK electricity")
        & (raw_full["Level 3"].str.strip() == "Electricity: UK")
        & (raw_full["UOM"].str.strip() == "kWh")
        & (raw_full["GHG/Unit"].str.strip() == "kg CO2e")
    ][ghg_cf_col]
    # No default: the grid factor changes every year, so an old value would give wrong kWh
    if _elec_kwh.dropna().empty:
        raise ValueError("No 'UK electricity' / 'Electricity: UK' kWh factor (kg CO2e) in the flat file")
    bev_gcv_ef = float(_elec_kwh.dropna().iloc[0])

    return gcv_fuel_ref, bev_gcv_ef


def build_gcv_ev_ref(gcv_fuel_ref: dict, bev_gcv_ef: float) -> dict:
    """Build kgCO2e/kWh factors for BEV and PHEV."""
    petrol_gcv = gcv_fuel_ref.get("petrol (average biofuel blend)", 0.21956)
    diesel_gcv = gcv_fuel_ref.get("diesel (average biofuel blend)", 0.24411)
    phev_gcv_ef = _PHEV_PETROL_SHARE * petrol_gcv + _PHEV_DIESEL_SHARE * diesel_gcv
    return {
        "Battery Electric Vehicle":        bev_gcv_ef,
        "Plug-in Hybrid Electric Vehicle": phev_gcv_ef,
    }


def synthesise_ncv_rows(
    df: pd.DataFrame,
    km_co2e_ref: dict,
    gcv_fuel_ref: dict,
    gcv_ev_ref: dict,
    ghg_cf_col: str,
) -> pd.DataFrame:
    """
    For each kWh (Net CV) / kWh (net) source row add:
      Row A – matching km kgCO2e row (if not already present)
      Row B – matching kWh (Gross CV) kgCO2e row
    """
    _existing_keys = set(
        zip(
            df["Level 1"].fillna("").str.strip(),
            df["Level 2"].fillna("").str.strip(),
            df["Level 3"].fillna("").str.strip(),
            df["Column Text"].fillna("").str.strip(),
            df["UOM"].fillna("").str.strip(),
            df["GHG/Unit"].fillna("").str.strip(),
        )
    )

    ncv_sources = df[df["GHG/Unit"].str.strip().isin(NCV_GHG_UNITS)]
    stats = {"km_added": 0, "km_skipped": 0, "gcv_added": 0, "no_ref": 0}
    synthetic_rows = []

    for _, src in ncv_sources.iterrows():
        l1  = str(src["Level 1"]).strip()   if pd.notna(src["Level 1"])    else ""
        l2  = str(src["Level 2"]).strip()   if pd.notna(src["Level 2"])    else ""
        l3  = str(src["Level 3"]).strip()   if pd.notna(src["Level 3"])    else ""
        ct  = str(src["Column Text"]).strip() if pd.notna(src["Column Text"]) else ""
        uom = str(src["UOM"]).strip()       if pd.notna(src["UOM"])        else ""

        km_factor  = km_co2e_ref.get((l2, l3, ct, uom))
        fuel_l3    = COLUMN_TEXT_TO_FUEL_L3.get(ct)
        gcv_factor = gcv_fuel_ref.get(fuel_l3) if fuel_l3 else None
        if gcv_factor is None:
            gcv_factor = gcv_ev_ref.get(ct)

        if km_factor is None and gcv_factor is None:
            logger.warning("No reference for (%s | %s | %s | %s), skipped", l2, l3, ct, uom)
            stats["no_ref"] += 1
            continue

        src_dict = src.to_dict()

        km_key = (l1, l2, l3, ct, uom, "kg CO2e")
        row_a = dict(src_dict)
        if (km_key not in _existing_keys
                and km_factor is not None
                and pd.notna(row_a[ghg_cf_col])):
            row_a["GHG/Unit"] = "kg CO2e"
            row_a[ghg_cf_col] = float(km_factor)
            synthetic_rows.append(row_a)
            _existing_keys.add(km_key)
            stats["km_added"] += 1
        else:
            stats["km_skipped"] += 1

        gcv_key = (l1, l2, l3, ct, "kWh (Gross CV)", "kg CO2e")
        row_b = dict(src_dict)
        if (gcv_key not in _existing_keys
                and gcv_factor is not None
                and pd.notna(row_b[ghg_cf_col])):
            row_b["UOM"]      = "kWh (Gross CV)"
            row_b["GHG/Unit"] = "kg CO2e"
            row_b[ghg_cf_col] = float(gcv_factor)
            synthetic_rows.append(row_b)
            _existing_keys.add(gcv_key)
            stats["gcv_added"] += 1

    if synthetic_rows:
        df = pd.concat([df, pd.DataFrame(synthetic_rows)], ignore_index=True)

    logger.info("NCV synthesis: km rows added=%d skipped(existing)=%d, GrossCV rows added=%d, "
                "no reference=%d, total rows=%d",
                stats['km_added'], stats['km_skipped'], stats['gcv_added'], stats['no_ref'], len(df))
    return df


def add_error_types(df: pd.DataFrame, ghg_cf_col: str) -> pd.DataFrame:
    """Step 2: Flag zero-value GHG conversion factors."""
    df["Error Types"] = df[ghg_cf_col].apply(
        lambda v: "Alert - Zero Value" if (pd.notna(v) and v == 0.0) else None
    )
    return df


def build_kwh_ef_lookups(df: pd.DataFrame, ghg_cf_col: str) -> tuple[dict, dict]:
    """Build Gross CV and Net CV kWh EF lookups keyed by (Level3_norm, GHG/Unit_norm, Level1_norm)."""
    kwh_ef_lookup_gross = (
        df[
            (df["UOM"] == "kWh (Gross CV)")
            & df["GHG/Unit_norm"].notna()
        ]
        .groupby(["Level 3_norm", "GHG/Unit_norm", "Level 1_norm"])[ghg_cf_col]
        .first()
        .dropna()
        .to_dict()
    )
    kwh_ef_lookup_net = (
        df[
            (df["UOM"] == "kWh")
            & df["GHG/Unit_norm"].notna()
        ]
        .groupby(["Level 3_norm", "GHG/Unit_norm", "Level 1_norm"])[ghg_cf_col]
        .first()
        .dropna()
        .to_dict()
    )
    return kwh_ef_lookup_gross, kwh_ef_lookup_net


def load_fuel_properties(fuel_props_file: str) -> tuple[dict, dict]:
    """Load Fuel Properties Normalized file. Returns (fp_gross_kg, fp_gross_litre)."""
    fp = pd.read_excel(fuel_props_file, sheet_name="All Fuel Properties")
    fp["_key"] = fp["Fuel Name"].str.strip().str.lower()
    fp_gross_kg    = dict(zip(fp["_key"], fp["Gross CV (kWh/kg)"]))
    fp_gross_litre = dict(zip(fp["_key"], fp["Gross CV (kWh/litre)"]))
    return fp_gross_kg, fp_gross_litre


def get_manual_kwh(
    row,
    kwh_ef_lookup_gross: dict,
    kwh_ef_lookup_net: dict,
    fp_gross_kg: dict,
    fp_gross_litre: dict,
    ghg_cf_col: str,
) -> object:
    """Step 3: Return a numeric value or null for Manual kWh CF."""
    uom          = str(row["UOM"]).strip()
    fuel_raw     = str(row["Level 3"]).strip()
    ghg_ef       = row[ghg_cf_col]
    ghg_unit_key = row["GHG/Unit_norm"]
    level1_norm  = row["Level 1_norm"]

    if uom in ("kWh (Gross CV)", "kWh"):
        return None
    if pd.isna(ghg_ef):
        return np.nan
    if uom in LEAVE_BLANK_UOMS:
        return None
    if uom in NO_FACTOR_UOMS:
        # GJ is an energy unit: a fixed conversion, no fuel properties needed
        return KWH_PER_GJ
    if str(row["Level 1"]).strip() == "Refrigerant & other":
        return None
    if fuel_raw.lower() in EXPLICIT_NO_FACTOR_FUELS:
        return np.nan

    fp_key = FUEL_PROPS_MAP.get(fuel_raw.lower(), fuel_raw.lower())
    if fp_key is not None:
        if uom == "tonnes":
            val = fp_gross_kg.get(fp_key)
            if val is not None and not (isinstance(val, float) and np.isnan(val)):
                return round(val * 1000)
        elif uom == "litres":
            val = fp_gross_litre.get(fp_key)
            if val is not None and not (isinstance(val, float) and np.isnan(val)):
                return round(val, 3)
        elif uom == "kg":
            val = fp_gross_kg.get(fp_key)
            if val is not None and not (isinstance(val, float) and np.isnan(val)):
                return round(val, 3)

    key    = (fuel_raw, ghg_unit_key, level1_norm)
    kwh_ef = kwh_ef_lookup_gross.get(key) or kwh_ef_lookup_net.get(key)
    if kwh_ef and pd.notna(ghg_ef) and kwh_ef != 0:
        derived = ghg_ef / kwh_ef
        return round(derived) if uom == "tonnes" else round(derived, 3)

    return np.nan


def basic_logic_kwh(row) -> object:
    """Step 4: Return 1, 0, or NaN based on UOM and Level 1."""
    uom    = str(row["UOM"]).strip()
    level1 = str(row["Level 1"]).strip()
    if uom in ("kWh (Gross CV)", "kWh"):
        return 1
    if uom == "kg" and level1 == "Refrigerant & other":
        return 0
    return np.nan


def build_column_text_to_kwh_ef(df: pd.DataFrame, ghg_cf_col: str, elec_ef: float) -> dict:
    """
    Step 5: Build Column Text → kgCO2e/kWh factor lookup for vehicle rows.
    elec_ef is the year's UK grid factor from build_gcv_fuel_ref.
    """
    _gross_by_l3 = (
        df[(df["UOM"] == "kWh (Gross CV)") & df["GHG/Unit_norm"].notna()]
        .groupby("Level 3_norm")[ghg_cf_col]
        .first()
        .dropna()
        .to_dict()
    )
    _net_by_l3 = (
        df[(df["UOM"] == "kWh") & df["GHG/Unit_norm"].notna()]
        .groupby("Level 3_norm")[ghg_cf_col]
        .first()
        .dropna()
        .to_dict()
    )

    def _resolve(level3_name, default):
        val = _gross_by_l3.get(level3_name) or _net_by_l3.get(level3_name)
        return val if (val is not None and pd.notna(val)) else default

    petrol_ef = _resolve("Petrol (average biofuel blend)", 0.21956)
    diesel_ef = _resolve("Diesel (average biofuel blend)", 0.24411)
    blend_ef  = round(_PETROL_SHARE * petrol_ef + _DIESEL_SHARE * diesel_ef, 5)

    ct_to_kwh_ef = {
        col: _resolve(l3, default)
        for col, (l3, default) in _DIRECT_FUEL_ENTRIES.items()
    }
    ct_to_kwh_ef.update({
        "Battery Electric Vehicle":        elec_ef,
        "Unknown":                         blend_ef,
        "Hybrid":                          blend_ef,
        "Plug-in Hybrid Electric Vehicle": blend_ef,
    })

    logger.info("kgCO2e/kWh factors resolved (Petrol=%s, Diesel=%s, Blend=%s, Electricity=%s)",
                petrol_ef, diesel_ef, blend_ef, elec_ef)
    for k, v in ct_to_kwh_ef.items():
        logger.debug("  %s: %s", k, v)

    return ct_to_kwh_ef


def get_kwh_ef_per_fuel(row, ct_to_kwh_ef: dict, ghg_cf_col: str) -> object:
    """Step 6: kgCO2e/kWh factor per fuel type for vehicle rows."""
    if str(row["Level 1"]).strip() not in VEHICLE_LEVEL1:
        return np.nan
    if str(row["UOM"]).strip() not in VEHICLE_UOMS:
        return np.nan
    if pd.isna(row[ghg_cf_col]):
        return np.nan
    # These rows hold only the grid electricity used, for PHEVs as well as BEVs. The
    # petrol/diesel blend is for the fuel part of a PHEV (Passenger / Delivery vehicles).
    if str(row["Level 1"]).strip() == EV_ELECTRICITY_LEVEL1:
        return ct_to_kwh_ef["Battery Electric Vehicle"]
    col_text = str(row["Column Text"]).strip() if pd.notna(row["Column Text"]) else None
    if col_text is None or col_text == "nan":
        return ct_to_kwh_ef.get("Petrol")
    return ct_to_kwh_ef.get(col_text)


def convert_vehicle_unit(
    row,
    km_co2e_ref: dict,
    gcv_fuel_ref: dict,
    gcv_ev_ref: dict,
    ghg_cf_col: str,
) -> object:
    """Step 7: Convert vehicle unit to kWh."""
    ef       = row[ghg_cf_col]
    kef      = row["kgCO2e/kWh Factor per Fuel Type"]
    ghg_unit = str(row.get("GHG/Unit", "")).strip()

    if pd.isna(ef):
        return np.nan

    if ghg_unit in NCV_GHG_UNITS:
        l2  = str(row.get("Level 2",    "")).strip()
        l3  = str(row.get("Level 3",    "")).strip()
        ct  = str(row.get("Column Text","")).strip()
        uom = str(row.get("UOM",        "")).strip()
        km_fac  = km_co2e_ref.get((l2, l3, ct, uom))
        fuel_l3 = COLUMN_TEXT_TO_FUEL_L3.get(ct)
        gcv_fac = gcv_fuel_ref.get(fuel_l3) if fuel_l3 else None
        if gcv_fac is None:
            gcv_fac = gcv_ev_ref.get(ct)
        if km_fac is not None and gcv_fac is not None and gcv_fac != 0:
            return round(km_fac / gcv_fac, 6)
        return np.nan

    if pd.isna(ef) or pd.isna(kef) or kef == 0:
        return np.nan
    return round(ef / kef, 6)


def applied_kwh(row, manual_kwh_col: str, ghg_cf_col: str) -> object:
    """Step 8: Priority cascade for Applied kWh Conversion Factor."""
    basic   = row["Basic Logic - kWh Conversion Factor"]
    manual  = row[manual_kwh_col]
    convert = row["Convert Vehicle Unit to kWh"]
    ghg_ef  = row[ghg_cf_col]

    if basic == 1:
        return 1
    if pd.notna(manual):
        return manual
    uom = str(row["UOM"]).strip()
    is_refrigerant = str(row["Level 1"]).strip() == "Refrigerant & other"
    if uom not in LEAVE_BLANK_UOMS and not (is_refrigerant and uom not in NO_FACTOR_UOMS):
        return np.nan
    if pd.notna(convert):
        return convert
    if basic == 0 and pd.notna(ghg_ef):
        return 0
    return np.nan


def assign_status(row, ghg_cf_col: str) -> str:
    """Step 9: Assign Include/Exclude status."""
    is_bev = str(row.get("Column Text", "")).strip() == "Battery Electric Vehicle"
    is_veh = str(row.get("Level 1", "")).strip() in ("Passenger vehicles", "Delivery vehicles")
    ghg_ef = row[ghg_cf_col]
    return "Exclude" if (is_bev and is_veh and pd.notna(ghg_ef) and int(ghg_ef) == 0) else "Include"


# ===========================================================================
# Main Pipeline
# ===========================================================================

def main_pipeline(dArgs: dict) -> str:
    """
    Run the full GHG cleaning pipeline.

    Expected keys in dArgs:
        raw_file        (str) : path to raw GHG flat-format Excel file
        fuel_props_file (str) : path to Fuel_Properties_Normalized.xlsx
        output_file     (str) : path for the cleaned output Excel file
        factor_year     (int) : emission factor year, e.g. 2025
        sheet_name      (str) : worksheet name in the raw file,
                                e.g. "Factors by Category"

    Returns JSON string with keys:
        status          (str) : "success" or "error"
        output_file     (str) : path written (on success)
        output_rows     (int) : number of rows written
        output_columns  (int) : number of columns written
        status_include  (int) : rows with Status == Include
        status_exclude  (int) : rows with Status == Exclude
        error           (str) : error message (on failure)
    """
    raw_file        = dArgs.get("raw_file")
    fuel_props_file = dArgs.get("fuel_props_file")
    output_file     = dArgs.get("output_file")
    factor_year     = dArgs.get("factor_year")
    sheet_name      = dArgs.get("sheet_name")

    missing = [k for k, v in {
        "raw_file": raw_file, "fuel_props_file": fuel_props_file,
        "output_file": output_file, "factor_year": factor_year,
        "sheet_name": sheet_name,
    }.items() if not v]
    if missing:
        logger.error("dArgs is missing required keys: %s", missing)
        return json.dumps({
            "status": "error",
            "error": f"dArgs is missing required keys: {missing}",
        })

    factor_year = int(factor_year)
    ghg_cf_col  = f"GHG Conversion Factor {factor_year}"
    manual_kwh_col  = f"Manual kWh Conversion Factor {factor_year}"
    applied_kwh_col = f"Applied kWh Conversion Factor {factor_year}"
    logger.info("Cleaning pipeline started: raw_file=%s, sheet=%s, factor_year=%s",
                raw_file, sheet_name, factor_year)

    # ------------------------------------------------------------------
    # Step 0: Detect header row
    # ------------------------------------------------------------------
    try:
        logger.info("Step 0: Detecting header row...")
        consensus_row = detect_header_row(raw_file, sheet_name)
        logger.info("Consensus header row: %s", consensus_row)
    except Exception as e:
        logger.exception("Step 0 (header detection) failed")
        return json.dumps({"status": "error", "error": f"Step 0 (header detection) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 1: Load raw data
    # ------------------------------------------------------------------
    try:
        logger.info("Step 1: Loading raw GHG flat-format file...")
        raw = load_raw_data(raw_file, sheet_name, consensus_row, ghg_cf_col)
        logger.info("Raw rows loaded: %d", len(raw))
    except Exception as e:
        logger.exception("Step 1 (load raw data) failed")
        return json.dumps({"status": "error", "error": f"Step 1 (load raw data) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 1.5: Build reference lookups for NCV row synthesis
    # ------------------------------------------------------------------
    try:
        logger.info("Step 1.5: Building reference lookups for NCV row synthesis...")
        km_co2e_ref              = build_km_co2e_ref(raw, ghg_cf_col)
        gcv_fuel_ref, bev_gcv_ef = build_gcv_fuel_ref(raw_file, sheet_name, consensus_row, ghg_cf_col)
        gcv_ev_ref               = build_gcv_ev_ref(gcv_fuel_ref, bev_gcv_ef)
        logger.info("km kgCO2e reference entries: %d", len(km_co2e_ref))
        logger.info("kWh (Gross CV) fuel entries: %d", len(gcv_fuel_ref))
        logger.info("kWh (Gross CV) EV factors: BEV=%s, PHEV=%s",
                    bev_gcv_ef, round(list(gcv_ev_ref.values())[1], 9))
    except Exception as e:
        logger.exception("Step 1.5 (reference lookups) failed")
        return json.dumps({"status": "error", "error": f"Step 1.5 (reference lookups) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 2: Synthesise NCV companion rows + add Error Types
    # ------------------------------------------------------------------
    try:
        logger.info("Step 2: Adding 'Error Types' and synthesising NCV companion rows...")
        df = raw.copy().reset_index(drop=True)
        df = synthesise_ncv_rows(df, km_co2e_ref, gcv_fuel_ref, gcv_ev_ref, ghg_cf_col)
        df = add_error_types(df, ghg_cf_col)
    except Exception as e:
        logger.exception("Step 2 (NCV synthesis / error types) failed")
        return json.dumps({"status": "error", "error": f"Step 2 (NCV synthesis / error types) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 3: Manual kWh Conversion Factor
    # ------------------------------------------------------------------
    try:
        logger.info("Step 3: Building Manual kWh Conversion Factor...")
        df["Level 3_norm"] = df["Level 3"].apply(
            lambda v: str(v).strip() if pd.notna(v) else None
        )
        df["Level 1_norm"] = df["Level 1"].apply(
            lambda v: str(v).strip() if pd.notna(v) else None
        )
        df["GHG/Unit_norm"] = df["GHG/Unit"].apply(
            lambda v: str(v).strip().lower()
            if pd.notna(v) and str(v).strip().lower() != "nan"
            else None
        )
        kwh_ef_lookup_gross, kwh_ef_lookup_net = build_kwh_ef_lookups(df, ghg_cf_col)
        fp_gross_kg, fp_gross_litre            = load_fuel_properties(fuel_props_file)

        df[manual_kwh_col] = df.apply(
            get_manual_kwh,
            axis=1,
            kwh_ef_lookup_gross=kwh_ef_lookup_gross,
            kwh_ef_lookup_net=kwh_ef_lookup_net,
            fp_gross_kg=fp_gross_kg,
            fp_gross_litre=fp_gross_litre,
            ghg_cf_col=ghg_cf_col,
        )
        numeric_cnt = df[manual_kwh_col].apply(
            lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
                      and not (isinstance(x, float) and np.isnan(x))
        ).sum()
        logger.info("Numeric Manual kWh factors: %d", numeric_cnt)
    except Exception as e:
        logger.exception("Step 3 (manual kWh CF) failed")
        return json.dumps({"status": "error", "error": f"Step 3 (manual kWh CF) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 4: Basic Logic - kWh Conversion Factor
    # ------------------------------------------------------------------
    try:
        logger.info("Step 4: Adding 'Basic Logic - kWh Conversion Factor'...")
        df["Basic Logic - kWh Conversion Factor"] = df.apply(basic_logic_kwh, axis=1)
    except Exception as e:
        logger.exception("Step 4 (basic logic kWh) failed")
        return json.dumps({"status": "error", "error": f"Step 4 (basic logic kWh) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 5: Build vehicle fuel-type kgCO2e/kWh lookup
    # ------------------------------------------------------------------
    try:
        logger.info("Step 5: Building vehicle fuel-type kgCO2e/kWh lookup...")
        ct_to_kwh_ef = build_column_text_to_kwh_ef(df, ghg_cf_col, bev_gcv_ef)
    except Exception as e:
        logger.exception("Step 5 (vehicle kWh lookup) failed")
        return json.dumps({"status": "error", "error": f"Step 5 (vehicle kWh lookup) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 6: kgCO2e/kWh Factor per Fuel Type
    # ------------------------------------------------------------------
    try:
        logger.info("Step 6: Adding 'kgCO2e/kWh Factor per Fuel Type'...")
        df["kgCO2e/kWh Factor per Fuel Type"] = df.apply(
            get_kwh_ef_per_fuel, axis=1, ct_to_kwh_ef=ct_to_kwh_ef, ghg_cf_col=ghg_cf_col
        )
    except Exception as e:
        logger.exception("Step 6 (kgCO2e/kWh per fuel) failed")
        return json.dumps({"status": "error", "error": f"Step 6 (kgCO2e/kWh per fuel) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 7: Convert Vehicle Unit to kWh
    # ------------------------------------------------------------------
    try:
        logger.info("Step 7: Adding 'Convert Vehicle Unit to kWh'...")
        df["Convert Vehicle Unit to kWh"] = df.apply(
            convert_vehicle_unit,
            axis=1,
            km_co2e_ref=km_co2e_ref,
            gcv_fuel_ref=gcv_fuel_ref,
            gcv_ev_ref=gcv_ev_ref,
            ghg_cf_col=ghg_cf_col,
        )
    except Exception as e:
        logger.exception("Step 7 (convert vehicle unit) failed")
        return json.dumps({"status": "error", "error": f"Step 7 (convert vehicle unit) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 8: Applied kWh Conversion Factor
    # ------------------------------------------------------------------
    try:
        logger.info("Step 8: Adding '%s'...", applied_kwh_col)
        df[applied_kwh_col] = df.apply(
            applied_kwh, axis=1, manual_kwh_col=manual_kwh_col, ghg_cf_col=ghg_cf_col
        )
    except Exception as e:
        logger.exception("Step 8 (applied kWh CF) failed")
        return json.dumps({"status": "error", "error": f"Step 8 (applied kWh CF) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 9: Status
    # ------------------------------------------------------------------
    try:
        logger.info("Step 9: Adding 'Status'...")
        df["Status"] = df.apply(assign_status, axis=1, ghg_cf_col=ghg_cf_col)
        excluded = int((df["Status"] == "Exclude").sum())
        logger.info("Excluded rows: %d", excluded)
    except Exception as e:
        logger.exception("Step 9 (status) failed")
        return json.dumps({"status": "error", "error": f"Step 9 (status) failed: {e}"})

    # ------------------------------------------------------------------
    # Step 10: Write output
    # ------------------------------------------------------------------
    try:
        logger.info("Step 10: Writing -> %s", output_file)
        with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name=sheet_name, index=False)
        logger.info("Cleaning pipeline complete: %d rows written", len(df))
    except Exception as e:
        logger.exception("Step 10 (write output) failed")
        return json.dumps({"status": "error", "error": f"Step 10 (write output) failed: {e}"})

    included = int((df["Status"] == "Include").sum())
    return json.dumps({
        "status":         "success",
        "output_file":    str(output_file),
        "output_rows":    len(df),
        "output_columns": len(df.columns),
        "status_include": included,
        "status_exclude": excluded,
    })


# ===========================================================================
# Entry point
# ===========================================================================

if __name__ == "__main__":
    args = {
        "raw_file":        r"D:\ESG Client Data Aquisition\Work\GHG Cleaning\ghg-conversion-factors-2025-flat-format.xlsx",
        "fuel_props_file": r"D:\ESG Client Data Aquisition\Work\GHG Cleaning\Fuel_Properties_Normalized.xlsx",
        "output_file":     r"D:\ESG Client Data Aquisition\Work\GHG Cleaning\ghg-conversion-factors-2025-flat-format_clean_output.xlsx",
        "factor_year":     2025,
        "sheet_name":      "Factors by Category",
    }
    result = main_pipeline(args)
    print(result)