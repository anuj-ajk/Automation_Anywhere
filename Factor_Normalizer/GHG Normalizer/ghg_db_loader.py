import csv
import json
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import esg_db
from add_session_id import fill_csv_blanks
from ghg_logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class LoadSpec:
    staging_table: str
    columns: tuple  # (csv column, staging table column)


def _same(*cols) -> tuple:
    return tuple((c, c) for c in cols)


GHG_SPEC = LoadSpec("Staging_GHG", (
    ("Scope", "Scope"),
    ("Category Group", "Category_Group"),
    ("Category Name", "Category_Name"),
    ("Sub-Category", "Sub_Category"),
    ("Units", "Units"),
    ("Unique Reference", "Unique_Reference"),
    ("Conversion to tCO2e", "Conversion_To_TCO2e"),
    ("Conversion to kWh", "Conversion_To_kWh"),
))

# Keys = table names in ghg_dropdown_staging's result["files"]; order = load order.
DROPDOWN_SPECS = {
    "Staging_RefUniqueCode_OtherFuel": LoadSpec("Staging_RefUniqueCode_OtherFuel", _same(
        "Description", "Type", "MeasurementUnit", "ReferenceCode", "CodeInFactorYear", "ChangeType")),
    "Staging_RefUniqueCode_Transport": LoadSpec("Staging_RefUniqueCode_Transport", _same(
        "TransportCategory", "Vehicle", "Fuel", "MeasurementUnit", "VehicleClass", "ReferenceCode",
        "CodeInFactorYear", "ChangeType")),
    "Staging_Dropdown_OtherFuelMapping": LoadSpec("Staging_Dropdown_OtherFuelMapping", _same(
        "EmissionSource", "FuelName", "MeasurementUnitType", "CodeInFactorYear", "ChangeType", "SourceReference")),
    "Staging_Dropdown_TransportConversionMapping": LoadSpec("Staging_Dropdown_TransportConversionMapping", _same(
        "VehicleName", "FuelName", "MeasurementUnitType", "VehicleClass", "MeasurementCategory",
        "CodeInFactorYear", "ChangeType", "SourceReference")),
}

LOCK_NAME = "factor_normalizer_load_{}"


