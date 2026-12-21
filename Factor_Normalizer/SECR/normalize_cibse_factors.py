import json
import re
from pathlib import Path
from typing import List, Tuple

import pandas as pd
import numpy as np


def load_cisbe_file(input_dict: dict) -> dict:
    """
    Load and inspect CISBE Excel file structure.
    
    Args:
        input_dict (dict): {"filepath": str}
        
    Returns:
        dict: {"status": "success"|"error", "data": DataFrame, "metadata": dict}
    """
    try:
        filepath = input_dict.get("filepath", "")
        if not filepath:
            raise ValueError("filepath is required")
        
        df = pd.read_excel(filepath, sheet_name=0)
        
        metadata = {
            "rows": len(df),
            "columns": len(df.columns),
            "column_names": df.columns.tolist(),
            "unnamed_columns": sum(1 for c in df.columns if "Unnamed" in str(c)),
            "file_size_mb": Path(filepath).stat().st_size / (1024 * 1024)
        }
        
        return {
            "status": "success",
            "data": df,
            "metadata": metadata,
            "message": f"Loaded {metadata['rows']} rows * {metadata['columns']} columns"
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def extract_practice_type(input_dict: dict) -> dict:
    """
    Extract practice type from description string.
    
    Args:
        input_dict (dict): {"description": str}
        
    Returns:
        dict: {"status": "success"|"error", "practice_type": str}
    """
    try:
        description = input_dict.get("description", "")
        
        if "Good Practice" in description:
            practice_type = "Good Practice"
        elif "Typical Practice" in description:
            practice_type = "Typical Practice"
        else:
            practice_type = ""
        
        return {
            "status": "success",
            "practice_type": practice_type
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def extract_utility_type(input_dict: dict) -> dict:
    """
    Extract utility type from description string.
    
    Args:
        input_dict (dict): {"description": str}
        
    Returns:
        dict: {"status": "success"|"error", "utility_type": str}
    """
    try:
        description = input_dict.get("description", "")
        utilities = ["Natural Gas", "Electricity", "Oil", "LPG", "District Heating"]
        
        utility_type = ""
        for utility in utilities:
            if utility in description:
                utility_type = utility
                break
        
        return {
            "status": "success",
            "utility_type": utility_type
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def extract_building_subtype(input_dict: dict) -> dict:
    """
    Extract building subtype by parsing description and removing prefixes/suffixes.
    
    Args:
        input_dict (dict): {"description": str, "building_type": str}
        
    Returns:
        dict: {"status": "success"|"error", "subtype": str}
    """
    try:
        description = input_dict.get("description", "")
        building_type = input_dict.get("building_type", "")
        
        # Remove building type prefix
        if building_type and building_type in description:
            description = description.replace(building_type + " - ", "", 1)
        
        # Remove practice type indicators
        description = re.sub(r"\s*-\s*(Good Practice|Typical Practice)\s*", " - ", description)
        
        # Remove utility types
        utilities = ["Natural Gas", "Electricity", "Oil", "LPG", "District Heating"]
        for utility in utilities:
            description = description.replace(f" - {utility}", "")
        
        subtype = description.strip(" - ").strip()
        
        return {
            "status": "success",
            "subtype": subtype if subtype else None
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def extract_kwh_values(input_dict: dict) -> dict:
    """
    Extract kWh per m² values from dataframe column.
    
    Args:
        input_dict (dict): {"dataframe": DataFrame, "column_index": int}
        
    Returns:
        dict: {"status": "success"|"error", "values": list, "statistics": dict}
    """
    try:
        df = input_dict.get("dataframe")
        col_idx = input_dict.get("column_index", 2)
        
        if df is None:
            raise ValueError("dataframe is required")
        
        kWh_values = []
        for value in df.iloc[:, col_idx]:
            try:
                kWh = float(value) if pd.notna(value) else None
                kWh_values.append(kWh)
            except (ValueError, TypeError):
                kWh_values.append(None)
        
        valid_values = [v for v in kWh_values if v is not None]
        statistics = {
            "total_count": len(kWh_values),
            "valid_count": len(valid_values),
            "null_count": len(kWh_values) - len(valid_values),
            "min": min(valid_values) if valid_values else None,
            "max": max(valid_values) if valid_values else None,
            "mean": np.mean(valid_values) if valid_values else None
        }
        
        return {
            "status": "success",
            "values": kWh_values,
            "statistics": statistics
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def extract_factor_year(input_dict: dict) -> dict:
    """
    Extract or infer factor year from dataframe.
    
    Args:
        input_dict (dict): {"dataframe": DataFrame, "column_index": int, "default_year": int}
        
    Returns:
        dict: {"status": "success"|"error", "years": list, "unique_years": list}
    """
    try:
        df = input_dict.get("dataframe")
        col_idx = input_dict.get("column_index", 7)
        default_year = input_dict.get("default_year", 2012)
        
        if df is None:
            raise ValueError("dataframe is required")
        
        factor_years = []
        for idx, row in df.iterrows():
            year_value = row.iloc[col_idx]
            
            if pd.notna(year_value):
                try:
                    year = int(float(year_value))
                    if 1900 < year < 2100:
                        factor_years.append(year)
                        continue
                except (ValueError, TypeError):
                    pass
            
            factor_years.append(default_year)
        
        unique_years = sorted(list(set(factor_years)))
        
        return {
            "status": "success",
            "years": factor_years,
            "unique_years": unique_years,
            "year_distribution": {year: factor_years.count(year) for year in unique_years}
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def parse_all_fields(input_dict: dict) -> dict:
    """
    Parse all fields from raw dataframe into structured components.
    
    Args:
        input_dict (dict): {"dataframe": DataFrame}
        
    Returns:
        dict: {"status": "success"|"error", "building_types": list, "subtypes": list, etc.}
    """
    try:
        df = input_dict.get("dataframe")
        if df is None:
            raise ValueError("dataframe is required")
        
        building_types = []
        building_subtypes = []
        practice_types = []
        utility_types = []
        
        col_0 = df.iloc[:, 0]
        col_1 = df.iloc[:, 1]
        
        for building_type_raw, description in zip(col_0, col_1):
            building_type = str(building_type_raw).strip() if pd.notna(building_type_raw) else ""
            description_str = str(description).strip() if pd.notna(description) else ""
            
            building_types.append(building_type)
            
            practice = extract_practice_type({"description": description_str})["practice_type"]
            utility = extract_utility_type({"description": description_str})["utility_type"]
            subtype = extract_building_subtype({
                "description": description_str,
                "building_type": building_type
            })["subtype"]
            
            practice_types.append(practice)
            utility_types.append(utility)
            building_subtypes.append(subtype)
        
        return {
            "status": "success",
            "building_types": building_types,
            "building_subtypes": building_subtypes,
            "practice_types": practice_types,
            "utility_types": utility_types,
            "statistics": {
                "unique_building_types": len(set(building_types)),
                "unique_subtypes": len(set(st for st in building_subtypes if st)),
                "unique_practice_types": len(set(practice_types)),
                "unique_utility_types": len(set(utility_types))
            }
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def normalize_to_schema(input_dict: dict) -> dict:
    """
    Normalize raw data into target schema with all columns.
    
    Args:
        input_dict (dict): {
            "dataframe": DataFrame,
            "building_types": list,
            "building_subtypes": list,
            "practice_types": list,
            "utility_types": list,
            "kwh_values": list,
            "factor_years": list
        }
        
    Returns:
        dict: {"status": "success"|"error", "normalized_dataframe": DataFrame, "quality": dict}
    """
    try:
        building_types = input_dict.get("building_types", [])
        building_subtypes = input_dict.get("building_subtypes", [])
        practice_types = input_dict.get("practice_types", [])
        utility_types = input_dict.get("utility_types", [])
        kwh_values = input_dict.get("kwh_values", [])
        factor_years = input_dict.get("factor_years", [])
        
        if not all([building_types, building_subtypes, practice_types, 
                    utility_types, kwh_values, factor_years]):
            raise ValueError("All field lists are required")
        
        normalized_df = pd.DataFrame({
            "BuildingType": building_types,
            "BuildingSubtype": building_subtypes,
            "PracticeType": practice_types,
            "UtilityType": utility_types,
            "KwhPerM2": kwh_values,
            "FactorYear": factor_years
        })
        
        # Quality metrics
        total_rows = len(normalized_df)
        complete_rows = (~normalized_df.isna().any(axis=1)).sum()
        total_nulls = normalized_df.isna().sum().sum()
        
        quality = {
            "total_rows": total_rows,
            "complete_rows": complete_rows,
            "completeness_percent": (complete_rows / total_rows * 100) if total_rows > 0 else 0,
            "total_null_values": total_nulls,
            "columns_with_nulls": normalized_df.columns[normalized_df.isna().any()].tolist()
        }
        
        return {
            "status": "success",
            "normalized_dataframe": normalized_df,
            "quality": quality,
            "message": f"Normalized {complete_rows}/{total_rows} complete rows"
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def save_normalized_output(input_dict: dict) -> dict:
    """
    Save normalized dataframe to Excel file.
    
    Args:
        input_dict (dict): {"dataframe": DataFrame, "output_path": str}
        
    Returns:
        dict: {"status": "success"|"error", "filepath": str, "message": str}
    """
    try:
        df = input_dict.get("dataframe")
        output_path = input_dict.get("output_path", "output_normalized.xlsx")
        
        if df is None:
            raise ValueError("dataframe is required")
        
        df.to_excel(output_path, index=False, sheet_name="CISBE_Normalized")
        
        file_size = Path(output_path).stat().st_size / 1024
        
        return {
            "status": "success",
            "filepath": str(output_path),
            "file_size_kb": round(file_size, 2),
            "message": f"Saved {len(df)} records to {output_path}"
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def generate_analysis_report(input_dict: dict) -> dict:
    """
    Generate comprehensive analysis report from normalized data.
    
    Args:
        input_dict (dict): {"dataframe": DataFrame}
        
    Returns:
        dict: {"status": "success"|"error", "report": dict}
    """
    try:
        df = input_dict.get("dataframe")
        if df is None:
            raise ValueError("dataframe is required")
        
        report = {
            "summary": {
                "total_records": len(df),
                "columns": df.columns.tolist()
            },
            "dimensions": {
                "building_types": sorted(df["BuildingType"].unique().tolist()),
                "utility_types": sorted(df["UtilityType"].unique().tolist()),
                "practice_types": sorted(df["PracticeType"].unique().tolist()),
                "factor_years": sorted(df["FactorYear"].unique().tolist())
            },
            "statistics": {
                "kwh_min": round(float(df["KwhPerM2"].min()), 2),
                "kwh_max": round(float(df["KwhPerM2"].max()), 2),
                "kwh_mean": round(float(df["KwhPerM2"].mean()), 2),
                "kwh_median": round(float(df["KwhPerM2"].median()), 2)
            },
            "counts_by_dimension": {
                "by_building_type": df["BuildingType"].value_counts().to_dict(),
                "by_utility_type": df["UtilityType"].value_counts().to_dict(),
                "by_practice_type": df["PracticeType"].value_counts().to_dict()
            }
        }
        
        return {
            "status": "success",
            "report": report
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def normalize_cisbe_data(input_dict: dict) -> dict:
    """
    Main orchestrator: Load, parse, and normalize CISBE data.
    
    Args:
        input_dict (dict): {
            "filepath": str,
            "output_path": str (optional)
        }
        
    Returns:
        dict: {"status": "success"|"error", "normalized_data": DataFrame, "report": dict, "summary": dict}
    """
    try:
        filepath = input_dict.get("filepath", "")
        output_path = input_dict.get("output_path")
        factor_year = input_dict.get("FactorYear", 2015)
        
        if not filepath:
            raise ValueError("filepath is required")
        
        # Step 1: Load file
        load_result = load_cisbe_file({"filepath": filepath})
        if load_result["status"] != "success":
            return load_result
        
        df = load_result["data"]
        
        # Step 2: Parse all fields
        parse_result = parse_all_fields({"dataframe": df})
        if parse_result["status"] != "success":
            return json.dumps(parse_result, indent=2)
        
        # Step 3: Extract kWh values
        kwh_result = extract_kwh_values({"dataframe": df, "column_index": 2})
        if kwh_result["status"] != "success":
            return json.dumps(kwh_result, indent=2)
        
        # Step 4: Extract factor years
        year_result = extract_factor_year({"dataframe": df, "column_index": 7, "default_year": factor_year})
        if year_result["status"] != "success":
            return json.dumps(year_result, indent=2)
        
        # Step 5: Normalize to schema
        normalize_result = normalize_to_schema({
            "dataframe": df,
            "building_types": parse_result["building_types"],
            "building_subtypes": parse_result["building_subtypes"],
            "practice_types": parse_result["practice_types"],
            "utility_types": parse_result["utility_types"],
            "kwh_values": kwh_result["values"],
            "factor_years": year_result["years"]
        })
        
        if normalize_result["status"] != "success":
            return json.dumps(normalize_result, indent=2)        
        normalized_df = normalize_result["normalized_dataframe"]
        
        # Step 6: Generate report
        report_result = generate_analysis_report({"dataframe": normalized_df})
        
        # Step 7: Save output (if path provided)
        if output_path:
            save_result = save_normalized_output({
                "dataframe": normalized_df,
                "output_path": output_path
            })
            save_message = save_result.get("message", "")
        else:
            save_message = "Output path not provided - data not saved to file"
        
        # Convert DataFrame to JSON-serializable structure (list of records)
        normalized_records = normalized_df.to_dict(orient="records")

        # Helper to convert numpy / pandas types to native Python for JSON
        def _make_serializable(obj):
            if isinstance(obj, dict):
                return { _make_serializable(k): _make_serializable(v) for k, v in obj.items() }
            if isinstance(obj, (list, tuple)):
                return [ _make_serializable(v) for v in obj ]
            # pandas / numpy missing
            try:
                if pd.isna(obj):
                    return None
            except Exception:
                pass
            # numpy scalar
            if isinstance(obj, np.generic):
                return obj.item()
            # fallback
            return obj

        payload = {
            "status": "success",
            "normalized_data": normalized_records,
            "quality_metrics": normalize_result["quality"],
            "report": report_result.get("report", {}),
            "statistics": {
                "kwh_statistics": kwh_result["statistics"],
                "year_distribution": year_result["year_distribution"],
                "field_statistics": parse_result["statistics"]
            },
            "summary": {
                "load_message": load_result["message"],
                "normalize_message": normalize_result["message"],
                "save_message": save_message
            }
        }

        serializable_payload = _make_serializable(payload)
        return json.dumps(serializable_payload, indent=2)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, indent=2)


if __name__ == "__main__":
    # Example usage
    result = normalize_cisbe_data({
        "filepath": r"D:\ESG Client Data Aquisition\Work\Fuel Prices & CISBE\CISBE_2012b_Factors.xlsx",
        "output_path": r"D:\ESG Client Data Aquisition\Work\Fuel Prices & CISBE\CISBE_2012b_Factors_normalized.xlsx",
        "FactorYear": 2025
    })
    
    print(result)