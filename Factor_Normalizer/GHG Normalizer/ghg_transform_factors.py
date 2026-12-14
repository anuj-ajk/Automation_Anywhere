"""
transform_factors.py
=========================
Reproduces the '2025 Factors' data from 2025_Factors.xlsx as a CSV from the
source file ghg-conversion-factors-2025-flat-format_clean_output.xlsx.

Steps performed (in order):
  1.  Load source sheet "Factors by Category"
  2.  Filter: keep Status == "Include" only (drops Battery Electric Vehicle zero-value rows)
  3.  Unit conversion: GHG Conversion Factor 2025 (kgCO2e) → tCO2e  (÷ 1000)
  4.  kWh conversion factor: map "Applied kWh Convesion Factor 2025" directly
  5.  UOM normalisation: rename UOM labels to match target convention
  6.  Category mapping: derive Category Group, Category Name, Sub-Category
      from the source Level 1 / Level 2 / Level 3 / Column Text hierarchy
  7.  Scope 3 row generation: duplicate relevant Scope 1 vehicle rows as
      Scope 3 "Vehicles_Grey Fleet"
  8.  Scope 2 EV rows: bring in UK electricity-for-EVs rows (Level 1 =
      "UK electricity for EVs") as Scope 2 vehicle sub-categories
  9.  Scope 2 Distribution Vehicle EV rows
  10. Electricity & Heat rows from dedicated source Level 1 groups
  11. Refrigerant rows (Kyoto protocol, Montreal protocol, Blends subset)
  12. Cooling / Cold Water row
  13. Build Unique Reference codes using a deterministic naming convention
  14. Assemble final column order and output to CSV
"""

import pandas as pd
import numpy as np
import json
import os
from ghg_logging import get_logger
from lookup_ref_config import (
    UOM_MAP, SCOPE_PREFIX, GROUP_ABBREV, CATNAME_ABBREV, SUBCAT_ABBREV,
    UOM_ABBREV, REFRIGERANT_NAMES_ORDERED, GASEOUS_CATEGORY_GROUP, GASEOUS_SUBCAT_MAP,
    BIOMASS_SUBCAT, ELECTRICITY_LEVEL1, ELECTRICITY_CATNAME, LIQUID_FUEL_GROUP, LIQUID_SUBCAT_MAP,
    SOLID_FUEL_SUBCAT_MAP, HEAT_CATNAME, HEAT_STEAM_CAT,
    VEHICLE_FUEL_CATS, VEHICLE_FUEL_SUBCAT_MAP,HYBRID_VARIANTS, PHEV_VARIANTS,
    MOTORBIKE_LEVEL3_TO_CATNAME, MOTORBIKE_SUBCAT_VARIANTS,
    HGV_CATNAME_MAP, HGV_LADEN_TO_SUBCAT, EV_COLTEXT_TO_SUBCAT, EV_CARS_BY_SIZE,
    REFRIGERANT_SOURCE_LEVEL2, ELECTRIC_VEHICLE_CAT, HGV_LEV2_CAT, OTHER_VEHICLE_FUELS,
    COVERAGE_IGNORE_LEVEL1, COVERAGE_IGNORE_LEVEL2, COVERAGE_IGNORE_LEVEL3,
    COVERAGE_IGNORE_COLUMN_TEXT,
    BIOFUEL_CATNAME_ABBREV, BIOFUEL_GROUP, CATNAME_ABBREV_BY_GROUP, KWH_PER_GJ,
    VAN_CLASS_COLTEXT_TO_SUBCAT, OTHER_FUEL_EXTRA_ABBREV, OTHER_FUEL_EXTRA_UOMS,
)

logger = get_logger(__name__)

CONFIG = {
    "SOURCE_FILE" : r"D:\ESG Client Data Aquisition\Work\GHG Cleaning\ghg-conversion-factors-2025-flat-format_clean_output.xlsx",
    "SOURCE_SHEET" : "Factors by Category",
    "OUTPUT_FILE" : r"D:\ESG Client Data Aquisition\Work\GHG Cleaning\2025_Factors_transformed.csv",
    "FACTOR_YEAR" : "2025",
}


# HELPER FUNCTIONS FOR ROW TRACKING & VALIDATION

class SourceRowTracker(pd.DataFrame):
    """
    DataFrame that records which rows each block selects with a boolean mask
    (src[mask]), so rows no block picked up can be reported after assembly.
    Results of selections are plain DataFrames, so only `src` itself is tracked.
    """
    _metadata = ["_used_rows"]

    @property
    def _constructor(self):
        return pd.DataFrame

    @classmethod
    def track(cls, df):
        tracked = cls(df)
        object.__setattr__(tracked, "_used_rows", set())
        return tracked

    def __getitem__(self, key):
        if isinstance(key, pd.Series) and key.dtype == bool:
            self._used_rows.update(key.index[key.to_numpy()].tolist())
        return super().__getitem__(key)

    def unused_rows(self):
        return pd.DataFrame(self[~self.index.isin(self._used_rows)])


def find_unmapped_rows(tracked_src):
    """
    Return the source rows (Status == Include) that no block selected and that
    are not deliberately excluded in lookup_ref_config.COVERAGE_IGNORE_*.
    These are usually new or renamed fuels, refrigerants or vehicle types.
    """
    unused = tracked_src.unused_rows()
    l1 = unused["Level 1"].astype(str).str.strip()
    l2 = unused["Level 2"].astype(str).str.strip()
    l3 = unused["Level 3"].astype(str).str.strip()
    ct = unused["Column Text"].astype(str).str.strip()
    ignored = (
        l1.isin(COVERAGE_IGNORE_LEVEL1)
        | pd.Series(list(zip(l1, l2)), index=unused.index).isin(COVERAGE_IGNORE_LEVEL2)
        | pd.Series(list(zip(l1, l2, l3)), index=unused.index).isin(COVERAGE_IGNORE_LEVEL3)
        | pd.Series(list(zip(l1, ct)), index=unused.index).isin(COVERAGE_IGNORE_COLUMN_TEXT)
    )
    return unused[~ignored]


def validate_category_coverage(source_df, category_col, excluded_list, block_name):
    """
    Validate that rows excluded from one block appear in other expected blocks.
    
    Args:
        source_df: Source DataFrame
        category_col: Column name to check
        excluded_list: List of category values that are excluded from this block
        block_name: Name of the block (for logging)
    
    Returns:
        None (logs warnings)
    """
    excluded_rows = source_df[source_df[category_col].isin(excluded_list)]
    if len(excluded_rows) > 0:
        logger.warning("%s is excluding %d rows with categories: %s. These rows MUST be added elsewhere "
                       "to avoid data loss.", block_name, len(excluded_rows),
                       excluded_rows[category_col].unique().tolist())
    return excluded_rows


def log_block_assembly(block_list, stage_name=""):
    """
    Log the number of rows in each block before concatenation.
    
    Args:
        block_list: List of DataFrames
        stage_name: Optional name for the logging stage
    
    Returns:
        Total number of rows across all blocks
    """
    logger.debug("%s Block counts:", stage_name)
    total = 0
    for i, block in enumerate(block_list):
        block_len = len(block) if block is not None and len(block) > 0 else 0
        logger.debug("  Block %d: %4d rows", i, block_len)
        total += block_len
    logger.info("%s TOTAL: %d rows (before dedup)", stage_name, total)
    return total

# ===========================================================================
# BLOCK BUILDERS
# Each builder returns a DataFrame with columns:
#   Scope, Category Group, Category Name, Sub-Category,
#   Units, Conversion to tCO2e, Conversion to kWh
# Unique Reference is added in a final pass.
# ===========================================================================

