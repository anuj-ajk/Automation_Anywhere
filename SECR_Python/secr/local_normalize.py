"""Recognise and normalize a file in Python (no AI): S3 download or a local file -> category CSVs.

    result = recognize_and_normalize("uploads/42/portfolio.xlsx", out_dir, storage=s3)   # from S3
    result = recognize_and_normalize(r"D:\\data\\portfolio.xlsx", out_dir, local_file=True)  # testing: no S3

``local_file=True`` skips the S3 download entirely (no bucket, no AWS credentials needed): ``source`` is a
path on this machine. Every sheet is recognised (``templates.detect_file``); the sheets of a category that
has a Python normalizer (Portfolio for now) are normalized together into one
``<Category>_ESG_Normalized_Data_YYYYMMDD_HHMMSS.csv`` with the error columns, ready for the staging load.
Sheets of other categories are reported as recognised but are left to the AI agent.
"""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from . import portfolio
from . import templates as tp
from .logging_setup import module_logger
from .paths import short_name

LOG = module_logger(__name__)


@dataclass(frozen=True)
class Normalizer:
    columns: tuple[str, ...]
    record_fields: tuple[str, ...]          # a source row is a record when one of these has a value
    run: Callable[..., list[dict[str, str]]]


# Categories that Python normalizes itself. Others are recognised but stay with the AI agent.
NORMALIZERS: dict[str, Normalizer] = {
    tp.PORTFOLIO: Normalizer(portfolio.OUTPUT_COLUMNS, portfolio.RECORD_FIELDS, portfolio.normalize_portfolio),
}


@dataclass
class CategoryOutput:
    category: str
    csv_path: Path
    sheets: list[str]
    records_in: int
    rows_out: int
    rows_with_errors: int

    def summary(self) -> dict[str, Any]:
        return {"category": self.category, "csv": str(self.csv_path), "sheets": self.sheets,
                "records_in": self.records_in, "rows_out": self.rows_out,
                "rows_with_errors": self.rows_with_errors, "rows_valid": self.rows_out - self.rows_with_errors}


@dataclass
class NormalizationResult:
    source: str
    local_path: Path
    local_file: bool
    detections: list[tp.SheetDetection] = field(default_factory=list)
    outputs: dict[str, CategoryOutput] = field(default_factory=dict)

    @property
    def left_for_ai(self) -> list[tp.SheetDetection]:
        """Recognised (or unrecognised) data sheets that Python did not normalize."""
        done = {s for o in self.outputs.values() for s in o.sheets}
        return [d for d in self.detections if not d.skipped and d.sheet_name not in done]

    def summary(self) -> dict[str, Any]:
        return {"source": self.source, "local_path": str(self.local_path), "local_file": self.local_file,
                "sheets": [d.summary() for d in self.detections],
                "outputs": {k: o.summary() for k, o in self.outputs.items()},
                "left_for_ai": [d.sheet_name for d in self.left_for_ai]}


def fetch_source(source: str | Path, work_dir: Path, *, local_file: bool = False, storage=None) -> Path:
    """The file to work on: ``source`` itself when ``local_file``, else downloaded from S3 into ``work_dir``."""
    if local_file:
        path = Path(source).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Local file not found: {path}")
        LOG.info("Local file mode: S3 download skipped, using %s", path)
        return path
    if storage is None:
        raise ValueError("An S3 storage is needed to download the file (or set local_file=True)")
    name = short_name(Path(str(source).split("?")[0]).name or "file.xlsx")
    return storage.download(str(source), Path(work_dir) / "src" / name)


def recognize_and_normalize(source: str | Path, output_dir: str | Path, *, local_file: bool = False,
                            storage=None, categories: Iterable[str] | None = None,
                            timestamp: dt.datetime | None = None,
                            consolidate_sites: bool = True) -> NormalizationResult:
    """Download (or take the local file), recognise every sheet and write one CSV per normalized category.

    ``categories``: categories to normalize in Python (default: every one in ``NORMALIZERS``).
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = fetch_source(source, output_dir, local_file=local_file, storage=storage)
    result = NormalizationResult(str(source), path, local_file)
    wanted = [c for c in (categories or NORMALIZERS) if c in NORMALIZERS]

    detected = tp.detect_file(path)
    result.detections = [d for d, _ in detected]
    stamp = (timestamp or dt.datetime.now()).strftime("%Y%m%d_%H%M%S")
    for category in wanted:
        sheets = [(d, s) for d, s in detected if d.category == category]
        if not sheets:
            continue
        out = normalize_sheets(category, sheets,
                               output_dir / f"{tp.CATEGORY_FILE_NAMES[category]}_ESG_Normalized_Data_{stamp}.csv",
                               consolidate_sites=consolidate_sites)
        result.outputs[category] = out
    if not result.outputs:
        LOG.info("%s: no sheet of a Python-normalized category (%s)", path.name, ", ".join(wanted) or "none")
    return result


def normalize_sheets(category: str, sheets: list[tuple[tp.SheetDetection, tp.SheetData]], csv_path: Path,
                     consolidate_sites: bool = True) -> CategoryOutput:
    """Normalize the sheets of one category together (one CSV per category, rows merged across sheets)."""
    normalizer = NORMALIZERS[category]
    records: list[dict[str, Any]] = []
    uncertain = False
    for det, sheet in sheets:
        recs = tp.records(det, sheet, normalizer.record_fields)
        for r in recs:
            r["_sheet"] = sheet.name
        records.extend(recs)
        uncertain = uncertain or not det.confident
        LOG.info("Sheet '%s': %d %s record(s) from row %d on", sheet.name, len(recs), category, det.header_row + 1)
    rows = normalizer.run(records, uncertain_category=uncertain, consolidate_sites=consolidate_sites)
    write_csv(csv_path, normalizer.columns, rows)
    with_errors = sum(1 for r in rows if r.get("Error_Code"))
    LOG.info("%s: %d record(s) in -> %d row(s) out (%d with errors) -> %s", category, len(records), len(rows),
             with_errors, csv_path.name)
    return CategoryOutput(category, csv_path, [d.sheet_name for d, _ in sheets], len(records), len(rows),
                          with_errors)


def write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path
