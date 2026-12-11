import json
import sys
import tempfile
from pathlib import Path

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


def run_ghg_pipeline(input_dict: dict) -> str:
    """
    Run the GHG factor normalizer in sequence, each step feeding the next:
    1) Normalize GHG Fuel Properties, 2) Normalize GHG Emission Flat File,
    3) Transform GHG Factors. Stops at the first step that returns an error.
    The intermediate fuel properties and cleaned flat files are written to a
    temporary folder that is removed when the function returns.

    Args:
        input_dict (dict): Parameters:
            - factor_year: Emission factor year, e.g. 2025 (required)
            - full_set_file: Path to the DESNZ full-set workbook (required)
            - flat_file: Path to the DESNZ flat-format workbook (required)
            - transformed_file: Path to write the transformed factors CSV (required)
            - fuel_props_sheet: Sheet in the full-set file (default "Fuel properties")
            - flat_file_sheet: Sheet in the flat file (default "Factors by Category")

    Returns:
        str: JSON string with status, the output path and each step's result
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
        fuel_props_sheet = input_dict.get("fuel_props_sheet", "Fuel properties")
        flat_file_sheet = input_dict.get("flat_file_sheet", "Factors by Category")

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

                if step_result.get("status") != "success":
                    return json.dumps({
                        "status": "error",
                        "error": f"Step {number} ({name}) failed: {step_result.get('error')}",
                        "failed_step": number,
                        "metadata": {"steps": step_results},
                    }, default=str)

        return json.dumps({
            "status": "success",
            "result": {"transformed_factors_file": transformed_file},
            "metadata": {"factor_year": factor_year, "steps": step_results},
        }, default=str)

    except Exception as e:
        return json.dumps({
            "status": "error",
            "error": str(e),
            "error_type": type(e).__name__,
        })


if __name__ == "__main__":
    result = run_ghg_pipeline({
        "factor_year": 2025,
        "full_set_file": r"D:\Automation_Anywhere\Factor_Normalizer\Input\ghg-conversion-factors-2025-full-set.xlsx",
        "flat_file": r"D:\Automation_Anywhere\Factor_Normalizer\Input\ghg-conversion-factors-2025-flat-format.xlsx",
        "transformed_file": r"D:\Automation_Anywhere\Factor_Normalizer\Output\2025_Factors_transformed.csv",
    })
    print(json.dumps(json.loads(result), indent=2))