OUTPUT_COLS = [
    "Scope", "Category Group", "Category Name", "Sub-Category",
    "Units", "Conversion to tCO2e", "Conversion to kWh",
]


def _pick(df, col, val):
    """Filter helper."""
    return df[df[col] == val]


def _pick_in(df, col, vals):
    return df[df[col].isin(vals)]


# Block A – Fuels – gaseous (Scope 1, Level 1=Fuels, Level 2=Gaseous fuels)

def build_gaseous_fuels(src):
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Gaseous fuels") &
        (src["Level 3"].isin(GASEOUS_CATEGORY_GROUP.keys()))
    ].copy()

    df["Category Group"] = df["Level 3"].map(GASEOUS_CATEGORY_GROUP)
    df["Category Name"]  = df["Level 3"]
    df["Sub-Category"]   = df["UOM"].map(GASEOUS_SUBCAT_MAP)
    return df[OUTPUT_COLS]

# Block B: Fuels – liquid (Scope 1, Level 1=Fuels, Level 2=Liquid fuels)

def build_liquid_fuels(src):
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Liquid fuels") &
        (src["Level 3"].isin(LIQUID_FUEL_GROUP.keys()))
    ].copy()

    df["Category Group"] = df["Level 3"].map(LIQUID_FUEL_GROUP)
    df["Category Name"]  = df["Level 3"]
    df["Sub-Category"]   = df["UOM"].map(LIQUID_SUBCAT_MAP)
    return df[OUTPUT_COLS]

# BLOCK C: Fuels – solid (Level 2 = Solid fuels) → Other_Fuel

def build_solid_fuels(src):
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Solid fuels")
    ].copy()
    df["Category Group"] = "Other_Fuel"
    df["Category Name"]  = df["Level 3"]
    df["Sub-Category"]   = df["UOM"].map(SOLID_FUEL_SUBCAT_MAP)
    return df[OUTPUT_COLS]

# BLOCK D: Bioenergy – Biogas & Biomass → Other_Fuel

def build_bioenergy(src):
    # Biogas / Landfill gas  (Level 2 = Biogas)
    biogas = src[
        (src["Level 1"] == "Bioenergy") &
        (src["Level 2"] == "Biogas")
    ].copy()
    biogas["Category Group"] = "Other_Fuel"
    biogas["Category Name"]  = biogas["Level 3"]          # "Biogas" or "Landfill gas"
    biogas["Sub-Category"]   = biogas["Level 3"]          # same in target

    # Biomass (Level 2 = Biomass) – Grass/straw, Wood chips, Wood logs, Wood pellets
    # Grass/straw carries a Sub-Category label in the lookup; wood variants do not.
    biomass = src[
        (src["Level 1"] == "Bioenergy") &
        (src["Level 2"] == "Biomass")
    ].copy()
    biomass["Category Group"] = "Other_Fuel"
    biomass["Category Name"]  = biomass["Level 3"]
    biomass["Sub-Category"]   = biomass["Level 3"].map(BIOMASS_SUBCAT)

    combined = pd.concat([biogas, biomass, build_biofuels(src)], ignore_index=True)
    return combined[OUTPUT_COLS]


def build_biofuels(src):
    """
    Bioenergy > Biofuel → Other_Biofuel (codes S1_OBF_<abbrev>_0_<UOM>).

    DESNZ gives litres, kg and GJ. The DB also looks up a tonnes code (its kg and
    tonnes dropdowns both point at ..._T) and, for Biodiesel HVO, a kWh code, so
    two exact unit conversions are added:
      tonnes = kg factor × 1000
      kWh    = GJ factor ÷ 277.778 (1 GJ = 277.778 kWh)
    """
    df = src[
        (src["Level 1"] == "Bioenergy") &
        (src["Level 2"] == "Biofuel") &
        (src["Level 3"].isin(BIOFUEL_CATNAME_ABBREV.keys()))
    ].copy()

    unmapped = sorted(set(src.loc[
        (src["Level 1"] == "Bioenergy") & (src["Level 2"] == "Biofuel"), "Level 3"
    ].dropna()) - set(BIOFUEL_CATNAME_ABBREV))
    if unmapped:
        logger.warning("Biofuels not in BIOFUEL_CATNAME_ABBREV, skipped: %s", unmapped)

    df["Category Group"] = BIOFUEL_GROUP
    df["Category Name"]  = df["Level 3"]
    df["Sub-Category"]   = np.nan
    df = df[OUTPUT_COLS]

    tonnes = df[df["Units"] == "kg"].copy()
    tonnes["Units"]               = "tonnes"
    tonnes["Conversion to tCO2e"] = tonnes["Conversion to tCO2e"] * 1000
    tonnes["Conversion to kWh"]   = tonnes["Conversion to kWh"] * 1000

    kwh = df[df["Units"] == "GJ"].copy()
    kwh["Units"]               = "kWh"
    kwh["Conversion to tCO2e"] = kwh["Conversion to tCO2e"] / KWH_PER_GJ
    kwh["Conversion to kWh"]   = 1.0

    return pd.concat([df, tonnes, kwh], ignore_index=True)

# BLOCK E: UK electricity (Level 1 = UK electricity) → Scope 2 & Scope 3 Electricity
#          Also Scope 2 Electricity row

def build_electricity(src):
    # "Electricity: UK" is a Level 3 value (Level 1 is "UK electricity"). Filtering
    # Level 1 on the Level 3 name matched nothing, so the Scope 2 / 3 building
    # electricity rows (S2_E_EUK_0_KWH, S3_E_EUK_0_KWH) were silently dropped.
    elec = src[
        src["Level 1"].astype(str).str.strip().isin(ELECTRICITY_LEVEL1)
        & src["Level 3"].astype(str).str.strip().isin(ELECTRICITY_CATNAME)
    ].copy()
    if elec.empty:
        raise ValueError(
            "Block E: no UK electricity row found (Level 1 in "
            f"{ELECTRICITY_LEVEL1}, Level 3 in {ELECTRICITY_CATNAME}); "
            "the Electricity factor (S2_E_EUK_0_KWH) would be missing."
        )
    rows = []
    for _, r in elec.iterrows():
        rows.append({
            "Scope":               r["Scope"],   # Scope 2
            "Category Group":      "Electricity",
            "Category Name":       r["Level 3"],  # "Electricity: UK"
            "Sub-Category":        np.nan,
            "Units":               r["Units"],
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   r["Conversion to kWh"],
        })
    # Scope 3 electricity row – same values as Scope 2
    for r2 in rows[:]:   # iterate copy
        scope3 = r2.copy()
        scope3["Scope"] = "Scope 3"
        rows.append(scope3)
    return pd.DataFrame(rows, columns=OUTPUT_COLS)


# BLOCK F: Heat and steam → Purchased_Heat (Scope 2)

def build_heat(src):
    df = src[src["Level 1"].isin(HEAT_STEAM_CAT)].copy()
    df["Category Group"] = "Purchased_Heat"
    df["Category Name"]  = df["Level 3"].map(HEAT_CATNAME).fillna(df["Level 3"])
    df["Sub-Category"]   = df["Level 3"].map(HEAT_CATNAME).fillna(df["Level 3"])
    return df[OUTPUT_COLS]


# BLOCK G: Purchased Cooling – No source row; manufactured from known value

