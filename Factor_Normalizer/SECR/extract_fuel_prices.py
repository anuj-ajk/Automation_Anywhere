from typing import Counter
import openpyxl
import pandas as pd
from datetime import datetime
import re
from header_detection_algorithms import HeaderDetectionAlgorithms

def detect_header_row(ws, max_rows_to_check=20):

    """
    Detect the header row in the given worksheet using multiple algorithms.
    """
    # Initialize header detection algorithms
    detector = HeaderDetectionAlgorithms(ws, max_rows_to_check)
    results = detector.run_all_algorithms()
    consensus_row = Counter([row for row, score in results.values() if row is not None]).most_common(1)[0][0]
    return consensus_row


def evaluate_formulas(ws, row_num, col_num):
    """
    Evaluate Excel formulas in a cell. If cell contains a formula,
    attempt to return the calculated value.
    
    Args:
        ws: Worksheet object
        row_num: Row number (1-indexed)
        col_num: Column number (1-indexed)
        
    Returns:
        The evaluated value or the original value
    """
    cell = ws.cell(row=row_num, column=col_num)
    
    if cell.value is None:
        return None
    
    # Check if it's a formula
    if isinstance(cell.value, str) and cell.value.startswith('='):
        # Try to get the cached value if available
        if cell.data_type == 'f':  # Formula type
            # Formulas without cached values will return the formula string
            # In a real scenario, you'd need to evaluate with a formula engine
            return None  # Return None for formulas without cached values
        return cell.value
    
    return cell.value


def extract_data_table(excel_file, sheet_name='Data', evaluate_formulas=True):
    """
    Extract table from the specified sheet with automatic header detection.
    
    Args:
        excel_file: Path to the Excel file
        sheet_name: Name of the sheet to extract from
        evaluate_formulas: Whether to attempt formula evaluation
        
    Returns:
        Tuple of (DataFrame with data, header_row_number, detected_headers)
    """
    
    # Load workbook
    wb = openpyxl.load_workbook(excel_file, data_only=evaluate_formulas)
    
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Sheet '{sheet_name}' not found. Available sheets: {wb.sheetnames}")
    
    ws = wb[sheet_name]
    
    # Detect header row
    header_row = detect_header_row(ws)
    
    if header_row is None:
        raise ValueError("Could not detect header row in the worksheet")
    
    print(f"✓ Detected header row: {header_row}")
    
    # Extract headers
    headers = [cell.value for cell in ws[header_row]]
    print(f"✓ Columns detected: {len(headers)}")
    print(f"  Headers: {headers}\n")
    
    # Extract data rows
    data_rows = []
    rows_with_data = 0
    
    for row_num in range(header_row + 1, ws.max_row + 1):
        row_data = []
        has_data = False
        
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=row_num, column=col_num)
            value = cell.value
            
            # Check if this cell has meaningful data
            if value is not None:
                has_data = True
            
            row_data.append(value)
        
        # Only include rows with at least some data
        if has_data:
            data_rows.append(row_data)
            rows_with_data += 1
    
    # Create DataFrame
    df = pd.DataFrame(data_rows, columns=headers)
    
    print(f"✓ Extracted {rows_with_data} data rows")
    print(f"✓ DataFrame shape: {df.shape}")
    print(f"\nFirst 5 rows:")
    print(df.head())
    print(f"\nLast 5 rows:")
    print(df.tail())
    print(f"\nData types:")
    print(df.dtypes)
    print(f"\nMissing values per column:")
    print(df.isnull().sum())
    
    return df, header_row, headers


def cleanup_data(df):
    """
    Clean up the extracted data by handling formulas and mixed types.
    
    Args:
        df: DataFrame to clean
        
    Returns:
        Cleaned DataFrame
    """
    df_clean = df.copy()
    
    # For columns that might contain formulas (formula strings like "=B10-B9")
    for col in df_clean.columns:
        # Check if column has formula strings
        has_formulas = any(
            isinstance(v, str) and v.startswith('=') 
            for v in df_clean[col] if v is not None
        )
        
        if has_formulas:
            print(f"Note: Column '{col}' contains formulas that need evaluation")
            # These would need to be evaluated using a proper formula engine
    
    return df_clean


if __name__ == "__main__":
    excel_file = r"D:\ESG Client Data Aquisition\Work\Fuel Prices & CISBE\weekly_road_fuel_prices_030826.xlsx"
    sheet = "Data"
    try:
        
        df, header_row_num, headers = extract_data_table(
            excel_file, 
            sheet_name=sheet,
            evaluate_formulas=True
        )
        
        df_clean = cleanup_data(df)
        
        # Save to CSV
        output_csv = r"D:\ESG Client Data Aquisition\Work\Fuel Prices & CISBE\extracted_fuel_prices.csv"
        df_clean.to_csv(output_csv, index=False)
        print(f"\n✓ Data saved to: {output_csv}")
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
