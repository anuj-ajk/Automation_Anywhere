import json
from pathlib import Path

import pandas as pd

from ghg_logging import get_logger

logger = get_logger(__name__)

INPUT_FILE = r"D:\ESG Client Data Aquisition\Work\GHG Cleaning\ghg-conversion-factors-2024-full_set__for_advanced_users__v1_1.xlsx"
SHEET_NAME = "Fuel properties"
OUTPUT_FILE = r"D:\ESG Client Data Aquisition\Work\GHG Cleaning\GHG_Cleaning\Fuel_Properties_Normalized_2024.xlsx"

COLUMNS = [
    "Fuel Category",
    "Fuel Name",
    "Year",
    "Net CV (GJ/tonne)",
    "Gross CV (GJ/tonne)",
    "Density (kg/m3)",
    "Litres per tonne",
    "Net CV (kWh/kg)",
    "Gross CV (kWh/kg)",
    "Net CV (kWh/litre)",
    "Gross CV (kWh/litre)"
]

SECTION_NAMES = [
    "Commonly Used Fossil Fuels",
    "Other fuels",
    "Gases"
]


def extract_section(df: pd.DataFrame, section_name: str, section_names: list[str]) -> pd.DataFrame:
    """Extract one fuel section and normalize it."""
    start = df[df.iloc[:, 0] == section_name].index[0]
    records = []

    for i in range(start, len(df)):
        first = df.iloc[i, 0]
        second = df.iloc[i, 1]

        if i != start and first in section_names:
            break

        if first == "Notes":
            break

        if second == "Fuel Name":
            continue

        if second == "Year":
            continue

        if pd.isna(second):
            continue

        records.append({
            "Fuel Category": section_name,
            "Fuel Name": second,
            "Year": df.iloc[i, 2],
            "Net CV (GJ/tonne)": df.iloc[i, 3],
            "Gross CV (GJ/tonne)": df.iloc[i, 4],
            "Density (kg/m3)": df.iloc[i, 5],
            "Litres per tonne": df.iloc[i, 6],
            "Net CV (kWh/kg)": df.iloc[i, 7],
            "Gross CV (kWh/kg)": df.iloc[i, 8],
            "Net CV (kWh/litre)": df.iloc[i, 9],
            "Gross CV (kWh/litre)": df.iloc[i, 10]
        })

    return pd.DataFrame(records, columns=COLUMNS)


def normalize_fuel_properties(input_dict: dict) -> str:
    """
    Read the source fuel properties workbook, normalize each fuel section,
    and write the cleaned data to Excel files.

    Args:
        input_dict (dict): Parameters including input_file, sheet_name,
            output_file, and optional section_names.

    Returns:
        str: JSON string with the result status and output path.
    """
    try:
        path = Path(input_dict.get("input_file", INPUT_FILE))
        output_path = Path(input_dict.get("output_file", OUTPUT_FILE))
        sheet_name = input_dict.get("sheet_name", SHEET_NAME)
        section_names = input_dict.get("section_names", SECTION_NAMES)

        logger.info("Reading fuel properties: %s [%s]", path, sheet_name)
        df = pd.read_excel(path, sheet_name=sheet_name, header=None)

        tables = {
            section: extract_section(df, section, section_names)
            for section in section_names
        }

        combined = pd.concat(tables.values(), ignore_index=True)
        combined = combined.dropna(how="all")
        combined = combined.drop_duplicates()

        output_path.parent.mkdir(parents=True, exist_ok=True)

        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            for name, table in tables.items():
                table.to_excel(writer, sheet_name=name[:31], index=False)

            combined.to_excel(writer, sheet_name="All Fuel Properties", index=False)
        logger.info("Fuel properties written: %s (%d rows; %s)", output_path, len(combined),
                    {name: len(table) for name, table in tables.items()})

        return json.dumps({
            "status": "success",
            "output_file": str(output_path),
            "sections": list(tables.keys()),
            "rows_written": int(len(combined))
        })

    except Exception as exc:
        logger.exception("Normalize fuel properties failed")
        return json.dumps({
            "status": "error",
            "error": str(exc)
        })


if __name__ == "__main__":
    result = normalize_fuel_properties({
        "input_file": INPUT_FILE,
        "sheet_name": SHEET_NAME,
        "output_file": OUTPUT_FILE,
        "section_names": SECTION_NAMES
    })
    print(result)