import json
import sys
import tempfile
import time
from pathlib import Path

import pandas as pd

COMMON_DIR = Path(__file__).resolve().parent
if str(COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_DIR))

from ghg_fuel_properties import normalize_fuel_properties
from ghg_cleaning_pipeline import main_pipeline
from ghg_transform_factors import transform_ghg_factors
from ghg_dropdown_staging import build_dropdown_staging
from ghg_db_loader import load_factor_files
from esg_db import read_previous_year_factors
from ghg_logging import configure_logging, get_logger, log_file_path

logger = get_logger(__name__)

REQUIRED_KEYS = [
    "factor_year",
    "full_set_file",
    "flat_file",
    "transformed_file",
]


def compare_with_previous_year(current_file: str, prev: pd.DataFrame, previous_year: int,
                               threshold_pct: float) -> dict:
    """
    Compare this year's transformed CSV with the previous year's factors in
    GHGEmissionFactor (esg_db.read_previous_year_factors): row counts per
    Scope / Category Group, and Unique Reference codes added or removed.
    Groups whose row count moves by more than threshold_pct (or that appear or
    disappear) are flagged.
    """
    cur = pd.read_csv(current_file)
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

    prev_refs = set(prev["Unique Reference"].dropna().astype(str))
    cur_refs = set(cur["Unique Reference"].astype(str))

    return {
        "previous_factor_year": previous_year,
        "threshold_pct": threshold_pct,
        "rows_previous": len(prev),
        "rows_current": len(cur),
        "flagged_groups": flagged.astype(object).where(flagged.notna(), None).to_dict("records"),
        "removed_references": sorted(prev_refs - cur_refs),
        "added_references": sorted(cur_refs - prev_refs),
    }


def _error(message: str) -> str:
    return json.dumps({"status": "error", "error": message, "log_file": log_file_path()})


