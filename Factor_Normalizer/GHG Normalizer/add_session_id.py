import json
import csv
from pathlib import Path

from ghg_logging import get_logger

logger = get_logger(__name__)


def fill_csv_blanks(input_dict: dict) -> str:
    """
    Fill blank values in a CSV file with "NA" string.
    
    Args:
        input_dict (dict): Input parameters containing:
            - input_file (str): Path to the input CSV file
            - output_file (str, optional): Path to save the output CSV. Defaults to adding '_filled' suffix
            - fill_value (str, optional): Value to fill blanks with. Defaults to "NA"
            
    Returns:
        str: Result as a JSON string with status and statistics
    """
    try:
        input_file = input_dict.get("input_file")
        output_file = input_dict.get("output_file")
        fill_value = input_dict.get("fill_value", "NA")
        session_id = input_dict.get("session_id")
        
        if not input_file:
            raise ValueError("input_file parameter is required")
        
        input_path = Path(input_file)
        if not input_path.exists():
            raise FileNotFoundError(f"File not found: {input_file}")
        
        if not output_file:
            output_file = str(input_path.stem) + "_filled.csv"
        
        rows_processed = 0
        blanks_filled = 0
        
        with open(input_file, 'r', encoding='utf-8-sig') as infile:
            reader = csv.reader(infile)
            rows = list(reader)
            
            for row in rows:
                for i, cell in enumerate(row):
                    if cell.strip() == "":
                        row[i] = fill_value
                        blanks_filled += 1
                rows_processed += 1

            if rows:
                rows[0].append("SessionId")
                for row in rows[1:]:
                    row.append(session_id)
        
        with open(output_file, 'w', encoding='utf-8', newline='') as outfile:
            writer = csv.writer(outfile)
            writer.writerows(rows)
        logger.debug("Filled %d blank(s) in %d row(s) of %s -> %s (SessionId %s)",
                     blanks_filled, rows_processed, input_file, output_file, session_id)
        
        return json.dumps({
            "status": "success",
            "result": {
                "output_file": output_file,
                "rows_processed": rows_processed,
                "blanks_filled": blanks_filled,
                "fill_value": fill_value
            }
        })
        
    except Exception as e:
        logger.exception("fill_csv_blanks failed for %s", input_dict.get("input_file"))
        return json.dumps({
            "status": "error",
            "error": str(e)
        })


if __name__ == "__main__":
    result = fill_csv_blanks({
        "input_file": r"D:\ESG Client Data Aquisition\Work\Fuel Prices & CISBE\extracted_fuel_prices.csv",
        "output_file": "sample_filled.csv",
        "fill_value": "NA",
        "session_id": "12345"
    })
    print(result)