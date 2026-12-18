"""Jefferson Amateur Radio Club - online membership application and PayPal dues payment.

Run locally (no PayPal account needed):
    PAYPAL_ENV=mock flask --app app run --debug
"""
from __future__ import annotations

import csv
import json
import os
import re
import uuid
from datetime import date, datetime
from pathlib import Path

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

from dues import MAX_FAMILY_MEMBERS, DuesError, calculate_dues, money
from paypal import PayPalClient, PayPalError

BASE_DIR = Path(__file__).resolve().parent


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines from a .env file (no extra package needed).
    Real environment variables take precedence over the file."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_dotenv(BASE_DIR / ".env")
MEMBERS_CSV = Path(os.environ.get("MEMBERS_CSV", BASE_DIR / "current_members.csv"))
MEMBERS_DIR = Path(os.environ.get("MEMBERS_DIR", BASE_DIR / "members"))
PENDING_DIR = Path(os.environ.get("PENDING_DIR", BASE_DIR / "pending"))
for d in (MEMBERS_DIR, PENDING_DIR, MEMBERS_CSV.parent):
    d.mkdir(parents=True, exist_ok=True)

# On a fresh Fly.io volume there is no member list yet: seed it once with the
# copy bundled in the image. Upload the real list later (see FLY_DEPLOY.md);
# it is never overwritten by a deploy.
_bundled_csv = BASE_DIR / "current_members.csv"
if not MEMBERS_CSV.exists() and _bundled_csv.exists() and _bundled_csv != MEMBERS_CSV:
    import shutil
    shutil.copyfile(_bundled_csv, MEMBERS_CSV)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
if os.environ.get("FLY_APP_NAME"):           # running on Fly.io (always HTTPS)
    if app.secret_key == "dev-only-change-me":
        raise RuntimeError("SECRET_KEY is not set. Run: fly secrets set SECRET_KEY=<random>")
    app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Lax")
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)  # for Fly.io etc.
paypal = PayPalClient.from_env()

# --------------------------------------------------------------------------- form
LICENSE_CLASSES = ["Technician", "General", "Amateur Extra", "Advanced", "Novice"]

# (field name, label) in the same order as the paper application
INTERESTS = [
    ("interest_ares", "ARES"),
    ("interest_arrl_field_day", "ARRL Field Day"),
    ("interest_contesting", "Contesting"),
    ("interest_cw_morse_code", "CW Morse Code"),
    ("interest_digital_modes", "Digital Modes"),
    ("interest_dxing", "DXing"),
    ("interest_education", "Education"),
    ("interest_fox_hunting", "Fox Hunting"),
    ("interest_hf_ssb", "HF SSB"),
    ("interest_open_house", "Open House"),
    ("interest_presentations", "Presentations"),
    ("interest_satellite_dxing", "Satellite DXing"),
    ("interest_special_events", "Special Events"),
    ("interest_vec_ve", "VEC VE"),
    ("interest_vhf_uhf_repeaters", "VHF/UHF Repeaters"),
    ("interest_weekly_nets", "Weekly Nets"),
    ("interest_working_with_youth", "Working w/Youth"),
    ("interest_other", "Other"),
]
INTEREST_KEYS = [k for k, _ in INTERESTS]

# Every field on the form. These are also the column headings expected in
# current_members.csv and the keys written to members/<name>.csv.
FORM_FIELDS = [
    "callsign", "application_type", "first_name", "middle_initial", "last_name",
    "suffix", "license_class", "address", "occupation", "arrl_member", "city",
    "state", "zip", "birthday", "spouse_name", "cell_phone", "home_phone", "email",
    "nal_issued", "do_not_share_contact", "membership_class", "family_members",
    "family_member_names", *INTEREST_KEYS, "interest_other_text",
    "agree_bylaws", "signature", "date_signed",
]
    
CHECKBOX_FIELDS = set(INTEREST_KEYS) | {"do_not_share_contact", "agree_bylaws"}

# Fields that must be filled in (callsign / license class are required unless Associate).
REQUIRED = {
    "application_type": "New or Renewal membership",
    "first_name": "First name", "last_name": "Last name",
    "address": "Mailing address", "city": "City", "state": "State code",
    "zip": "ZIP code", "cell_phone": "Cell phone number", "email": "E-mail address",
    "arrl_member": "ARRL member?", "nal_issued": "Notice of Apparent Liability question",
    "membership_class": "Membership desired", "signature": "Signature of applicant",
}