def _read_mapped(cleaned_csv: Path, spec: LoadSpec) -> tuple:
    """Rows of the cleaned CSV in staging-table column order, SessionId last."""
    with open(cleaned_csv, "r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader)]
        index = {name.lower(): i for i, name in enumerate(header)}
        wanted = [c for c, _ in spec.columns] + ["SessionId"]
        missing = [c for c in wanted if c.lower() not in index]
        if missing:
            raise ValueError(f"{cleaned_csv.name} is missing column(s) {missing} for {spec.staging_table}")
        positions = [index[c.lower()] for c in wanted]
        rows = [tuple(r[p] if p < len(r) else None for p in positions) for r in reader if any(r)]
    return [t for _, t in spec.columns] + ["SessionId"], rows


def _proc_message(conn, name: str, in_args: list) -> str:
    message = str((esg_db.call_proc(conn, name, in_args, 1) or [None])[0] or "")
    logger.info("%s returned: %s", name, message)
    if not message.strip().upper().startswith(("SUCCESS", "WARNING")):
        raise RuntimeError(f"{name} reported a failure: {message or 'no message returned'}")
    return message


def load_factor_files(input_dict: dict) -> str:
    """
    Load the transformed factors CSV and the dropdown staging CSVs into esgdb and
    run their stored procedures, the way SECR_Python loads its staging tables:
    each CSV gets blanks filled with "NA" and a SessionId column (add_session_id),
    earlier rows of that SessionId are deleted from the staging table, the rows
    are inserted in chunks, then the procedure is called and its p_Message checked.

      transformed_file -> Staging_GHG -> LoadGHGData(SessionId, CreatedBy, 'DESNZ - <year>', FactorYear)
      dropdown_files   -> Staging_RefUniqueCode_* / Staging_Dropdown_*
                       -> LoadFactorDropdowns(SessionId, CreatedBy, FactorYear, DeactivateMissing)

    Args:
        input_dict (dict): Parameters:
            - db_connection: esgdb connection dict (host, user, password; optional
              port, database, connect_timeout) (required)
            - factor_year: Emission factor year, e.g. 2026 (required)
            - transformed_file: Transformed factors CSV to load into Staging_GHG (optional)
            - dropdown_files: {staging table name: CSV path} from build_dropdown_staging (optional)
            - session_id: SessionId for the staging rows (default today as ddMMyyyy)
            - created_by: CreatedBy passed to the procedures (default "FactorNormalizer")
            - deactivate_missing: 1 to set IsActive = 0 on dropdown rows whose code is
              not in this year's factors (default 0)
            - chunk_size: Rows per INSERT batch (default 1000)
            - lock_timeout_seconds: Wait for another load of the same table (default 900)

    Returns:
        str: JSON string with status, rows loaded per staging table and procedure messages
    """
    try:
        db_connection = input_dict.get("db_connection")
        missing = [k for k in ("db_connection", "factor_year") if not input_dict.get(k)]
        missing += [f"db_connection.{k}" for k in esg_db.missing_connection_keys(db_connection)] if db_connection else []
        if missing:
            logger.error("input_dict is missing required keys: %s", missing)
            return json.dumps({"status": "error", "error": f"input_dict is missing required keys: {missing}"})

        factor_year = int(input_dict["factor_year"])
        transformed_file = input_dict.get("transformed_file")
        dropdown_files = input_dict.get("dropdown_files") or {}
        session_id = str(input_dict.get("session_id") or date.today().strftime("%d%m%Y"))
        created_by = input_dict.get("created_by") or "FactorNormalizer"
        deactivate_missing = int(input_dict.get("deactivate_missing", 0))
        chunk_size = int(input_dict.get("chunk_size", 1000))
        lock_timeout = int(input_dict.get("lock_timeout_seconds", 900))

        unknown = [t for t in dropdown_files if t not in DROPDOWN_SPECS]
        if unknown:
            return json.dumps({"status": "error", "error": f"Unknown dropdown staging tables: {unknown}"})
        absent = [t for t in DROPDOWN_SPECS if dropdown_files and t not in dropdown_files]
        if absent:
            return json.dumps({"status": "error", "error": f"dropdown_files is missing: {absent}"})
        if not transformed_file and not dropdown_files:
            return json.dumps({"status": "error", "error": "Nothing to load: give transformed_file and/or dropdown_files"})
        if len(session_id) > 10:
            return json.dumps({"status": "error", "error": f"session_id longer than 10 characters: {session_id}"})

        logger.info("Loading factor year %s to esgdb: SessionId %s, transformed_file=%s, dropdown tables=%s",
                    factor_year, session_id, transformed_file, list(dropdown_files))
        jobs = ([(GHG_SPEC, transformed_file)] if transformed_file else []) + \
               [(DROPDOWN_SPECS[t], dropdown_files[t]) for t in DROPDOWN_SPECS if t in dropdown_files]

        loaded, messages = {}, {}
        with tempfile.TemporaryDirectory(prefix="factor_load_", ignore_cleanup_errors=True) as temp_dir:
            prepared = []
            for spec, source in jobs:
                cleaned = Path(temp_dir) / f"{spec.staging_table}.csv"
                fill = json.loads(fill_csv_blanks({
                    "input_file": str(source),
                    "output_file": str(cleaned),
                    "fill_value": "NA",
                    "session_id": session_id,
                }))
                if fill.get("status") != "success":
                    raise RuntimeError(f"add_session_id failed for {source}: {fill.get('error')}")
                prepared.append((spec, *_read_mapped(cleaned, spec)))

            conn = esg_db.connect(db_connection)
            try:
                def load(spec, columns, rows):
                    esg_db.delete_staging_rows(conn, spec.staging_table, session_id)
                    loaded[spec.staging_table] = esg_db.bulk_insert(conn, spec.staging_table, columns, rows, chunk_size)
                    logger.info("%s: %d row(s) inserted (SessionId %s)", spec.staging_table,
                                loaded[spec.staging_table], session_id)

                ghg = [p for p in prepared if p[0] is GHG_SPEC]
                if ghg:
                    with esg_db.named_lock(conn, LOCK_NAME.format(GHG_SPEC.staging_table), lock_timeout):
                        load(*ghg[0])
                        messages["LoadGHGData"] = _proc_message(
                            conn, "LoadGHGData", [session_id, created_by, f"DESNZ - {factor_year}", factor_year])

                dropdowns = [p for p in prepared if p[0] is not GHG_SPEC]
                if dropdowns:
                    with esg_db.named_lock(conn, LOCK_NAME.format("dropdowns"), lock_timeout):
                        for item in dropdowns:
                            load(*item)
                        messages["LoadFactorDropdowns"] = _proc_message(
                            conn, "LoadFactorDropdowns", [session_id, created_by, factor_year, deactivate_missing])
            finally:
                conn.close()

        warnings = [f"{name}: {msg}" for name, msg in messages.items() if msg.strip().upper().startswith("WARNING")]
        for w in warnings:
            logger.warning(w)
        return json.dumps({
            "status": "warning" if warnings else "success",
            "result": {"session_id": session_id, "rows_loaded": loaded, "procedure_messages": messages},
            "metadata": {"warnings": warnings},
        })

    except Exception as e:
        logger.exception("Load to esgdb failed")
        return json.dumps({"status": "error", "error": str(e), "error_type": type(e).__name__})


if __name__ == "__main__":
    result = load_factor_files({
        "db_connection": {
            "host": "localhost",
            "port": 3306,
            "user": "aa.admin",
            "password": "<password>",
            "database": "esgdb",
        },
        "factor_year": 2026,
        "transformed_file": r"D:\Automation_Anywhere\Factor_Normalizer\Output\2026_Factors_transformed.csv",
        "dropdown_files": {
            t: rf"D:\Automation_Anywhere\Factor_Normalizer\Output\Dropdown Staging\{t}_2026.csv"
            for t in DROPDOWN_SPECS
        },
        "created_by": "factor.normalizer",
    })
    print(json.dumps(json.loads(result), indent=2))
