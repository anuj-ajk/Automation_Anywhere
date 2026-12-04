"""Split a workbook into one workbook per sheet (port of ST_SplitSheetsAndCreateIndividualExcel)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Collection

SPLITTABLE_EXTENSIONS = {".xlsx", ".xlsm"}
# Sheets whose name contains one of these words are not data and are skipped (same list as the bot).
SKIP_SHEET_KEYWORDS = ("instructions", "start", "lookup", "comparison", "original", "qa action")


@dataclass
class SheetResult:
    sheet_name: str
    file_path: Path | None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


class SplitError(Exception):
    pass


def _safe_name(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).rstrip() or "Sheet"


from .logging_setup import module_logger  # noqa: E402

LOG = module_logger(__name__)


def split_workbook(source_file: Path, output_dir: Path, prefix: str = "Sheet_",
                   skip: Collection[str] = ()) -> list[SheetResult]:
    """Return one result per data sheet.

    Non-Excel files (e.g. CSV) are passed through unchanged as a single result.
    ``skip``: sheet names already completed in an earlier run; they are not split again. When every data
    sheet is in ``skip`` the result is an empty list.
    Raises SplitError when the workbook cannot be opened or no sheet could be split.
    """
    skip = set(skip or ())
    if source_file.suffix.lower() not in SPLITTABLE_EXTENSIONS:
        if source_file.name in skip:
            LOG.info("%s was already completed in an earlier run; skipped", source_file.name)
            return []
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
            if any(k in sheet_name.lower() for k in SKIP_SHEET_KEYWORDS):
                LOG.info("Sheet '%s' skipped (instruction / lookup sheet)", sheet_name)
                continue
            if sheet_name in skip:
                already_done.append(sheet_name)
                continue
            try:
                target_wb = Workbook(write_only=True)
                target_sheet = target_wb.create_sheet(title=sheet_name[:31])
                n_rows = 0
                for row in source_wb[sheet_name].iter_rows(values_only=True):
                    target_sheet.append(row)
                    n_rows += 1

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


# ---------------------------------------------------------------------------------------------- zip uploads
ZIP_EXTENSIONS = {".zip"}
# Files inside a zip that are processed; anything else (PDF, images, readme, nested zips) is skipped with a warning.
ZIP_MEMBER_EXTENSIONS = {".xlsx", ".xlsm", ".xls", ".csv"}
ZIP_MAX_MEMBERS = 500
ZIP_MAX_TOTAL_BYTES = 2 * 1024 ** 3  # 2 GiB uncompressed: protects the work folder from zip bombs
# Sheet names in a zip are "<path in zip> > <sheet>", so equal sheet names of two workbooks stay apart.
ZIP_SHEET_SEPARATOR = " > "
_ZIP_JUNK_PARTS = ("__macosx",)
_ZIP_JUNK_NAMES = ("thumbs.db", "desktop.ini")


def is_zip_upload(path: Path) -> bool:
    return path.suffix.lower() in ZIP_EXTENSIONS


def _is_junk(member: str) -> bool:
    parts = [p for p in member.replace("\\", "/").split("/") if p]
    if not parts:
        return True
    name = parts[-1].lower()
    return (any(p.lower() in _ZIP_JUNK_PARTS for p in parts) or name.startswith((".", "~$"))
            or name in _ZIP_JUNK_NAMES)


def extract_zip(source_file: Path, output_dir: Path, max_members: int = ZIP_MAX_MEMBERS,
                max_total_bytes: int = ZIP_MAX_TOTAL_BYTES) -> list[tuple[str, Path | None, str | None]]:
    """Extract the Excel / CSV files of ``source_file`` into ``output_dir``.

    Returns ``(path inside the zip, local file, error)`` per supported file, in the order of the zip.
    Files are written under short, generated names (never the paths stored in the zip), so a crafted
    member such as ``../../x.xlsx`` cannot write outside ``output_dir``. Folders inside the zip are allowed.
    Raises SplitError when the zip cannot be read, is too large, or holds no supported file.
    """
    import zipfile

    from .paths import check_path_length, short_name

    try:
        zf = zipfile.ZipFile(source_file)
    except (zipfile.BadZipFile, OSError) as exc:
        raise SplitError(f"Cannot open zip file {source_file.name}: {exc}") from exc

    out: list[tuple[str, Path | None, str | None]] = []
    with zf:
        members = [m for m in zf.infolist() if not m.is_dir() and not _is_junk(m.filename)]
        supported = [m for m in members if Path(m.filename).suffix.lower() in ZIP_MEMBER_EXTENSIONS]
        for m in members:
            if m not in supported:
                LOG.warning("%s: '%s' skipped (only %s files inside a zip are processed)", source_file.name,
                            m.filename, ", ".join(sorted(ZIP_MEMBER_EXTENSIONS)))
        if not supported:
            raise SplitError(f"Zip file {source_file.name} contains no "
                             f"{'/'.join(sorted(e.lstrip('.') for e in ZIP_MEMBER_EXTENSIONS))} file")
        if len(supported) > max_members:
            raise SplitError(f"Zip file {source_file.name} contains {len(supported)} files; "
                             f"at most {max_members} are allowed")
        declared = sum(m.file_size for m in supported)
        if declared > max_total_bytes:
            raise SplitError(f"Zip file {source_file.name} unpacks to {declared} bytes; "
                             f"at most {max_total_bytes} are allowed")

        output_dir.mkdir(parents=True, exist_ok=True)
        written = 0
        for idx, m in enumerate(supported, 1):
            target = output_dir / f"{idx:02d}_{short_name(Path(m.filename.replace(chr(92), '/')).name)}"
            try:
                check_path_length(target)
                with zf.open(m) as src, target.open("wb") as dst:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > max_total_bytes:  # the sizes in the zip header can be wrong
                            raise SplitError(f"Zip file {source_file.name} unpacks to more than "
                                             f"{max_total_bytes} bytes")
                        dst.write(chunk)
                LOG.info("%s: extracted '%s' -> %s (%d bytes)", source_file.name, m.filename, target.name,
                         target.stat().st_size)
                out.append((m.filename, target, None))
            except SplitError:
                raise
            except Exception as exc:  # e.g. an encrypted member: that file fails, the others go on
                LOG.warning("%s: '%s' could not be extracted: %s", source_file.name, m.filename, exc)
                out.append((m.filename, None, f"could not be extracted from the zip ({exc})"))
    return out


def split_upload(source_file: Path, output_dir: Path, prefix: str = "Sheet_",
                 skip: Collection[str] = ()) -> list[SheetResult]:
    """Split an uploaded file into the sheets to send to the AI.

    * Excel / CSV / other files: same as :func:`split_workbook`.
    * Zip files: every Excel / CSV file inside is extracted and split; the sheets of all of them are returned.
      Their names are ``"<path in zip> > <sheet>"`` (just ``"<path in zip>"`` for a CSV), so the rerun logic in
      ``UploadedFile.SheetResults`` keeps working per sheet. A file inside the zip that cannot be extracted or
      opened is returned as a failed sheet; the other files go on.
    """
    if not is_zip_upload(source_file):
        return split_workbook(source_file, output_dir, prefix=prefix, skip=skip)

    skip = set(skip or ())
    members = extract_zip(source_file, output_dir / "unzipped")
    LOG.info("Zip %s: %d file(s) to process: %s", source_file.name, len(members),
             ", ".join(name for name, _p, _e in members))

    results: list[SheetResult] = []
    for idx, (member, local, error) in enumerate(members, 1):
        if error is not None:
            results.append(SheetResult(sheet_name=member, file_path=None, error=error))
            continue
        assert local is not None
        if local.suffix.lower() not in SPLITTABLE_EXTENSIONS:  # CSV / xls: sent to the AI as it is
            if member in skip:
                LOG.info("'%s' in %s was already completed in an earlier run; skipped", member, source_file.name)
            else:
                results.append(SheetResult(sheet_name=member, file_path=local))
            continue
        head = member + ZIP_SHEET_SEPARATOR
        inner_skip = {s[len(head):] for s in skip if s.startswith(head)}
        try:
            parts = split_workbook(local, output_dir / f"z{idx:02d}", prefix=prefix, skip=inner_skip)
        except SplitError as exc:
            LOG.warning("'%s' in %s could not be split: %s", member, source_file.name, exc)
            results.append(SheetResult(sheet_name=member, file_path=None, error=str(exc)))
            continue
        for part in parts:
            results.append(SheetResult(sheet_name=head + part.sheet_name, file_path=part.file_path,
                                       error=part.error))

    if results and not any(r.ok for r in results) and not skip:  # nothing done now or earlier
        last = results[-1]
        raise SplitError(f"No file in the zip {source_file.name} could be split. "
                         f"Last error: {last.sheet_name} - {last.error}")
    return results
