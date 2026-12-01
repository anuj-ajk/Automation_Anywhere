import json
import re
from collections import Counter
from datetime import date, datetime

import openpyxl
import pandas as pd

from header_detection_algorithms import HeaderDetectionAlgorithms


FUEL_PRICE_COLUMNS = (
    ("Date", None, "date"),
    ("ULSP Pump Price", "ulsp", "pump_price"),
    ("ULSP Diff on previous week", "ulsp", "diff_week"),
    ("ULSP Diff on previous year", "ulsp", "diff_year"),
    ("ULSP Duty rate", "ulsp", "duty"),
    ("ULSP VAT rate", "ulsp", "vat"),
    ("ULSD Pump price", "ulsd", "pump_price"),
    ("ULSD Diff on previous week", "ulsd", "diff_week"),
    ("ULSD Diff on previous year", "ulsd", "diff_year"),
    ("ULSD Duty rate", "ulsd", "duty"),
    ("ULSD VAT rate", "ulsd", "vat"),
)


def _matches_fuel_price_column(header, fuel, metric):
    """Check whether a source header describes one of the expected fields."""
    if header is None:
        return False

    words = set(re.findall(r"[a-z0-9]+", str(header).lower()))
    if metric == "date":
        return "date" in words or (
            "week" in words
            and bool(words.intersection({"ending", "commencing", "beginning", "start"}))
        )

    if fuel not in words:
        return False

    if metric == "pump_price":
        return "pump" in words and "price" in words
    if metric == "diff_week":
        return bool(words.intersection({"diff", "difference", "change"})) and bool(
            words.intersection({"previous", "prior", "last"})
        ) and "week" in words
    if metric == "diff_year":
        return bool(words.intersection({"diff", "difference", "change"})) and bool(
            words.intersection({"previous", "prior", "last"})
        ) and "year" in words
    if metric == "duty":
        return "duty" in words
    if metric == "vat":
        return "vat" in words
    return False


def _standardize_fuel_price_columns(df):
    """Rename and order recognized fuel price columns; retain any extra columns."""
    matched_indices = {}
    for target, fuel, metric in FUEL_PRICE_COLUMNS:
        matches = [
            index
            for index, header in enumerate(df.columns)
            if _matches_fuel_price_column(header, fuel, metric)
        ]
        if len(matches) != 1:
            issue = "missing" if not matches else "ambiguous"
            raise ValueError(f"Expected exactly one source column for '{target}', but it is {issue}")
        matched_indices[target] = matches[0]

    target_indices = list(matched_indices.values())
    extra_indices = [index for index in range(len(df.columns)) if index not in target_indices]
    ordered_indices = target_indices + extra_indices
    standardized = df.iloc[:, ordered_indices].copy()
    extra_columns = [df.columns[index] for index in extra_indices]
    standardized.columns = [target for target, _, _ in FUEL_PRICE_COLUMNS] + extra_columns
    return standardized


def _json_default(value):
    """Convert pandas or datetime objects into JSON-safe values."""
    if pd.isna(value):
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime().isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except ValueError:
            pass
    if isinstance(value, pd.Timedelta):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def detect_header_row(input_dict: dict) -> str:
    """
    Detect the header row in a worksheet using multiple algorithms.

    Args:
        input_dict (dict): Dictionary containing the worksheet and optional
            max_rows_to_check.

    Returns:
        str: JSON string containing the detected header row.
    """
    try:
        ws = input_dict.get("ws")
        max_rows_to_check = input_dict.get("max_rows_to_check", 20)

        if ws is None:
            raise ValueError("Missing required 'ws' in input_dict")

        detector = HeaderDetectionAlgorithms(ws, max_rows_to_check)
        results = detector.run_all_algorithms()
        candidate_rows = [row for row, _score in results.values() if row is not None]

        if not candidate_rows:
            return json.dumps({"status": "success", "outfile": None})

        consensus_row = Counter(candidate_rows).most_common(1)[0][0]
        return json.dumps({"status": "success", "outfile": None, "header_row": consensus_row})

    except Exception as e:
        return json.dumps({"status": "error", "outfile": None, "exception": str(e)})


