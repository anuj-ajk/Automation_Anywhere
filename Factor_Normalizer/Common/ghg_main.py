import json
import sys
import tempfile
from pathlib import Path

import pandas as pd

COMMON_DIR = Path(__file__).resolve().parent
if str(COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_DIR))

from ghg_fuel_properties import normalize_fuel_properties
from ghg_cleaning_pipeline import main_pipeline
from ghg_transform_factors import transform_ghg_factors

REQUIRED_KEYS = [
    "factor_year",
    "full_set_file",
    "flat_file",
    "transformed_file",
]


def compare_with_previous_year(current_file: str, previous_file: str, threshold_pct: float) -> dict:
    """
    Compare this year's transformed CSV with the previous year's: row counts per
    Scope / Category Group, and Unique Reference codes added or removed.
    Groups whose row count moves by more than threshold_pct (or that appear or
    disappear) are flagged.
    """
    cur = pd.read_csv(current_file)
    prev = pd.read_csv(previous_file)
    keys = ["Scope", "Category Group"]

    counts = pd.concat(
        [prev.groupby(keys).size(), cur.groupby(keys).size()],
        axis=1, keys=["previous", "current"],
    ).fillna(0).astype(int).reset_index()
    counts["change"] = counts["current"] - counts["previous"]
    counts["change_pct"] = (
        (counts["change"] / counts["previous"].where(counts["previous"] > 0) * 100).round(1)
    )
    flagged = counts[
        (counts["previous"] == 0) | (counts["current"] == 0)
        | (counts["change_pct"].abs() > threshold_pct)
    ]

    prev_refs = set(prev["Unique Reference"].astype(str))
    cur_refs = set(cur["Unique Reference"].astype(str))

    return {
        "previous_file": previous_file,
        "threshold_pct": threshold_pct,
        "rows_previous": len(prev),
        "rows_current": len(cur),
        "flagged_groups": flagged.astype(object).where(flagged.notna(), None).to_dict("records"),
        "removed_references": sorted(prev_refs - cur_refs),
        "added_references": sorted(cur_refs - prev_refs),
    }