def build_purchased_cooling():
    """
    The source contains no Purchased Cooling row.
    The target has a fixed row: Scope 2, 0 tCO2e, 1.0 kWh,
    with note "No BEIS factors currently for conversion to CO2e".
    """
    return pd.DataFrame([{
        "Scope":               "Scope 2",
        "Category Group":      "Purchased_Cooling",
        "Category Name":       "Purchased cooling",
        "Sub-Category":        "Purchased cooling",
        "Units":               "kWh",
        "Conversion to tCO2e": 0.0,
        "Conversion to kWh":   1.0,
    }], columns=OUTPUT_COLS)

# BLOCK H: Cooling / Cold Water – Scope 2 (not in source; use target values)

def build_cooling():
    """
    Cold Water does not appear in the source flat file.
    The value is sourced externally and inserted as a static row.
    """
    return pd.DataFrame([{
        "Scope":               "Scope 2",
        "Category Group":      "Cooling",
        "Category Name":       "Cold Water",
        "Sub-Category":        np.nan,
        "Units":               "kWh",
        "Conversion to tCO2e": 0.000104,
        "Conversion to kWh":   1.0,
    }], columns=OUTPUT_COLS)

# BLOCK I: Vehicles – Scope 1 fuel-type flat blocks
#          (Level 1 = Fuels, liquid fuels: diesel/petrol but mapped to vehicles)
#          PLUS extra rows already captured in BLOCK B above.
#          Here we explicitly build the VCC / VDV / VO fuel blocks.

def build_vehicle_fuel_blocks(src, category_group, label_suffix=""):
    """
    Build the 3-row (kWh, litres, tonnes) fuel blocks for a vehicle category group.
    category_group: 'Vehicles_Company Cars', 'Vehicles_Distribution Vehicles', 'Vehicles_Other'
    Source rows for all three share the same Level 3 names as the general liquid fuels.
    """
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Liquid fuels") &
        (src["Level 3"].isin(VEHICLE_FUEL_CATS.keys()))
    ].copy()
    df["Category Group"] = category_group
    df["Category Name"]  = df["Level 3"]
    df["Sub-Category"]   = df["UOM"].map(VEHICLE_FUEL_SUBCAT_MAP)
    return df[OUTPUT_COLS]

# BLOCK J: Vehicles – by size (Cars and Motorbikes), Scope 1
#          Source: Level 1 = Passenger vehicles, Level 2 = Cars (by size) / Motorbike

def build_cars_by_size(src, category_group="Vehicles_Company Cars"):
    """
    Build car by-size rows for Company Cars (Scope 1) or Grey Fleet (Scope 3).
    """
    df = src[
        (src["Level 1"] == "Passenger vehicles") &
        (src["Level 2"] == "Cars (by size)")
    ].copy()

    rows = []
    for _, r in df.iterrows():
        col_text = r["Column Text"]
        cat_name = r["Level 3"]       # Small car / Medium car / Large car / Average car
        units    = r["Units"]
        co2e     = r["Conversion to tCO2e"]
        kwh      = r["Conversion to kWh"]

        if col_text == "Battery Electric Vehicle":
            continue   # Scope 1 BEV excluded; Scope 2 handled separately

        elif col_text == "Hybrid":
            # Expand to 3 sub-categories – same factor value for all three
            for variant in HYBRID_VARIANTS:
                rows.append({
                    "Scope":               r["Scope"],
                    "Category Group":      category_group,
                    "Category Name":       cat_name,
                    "Sub-Category":        variant,
                    "Units":               units,
                    "Conversion to tCO2e": co2e,
                    "Conversion to kWh":   kwh,
                })

        elif col_text == "Plug-in Hybrid Electric Vehicle":
            for variant in PHEV_VARIANTS:
                rows.append({
                    "Scope":               r["Scope"],
                    "Category Group":      category_group,
                    "Category Name":       cat_name,
                    "Sub-Category":        variant,
                    "Units":               units,
                    "Conversion to tCO2e": co2e,
                    "Conversion to kWh":   kwh,
                })

        else:
            # Direct mapping: Diesel, Petrol, Unknown, CNG, LPG
            # (CNG/LPG rows with no factor are dropped later by the NaN filter)
            rows.append({
                "Scope":               r["Scope"],
                "Category Group":      category_group,
                "Category Name":       cat_name,
                "Sub-Category":        col_text,
                "Units":               units,
                "Conversion to tCO2e": co2e,
                "Conversion to kWh":   kwh,
            })

    return pd.DataFrame(rows, columns=OUTPUT_COLS)


def build_motorbikes(src, category_group="Vehicles_Company Cars"):
    df = src[
        (src["Level 1"] == "Passenger vehicles") &
        (src["Level 2"] == "Motorbike")
    ].copy()

    rows = []
    for _, r in df.iterrows():
        cat_name = MOTORBIKE_LEVEL3_TO_CATNAME.get(r["Level 3"], r["Level 3"])
        # Expand each source row (single factor, no fuel type) into 3 sub-category rows
        for fuel in MOTORBIKE_SUBCAT_VARIANTS:
            rows.append({
                "Scope":               r["Scope"],
                "Category Group":      category_group,
                "Category Name":       cat_name,
                "Sub-Category":        f"{cat_name} {fuel}",
                "Units":               r["Units"],
                "Conversion to tCO2e": r["Conversion to tCO2e"],
                "Conversion to kWh":   r["Conversion to kWh"],
            })

    return pd.DataFrame(rows, columns=OUTPUT_COLS)



# BLOCK K: Vehicles – Scope 1 fuel-type extra rows for VCC
#          (LPG per litre – single row in target)

def build_vcc_lpg(src):
    """Single LPG Volume row under Vehicles_Company Cars Scope 1."""
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Gaseous fuels") &
        (src["Level 3"] == "LPG") &
        (src["UOM"] == "litres")
    ].copy()
    df["Category Group"] = "Vehicles_Company Cars"
    df["Category Name"]  = "LPG"
    df["Sub-Category"]   = "Volume"   # lookup: S1_VCC_LPG_V_LTR
    return df[OUTPUT_COLS]


def build_vcc_unknown(src):
    """Unknown fuel (energy / volume / weight) rows under Vehicles_Company Cars."""
    # The source has a computed "Unknown" blend derived from diesel+petrol average
    # It appears in Fuels > Liquid fuels as a synthetic row IF present, else
    # the target uses average values. Check if present:
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Liquid fuels") &
        (src["Level 3"] == "Unknown") if "Unknown" in src["Level 3"].values else (src["Scope"] == "NONE")
    ].copy()
    # If not found in fuels (usually it's not) → return empty
    if len(df) == 0:
        return pd.DataFrame(columns=OUTPUT_COLS)
    df["Category Group"] = "Vehicles_Company Cars"
    df["Category Name"]  = "Unknown"
    df["Sub-Category"]   = df["UOM"].map(VEHICLE_FUEL_SUBCAT_MAP)
    return df[OUTPUT_COLS]


# BLOCK L: Delivery Vehicles (Vans) – Scope 1
#          Source: Level 1 = Delivery vehicles, Level 2 = Vans

def build_vans_scope1(src):
    df = src[
        (src["Level 1"] == "Delivery vehicles") &
        (src["Level 2"] == "Vans")
    ].copy()
    rows = []
    for _, r in df.iterrows():
        col_text = r["Column Text"]
        # BEV vans are 0 in Scope 1 (Status=Exclude); they come in via Scope 2 EVs.
        sub_cat = VAN_CLASS_COLTEXT_TO_SUBCAT.get(col_text)
        if sub_cat is None:
            continue
        if pd.isna(r["Conversion to tCO2e"]):
            continue
        rows.append({
            "Scope":               "Scope 1",
            "Category Group":      "Vehicles_Distribution Vehicles",
            "Category Name":       r["Level 3"],
            "Sub-Category":        sub_cat,
            "Units":               r["Units"],
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   r["Conversion to kWh"],
        })
    return pd.DataFrame(rows, columns=OUTPUT_COLS)