def evaluate_formulas(input_dict: dict) -> str:
    """
    Return the value for a worksheet cell, handling formula cells safely.

    Args:
        input_dict (dict): Dictionary containing the worksheet, row number,
            and column number.

    Returns:
        str: JSON string containing the evaluated cell value.
    """
    try:
        ws = input_dict.get("ws")
        row_num = input_dict.get("row_num")
        col_num = input_dict.get("col_num")

        if ws is None or row_num is None or col_num is None:
            raise ValueError("Missing required 'ws', 'row_num', or 'col_num' in input_dict")

        cell = ws.cell(row=row_num, column=col_num)

        if cell.value is None:
            return json.dumps({"status": "success", "outfile": None, "value": None})

        if isinstance(cell.value, str) and cell.value.startswith("="):
            if cell.data_type == "f":
                return json.dumps({
                    "status": "success",
                    "outfile": None,
                    "value": None,
                    "note": "Formula has no cached value"
                }, default=_json_default)
            return json.dumps({"status": "success", "outfile": None, "value": cell.value}, default=_json_default)

        return json.dumps({"status": "success", "outfile": None, "value": cell.value}, default=_json_default)

    except Exception as e:
        return json.dumps({"status": "error", "outfile": None, "exception": str(e)}, default=_json_default)


def extract_data_table(input_dict: dict) -> str:
    """
    Extract a table from the specified worksheet with automatic header detection.

    Args:
        input_dict (dict): Dictionary containing excel_file, optional sheet_name,
            and evaluate_formulas flag.

    Returns:
        str: JSON string containing extracted data and metadata.
    """
    try:
        excel_file = input_dict.get("excel_file")
        sheet_name = input_dict.get("sheet_name", "Data")
        evaluate_formulas_flag = input_dict.get("evaluate_formulas", True)

        if not excel_file:
            raise ValueError("Missing required 'excel_file' in input_dict")

        workbook = openpyxl.load_workbook(excel_file, data_only=evaluate_formulas_flag)

        if sheet_name not in workbook.sheetnames:
            raise ValueError(f"Sheet '{sheet_name}' not found. Available sheets: {workbook.sheetnames}")

        ws = workbook[sheet_name]

        header_result = json.loads(detect_header_row({"ws": ws, "max_rows_to_check": 20}))
        if header_result.get("status") == "error":
            raise ValueError(header_result.get("exception", "Could not detect header row"))

        header_row = header_result.get("header_row")
        if header_row is None:
            raise ValueError("Could not detect header row in the worksheet")

        headers = [cell.value for cell in ws[header_row]]
        data_rows = []
        rows_with_data = 0

        for row_num in range(header_row + 1, ws.max_row + 1):
            row_data = []
            has_data = False

            for col_num, _header in enumerate(headers, 1):
                cell = ws.cell(row=row_num, column=col_num)
                value = cell.value

                if value is not None:
                    has_data = True

                row_data.append(value)

            if has_data:
                data_rows.append(row_data)
                rows_with_data += 1

        df = _standardize_fuel_price_columns(pd.DataFrame(data_rows, columns=headers))
        outfile = input_dict.get("outfile")
        if outfile:
            df.to_csv(outfile, index=False)
        else:
            outfile = None

        result = {
            "status": "success",
            "outfile": outfile,
        }
        return json.dumps(result, default=_json_default)

    except Exception as e:
        return json.dumps({"status": "error", "outfile": None, "exception": str(e)}, default=_json_default)


def cleanup_data(input_dict: dict) -> str:
    """
    Clean extracted data by identifying formula-like values and preserving the frame.

    Args:
        input_dict (dict): Dictionary containing the dataframe to clean.

    Returns:
        str: JSON string containing the cleaned dataframe.
    """
    try:
        df = input_dict.get("df")
        if df is None or not isinstance(df, pd.DataFrame):
            raise ValueError("Missing required 'df' DataFrame in input_dict")

        df_clean = df.copy()
        formula_columns = []

        for col in df_clean.columns:
            has_formulas = any(
                isinstance(value, str) and value.startswith("=")
                for value in df_clean[col]
                if value is not None
            )
            if has_formulas:
                formula_columns.append(col)

        outfile = input_dict.get("outfile")
        if outfile:
            df_clean.to_csv(outfile, index=False)

        result = {
            "status": "success",
            "outfile": outfile,
        }
        return json.dumps(result, default=_json_default)

    except Exception as e:
        return json.dumps({"status": "error", "outfile": None, "exception": str(e)}, default=_json_default)


if __name__ == "__main__":
    excel_file = r"D:\ESG Client Data Aquisition\Work\Fuel Prices & CISBE\weekly_road_fuel_prices_030826.xlsx"
    output_csv = r"D:\ESG Client Data Aquisition\Work\Fuel Prices & CISBE\extracted_fuel_prices.csv"

    result = extract_data_table({
        "excel_file": excel_file,
        "sheet_name": "Data",
        "evaluate_formulas": True,
        "outfile": output_csv,
    })
    print(result)
