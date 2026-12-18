"""Refresh the PayPal status of every PENDING member CSV.

For each members/*.csv whose paypal_capture_status is PENDING, ask PayPal for the
current status of that capture and update the file (and its pending/<order>.json).

Usage
    python refresh_pending.py            # check and update
    python refresh_pending.py --dry-run  # report only, change nothing
    python refresh_pending.py --all      # check every file that is not COMPLETED

On Fly.io (from PowerShell on your PC):
    .\\fly_refresh_pending.ps1 -AppName jarc-membership
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv(BASE_DIR / ".env")
from paypal import PayPalClient, PayPalError  # noqa: E402  (after .env is loaded)

MEMBERS_DIR = Path(os.environ.get("MEMBERS_DIR", BASE_DIR / "members"))
PENDING_DIR = Path(os.environ.get("PENDING_DIR", BASE_DIR / "pending"))

# Statuses after which PayPal will not change the capture again on its own.
FINAL = {"COMPLETED", "DECLINED", "FAILED", "REFUNDED", "PARTIALLY_REFUNDED"}


def read_record(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8") as f:
        return {row[0]: (row[1] if len(row) > 1 else "") for row in csv.reader(f) if row}


def write_record(path: Path, record: dict[str, str]) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        for k, v in record.items():
            w.writerow([k, "" if v is None else str(v)])
    tmp.replace(path)


def update_pending_json(order_id: str, new_status: str) -> None:
    p = PENDING_DIR / f"{order_id}.json"
    if not order_id or not p.exists():
        return
    data = json.loads(p.read_text())
    data["status"] = {"COMPLETED": "completed", "PENDING": "payment_pending"}.get(
        new_status, "capture_" + new_status.lower())
    data["status_refreshed_at"] = datetime.now().isoformat(timespec="seconds")
    p.write_text(json.dumps(data, indent=2))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="report only; do not change files")
    ap.add_argument("--all", action="store_true",
                    help="check every file whose status is not COMPLETED (not just PENDING)")
    args = ap.parse_args()

    try:
        client = PayPalClient.from_env()
    except PayPalError as e:
        print(f"ERROR: {e}")
        return 2

    files = sorted(MEMBERS_DIR.glob("*.csv"))
    print(f"PayPal environment: {client.env}   Members folder: {MEMBERS_DIR}   Files: {len(files)}")
    checked = changed = errors = 0
    now = datetime.now().isoformat(timespec="seconds")

    for path in files:
        rec = read_record(path)
        status = rec.get("paypal_capture_status", "")
        wanted = (status != "COMPLETED") if args.all else (status == "PENDING")
        if not wanted:
            continue
        cap_id = rec.get("paypal_capture_id", "")
        rec_env = rec.get("paypal_environment", "")
        if not cap_id:
            print(f"  {path.name:<28} {status:<10} SKIPPED - no paypal_capture_id")
            continue
        if rec_env and rec_env != client.env:
            print(f"  {path.name:<28} {status:<10} SKIPPED - recorded in '{rec_env}', "
                  f"app is using '{client.env}'")
            continue

        checked += 1
        try:
            cur = client.get_capture(cap_id)
        except PayPalError as e:
            errors += 1
            print(f"  {path.name:<28} {status:<10} ERROR - {e}")
            continue

        new = cur["paypal_capture_status"]
        reason = cur["paypal_capture_status_reason"]
        label = f"{status} -> {new}" if new != status else f"{status} (unchanged)"
        print(f"  {path.name:<28} {label:<24} {reason}")
        if args.dry_run:
            continue

        rec["paypal_status_checked_at"] = now
        if new != status:
            changed += 1
            history = rec.get("paypal_status_history", "")
            entry = f"{status}->{new} {cur['paypal_capture_update_time'] or now}"
            rec["paypal_status_history"] = f"{history}; {entry}" if history else entry
            update_pending_json(rec.get("paypal_order_id", ""), new)
        for k, v in cur.items():
            if v or k in ("paypal_capture_status", "paypal_capture_status_reason"):
                rec[k] = v
        write_record(path, rec)

    print(f"Checked {checked}, changed {changed}, errors {errors}"
          + ("  (dry run - no files changed)" if args.dry_run else ""))
    still = [p.name for p in files if read_record(p).get("paypal_capture_status") == "PENDING"]
    if still and not args.dry_run:
        print(f"Still PENDING: {', '.join(still)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