def run_ghg_pipeline(input_dict: dict) -> str:
    """
    Run the GHG factor normalizer in sequence, each step feeding the next:
    1) Normalize GHG Fuel Properties, 2) Normalize GHG Emission Flat File,
    3) Transform GHG Factors, and optionally 4) Build Dropdown Staging CSVs and
    5) Load to esgdb (Staging_GHG -> LoadGHGData, Staging_RefUniqueCode_* /
    Staging_Dropdown_* -> LoadFactorDropdowns). Stops at the first step that
    returns an error.
    The intermediate fuel properties and cleaned flat files are written to a
    temporary folder that is removed when the function returns.

    Two checks can turn a completed run into status "warning":
      - source rows that no output block picked up (new or renamed fuels,
        refrigerants, vehicle types), reported by step 3
      - year-on-year differences against the previous factor year already in
        GHGEmissionFactor, when db_connection is given

    Args:
        input_dict (dict): Parameters:
            - factor_year: Emission factor year, e.g. 2025 (required)
            - full_set_file: Path to the DESNZ full-set workbook (required)
            - flat_file: Path to the DESNZ flat-format workbook (required)
            - transformed_file: Path to write the transformed factors CSV (required)
            - previous_factor_year: Factor year in GHGEmissionFactor to compare with
              (default: the latest FactorYear below factor_year) (optional)
            - yoy_threshold_pct: Row-count change per Category Group that is
              flagged, in percent (default 10)
            - fuel_props_sheet: Sheet in the full-set file (default "Fuel properties")
            - flat_file_sheet: Sheet in the flat file (default "Factors by Category")
            - db_connection: esgdb connection dict (host, user, password, and
              optional port, database); with dropdown_output_dir, runs step 4,
              which reads the current dropdown / reference rows (optional)
            - dropdown_output_dir: Folder for the Staging_* CSVs (optional)
            - load_to_db: true to run step 5; needs db_connection (default false)
            - load_on_warning: run step 5 even when steps 1-4 or the year-on-year
              check raised warnings (default false: skip the load)
            - session_id: SessionId of the staging rows (default today, ddMMyyyy)
            - created_by: CreatedBy passed to the procedures (default "FactorNormalizer")
            - deactivate_missing: 1 to set IsActive = 0 on dropdown rows whose code
              is not in this year's factors (default 0)
            - log_dir: Folder for ghg_normalizer.log (default GHG_LOG_DIR, else the
              "logs" folder next to these scripts) (optional)
            - log_level: Console log level, e.g. "DEBUG" (default INFO; the log
              file always records DEBUG) (optional)

    Returns:
        str: JSON string kept short for the bot:
             {"status": "success" | "warning", "transformed_factors_file": ...,
              "warnings": [...], "log_file": ...}
             or {"status": "error", "error": ..., "log_file": ...}.
             Each step's full result and the year-on-year detail go to the log file.
    """
    if input_dict.get("log_dir") or input_dict.get("log_level"):
        configure_logging(input_dict.get("log_dir"), input_dict.get("log_level"))
    run_started = time.perf_counter()
    try:
        missing = [key for key in REQUIRED_KEYS if not input_dict.get(key)]
        if missing:
            logger.error("input_dict is missing required keys: %s", missing)
            return _error(f"input_dict is missing required keys: {missing}")

        factor_year = int(input_dict["factor_year"])
        full_set_file = input_dict["full_set_file"]
        flat_file = input_dict["flat_file"]
        transformed_file = input_dict["transformed_file"]
        previous_factor_year = input_dict.get("previous_factor_year")
        yoy_threshold_pct = float(input_dict.get("yoy_threshold_pct", 10))
        fuel_props_sheet = input_dict.get("fuel_props_sheet", "Fuel properties")
        flat_file_sheet = input_dict.get("flat_file_sheet", "Factors by Category")

        db_connection = input_dict.get("db_connection")
        dropdown_output_dir = input_dict.get("dropdown_output_dir")
        if dropdown_output_dir and not db_connection:
            logger.error("dropdown_output_dir needs db_connection")
            return _error("dropdown_output_dir needs db_connection")

        load_to_db = bool(input_dict.get("load_to_db", False))
        load_on_warning = bool(input_dict.get("load_on_warning", False))
        if load_to_db and not db_connection:
            logger.error("load_to_db needs db_connection")
            return _error("load_to_db needs db_connection")

        logger.info("GHG pipeline started: factor_year=%s, full_set_file=%s, flat_file=%s, transformed_file=%s, "
                    "dropdown_output_dir=%s, load_to_db=%s, db=%s", factor_year, full_set_file, flat_file,
                    transformed_file, dropdown_output_dir, load_to_db,
                    f"{db_connection.get('host')}/{db_connection.get('database', 'esgdb')}" if db_connection else None)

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
                logger.info("=" * 70)
                logger.info("STEP %d: %s", number, name)
                logger.info("=" * 70)
                step_started = time.perf_counter()
                step_result = json.loads(func(step_args))
                step_results.append({"step": number, "name": name, **step_result})
                logger.info("STEP %d finished: %s in %.1fs", number, step_result.get("status"),
                            time.perf_counter() - step_started)
                logger.debug("STEP %d result: %s", number, json.dumps(step_result, default=str))

                if step_result.get("status") not in ("success", "warning"):
                    logger.error("Step %d (%s) failed: %s", number, name, step_result.get("error"))
                    return _error(f"Step {number} ({name}) failed: {step_result.get('error')}")
                warnings += [f"Step {number}: {w}" for w in step_result.get("metadata", {}).get("warnings", [])]

        previous_year = None
        if db_connection:
            previous_year, previous_factors = read_previous_year_factors(db_connection, factor_year, previous_factor_year)
            if previous_year and len(previous_factors):
                logger.info("Comparing with FactorYear %s in GHGEmissionFactor (%d rows)",
                            previous_year, len(previous_factors))
                year_on_year = compare_with_previous_year(
                    transformed_file, previous_factors, previous_year, yoy_threshold_pct)
                logger.info("Year-on-year: %d rows in %s, %d rows now; %d group(s) flagged, "
                            "%d reference(s) removed, %d added", year_on_year["rows_previous"], previous_year,
                            year_on_year["rows_current"], len(year_on_year["flagged_groups"]),
                            len(year_on_year["removed_references"]), len(year_on_year["added_references"]))
                for g in year_on_year["flagged_groups"]:
                    logger.warning("Year-on-year flagged: %s / %s: %s -> %s (%s%%)", g["Scope"],
                                   g["Category Group"], g["previous"], g["current"], g["change_pct"])
                if year_on_year["removed_references"]:
                    logger.warning("Unique References removed since %s: %s", previous_year,
                                   year_on_year["removed_references"])
                if year_on_year["added_references"]:
                    logger.info("Unique References added since %s: %s", previous_year,
                                year_on_year["added_references"])
                if year_on_year["flagged_groups"]:
                    groups = [f"{g['Scope']} / {g['Category Group']} ({g['previous']} -> {g['current']})"
                              for g in year_on_year["flagged_groups"]]
                    warnings.append(f"Year-on-year row count change over {yoy_threshold_pct}% "
                                    f"against {previous_year}: {groups}")
                if year_on_year["removed_references"]:
                    warnings.append(
                        f"{len(year_on_year['removed_references'])} Unique References from {previous_year} "
                        f"are missing (listed in the log file)"
                    )
            else:
                which = f"FactorYear {previous_factor_year}" if previous_factor_year else f"any year before {factor_year}"
                warnings.append(f"No factors for {which} in GHGEmissionFactor: year-on-year check not run")

        if dropdown_output_dir:
            name = "Build Dropdown Staging CSVs"
            logger.info("=" * 70)
            logger.info("STEP 4: %s", name)
            logger.info("=" * 70)
            step_started = time.perf_counter()
            step_result = json.loads(build_dropdown_staging({
                "factor_year": factor_year,
                "transformed_file": transformed_file,
                "db_connection": db_connection,
                "output_dir": dropdown_output_dir,
                "previous_factor_year": previous_year,
            }))
            step_results.append({"step": 4, "name": name, **step_result})
            logger.info("STEP 4 finished: %s in %.1fs", step_result.get("status"), time.perf_counter() - step_started)
            logger.debug("STEP 4 result: %s", json.dumps(step_result, default=str))
            if step_result.get("status") not in ("success", "warning"):
                logger.error("Step 4 (%s) failed: %s", name, step_result.get("error"))
                return _error(f"Step 4 ({name}) failed: {step_result.get('error')}")
            warnings += [f"Step 4: {w}" for w in step_result.get("metadata", {}).get("warnings", [])
                         if not w.startswith("No factors for")]

        if load_to_db:
            name = "Load to esgdb"
            logger.info("=" * 70)
            logger.info("STEP 5: %s", name)
            logger.info("=" * 70)
            step_started = time.perf_counter()
            if warnings and not load_on_warning:
                logger.warning("Step 5 skipped: %d earlier warning(s) and load_on_warning is false", len(warnings))
                step_results.append({"step": 5, "name": name, "status": "skipped",
                                     "reason": "earlier warnings; review them or set load_on_warning"})
                warnings.append("Step 5: load to esgdb skipped because of the warnings above")
            else:
                dropdown_files = {}
                if dropdown_output_dir:
                    dropdown_files = {t: f for t, f in step_results[3]["result"]["files"].items() if t != "review"}
                step_result = json.loads(load_factor_files({
                    "db_connection": db_connection,
                    "factor_year": factor_year,
                    "transformed_file": transformed_file,
                    "dropdown_files": dropdown_files,
                    "session_id": input_dict.get("session_id"),
                    "created_by": input_dict.get("created_by"),
                    "deactivate_missing": input_dict.get("deactivate_missing", 0),
                }))
                step_results.append({"step": 5, "name": name, **step_result})
                logger.info("STEP 5 finished: %s in %.1fs", step_result.get("status"),
                            time.perf_counter() - step_started)
                logger.debug("STEP 5 result: %s", json.dumps(step_result, default=str))
                if step_result.get("status") not in ("success", "warning"):
                    logger.error("Step 5 (%s) failed: %s", name, step_result.get("error"))
                    return _error(f"Step 5 ({name}) failed: {step_result.get('error')}")
                warnings += [f"Step 5: {w}" for w in step_result.get("metadata", {}).get("warnings", [])]

        for w in warnings:
            logger.warning(w)
        logger.info("GHG pipeline finished: %s, %d warning(s), %.1fs", "warning" if warnings else "success",
                    len(warnings), time.perf_counter() - run_started)

        return json.dumps({
            "status": "warning" if warnings else "success",
            "transformed_factors_file": transformed_file,
            "warnings": warnings,
            "log_file": log_file_path(),
        })

    except Exception as e:
        logger.exception("GHG pipeline failed")
        return _error(f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    result = run_ghg_pipeline({
        "factor_year": 2026,
        "full_set_file": r"D:\Automation_Anywhere\Factor_Normalizer\Input\ghg-conversion-factors-2026-full-set.xlsx",
        "flat_file": r"D:\Automation_Anywhere\Factor_Normalizer\Input\ghg-conversion-factors-2026-flat-format-revised.xlsx",
        "transformed_file": r"D:\Automation_Anywhere\Factor_Normalizer\Output\2026_Factors_transformed.csv",
        "db_connection": {
            "host": "localhost",
            "port": 3306,
            "user": "aa.admin",
            "password": "<password>",
            "database": "esgdb",
        },
        "dropdown_output_dir": r"D:\Automation_Anywhere\Factor_Normalizer\Output\Dropdown Staging",
        "load_to_db": True,
        "created_by": "factor.normalizer",
        "log_dir": r"D:\Automation_Anywhere\Factor_Normalizer\Logs",
        "log_level": "INFO",
    })
    print(json.dumps(json.loads(result), indent=2))
