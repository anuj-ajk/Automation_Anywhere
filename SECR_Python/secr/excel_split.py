"""Split a workbook into one workbook per sheet (port of ST_SplitSheetsAndCreateIndividualExcel)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Collection

SPLITTABLE_EXTENSIONS = {".xlsx", ".xlsm"}
# Sheets whose name contains one of these words (any case) are not data and are skipped. Default for
# run.skip_sheet_keywords in config.yaml; the bot used "instructions", so a sheet named "Instruction" got through.
# "=word" matches the whole name only: "=list" skips "List" but not a data sheet such as "Site List".
SKIP_SHEET_KEYWORDS = ("instruction", "start", "lookup", "comparison", "original", "qa action", "=list", "=lists")


@dataclass
class SheetResult:
    sheet_name: str
    file_path: Path | None
    error: str | None = None
    # No data: the sheet / CSV has no row with a value below its first (header) row. It is not sent to the AI.
    empty: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None


class SplitError(Exception):
    pass


def _has_value(row) -> bool:
    return any(v is not None and str(v).strip() != "" for v in row)


def _csv_has_data(path: Path) -> bool:
    """True when the CSV has a non-blank line after its first non-blank (header) line."""
    import csv

    try:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            seen = 0
            for row in csv.reader(fh):
                if _has_value(row):
                    seen += 1
                    if seen > 1:
                        return True
    except Exception:  # unreadable here: let the AI agent decide, as before
        return True
    return False


def _safe_name(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).rstrip() or "Sheet"


from .logging_setup import module_logger  # noqa: E402

LOG = module_logger(__name__)


def _matches_keyword(sheet_name: str, keyword: str) -> bool:
    """keyword (lower case): "=word" = the whole sheet name, otherwise the name contains it."""
    name = sheet_name.strip().lower()
    if keyword.startswith("="):
        return name == keyword[1:].strip()
    return keyword in name


def split_workbook(source_file: Path, output_dir: Path, prefix: str = "Sheet_",
                   skip: Collection[str] = (), skip_keywords: Collection[str] | None = None) -> list[SheetResult]:
    """Return one result per data sheet.

    Non-Excel files (e.g. CSV) are passed through unchanged as a single result.
    ``skip``: sheet names already completed in an earlier run; they are not split again. When every data
    sheet is in ``skip`` the result is an empty list.
    ``skip_keywords``: sheets whose name contains one of them (any case) are skipped; None = SKIP_SHEET_KEYWORDS.
    "=word" skips only a sheet with exactly that name.
    Raises SplitError when the workbook cannot be opened or no sheet could be split.
    """
    skip = set(skip or ())
    keywords = [k.lower() for k in (SKIP_SHEET_KEYWORDS if skip_keywords is None else skip_keywords) if k]
    if source_file.suffix.lower() not in SPLITTABLE_EXTENSIONS:
        if source_file.name in skip:
            LOG.info("%s was already completed in an earlier run; skipped", source_file.name)
            return []
        if source_file.suffix.lower() == ".csv" and not _csv_has_data(source_file):
            LOG.warning("%s has no data rows (empty or header only); not sent to the AI", source_file.name)
            return [SheetResult(sheet_name=source_file.name, file_path=None, empty=True)]
        LOG.info("%s is not an Excel workbook; sent to the AI as it is", source_file.name)
        return [SheetResult(sheet_name=source_file.name, file_path=source_file)]

    from openpyxl import Workbook, load_workbook

    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        source_wb = load_workbook(source_file, read_only=True, data_only=True, keep_links=False)
    except Exception as exc:
        raise SplitError(f"Cannot open workbook {source_file.name}: {exc}") from exc
    LOG.info("Workbook %s has %d sheet(s): %s", source_file.name, len(source_wb.sheetnames),
             ", ".join(source_wb.sheetnames))

    results: list[SheetResult] = []
    used_names: set[str] = set()
    already_done: list[str] = []
    try:
        for sheet_name in source_wb.sheetnames:
            matched = next((k for k in keywords if _matches_keyword(sheet_name, k)), None)
            if matched:
                LOG.info("Sheet '%s' skipped (name matches '%s', see run.skip_sheet_keywords)", sheet_name, matched)
                continue
            if sheet_name in skip:
                already_done.append(sheet_name)
                continue
            try:
                target_wb = Workbook(write_only=True)
                target_sheet = target_wb.create_sheet(title=sheet_name[:31])
                n_rows = 0
                n_filled = 0  # rows with at least one value
                for row in source_wb[sheet_name].iter_rows(values_only=True):
                    target_sheet.append(row)
                    n_rows += 1
                    if _has_value(row):
                        n_filled += 1
                if n_filled <= 1:  # nothing, or only a header row
                    LOG.warning("Sheet '%s' has no data rows (%s); not sent to the AI", sheet_name,
                                "empty" if n_filled == 0 else "header only")
                    results.append(SheetResult(sheet_name=sheet_name, file_path=None, empty=True))
                    continue

                base = _safe_name(sheet_name)
                name, n = base, 1
                while name.lower() in used_names:  # two sheets can map to the same safe name
                    n += 1
                    name = f"{base}_{n}"
                used_names.add(name.lower())

                out = output_dir / f"{prefix}{name}.xlsx"
                target_wb.save(out)
                results.append(SheetResult(sheet_name=sheet_name, file_path=out))
                LOG.info("Sheet '%s' -> %s (%d row(s))", sheet_name, out.name, n_rows)
            except Exception as exc:  # one bad sheet does not fail the file
                LOG.warning("Sheet '%s' could not be split: %s", sheet_name, exc)
                results.append(SheetResult(sheet_name=sheet_name, file_path=None, error=str(exc)))
    finally:
        source_wb.close()

    if already_done:
        LOG.info("%d sheet(s) already completed in an earlier run, not split again: %s", len(already_done),
                 ", ".join(already_done))
    if not results:
        if already_done:
            return []
        raise SplitError(f"Workbook {source_file.name} has no data sheets")
    if not any(r.ok for r in results) and not already_done:
        last = results[-1]
        raise SplitError(
            f"All sheets failed to split for {source_file.name}. Last sheet error: {last.sheet_name} - {last.error}"
        )
    return results
