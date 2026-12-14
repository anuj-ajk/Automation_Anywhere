import json
import re
from pathlib import Path

import pandas as pd

import esg_db
from ghg_logging import get_logger

logger = get_logger(__name__)

OTHER_FUEL_GROUPS = {
    "Other_Fuel",
    "Other_Biofuel",
    "Other_(LPG)",
    "Other_(CNG)",
    "Other_(LNG)",
    "Other_(Other Petroleum Gases)",
}
FUEL_UNIT_TO_MEASUREMENT = {
    "tonnes": ["Weight: tonnes", "Weight: kg"],
    "litres": ["Volume: litres"],
}
REFRIGERANT_GROUP = "Other_Refrigerant"
REFRIGERANT_MEASUREMENT = "Weight - kg"
NULL = ""

CURRENT_TABLE_QUERIES = {
    "RefOtherFuelUniqueCode":
        "SELECT `Description`, `Type`, `MeasurementUnit`, `ReferenceCode` "
        "FROM `RefOtherFuelUniqueCode` WHERE `IsDeleted` = 0 ORDER BY `ID`",
    "RefTransportUniqueCode":
        "SELECT `TransportCategory`, `Vehicle`, `Fuel`, `MeasurementUnit`, `VehicleClass`, `ReferenceCode` "
        "FROM `RefTransportUniqueCode` WHERE `IsDeleted` = 0 ORDER BY `ID`",
    "DropdownOtherFuelMapping":
        "SELECT `EmissionSource`, `FuelName`, `MeasurementUnitType`, `SourceReference` "
        "FROM `DropdownOtherFuelMapping` WHERE `IsDeleted` = 0 ORDER BY `Id`",
    "DropdownTransportConversionMapping":
        "SELECT `VehicleName`, `FuelName`, `MeasurementUnitType`, `VehicleClass`, `MeasurementCategory`, "
        "`SourceReference` FROM `DropdownTransportConversionMapping` WHERE `IsDeleted` = 0 ORDER BY `Id`",
}
def read_current_tables(db_connection: dict) -> dict:
    """
    Read the live (not deleted) rows of the reference and dropdown tables from
    esgdb, SELECT only. db_connection: see esg_db.connect.
    """
    conn = esg_db.connect(db_connection)
    try:
        tables = {}
        for table, sql in CURRENT_TABLE_QUERIES.items():
            columns = sql.split("SELECT ", 1)[1].split(" FROM", 1)[0].replace("`", "").split(", ")
            tables[table] = pd.DataFrame(esg_db.query(conn, sql), columns=columns)
            logger.debug("Read %d row(s) from %s", len(tables[table]), table)
        return tables
    finally:
        conn.close()