# BLOCK M: Delivery Vehicles (HGVs) – Scope 1
#          Source: Level 2 = HGV (all diesel) and HGVs refrigerated (all diesel)

def build_hgvs(src):
    df = src[
        (src["Level 1"] == "Delivery vehicles") &
        (src["Level 2"].isin(HGV_LEV2_CAT))
    ].copy()
    rows = []
    for _, r in df.iterrows():
        cat_name_key = (r["Level 2"], r["Level 3"])
        cat_name = HGV_CATNAME_MAP.get(cat_name_key, r["Level 3"])
        sub_cat  = HGV_LADEN_TO_SUBCAT.get(r["Column Text"], r["Column Text"])
        rows.append({
            "Scope":               "Scope 1",
            "Category Group":      "Vehicles_Distribution Vehicles",
            "Category Name":       cat_name,
            "Sub-Category":        sub_cat,
            "Units":               r["Units"],
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   r["Conversion to kWh"],
        })
    return pd.DataFrame(rows, columns=OUTPUT_COLS)


# BLOCK N: Refrigerants (Scope 1, Level 1 = Refrigerant & other)
#          Target keeps a curated subset: Kyoto protocol + specific blends only

REFRIGERANT_REF_MAP = {
    name: f"REF{i+1}" for i, name in enumerate(REFRIGERANT_NAMES_ORDERED)
}
TARGET_REFRIGERANT_NAMES = set(REFRIGERANT_NAMES_ORDERED)

def build_refrigerants(src):
    # Each refrigerant substance has exactly 3 rows in the source, distinguished
    # by Column Text:
    #   1. "Emissions including only Kyoto products"
    #   2. "Emissions including only non-Kyoto products"
    #   3. "Total emissions including non-Kyoto products"  <- correct row to use
    # We filter to the "Total" row so that all refrigerants (including Montreal
    # protocol products and blends) receive their correct combined factor.
    df = src[
        (src["Level 1"] == "Refrigerant & other") &
        (src["Level 2"].isin(REFRIGERANT_SOURCE_LEVEL2)) &
        (src["Level 3"].isin(TARGET_REFRIGERANT_NAMES)) &
        (src["Column Text"] == "Total emissions including non-Kyoto products")
    ].copy()

    rows = []
    for _, r in df.iterrows():
        rows.append({
            "Scope":               "Scope 1",
            "Category Group":      "Other_Refrigerant",
            "Category Name":       r["Level 3"],
            "Sub-Category":        np.nan,
            "Units":               "kg",
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   np.nan,
        })

    return pd.DataFrame(rows, columns=OUTPUT_COLS)

# BLOCK O: Scope 2 EV rows (Level 1 = UK electricity for EVs)

def build_scope2_ev_cars(src):
    df = src[
        (src["Level 1"].isin(ELECTRIC_VEHICLE_CAT)) &
        (src["Level 2"] == "Cars (by size)") &
        (src["Level 3"].isin(EV_CARS_BY_SIZE))
    ].copy()

    rows = []
    for _, r in df.iterrows():
        sub_cat = EV_COLTEXT_TO_SUBCAT.get(r["Column Text"])
        if sub_cat is None or pd.isna(r["Conversion to tCO2e"]):
            continue
        rows.append({
            "Scope":               "Scope 2",
            "Category Group":      "Vehicles_Company Cars",
            "Category Name":       r["Level 3"],
            "Sub-Category":        sub_cat,
            "Units":               r["Units"],
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   r["Conversion to kWh"],
        })

    return pd.DataFrame(rows, columns=OUTPUT_COLS)


def build_scope2_ev_vans(src):
    """Scope 2 BEV vans under Vehicles_Distribution Vehicles."""
    df = src[
        (src["Level 1"].isin(ELECTRIC_VEHICLE_CAT)) &
        (src["Level 2"] == "Vans")
    ].copy()

    rows = []
    for _, r in df.iterrows():
        # Same mapping as cars: PHEV → "... Electricity" (code PHEVE), BEV → BEV
        sub_cat = EV_COLTEXT_TO_SUBCAT.get(r["Column Text"])
        if sub_cat is None or pd.isna(r["Conversion to tCO2e"]):
            continue
        rows.append({
            "Scope":               "Scope 2",
            "Category Group":      "Vehicles_Distribution Vehicles",
            "Category Name":       r["Level 3"],
            "Sub-Category":        sub_cat,
            "Units":               r["Units"],
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   r["Conversion to kWh"],
        })

    return pd.DataFrame(rows, columns=OUTPUT_COLS)

# BLOCK P: Scope 2 Electricity: UK for Vehicles (reference row)
#          One kWh row added per vehicle category group in Scope 2

def build_scope2_electricity_ref_rows(elec_tco2e, elec_kwh):
    """Add Scope 2 Electricity UK reference rows for each EV-capable category group."""
    groups = [
        "Vehicles_Company Cars",
        "Vehicles_Distribution Vehicles",
        "Vehicles_Other",
    ]
    rows = []
    for grp in groups:
        rows.append({
            "Scope":               "Scope 2",
            "Category Group":      grp,
            "Category Name":       "Electricity: UK",
            "Sub-Category":        np.nan,
            "Units":               "kWh",
            "Conversion to tCO2e": elec_tco2e,
            "Conversion to kWh":   elec_kwh,
        })
    # Also Scope 3 Grey Fleet
    rows.append({
        "Scope":               "Scope 3",
        "Category Group":      "Vehicles_Grey Fleet",
        "Category Name":       "Electricity: UK",
        "Sub-Category":        np.nan,
        "Units":               "kWh",
        "Conversion to tCO2e": elec_tco2e,
        "Conversion to kWh":   elec_kwh,
    })
    return pd.DataFrame(rows, columns=OUTPUT_COLS)

# BLOCK Q: Vehicles_Other – same fuel blocks as VCC but different group

def build_vehicles_other(src):
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Liquid fuels") &
        (src["Level 3"].isin(OTHER_VEHICLE_FUELS))
    ].copy()

    rows = []
    for _, r in df.iterrows():
        sub_cat = {
            "kWh (Gross CV)": "Energy - Gross CV",
            "litres":         "Volume",
            "tonnes":         "Tonnes",
        }.get(r["UOM"])
        if sub_cat is None:
            continue
        rows.append({
            "Scope":               "Scope 1",
            "Category Group":      "Vehicles_Other",
            "Category Name":       r["Level 3"],
            "Sub-Category":        sub_cat,
            "Units":               r["Units"],
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   r["Conversion to kWh"],
        })
    # Unknown row: average of diesel+petrol biofuel blends (calculated)
    diesel = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Liquid fuels") &
        (src["Level 3"] == "Diesel (average biofuel blend)")
    ].set_index("UOM")
    petrol = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Liquid fuels") &
        (src["Level 3"] == "Petrol (average biofuel blend)")
    ].set_index("UOM")
    for uom, sub_cat in [("kWh (Gross CV)", "Energy - Gross CV"),
                         ("litres",         "Volume"),
                         ("tonnes",         "Tonnes")]:
        if uom in diesel.index and uom in petrol.index:
            avg_co2e = (diesel.loc[uom, "Conversion to tCO2e"] +
                        petrol.loc[uom, "Conversion to tCO2e"]) / 2
            avg_kwh  = (diesel.loc[uom, "Conversion to kWh"] +
                        petrol.loc[uom, "Conversion to kWh"]) / 2
            rows.append({
                "Scope":               "Scope 1",
                "Category Group":      "Vehicles_Other",
                "Category Name":       "Unknown",
                "Sub-Category":        sub_cat,
                "Units":               UOM_MAP.get(uom, uom),
                "Conversion to tCO2e": avg_co2e,
                "Conversion to kWh":   avg_kwh,
            })
    return pd.DataFrame(rows, columns=OUTPUT_COLS)