def run_ghg_pipeline(input_dict: dict) -> str:
    """
    Run the GHG factor normalizer in sequence, each step feeding the next:
    1) Normalize GHG Fuel Properties, 2) Normalize GHG Emission Flat File,
    3) Transform GHG Factors. Stops at the first step that returns an error.
    The intermediate fuel properties and cleaned flat files are written to a
    temporary folder that is removed when the function returns.

    Two checks can turn a completed run into status "warning":
      - source rows that no output block picked up (new or renamed fuels,
        refrigerants, vehicle types), reported by step 3
      - year-on-year differences against previous_year_file, if given

    Args:
        input_dict (dict): Parameters:
            - factor_year: Emission factor year, e.g. 2025 (required)
            - full_set_file: Path to the DESNZ full-set workbook (required)
            - flat_file: Path to the DESNZ flat-format workbook (required)
            - transformed_file: Path to write the transformed factors CSV (required)
            - previous_year_file: Path to the previous year's transformed CSV (optional)
            - yoy_threshold_pct: Row-count change per Category Group that is
              flagged, in percent (default 10)
            - fuel_props_sheet: Sheet in the full-set file (default "Fuel properties")
            - flat_file_sheet: Sheet in the flat file (default "Factors by Category")

    Returns:
        str: JSON string with status (success / warning / error), the output
             path, warnings, each step's result and the year-on-year comparison
    """
    try:
        missing = [key for key in REQUIRED_KEYS if not input_dict.get(key)]
        if missing:
            return json.dumps({
                "status": "error",
                "error": f"input_dict is missing required keys: {missing}",
            })

        factor_year = int(input_dict["factor_year"])
        full_set_file = input_dict["full_set_file"]
        flat_file = input_dict["flat_file"]
        transformed_file = input_dict["transformed_file"]
        previous_year_file = input_dict.get("previous_year_file")
        yoy_threshold_pct = float(input_dict.get("yoy_threshold_pct", 10))
        fuel_props_sheet = input_dict.get("fuel_props_sheet", "Fuel properties")
        flat_file_sheet = input_dict.get("flat_file_sheet", "Factors by Category")

        if previous_year_file and not Path(previous_year_file).is_file():
            return json.dumps({
                "status": "error",
                "error": f"previous_year_file not found: {previous_year_file}",
            })

        warnings = []
        with tempfile.TemporaryDirectory(prefix="ghg_", ignore_cleanup_errors=True) as temp_dir:
            fuel_props_file = str(Path(temp_dir) / f"Fuel_Properties_Normalized_{factor_year}.xlsx")
            clean_output_file = str(Path(temp_dir) / f"ghg-{factor_year}-flat-format_clean_output.xlsx")

            steps = [
                ("Normalize GHG Fuel Properties", normalize_fuel_properties, {
                    "input_file": full_set_file,
                    "sheet_name": fuel_props_sheet,
                    "output_file": fuel_props_file,
                }),
                ("Normalize GHG Emission Flat File", main_pipeline, {
                    "raw_file": flat_file,
                    "fuel_props_file": fuel_props_file,
                    "output_file": clean_output_file,
                    "factor_year": factor_year,
                    "sheet_name": flat_file_sheet,
                }),
                ("Transform GHG Factors", transform_ghg_factors, {
                    "source_file": clean_output_file,
                    "source_sheet": flat_file_sheet,
                    "output_file": transformed_file,
                    "factor_year": str(factor_year),
                }),
            ]

            step_results = []
            for number, (name, func, step_args) in enumerate(steps, start=1):
                print(f"\n{'=' * 70}\nSTEP {number}: {name}\n{'=' * 70}")
                step_result = json.loads(func(step_args))
                step_results.append({"step": number, "name": name, **step_result})

                if step_result.get("status") not in ("success", "warning"):
                    return json.dumps({
                        "status": "error",
                        "error": f"Step {number} ({name}) failed: {step_result.get('error')}",
                        "failed_step": number,
                        "metadata": {"steps": step_results},
                    }, default=str)
                warnings += [f"Step {number}: {w}" for w in step_result.get("metadata", {}).get("warnings", [])]

        year_on_year = None
        if previous_year_file:
            year_on_year = compare_with_previous_year(transformed_file, previous_year_file, yoy_threshold_pct)
            if year_on_year["flagged_groups"]:
                groups = [f"{g['Scope']} / {g['Category Group']} ({g['previous']} -> {g['current']})"
                          for g in year_on_year["flagged_groups"]]
                warnings.append(f"Year-on-year row count change over {yoy_threshold_pct}%: {groups}")
            if year_on_year["removed_references"]:
                warnings.append(
                    f"{len(year_on_year['removed_references'])} Unique References from the previous year "
                    f"are missing (see metadata.year_on_year.removed_references)"
                )

        for w in warnings:
            print(f"WARNING: {w}")

        return json.dumps({
            "status": "warning" if warnings else "success",
            "result": {"transformed_factors_file": transformed_file},
            "warnings": warnings,
            "metadata": {
                "factor_year": factor_year,
                "steps": step_results,
                "year_on_year": year_on_year,
            },
        }, default=str)

    except Exception as e:
        return json.dumps({
            "status": "error",
            "error": str(e),
            "error_type": type(e).__name__,
        })


if __name__ == "__main__":
    result = run_ghg_pipeline({
        "factor_year": 2026,
        "full_set_file": r"D:\Automation_Anywhere\Factor_Normalizer\Input\ghg-conversion-factors-2026-full-set.xlsx",
        "flat_file": r"D:\Automation_Anywhere\Factor_Normalizer\Input\ghg-conversion-factors-2026-flat-format-revised.xlsx",
        "transformed_file": r"D:\Automation_Anywhere\Factor_Normalizer\Output\2026_Factors_transformed.csv",
        "previous_year_file": r"D:\Automation_Anywhere\Factor_Normalizer\Output\2025_Factors_transformed.csv",
    })
    print(json.dumps(json.loads(result), indent=2))
