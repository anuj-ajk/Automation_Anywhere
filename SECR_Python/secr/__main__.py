"""Command line entry point.

Examples:
    python -m secr --config config.yaml run --batch-ids 40 41 42
    python -m secr --config config.yaml run --batch-file batches.txt
    python -m secr --config config.yaml run --pending
    python -m secr --config config.yaml run --batch-ids 40 --max-batches 1 --max-files 2
    python -m secr normalize-file --local D:\data\Portfolio.xlsx          # recognise + normalize, no S3/AI/DB
    python -m secr --config config.yaml normalize-file uploads/42/file.xlsx   # same, downloaded from S3
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import load_config
from .db import EsgDb
from .runner import apply_overrides, build, execute, execute_pending


def _parse(argv):
    p = argparse.ArgumentParser(prog="secr", description="SECR Normalizer Uploaded Data (Python port)")
    p.add_argument("--config", default="config.yaml", help="Path to the YAML config file")
    p.add_argument("--debug", action="store_true", help="Verbose logging")
    sub = p.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Process one or more batches")
    src = run.add_mutually_exclusive_group(required=True)
    src.add_argument("--batch-ids", nargs="+", help="Batch ids to process")
    src.add_argument("--batch-file", type=Path, help="Text file with one batch id per line")
    src.add_argument("--pending", action="store_true", help="Use run.pending_batches_query from the config")
    run.add_argument("--max-batches", type=int, help="Override run.max_parallel_batches")
    run.add_argument("--max-files", type=int, help="Override run.max_parallel_files_per_batch")
    run.add_argument("--work-dir", help="Override run.work_dir (temp folder, e.g. %%TEMP%%\\SECR_work)")
    run.add_argument("--log-dir", help="Override run.log_dir")
    run.add_argument("--force", action="store_true",
                     help="Process every file again, also those already COMPLETED / DATA_NOT_AVAILABLE")

    nf = sub.add_parser("normalize-file", help="Recognise one file's template/category and normalize it in "
                                                "Python (writes CSVs only: no AI, no DB)")
    nf.add_argument("file", help="S3 storage path, or a local path with --local")
    nf.add_argument("--local", action="store_true", help="Local file: skip the S3 download (testing)")
    nf.add_argument("--output-dir", default="output", help="Folder for the normalized CSVs (default: output)")
    nf.add_argument("--categories", nargs="*", help="Categories to normalize (default: all Python normalizers)")
    return p.parse_args(argv)


def _normalize_file(args) -> int:
    import json
    import logging

    from .local_normalize import recognize_and_normalize
    from .logging_setup import setup_logging

    cfg = None if args.local else load_config(args.config)  # local test: no config / secrets needed
    setup_logging(cfg.run.log_dir if cfg else Path("logs"), logging.DEBUG if args.debug else logging.INFO)
    storage = None
    if not args.local:
        from .storage import S3Storage

        storage = S3Storage(cfg.s3)
    result = recognize_and_normalize(args.file, Path(args.output_dir), local_file=args.local, storage=storage,
                                     categories=args.categories or None)
    print(json.dumps(result.summary(), indent=2, default=str))
    return 0 if result.outputs else 1


def _batch_ids(args, cfg, db: EsgDb) -> list[str]:
    if args.batch_ids:
        return args.batch_ids
    return [ln.strip() for ln in args.batch_file.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")]


def main(argv=None) -> int:
    args = _parse(argv)
    if args.command == "normalize-file":
        return _normalize_file(args)
    cfg = load_config(args.config)
    apply_overrides(cfg, args.max_batches, args.max_files, force=args.force, work_dir=args.work_dir,
                    log_dir=args.log_dir, base=Path(args.config).resolve().parent)
    processor, db, notifier, _ = build(cfg, debug=args.debug)
    if args.pending:  # claim pending batches and keep every free slot busy until nothing is pending
        if not cfg.run.pending_batches_query and not cfg.run.claim_procedure:
            raise SystemExit("--pending needs run.pending_batches_query (or run.claim_procedure) in the config")
        _, code, _ = execute_pending(processor, notifier, cfg, db)
        return code
    _, code, _ = execute(processor, notifier, _batch_ids(args, cfg, db), cfg.run.max_parallel_batches)
    return code


if __name__ == "__main__":
    sys.exit(main())