def _norm(value) -> str:
    """Normalise labels so Ref (Volume_litres_diesel, n/a) and Dropdown (Volume litres: diesel, n\\a) spellings meet."""
    text = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)
    text = text.replace("n\\a", "n/a").replace("_", " ").replace(":", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


def _code_flag(codes: set, year_codes: set):
    return NULL if not codes else int(bool(codes & year_codes))


def _change_type(flag) -> str:
    return "code_missing" if flag == 0 else "existing"


def _code_unit(code: str) -> str:
    return str(code).rsplit("_", 1)[-1]


NOT_SELECTABLE = "not selectable"
NOT_OFFERED = "not offered"
AMBIGUOUS = "needs a choice"


def _review_reason(group: str, units: str, code: str, used_units: set) -> tuple:
    """
    Why a new code got no dropdown row, as (kind, text). Only AMBIGUOUS needs a person;
    the others are expected and are written to the review file for reference only.
    """
    if _code_unit(code) not in used_units:
        return NOT_SELECTABLE, f"no dropdown option uses {units} codes (_{_code_unit(code)})"
    if group in OTHER_FUEL_GROUPS and units == "kg":
        return NOT_SELECTABLE, "fuel weights in kg are calculated with the tonnes code"
    if group in OTHER_FUEL_GROUPS and units in FUEL_UNIT_TO_MEASUREMENT:
        return AMBIGUOUS, "more than one new code for this fuel and unit: choose the one the dropdown uses"
    return NOT_OFFERED, "the dropdowns offer no option for this vehicle / fuel / unit"


def build_dropdown_staging(input_dict: dict) -> str:
    """
    Build the Staging_RefUniqueCode_* and Staging_Dropdown_* CSV files for one
    factor year from the transformed factors CSV and the current rows of the
    reference and dropdown tables in esgdb.
    Automation Anywhere inserts them into the staging tables with a SessionId and
    calls LoadFactorDropdowns(SessionId, CreatedBy, FactorYear, DeactivateMissing)
    (Calculation/Database: tables/Staging_*.sql, sps/LoadFactorDropdowns.sql).

    Every current Ref / Dropdown row is written with CodeInFactorYear (1 / 0 /
    empty when the row has no code) and ChangeType "existing" or "code_missing".
    Codes that are new this year (not in the previous factor year in
    GHGEmissionFactor and not in any Ref
    table) are added as ChangeType "new" when a rule can label them (refrigerants;
    other fuels in tonnes or litres); everything else new goes to the review file
    with a Kind and Reason:
      - "not selectable": the unit is never used by a dropdown (km, tonne.km,
        kWh (Net CV) codes; fuel kg, which is calculated with the tonnes code)
      - "not offered": the dropdowns have no option for it today (HGV laden
        levels other than average, fuels in kWh / GJ, ...); adding one is a
        change to what users can pick, not part of the yearly load
      - "needs a choice": a new fuel has several codes for tonnes or litres, so
        the rule can't tell which one its dropdown row should use
    Only "needs a choice" rows, and existing rows whose code is gone this year
    (unless deactivate_missing is 1, which deactivates them), are warnings.

    Args:
        input_dict (dict): Parameters:
            - factor_year: Emission factor year, e.g. 2026 (required)
            - transformed_file: This year's transformed factors CSV (required)
            - db_connection: esgdb connection, a dict with host, user, password
              (required) and port (default 3306), database (default "esgdb")
            - output_dir: Folder to write the staging CSVs to (required)
            - previous_factor_year: Factor year in GHGEmissionFactor to compare with
              (default: the latest FactorYear below factor_year); with no
              previous year in esgdb no codes are treated as new (optional)
            - source_reference: SourceReference for new rows (default "DESNZ - <year>")
            - deactivate_missing: 1 when the load will deactivate rows whose code is
              not in this year's factors; those rows are then not a warning (default 0)

    Returns:
        str: JSON string with status, the files written and row counts
    """
    try:
        missing = [k for k in ("factor_year", "transformed_file", "db_connection", "output_dir") if not input_dict.get(k)]
        if missing:
            logger.error("input_dict is missing required keys: %s", missing)
            return json.dumps({"status": "error", "error": f"input_dict is missing required keys: {missing}"})
        db_connection = input_dict["db_connection"]
        if not isinstance(db_connection, dict):
            return json.dumps({"status": "error", "error": "db_connection must be a dict"})
        missing = esg_db.missing_connection_keys(db_connection)
        if missing:
            logger.error("db_connection is missing required keys: %s", missing)
            return json.dumps({"status": "error", "error": f"db_connection is missing required keys: {missing}"})

        year = int(input_dict["factor_year"])
        output_dir = Path(input_dict["output_dir"])
        logger.info("Building dropdown staging CSVs for %s in %s", year, output_dir)
        previous_year, previous_factors = esg_db.read_previous_year_factors(
            db_connection, year, input_dict.get("previous_factor_year"))
        source_reference = input_dict.get("source_reference", f"DESNZ - {year}")
        output_dir.mkdir(parents=True, exist_ok=True)

        factors = pd.read_csv(input_dict["transformed_file"])
        year_codes = set(factors["Unique Reference"].astype(str))

        current = read_current_tables(db_connection)
        ref_other = current["RefOtherFuelUniqueCode"]
        ref_transport = current["RefTransportUniqueCode"]
        drop_other = current["DropdownOtherFuelMapping"]
        drop_transport = current["DropdownTransportConversionMapping"]

        # ---- Ref tables: current rows ------------------------------------------------
        ref_other_cols = ["Description", "Type", "MeasurementUnit", "ReferenceCode"]
        stg_ref_other = ref_other[ref_other_cols].copy()
        stg_ref_other["CodeInFactorYear"] = stg_ref_other["ReferenceCode"].map(
            lambda c: _code_flag({c} if c else set(), year_codes))

        ref_transport_cols = ["TransportCategory", "Vehicle", "Fuel", "MeasurementUnit", "VehicleClass", "ReferenceCode"]
        stg_ref_transport = ref_transport[ref_transport_cols].copy()
        stg_ref_transport["CodeInFactorYear"] = stg_ref_transport["ReferenceCode"].map(
            lambda c: _code_flag({c} if c else set(), year_codes))

        # ---- Dropdown tables: current rows, flagged through their Ref rows -----------
        other_codes = {}
        for r in ref_other.itertuples():
            other_codes.setdefault((_norm(r.Description), _norm(r.Type), _norm(r.MeasurementUnit)), set()).add(r.ReferenceCode)
        stg_drop_other = drop_other[["EmissionSource", "FuelName", "MeasurementUnitType"]].copy()
        stg_drop_other["CodeInFactorYear"] = [
            _code_flag(other_codes.get((_norm(a), _norm(b), _norm(c)), set()), year_codes)
            for a, b, c in stg_drop_other.itertuples(index=False)
        ]
        stg_drop_other["SourceReference"] = drop_other["SourceReference"]

        transport_codes = {}
        for r in ref_transport.itertuples():
            key = (_norm(r.Vehicle), _norm(r.Fuel), _norm(r.MeasurementUnit), _norm(r.VehicleClass))
            transport_codes.setdefault(key, set()).add(r.ReferenceCode)
        stg_drop_transport = drop_transport[
            ["VehicleName", "FuelName", "MeasurementUnitType", "VehicleClass", "MeasurementCategory"]].copy()
        stg_drop_transport["CodeInFactorYear"] = [
            _code_flag(transport_codes.get((_norm(a), _norm(b), _norm(c), _norm(d)), set()), year_codes)
            for a, b, c, d, _ in stg_drop_transport.itertuples(index=False)
        ]
        stg_drop_transport["SourceReference"] = drop_transport["SourceReference"]

        for df in (stg_ref_other, stg_ref_transport, stg_drop_other, stg_drop_transport):
            df["ChangeType"] = df["CodeInFactorYear"].map(_change_type)

        # ---- New codes this year -------------------------------------------------------
        new_ref_other, new_drop_other, review = [], [], []
        if previous_year and len(previous_factors):
            previous_codes = set(previous_factors["Unique Reference"].dropna().astype(str))
            known_codes = set(ref_other["ReferenceCode"]) | set(ref_transport["ReferenceCode"])
            new_rows = factors[~factors["Unique Reference"].isin(previous_codes | known_codes)]
            used_units = {_code_unit(c) for c in known_codes if c}

            fuel_name_counts = new_rows.groupby(["Category Group", "Category Name", "Units"]).size()
            for r in new_rows.itertuples(index=False):
                group, name, units, code = r[1], r[2], str(r[4]), r[5]
                labels = None
                if group == REFRIGERANT_GROUP:
                    labels = ("Refrigerant", [REFRIGERANT_MEASUREMENT])
                elif group in OTHER_FUEL_GROUPS and units in FUEL_UNIT_TO_MEASUREMENT \
                        and fuel_name_counts[(group, name, units)] == 1:
                    labels = ("Fuel", FUEL_UNIT_TO_MEASUREMENT[units])

                if labels is None:
                    kind, reason = _review_reason(group, units, code, used_units)
                    review.append({**dict(zip(factors.columns, r)), "Kind": kind, "Reason": reason})
                    continue
                source, measurements = labels
                for measurement in measurements:
                    new_ref_other.append({"Description": source, "Type": name, "MeasurementUnit": measurement,
                                          "ReferenceCode": code, "CodeInFactorYear": 1, "ChangeType": "new"})
                    new_drop_other.append({"EmissionSource": source, "FuelName": name, "MeasurementUnitType": measurement,
                                           "CodeInFactorYear": 1, "SourceReference": source_reference,
                                           "ChangeType": "new"})

        if new_ref_other:
            stg_ref_other = pd.concat([stg_ref_other, pd.DataFrame(new_ref_other)], ignore_index=True)
            new_drop = pd.DataFrame(new_drop_other)
            existing_keys = set(map(tuple, stg_drop_other[["EmissionSource", "FuelName", "MeasurementUnitType"]]
                                    .apply(lambda col: col.map(_norm)).values))
            new_drop = new_drop[[(_norm(a), _norm(b), _norm(c)) not in existing_keys
                                 for a, b, c in new_drop[["EmissionSource", "FuelName", "MeasurementUnitType"]]
                                 .itertuples(index=False)]]
            stg_drop_other = pd.concat([stg_drop_other, new_drop], ignore_index=True)

        # ---- Write ---------------------------------------------------------------------
        files = {}
        outputs = {
            "Staging_RefUniqueCode_OtherFuel": (stg_ref_other, ref_other_cols + ["CodeInFactorYear", "ChangeType"]),
            "Staging_RefUniqueCode_Transport": (stg_ref_transport, ref_transport_cols + ["CodeInFactorYear", "ChangeType"]),
            "Staging_Dropdown_OtherFuelMapping": (
                stg_drop_other,
                ["EmissionSource", "FuelName", "MeasurementUnitType", "CodeInFactorYear", "ChangeType", "SourceReference"]),
            "Staging_Dropdown_TransportConversionMapping": (
                stg_drop_transport,
                ["VehicleName", "FuelName", "MeasurementUnitType", "VehicleClass", "MeasurementCategory",
                 "CodeInFactorYear", "ChangeType", "SourceReference"]),
        }
        counts = {}
        for table, (df, cols) in outputs.items():
            out = df[cols].copy()
            path = output_dir / f"{table}_{year}.csv"
            out.to_csv(path, index=False, na_rep=NULL, encoding="utf-8", lineterminator="\n")
            files[table] = str(path)
            counts[table] = out["ChangeType"].value_counts().to_dict()
            logger.info("%s: %d row(s) %s -> %s", table, len(out), counts[table], path)

        review_path = output_dir / f"Dropdown_Review_{year}.csv"
        review_df = pd.DataFrame(review, columns=list(factors.columns) + ["Kind", "Reason"])
        review_df.to_csv(review_path, index=False, encoding="utf-8", lineterminator="\n")
        files["review"] = str(review_path)
        review_counts = review_df.groupby(["Kind", "Reason"]).size()
        logger.info("New codes without a dropdown row: %d -> %s", len(review_df), review_path)
        for (kind, reason), n in review_counts.items():
            logger.info("  %4d %s: %s", n, kind, reason)

        warnings = []
        ambiguous = int((review_df["Kind"] == AMBIGUOUS).sum())
        if ambiguous:
            warnings.append(f"{ambiguous} new fuel codes need a choice of which code the dropdown uses "
                            f"(Kind '{AMBIGUOUS}' in {review_path.name})")
        missing_codes = sum(c.get("code_missing", 0) for c in counts.values())
        if missing_codes:
            message = f"{missing_codes} existing dropdown/ref rows point at codes not in the {year} factors"
            if int(input_dict.get("deactivate_missing", 0)):
                logger.info("%s; the load deactivates them (deactivate_missing = 1)", message)
            else:
                warnings.append(f"{message}; set deactivate_missing to 1 to deactivate them on load")
        if not previous_year or not len(previous_factors):
            which = f"FactorYear {previous_year}" if previous_year else f"any year before {year}"
            logger.info("No factors for %s in GHGEmissionFactor: new codes were not detected", which)

        for w in warnings:
            logger.warning(w)
        return json.dumps({
            "status": "warning" if warnings else "success",
            "result": {"files": files, "row_counts": counts, "new_codes_without_dropdown": len(review_df),
                       "new_codes_needing_a_choice": ambiguous,
                       "previous_factor_year": previous_year},
            "metadata": {"warnings": warnings},
        }, default=str)

    except Exception as e:
        logger.exception("Build dropdown staging failed")
        return json.dumps({"status": "error", "error": str(e), "error_type": type(e).__name__})


if __name__ == "__main__":
    result = build_dropdown_staging({
        "factor_year": 2026,
        "transformed_file": r"D:\Automation_Anywhere\Factor_Normalizer\Output\2026_Factors_transformed.csv",
        "db_connection": {
            "host": "localhost",
            "port": 3306,
            "user": "aa.admin",
            "password": "<password>",
            "database": "esgdb",
        },
        "output_dir": r"D:\Automation_Anywhere\Factor_Normalizer\Output\Dropdown Staging",
    })
    print(json.dumps(json.loads(result), indent=2))