CALLSIGN_RE = re.compile(r"^[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,4}[A-Z](/[A-Z0-9]+)?$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def today() -> date:
    """Today's date; DUES_TODAY=YYYY-MM-DD overrides it for testing."""
    override = os.environ.get("DUES_TODAY")
    return date.fromisoformat(override) if override else date.today()


# ---------------------------------------------------------------- member lookup
_members_cache: dict = {"mtime": None, "data": {}}


def load_members() -> dict[str, dict[str, str]]:
    """Read current_members.csv into {CALLSIGN: {field: value}}; reloads when the file changes."""
    if not MEMBERS_CSV.exists():
        return {}
    mtime = MEMBERS_CSV.stat().st_mtime
    if _members_cache["mtime"] != mtime:
        members = {}
        with MEMBERS_CSV.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
                call = row.get("callsign", "").upper()
                if call:
                    members[call] = row
        _members_cache.update(mtime=mtime, data=members)
    return _members_cache["data"]


def lookup_member(callsign: str) -> dict[str, str] | None:
    return load_members().get((callsign or "").strip().upper())


# ------------------------------------------------------------ form helpers
def read_form(form) -> dict[str, str]:
    data = {}
    for f in FORM_FIELDS:
        if f in CHECKBOX_FIELDS:
            data[f] = "Yes" if form.get(f) else ""
        else:
            data[f] = (form.get(f) or "").strip()
    data["callsign"] = data["callsign"].upper()
    data["state"] = data["state"].upper()
    data["middle_initial"] = data["middle_initial"][:1].upper()
    data["family_members"] = data["family_members"] or "0"
    data["date_signed"] = today().isoformat()
    return data


def validate(data: dict[str, str]) -> list[str]:
    errors = [f"{label} is required." for k, label in REQUIRED.items() if not data.get(k)]
    associate = data.get("membership_class") == "Associate"
    if not associate:
        if not data["callsign"]:
            errors.append("Station call sign is required (except for Associate membership).")
        if not data["license_class"]:
            errors.append("Operator license class is required (except for Associate membership).")
    if data["callsign"] and not CALLSIGN_RE.match(data["callsign"]):
        errors.append(f"{data['callsign']} does not look like a valid call sign.")
    if data["email"] and not EMAIL_RE.match(data["email"]):
        errors.append("E-mail address is not valid.")
    if data["state"] and not re.fullmatch(r"[A-Z]{2}", data["state"]):
        errors.append("State code must be 2 letters.")
    if data["zip"] and not re.fullmatch(r"\d{5}(-\d{4})?", data["zip"]):
        errors.append("ZIP code must be 5 digits (or ZIP+4).")
    if data["interest_other"] and not data["interest_other_text"]:
        errors.append("Describe your 'Other' interest.")
    if not data["agree_bylaws"]:
        errors.append("You must agree to accept the JARC Bylaws and Code of Conduct.")
    try:
        calculate_dues(data["application_type"], data["membership_class"],
                       data["family_members"], today())
    except DuesError as e:
        errors.append(str(e))
    return errors


def member_filename(data: dict[str, str]) -> str:
    """<CALLSIGN>.csv, or <lastname-firstname>.csv when there is no call sign."""
    if data.get("callsign"):
        stem = data["callsign"].replace("/", "_")
    else:
        stem = f"{data['last_name']}-{data['first_name']}".lower()
    stem = re.sub(r"[^A-Za-z0-9_-]+", "", stem.replace(" ", "_")) or "member"
    return f"{stem}.csv"

def write_csv_header_file(csv_header: str):
    path = MEMBERS_DIR / "csv_header.csv"
    with path.open("w",  encoding="utf-8") as f:
        f.write(csv_header)
        

def write_member_file(record: dict[str, str]) -> Path:
    """Write the record as two-column CSV rows (key, value) - i.e. a Python dict on disk."""
    path = MEMBERS_DIR / record["output_file"]
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        for k, v in record.items():
            w.writerow([k, "" if v is None else str(v)])
    tmp.replace(path)
    return path


def read_member_file(path: Path) -> dict[str, str]:
    """Load a members/*.csv file back into a dict."""
    with path.open(newline="", encoding="utf-8") as f:
        return {row[0]: row[1] for row in csv.reader(f) if row}


def pending_path(order_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", order_id or ""):
        abort(400)
    return PENDING_DIR / f"{order_id}.json"


# ---------------------------------------------------------------------- routes
@app.context_processor
def inject_globals():
    return dict(interests=INTERESTS, license_classes=LICENSE_CLASSES, money=money,
                max_family=MAX_FAMILY_MEMBERS, paypal_env=paypal.env, year=today().year,
                today_str=today().strftime('%m/%d/%Y'))


@app.get("/healthz")
def healthz():
    """Used by the Fly.io health check."""
    return {"ok": True, "paypal_env": paypal.env, "members_loaded": len(load_members())}


@app.get("/")
def application_form():
    data = session.pop("form_data", None) or {}
    errors = session.pop("form_errors", [])
    return render_template("form.html", data=data, errors=errors)


@app.get("/api/lookup")
def api_lookup():
    member = lookup_member(request.args.get("callsign", ""))
    if not member:
        return jsonify(found=False)
    fields = {k: v for k, v in member.items() if k in FORM_FIELDS and v}
    # Signature / agreement must be given fresh on every application.
    for k in ("signature", "agree_bylaws", "date_signed", "application_type"):
        fields.pop(k, None)
    return jsonify(found=True, member=fields)


@app.post("/api/quote")
def api_quote():
    f = request.get_json(silent=True) or request.form
    try:
        q = calculate_dues(f.get("application_type", ""), f.get("membership_class", ""),
                           f.get("family_members", 0), today())
    except DuesError as e:
        return jsonify(ok=False, error=str(e))
    return jsonify(ok=True, **q.to_dict())


@app.post("/checkout")
def checkout():
    data = read_form(request.form)
    errors = validate(data)
    if errors:
        session["form_data"], session["form_errors"] = data, errors
        return redirect(url_for("application_form") + "#errors")

    # Always recompute dues on the server; never trust a client-side amount.
    quote = calculate_dues(data["application_type"], data["membership_class"],
                           data["family_members"], today())
    reference = f"JARC-{uuid.uuid4().hex[:12].upper()}"
    try:
        order_id, approve_url = paypal.create_order(
            quote, reference,
            return_url=url_for("paypal_return", _external=True),
            cancel_url=url_for("paypal_cancel", _external=True))
    except PayPalError as e:
        app.logger.error("PayPal create_order failed: %s", e)
        session["form_data"] = data
        session["form_errors"] = ["We could not start the PayPal payment. "
                                  "Please try again later."]
        return redirect(url_for("application_form") + "#errors")

    pending = {"reference": reference, "order_id": order_id, "form": data,
               "quote": quote.to_dict(),
               "created": datetime.now().isoformat(timespec="seconds")}
    pending_path(order_id).write_text(json.dumps(pending, indent=2))
    session["pending_order"] = order_id

    if paypal.env == "mock":
        approve_url = url_for("mock_paypal", token=order_id)
    return redirect(approve_url)


@app.get("/paypal/return")
def paypal_return():
    order_id = request.args.get("token", "")
    p = pending_path(order_id)
    if not p.exists():
        # Already processed (e.g. browser refresh) - show the summary if it's theirs.
        if session.get("summary_file"):
            return redirect(url_for("summary"))
        abort(404)
    pending = json.loads(p.read_text())
    if pending.get("status") in ("completed", "payment_pending"):
        session["summary_file"] = pending["output_file"]
        return redirect(url_for("summary"))

    try:
        confirmation = paypal.capture_order(order_id, pending["quote"]["total"])
    except PayPalError as e:
        # No money was taken. Record why, so the pending file explains itself.
        app.logger.error("PayPal capture failed for %s: %s", order_id, e)
        pending.update(status="capture_failed", error=str(e)[:1000],
                       failed_at=datetime.now().isoformat(timespec="seconds"))
        p.write_text(json.dumps(pending, indent=2))
        return render_template("message.html", title="Payment not completed",
                               message="PayPal did not complete the payment, so no money was "
                                       "taken and no membership record was saved. Please try "
                                       f"again. Reference {pending['reference']}."), 502

    capture_status = confirmation.get("paypal_capture_status") or "UNKNOWN"
    if capture_status not in ("COMPLETED", "PENDING"):
        # DECLINED / FAILED: no money collected.
        app.logger.error("PayPal capture %s for %s: %s", capture_status, order_id, confirmation)
        pending.update(status="capture_" + capture_status.lower(), paypal=confirmation)
        p.write_text(json.dumps(pending, indent=2))
        return render_template("message.html", title="Payment not completed",
                               message=f"PayPal reports the payment as {capture_status}. No "
                                       f"membership record was saved. Reference {pending['reference']}."), 402
    # COMPLETED, or PENDING (PayPal accepted it but is holding the funds, e.g. a review
    # or eCheck). PENDING is still recorded in members/ with its status so the club can follow up.

    form, quote = pending["form"], pending["quote"]
    looked_up = lookup_member(form.get("callsign", ""))
    record = {
        **form,
        "reference": pending["reference"],
        "submitted_at": datetime.now().isoformat(timespec="seconds"),
        "found_in_current_members": "Yes" if looked_up else "No",
        "dues_as_of_date": quote["as_of"],
        "dues_months": str(quote["months"]),
        **{f"dues_item_{n}": f"{i['description']} = ${i['total']}"
           for n, i in enumerate(quote["items"], 1)},
        "dues_total": quote["total"],
        "dues_description": quote["description"].replace("\n", "; "),
        **confirmation,
        "output_file": member_filename(form),
    }
    write_member_file(record)

    pending.update(status="completed" if capture_status == "COMPLETED" else "payment_pending",
                   output_file=record["output_file"])
    p.write_text(json.dumps(pending, indent=2))
    session.pop("pending_order", None)
    session["summary_file"] = record["output_file"]
    return redirect(url_for("summary"))


@app.get("/paypal/cancel")
def paypal_cancel():
    order_id = request.args.get("token") or session.get("pending_order", "")
    p = pending_path(order_id) if order_id else None
    if p and p.exists():
        pending = json.loads(p.read_text())
        if pending.get("status") != "completed":
            session["form_data"] = pending["form"]
            p.unlink()
    session["form_errors"] = ["PayPal payment was cancelled. Your application has not been "
                              "submitted. You may review it and try again."]
    return redirect(url_for("application_form") + "#errors")


@app.route("/summary", methods=["GET", "POST"])
def summary():
    filename = session.get("summary_file")
    if not filename or not (MEMBERS_DIR / filename).exists():
        return redirect(url_for("application_form"))
    path = MEMBERS_DIR / filename
    record = read_member_file(path)

    if request.method == "POST":
        new_email = (request.form.get("email") or "").strip()
        if not EMAIL_RE.match(new_email):
            flash("Please enter a valid e-mail address.", "error")
        elif new_email != record.get("email"):
            record["email_on_application"] = record.get("email_on_application") or record.get("email", "")
            record["email"] = new_email
            record["email_updated_at"] = datetime.now().isoformat(timespec="seconds")
            write_member_file(record)
            flash("E-mail address updated.", "ok")
        return redirect(url_for("summary"))

    # For renewals, show the e-mail on file in the current member list.
    on_file = lookup_member(record.get("callsign", ""))
    email_on_file = on_file.get("email", "") if on_file else ""
    return render_template("summary.html", r=record, email_on_file=email_on_file,
                           interest_labels=[lbl for k, lbl in INTERESTS if record.get(k) == "Yes"])


@app.route("/mock-paypal", methods=["GET"])
def mock_paypal():
    """Stand-in for the PayPal checkout page when PAYPAL_ENV=mock."""
    if paypal.env != "mock":
        abort(404)
    order_id = request.args.get("token", "")
    p = pending_path(order_id)
    if not p.exists():
        abort(404)
    pending = json.loads(p.read_text())
    return render_template("mock_paypal.html", order_id=order_id, q=pending["quote"])


if __name__ == "__main__":
    csv_header = ",".join(FORM_FIELDS)  # for the CSV file header row
    write_csv_header_file(csv_header)
    app.run(debug=True)