# BLOCK R: Other_Fuel – fuels the DB also offers under Other Fuel
#          (codes S1_OF_<abbrev>_0_<UOM>, no Sub-Category)

def build_other_fuel_extras(src):
    parts = []
    for level2, names in OTHER_FUEL_EXTRA_ABBREV.items():
        parts.append(src[
            (src["Level 1"] == "Fuels") &
            (src["Level 2"] == level2) &
            (src["Level 3"].isin(names.keys())) &
            (src["UOM"].isin(OTHER_FUEL_EXTRA_UOMS))
        ])
    df = pd.concat(parts, ignore_index=True)
    df["Category Group"] = "Other_Fuel"
    df["Category Name"]  = df["Level 3"]
    df["Sub-Category"]   = np.nan
    return df[OUTPUT_COLS]


# BLOCK S: Liquid fuel rows (Level 1 = Fuels, Level 2 = Liquid fuels) for one
#          fuel, re-labelled into a vehicle group (Volume / Tonnes / Energy)

def build_liquid_fuel_rows(src, level3, category_group, scope="Scope 1"):
    df = src[
        (src["Level 1"] == "Fuels") &
        (src["Level 2"] == "Liquid fuels") &
        (src["Level 3"] == level3) &
        (src["UOM"].isin(LIQUID_SUBCAT_MAP.keys()))
    ].copy()
    df["Scope"]          = scope
    df["Category Group"] = category_group
    df["Category Name"]  = level3
    df["Sub-Category"]   = df["UOM"].map(LIQUID_SUBCAT_MAP)
    return df[OUTPUT_COLS]


# BLOCK T: Hybrid cars by volume (..._CAR_HYB{P,D,U}_LTR). DESNZ has no per-litre
#          hybrid factor; a litre of fuel is a litre of fuel, so each variant
#          takes the matching fuel's volume factor.

def build_hybrid_litres(fuel_litre_rows, category_group, scope):
    """fuel_litre_rows: {Hybrid sub-category: row (Series) with the fuel's litres factor}"""
    rows = []
    for sub_cat, r in fuel_litre_rows.items():
        rows.append({
            "Scope":               scope,
            "Category Group":      category_group,
            "Category Name":       "Average car",
            "Sub-Category":        sub_cat,
            "Units":               "litres",
            "Conversion to tCO2e": r["Conversion to tCO2e"],
            "Conversion to kWh":   r["Conversion to kWh"],
        })
    return pd.DataFrame(rows, columns=OUTPUT_COLS)


# BLOCK U: kg rows derived from tonnes rows (..._0_KG). DESNZ gives these fuels
#          per tonne only; 1 kg = 1/1000 tonne.

def build_kg_from_tonnes(df):
    kg = df[df["Units"] == "tonnes"].copy()
    kg["Units"]               = "kg"
    kg["Sub-Category"]        = np.nan
    kg["Conversion to tCO2e"] = kg["Conversion to tCO2e"] / 1000
    kg["Conversion to kWh"]   = kg["Conversion to kWh"] / 1000
    return kg[OUTPUT_COLS]


# BLOCK V: Cost rows (..._GBP). CalculateTransportData turns a cost into litres with
#          FuelPriceFactor (diesel price, petrol price, or their average for any other fuel)
#          and then applies the factor found under the _GBP code, so that factor is the
#          fuel's per-litre factor. Codes as seeded in RefTransportUniqueCode.

def build_cost_rows(fuel_litre_rows):
    """fuel_litre_rows: {"Diesel" | "Petrol" | "Unknown": row with that fuel's litres factor}"""
    hybrid = {"Hybrid Petrol": "Petrol", "Hybrid Diesel": "Diesel", "Hybrid Unknown": "Unknown"}
    plain  = {"Diesel": "Diesel", "Petrol": "Petrol", "Unknown": "Unknown"}
    blocks = [
        # (scope, group, category name, {sub-category: fuel})
        ("Scope 1", "Vehicles_Company Cars",          "Average car",                {**plain, **hybrid}),
        ("Scope 1", "Vehicles_Company Cars",          "Average Motorbike",          plain),
        ("Scope 1", "Vehicles_Company Cars",          "Unknown",                    {"Unknown": "Unknown"}),
        ("Scope 1", "Vehicles_Distribution Vehicles", "Average (up to 3.5 tonnes)", plain),
        ("Scope 1", "Vehicles_Distribution Vehicles", "Unknown",                    plain),
        ("Scope 1", "Vehicles_Other",                 "Unknown",                    plain),
        ("Scope 3", "Vehicles_Grey Fleet",            "Average car",                {**plain, **hybrid}),
        ("Scope 3", "Vehicles_Grey Fleet",            "Average Motorbike",          plain),
        ("Scope 3", "Vehicles_Grey Fleet",            "Unknown",                    {"Unknown": "Unknown"}),
        ("Scope 3", "Vehicles_Grey Fleet",            "Average (up to 3.5 tonnes)", plain),
    ]
    rows = []
    for scope, group, cat_name, subcats in blocks:
        for sub_cat, fuel in subcats.items():
            r = fuel_litre_rows[fuel]
            rows.append({
                "Scope":               scope,
                "Category Group":      group,
                "Category Name":       cat_name,
                "Sub-Category":        sub_cat,
                "Units":               "Cost",   # code suffix GBP; the factor is per litre
                "Conversion to tCO2e": r["Conversion to tCO2e"],
                "Conversion to kWh":   r["Conversion to kWh"],
            })
    return pd.DataFrame(rows, columns=OUTPUT_COLS)


def format_factor(v):
    """Plain decimal text (no exponent, no float noise) for the CSV the DB loads."""
    if pd.isna(v):
        return ""
    return f"{round(float(v), 12):.12f}".rstrip("0").rstrip(".")


def to_grey_fleet(df):
    """Copy a vehicle block into Scope 3 Vehicles_Grey Fleet."""
    gf = df.copy()
    gf["Scope"]          = "Scope 3"
    gf["Category Group"] = "Vehicles_Grey Fleet"
    return gf


def build_unique_ref(row):
    """
    Generate a Unique Reference code.
    Primary:  look up the pre-defined code from the lookup reference table.
    Fallback: derive the code from the abbreviation maps below.
    """
    # -- Construct from abbreviation maps --
    scope_pfx = SCOPE_PREFIX.get(row["Scope"], "SX")
    grp_pfx   = GROUP_ABBREV.get(row["Category Group"], "XX")
    cat_abbr  = CATNAME_ABBREV_BY_GROUP.get(row["Category Group"], {}).get(row["Category Name"]) \
                or CATNAME_ABBREV.get(row["Category Name"], "XX")
    uom_abbr  = UOM_ABBREV.get(str(row["Units"]), "XX")

    sub_raw  = row["Sub-Category"] if pd.notna(row["Sub-Category"]) else ""
    sub_abbr = SUBCAT_ABBREV.get(sub_raw, "0") if sub_raw else "0"

    # Refrigerant special handling
    if row["Category Group"] == "Other_Refrigerant":
        ref_num = REFRIGERANT_REF_MAP.get(row["Category Name"], "REFXX")
        return f"{scope_pfx}_{grp_pfx}_{ref_num}_{sub_abbr}_{uom_abbr}"

    return f"{scope_pfx}_{grp_pfx}_{cat_abbr}_{sub_abbr}_{uom_abbr}"


