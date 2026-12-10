import json
import sys
from pathlib import Path

COMMON_DIR = Path(__file__).resolve().parent
if str(COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_DIR))

from ghg_fuel_properties import normalize_fuel_properties
from ghg_cleaning_pipeline import main_pipeline
from ghg_transform_factors import transform_ghg_factors

DEFAULT_YEAR = 2025
DEFAULT_INPUT_DIR = COMMON_DIR.parent / "Input"
DEFAULT_OUTPUT_DIR = COMMON_DIR.parent / "Output"
FUEL_PROPS_SHEET = "Fuel properties"
FLAT_FILE_SHEET = "Factors by Category"


def run_ghg_pipeline(input_dict: dict) -> str:
    """
    Run the GHG factor normalizer in sequence, each step feeding the next:
    1) Normalize GHG Fuel Properties, 2) Normalize GHG Emission Flat File,
    3) Transform GHG Factors. Stops at the first step that returns an error.

    Args:
        input_dict (dict): Optional parameters:
            - factor_year: Emission factor year (default 2025)
            - input_dir: Folder with the raw DESNZ workbooks (default ../Input)
            - output_dir: Folder for all outputs (default ../Output)
            - full_set_file, fuel_props_sheet, fuel_props_file,
              flat_file, flat_file_sheet, clean_output_file,
              transformed_file: override individual paths or sheet names

    Returns:
        str: JSON string with status, each step's result and the output paths
    """
    try:
        factor_year = int(input_dict.get("factor_year", DEFAULT_YEAR))
        input_dir = Path(input_dict.get("input_dir", DEFAULT_INPUT_DIR))
        output_dir = Path(input_dict.get("output_dir", DEFAULT_OUTPUT_DIR))

        full_set_file = input_dict.get(
            "full_set_file", str(input_dir / f"ghg-conversion-factors-{factor_year}-full-set.xlsx"))
        fuel_props_sheet = input_dict.get("fuel_props_sheet", FUEL_PROPS_SHEET)
        fuel_props_file = input_dict.get(
            "fuel_props_file", str(output_dir / f"Fuel_Properties_Normalized_{factor_year}.xlsx"))
        flat_file = input_dict.get(
            "flat_file", str(input_dir / f"ghg-conversion-factors-{factor_year}-flat-format.xlsx"))
        flat_file_sheet = input_dict.get("flat_file_sheet", FLAT_FILE_SHEET)
        clean_output_file = input_dict.get(
            "clean_output_file",
            str(output_dir / f"ghg-conversion-factors-{factor_year}-flat-format_clean_output.xlsx"))
        transformed_file = input_dict.get(
            "transformed_file", str(output_dir / f"{factor_year}_Factors_transformed.csv"))

        for path in (fuel_props_file, clean_output_file, transformed_file):
            Path(path).parent.mkdir(parents=True, exist_ok=True)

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
            "result": {
                "fuel_properties_file": fuel_props_file,
                "clean_flat_file": clean_output_file,
                "transformed_factors_file": transformed_file,
            },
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
        "input_dir": str(DEFAULT_INPUT_DIR),
        "output_dir": str(DEFAULT_OUTPUT_DIR),
    })
    print(json.dumps(json.loads(result), indent=2))