def transform_ghg_factors(input_dict: dict) -> str:
    """
    Transform GHG conversion factors from source to target format.
    
    Args:
        input_dict (dict): Configuration with keys:
            - source_file: Path to source Excel file
            - source_sheet: Sheet name in source file
            - output_file: Path to output CSV file
            - factor_year: Year for conversion factors (e.g., "2025")
    
    Returns:
        str: JSON string with status and transformation metadata
    """
    try:
        # Extract configuration
        source_file = input_dict.get("source_file", CONFIG["SOURCE_FILE"])
        source_sheet = input_dict.get("source_sheet", CONFIG["SOURCE_SHEET"])
        output_file = input_dict.get("output_file", CONFIG["OUTPUT_FILE"])
        factor_year = input_dict.get("factor_year", CONFIG["FACTOR_YEAR"])
        logger.info("Transform started: source=%s, sheet=%s, factor_year=%s", source_file, source_sheet, factor_year)

        metadata = {
            "steps_completed": [],
            "row_counts": {},
            "warnings": []
        }
        # STEP 1: Load source

        src = pd.read_excel(source_file, sheet_name=source_sheet)
        metadata["row_counts"]["loaded"] = len(src)
        metadata["steps_completed"].append("Load source")

        # STEP 2: Filter – keep Include only

        src = src[src["Status"] == "Include"].copy()
        metadata["row_counts"]["after_include_filter"] = len(src)
        metadata["steps_completed"].append("Filter Status == 'Include'")

        # STEP 3 + 4: tCO2e and kWh columns

        col = "GHG Conversion Factor " + str(factor_year)
        vals = src[col]
        src["Conversion to tCO2e"] = pd.to_numeric(vals, errors="coerce") / 1000.0

        src["Conversion to kWh"]   = src["Applied kWh Conversion Factor " + str(factor_year)]
        src["Conversion to kWh"]   = src["Applied kWh Conversion Factor " + str(factor_year)]

        metadata["steps_completed"].append("Convert to tCO2e and kWh")

        # STEP 5: Normalise UOM

        src["Units"] = src["UOM"].map(UOM_MAP).fillna(src["UOM"])
        metadata["steps_completed"].append("Normalize UOM")

        src = SourceRowTracker.track(src)

        # ===========================================================================
        # STEP 6: ASSEMBLE ALL BLOCKS
        # ===========================================================================

        # Pre-check: Identify which rows will be excluded and warn if they might be orphaned

        vehicle_fuel_exclusions = list(VEHICLE_FUEL_CATS.keys()) + ["Marine fuel oil", "Marine gas oil", "Aviation spirit", "Aviation turbine fuel"]
        # This will be logged in the assembly section

        # Get UK electricity factor for reference rows
        uk_elec = src[src["Level 1"] == "UK electricity"].iloc[0]
        elec_tco2e = uk_elec["Conversion to tCO2e"]
        elec_kwh   = uk_elec["Conversion to kWh"]

        # ---------- Scope 2 / 3 electricity rows ----------
        df_elec = build_electricity(src)

        # ---------- Fuels ----------
        df_gas    = build_gaseous_fuels(src)
        df_liq    = build_liquid_fuels(src)
        df_solid  = build_solid_fuels(src)
        df_bio    = build_bioenergy(src)

        # ---------- Heat / Cooling ----------
        df_heat   = build_heat(src)
        df_pcool  = build_purchased_cooling()
        df_cool   = build_cooling()

        # ---------- Vehicles Scope 1 – fuel blocks ----------
        # Company Cars fuel-type blocks (diesel/petrol by energy/volume/weight)
        df_vcc_fuels = build_liquid_fuels(src)
        df_vcc_fuels = df_vcc_fuels[
            df_vcc_fuels["Category Name"].isin(VEHICLE_FUEL_CATS.keys())
        ].copy()
        df_vcc_fuels["Category Group"] = "Vehicles_Company Cars"

        df_vcc_lpg   = build_vcc_lpg(src)
        # Unknown fuel (average): computed as average of diesel/petrol biofuel blend rows
        diesel_kwhgcv = src[
            (src["Level 1"] == "Fuels") & (src["Level 2"] == "Liquid fuels") &
            (src["Level 3"] == "Diesel (average biofuel blend)") & (src["UOM"] == "kWh (Gross CV)")
        ].iloc[0]
        petrol_kwhgcv = src[
            (src["Level 1"] == "Fuels") & (src["Level 2"] == "Liquid fuels") &
            (src["Level 3"] == "Petrol (average biofuel blend)") & (src["UOM"] == "kWh (Gross CV)")
        ].iloc[0]
        diesel_ltr = src[
            (src["Level 1"] == "Fuels") & (src["Level 2"] == "Liquid fuels") &
            (src["Level 3"] == "Diesel (average biofuel blend)") & (src["UOM"] == "litres")
        ].iloc[0]
        petrol_ltr = src[
            (src["Level 1"] == "Fuels") & (src["Level 2"] == "Liquid fuels") &
            (src["Level 3"] == "Petrol (average biofuel blend)") & (src["UOM"] == "litres")
        ].iloc[0]
        diesel_t = src[
            (src["Level 1"] == "Fuels") & (src["Level 2"] == "Liquid fuels") &
            (src["Level 3"] == "Diesel (average biofuel blend)") & (src["UOM"] == "tonnes")
        ].iloc[0]
        petrol_t = src[
            (src["Level 1"] == "Fuels") & (src["Level 2"] == "Liquid fuels") &
            (src["Level 3"] == "Petrol (average biofuel blend)") & (src["UOM"] == "tonnes")
        ].iloc[0]

        vcc_unknown_rows = []
        for base_d, base_p, sub_cat, units in [
            (diesel_kwhgcv, petrol_kwhgcv, "Energy - Gross CV", "kWh"),
            (diesel_ltr,    petrol_ltr,    "Volume",             "litres"),
            (diesel_t,      petrol_t,      "Tonnes",             "tonnes"),
        ]:
            vcc_unknown_rows.append({
                "Scope":               "Scope 1",
                "Category Group":      "Vehicles_Company Cars",
                "Category Name":       "Unknown",
                "Sub-Category":        sub_cat,
                "Units":               units,
                "Conversion to tCO2e": (base_d["Conversion to tCO2e"] + base_p["Conversion to tCO2e"]) / 2,
                "Conversion to kWh":   (base_d["Conversion to kWh"]   + base_p["Conversion to kWh"])   / 2,
            })
        df_vcc_unknown = pd.DataFrame(vcc_unknown_rows, columns=OUTPUT_COLS)

        # ---------- Vehicles Scope 1 – by size ----------
        df_cars_s1    = build_cars_by_size(src, "Vehicles_Company Cars")
        df_moto_s1    = build_motorbikes(src, "Vehicles_Company Cars")

        # ---------- Vehicles Distribution ----------
        df_vans_s1    = build_vans_scope1(src)
        df_hgvs       = build_hgvs(src)
        # Also bring fuel-type flat blocks for VDV
        df_vdv_fuels  = df_liq[
            df_liq["Category Name"].isin(VEHICLE_FUEL_CATS.keys())
        ].copy()
        df_vdv_fuels["Category Group"] = "Vehicles_Distribution Vehicles"

        # ---------- Vehicles Other ----------
        df_vother     = build_vehicles_other(src)

        # ---------- Scope 2 – EV rows ----------
        df_ev_cars    = build_scope2_ev_cars(src)
        df_ev_vans    = build_scope2_ev_vans(src)
        df_elec_refs  = build_scope2_electricity_ref_rows(elec_tco2e, elec_kwh)

        # ---------- Scope 3 – Grey Fleet (duplicate of Scope 1 vehicle blocks) ----------
        # Cars by size
        df_gf_cars    = build_cars_by_size(src, "Vehicles_Grey Fleet")
        df_gf_cars["Scope"] = "Scope 3"

        # Motorbikes
        df_gf_moto    = build_motorbikes(src, "Vehicles_Grey Fleet")
        df_gf_moto["Scope"] = "Scope 3"

        # Grey fleet fuel-type flat blocks (diesel/petrol/unknown)
        df_gf_fuels   = df_vcc_fuels.copy()
        df_gf_fuels["Scope"]          = "Scope 3"
        df_gf_fuels["Category Group"] = "Vehicles_Grey Fleet"

        df_gf_lpg     = df_vcc_lpg.copy()
        df_gf_lpg["Scope"]          = "Scope 3"
        df_gf_lpg["Category Group"] = "Vehicles_Grey Fleet"

        df_gf_unknown = df_vcc_unknown.copy()
        df_gf_unknown["Scope"]          = "Scope 3"
        df_gf_unknown["Category Group"] = "Vehicles_Grey Fleet"

        # Grey fleet vans (Scope 3)
        df_gf_vans    = df_vans_s1.copy()
        df_gf_vans["Scope"]          = "Scope 3"
        df_gf_vans["Category Group"] = "Vehicles_Grey Fleet"

        # Grey fleet electric vehicles (Scope 3 copies of the Scope 2 EV rows)
        df_gf_ev_cars = to_grey_fleet(df_ev_cars)
        df_gf_ev_vans = to_grey_fleet(df_ev_vans)

        # Grey fleet CNG by volume (S3_VGF_CNG_V_LTR)
        df_gf_cng = src[
            (src["Level 1"] == "Fuels") & (src["Level 2"] == "Gaseous fuels") &
            (src["Level 3"] == "CNG") & (src["UOM"] == "litres")
        ].copy()
        df_gf_cng["Scope"]          = "Scope 3"
        df_gf_cng["Category Group"] = "Vehicles_Grey Fleet"
        df_gf_cng["Category Name"]  = "CNG"
        df_gf_cng["Sub-Category"]   = "Volume"
        df_gf_cng = df_gf_cng[OUTPUT_COLS]

        # Distribution vehicles – unknown fuel (S1_VDV_U_V_LTR etc.)
        df_vdv_unknown = df_vcc_unknown.copy()
        df_vdv_unknown["Category Group"] = "Vehicles_Distribution Vehicles"

        # Hybrid cars by volume: petrol / diesel / unknown fuel litres factors
        vcc_unknown_ltr = df_vcc_unknown[df_vcc_unknown["Units"] == "litres"].iloc[0]
        hybrid_litre_rows = {
            "Hybrid Petrol":  petrol_ltr,
            "Hybrid Diesel":  diesel_ltr,
            "Hybrid Unknown": vcc_unknown_ltr,
        }
        df_vcc_hyb_ltr = build_hybrid_litres(hybrid_litre_rows, "Vehicles_Company Cars", "Scope 1")
        df_gf_hyb_ltr  = build_hybrid_litres(hybrid_litre_rows, "Vehicles_Grey Fleet",   "Scope 3")

        # Cost rows (..._GBP): per-litre factor of the fuel the cost bought
        df_cost = build_cost_rows({
            "Diesel":  diesel_ltr,
            "Petrol":  petrol_ltr,
            "Unknown": vcc_unknown_ltr,
        })

        # Other_Fuel extras (S1_OF_<abbrev>_0_<UOM>)
        df_of_extra = build_other_fuel_extras(src)

        # Air / Sea blocks (Sea gains Diesel: S1_VSEA_D2_*)
        df_air = (df_liq[df_liq["Category Name"].isin(["Aviation spirit", "Aviation turbine fuel"])]
                  .copy().assign(**{"Category Group": "Vehicles_Air"}))
        df_sea = pd.concat([
            df_liq[df_liq["Category Name"].isin(["Marine fuel oil", "Marine gas oil"])]
                .copy().assign(**{"Category Group": "Vehicles_Sea"}),
            build_liquid_fuel_rows(src, "Diesel (average biofuel blend)", "Vehicles_Sea"),
        ], ignore_index=True)

        # kg rows derived from tonnes for Air, Sea and Onsite vehicles (..._0_KG)
        df_kg = pd.concat([
            build_kg_from_tonnes(df_air),
            build_kg_from_tonnes(df_sea),
            build_kg_from_tonnes(df_vother),
        ], ignore_index=True)

        # ---------- Refrigerants ----------
        df_ref = build_refrigerants(src)

        metadata["steps_completed"].append("Build all category blocks")

        # Source rows no block picked up (new or renamed fuels, refrigerants, vehicles)
        unmapped = find_unmapped_rows(src)
        unmapped_summary = (
            unmapped.groupby(["Level 1", "Level 2", "Level 3"], dropna=False)
            .size().reset_index(name="rows")
            .astype({"Level 1": str, "Level 2": str, "Level 3": str})
            .to_dict("records")
        )
        metadata["row_counts"]["unmapped_source_rows"] = len(unmapped)
        metadata["unmapped_source_rows"] = unmapped_summary
        if len(unmapped):
            metadata["warnings"].append(
                f"{len(unmapped)} source rows ({len(unmapped_summary)} Level 1/2/3 groups) were not "
                f"mapped to any output block; map them or add them to COVERAGE_IGNORE_* in "
                f"lookup_ref_config.py. See metadata.unmapped_source_rows."
            )
            logger.warning("%d source rows not mapped to any output block:", len(unmapped))
            for item in unmapped_summary:
                logger.warning("  %4d  %s | %s | %s", item['rows'], item['Level 1'], item['Level 2'], item['Level 3'])

        # ===========================================================================
        # STEP 7: Combine all blocks
        # ===========================================================================
        # Order mirrors the target sheet structure
        all_blocks = [
            # Electricity (Scope 2 first, then 3 embedded)
            df_elec,
            # Fuels – gaseous
            df_gas,
            # Fuels – other (not vehicle-related liquid/solid/bioenergy)
            # FIX #4: Track which rows are excluded to catch orphaned rows
            (lambda df: (
                logger.debug("df_liq rows excluded from general fuels: %d / %d", len(df[df['Category Name'].isin(list(VEHICLE_FUEL_CATS.keys()) + ['Marine fuel oil','Marine gas oil','Aviation spirit','Aviation turbine fuel'])]), len(df))
                or df[~df["Category Name"].isin(list(VEHICLE_FUEL_CATS.keys()) +
                                                ["Marine fuel oil","Marine gas oil",
                                                "Aviation spirit","Aviation turbine fuel"])]
            ))(df_liq),
            df_solid,
            df_bio,
            # Heat / Cooling
            df_heat,
            df_pcool,
            # Vehicles_Company Cars – fuel blocks
            df_vcc_fuels,
            df_vcc_lpg,
            df_vcc_unknown,
            # Vehicles_Company Cars – by size + motorbikes (Scope 1)
            df_cars_s1,
            df_moto_s1,
            # Vehicles_Company Cars – Scope 2 EVs + electricity ref
            df_ev_cars,
            df_elec_refs[df_elec_refs["Category Group"] == "Vehicles_Company Cars"],
            # Vehicles_Distribution Vehicles – fuel blocks
            df_vdv_fuels,
            # Vehicles_Distribution Vehicles – Scope 1 vans + HGVs
            df_vans_s1,
            df_hgvs,
            # Vehicles_Distribution Vehicles – Scope 2 EVs + electricity ref
            df_ev_vans,
            df_elec_refs[df_elec_refs["Category Group"] == "Vehicles_Distribution Vehicles"],
            # Vehicles_Other
            df_vother,
            df_elec_refs[df_elec_refs["Category Group"] == "Vehicles_Other"],
            # Vehicles_Air + Sea
            df_air,
            df_sea,
            # kg rows (Air, Sea, Onsite vehicles)
            df_kg,
            # Extra rows the DB looks up
            df_of_extra,
            df_vdv_unknown,
            df_vcc_hyb_ltr,
            df_cost,
            # Refrigerants
            df_ref,
            # Grey Fleet (Scope 3)
            df_gf_fuels,
            df_gf_lpg,
            df_gf_unknown,
            df_gf_cars,
            df_gf_moto,
            df_gf_vans,
            df_gf_ev_cars,
            df_gf_ev_vans,
            df_gf_cng,
            df_gf_hyb_ltr,
            df_elec_refs[df_elec_refs["Category Group"] == "Vehicles_Grey Fleet"],
            # Cooling
            df_cool,
        ]

        total_before_concat = log_block_assembly(all_blocks, "Before concat")
        metadata["row_counts"]["before_concat"] = total_before_concat

        result = pd.concat(all_blocks, ignore_index=True)
        metadata["row_counts"]["after_concat"] = len(result)
        metadata["steps_completed"].append("Concatenate blocks")

        # Drop rows with NaN conversion factors (CNG/LPG vehicle rows etc.)
        # BUT: Keep rows if they have EITHER a conversion to tCO2e OR conversion to kWh
        # This preserves reference rows and electricity mapping rows
        rows_before_nan_filter = len(result)
        result = result[
            (result["Conversion to tCO2e"].notna()) | 
            (result["Conversion to kWh"].notna()) |
            result["Category Group"].isin(["Other_Refrigerant", "Purchased_Cooling"])
        ].copy()
        rows_after_nan_filter = len(result)

        metadata["row_counts"]["after_nan_filter"] = rows_after_nan_filter
        metadata["steps_completed"].append("Filter NaN conversion factors")

        # Drop exact duplicates
        # IMPROVED: Include conversion factors in the dedup key so rows with different
        # values are not merged. Use fillna to handle NaN values in dedup comparison.
        dedup_cols = ["Scope", "Category Group", "Category Name", "Sub-Category", "Units",
                    "Conversion to tCO2e", "Conversion to kWh"]
        result_dedup_filled = result[dedup_cols].fillna(-999999)  # temp: use sentinel value for NaN
        result["_dedup_key"] = result_dedup_filled.astype(str).sum(axis=1)  # create composite key
        result = result.drop_duplicates(
            subset=["_dedup_key"],
            keep="first"
        ).reset_index(drop=True).drop(columns=["_dedup_key"])

        rows_after_dedup = len(result)
        metadata["row_counts"]["after_dedup"] = rows_after_dedup
        metadata["steps_completed"].append("Deduplicate")

        # ===========================================================================
        # STEP 8: Build Unique Reference codes
        # ===========================================================================

        result["Unique Reference"] = result.apply(build_unique_ref, axis=1)

        # The DB keeps one row per FactorYear + Unique Reference, so a repeated code
        # silently overwrites a factor on load. Fail here instead.
        dup_refs = result.loc[result["Unique Reference"].duplicated(keep=False), "Unique Reference"]
        if not dup_refs.empty:
            raise ValueError(
                f"{dup_refs.nunique()} Unique Reference codes appear more than once "
                f"(e.g. {sorted(dup_refs.unique())[:5]}); each code must map to one factor."
            )

        # An unmapped scope / group / category / unit falls back to SX / XX / REFXX in
        # build_unique_ref, giving a code the calculation never looks up. Fail here instead.
        placeholder = result["Unique Reference"].str.split("_").map(
            lambda parts: any(p in ("SX", "XX", "REFXX") for p in parts)
        )
        if placeholder.any():
            bad = result.loc[placeholder, ["Category Group", "Category Name", "Units", "Unique Reference"]]
            raise ValueError(
                f"{len(bad)} rows have no abbreviation mapping (add them to lookup_ref_config.py): "
                f"{bad.head(5).to_dict('records')}"
            )
        metadata["steps_completed"].append("Generate Unique Reference codes")

        # =========================================================================
        # STEP 9: Final column order and output
        # ===========================================================================
        FINAL_COLS = [
            "Scope",
            "Category Group",
            "Category Name",
            "Sub-Category",
            "Units",
            "Unique Reference",
            "Conversion to tCO2e",
            "Conversion to kWh",
        ]

        result = result[FINAL_COLS].reset_index(drop=True)
        metadata["row_counts"]["final"] = len(result)

        # NEW: Detailed breakdown for verification
        for scope in sorted(result["Scope"].unique()):
            scope_data = result[result["Scope"] == scope]
            logger.info("%s: %d rows", scope, len(scope_data))
            scope_breakdown = scope_data.groupby("Category Group").size().sort_values(ascending=False)
            for cat_group, count in scope_breakdown.items():
                logger.info("  %-40s: %4d rows", cat_group, count)

        # ===========================================================================
        # STEP 10: Write to CSV
        # ===========================================================================
        # Factors as plain decimals to 12 places (GHGEmissionFactor is DECIMAL(28,12)):
        # no exponent notation (2.2e-07) and no float noise (2.0000000000000002e-07).
        csv_out = result.copy()
        for c in ("Conversion to tCO2e", "Conversion to kWh"):
            csv_out[c] = csv_out[c].map(format_factor)
        csv_out.to_csv(output_file, index=False)
        logger.info("Transformed factors written: %s (%d rows)", output_file, len(result))
        
        metadata["steps_completed"].append("Write to CSV")
        metadata["output_file"] = output_file
        metadata["rows_by_scope"] = result.groupby("Scope").size().to_dict()
        metadata["rows_by_category"] = result.groupby("Category Group").size().to_dict()

        return json.dumps({
            "status": "warning" if len(unmapped) else "success",
            "result": {
                "output_file": output_file,
                "rows_written": len(result),
                "columns": len(result.columns)
            },
            "metadata": metadata
        })

    except Exception as e:
        logger.exception("Transform GHG factors failed")
        return json.dumps({
            "status": "error",
            "error": str(e),
            "error_type": type(e).__name__
        })

if __name__ == "__main__":
    # Use default configuration
    result = transform_ghg_factors({})
    
    # Parse and print result
    result_data = json.loads(result)
    print(json.dumps(result_data, indent=2))

    # Alternatively, use custom paths:
    # result = transform_ghg_factors({
    #     "source_file": r"D:\path\to\source.xlsx",
    #     "source_sheet": "GHG Conversion Factors",
    #     "output_file": r"D:\path\to\output.csv",
    #     "factor_year": "2025"
    # })
    # print(json.dumps(json.loads(result), indent=2))