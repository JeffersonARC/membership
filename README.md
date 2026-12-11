# Running MOCK version on fly.io
fly auth login
fly apps create jarc-membership
fly volumes create jarc_member_data --region iad --size 1 -a jarc-membership

$key = [Convert]::ToBase64String((1..32 | ForEach-Object { Get-Random -Maximum 256 }) -as [byte[]])
fly secrets set --stage -a jarc-membership "SECRET_KEY=$key"

fly deploy --ha=false -a jarc-membership

# JARC Online Membership Application

Flask app for the Jefferson Amateur Radio Club membership application (New or Renewal) with PayPal dues payment.

## Files

| File | Purpose |
|---|---|
| `app.py` | Flask routes, member lookup, validation, CSV output |
| `dues.py` | Dues calculation rules (edit amounts here) |
| `paypal.py` | PayPal Orders v2 REST client (create + capture, redirect flow) |
| `current_members.csv` | Current member list, one row per member, header row = form field names, keyed by `callsign` |
| `members/` | Output: one `<CALLSIGN>.csv` or `<lastname-firstname>.csv` per completed payment |
| `pending/` | Orders that were sent to PayPal but not yet returned/captured |
| `templates/`, `static/` | Page templates, CSS, club logo |

## Run locally (simulated PayPal, no account needed)

Windows (PowerShell or Command Prompt):

```
cd C:\Users\Ham\Documents\GitHub\membership
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m flask --app app run --debug
```

Or just double-click `run_local.bat` after installing the requirements.

Settings are read from a `.env` file next to `app.py` (copy `.env.example` to `.env`).
If `PAYPAL_ENV` is not set and there are no PayPal credentials, the app starts in simulated (mock) mode.
To set a variable for one session instead: PowerShell `$env:PAYPAL_ENV = "mock"`; Command Prompt `set PAYPAL_ENV=mock`.

Open http://127.0.0.1:5000 and try call sign `W5XYZ` or `KI5ABC` from the sample member list.
To test pro-rating on a different date, add `DUES_TODAY=2026-07-15` to `.env`.

## Environment variables

| Variable | Default | Notes |
|---|---|---|
| `PAYPAL_ENV` | `sandbox` | `sandbox`, `live`, or `mock` |
| `PAYPAL_CLIENT_ID` / `PAYPAL_CLIENT_SECRET` | | From developer.paypal.com > Apps & Credentials (REST app) |
| `SECRET_KEY` | dev value | Set a long random value in production |
| `MEMBERS_CSV` | `./current_members.csv` | Reloaded automatically when the file changes |
| `MEMBERS_DIR` / `PENDING_DIR` | `./members`, `./pending` | Put these on a persistent volume in production |
| `DUES_TODAY` | today | Testing only |

## PayPal flow

1. "Pay with PayPal" posts the form to `/checkout`. The server validates it, recomputes dues (the browser amount is never trusted), creates a PayPal order with itemized line items, saves the application in `pending/<order_id>.json`, and redirects to PayPal.
2. PayPal returns the buyer to `/paypal/return?token=<order_id>`. The server captures the payment, checks the captured amount, writes `members/<file>.csv`, and shows the printable `/summary` page.
3. Cancel at PayPal returns to the form with everything still filled in.

## Output file format

Two columns per line, `key,value` (standard CSV quoting). Load it back as a dict:

```python
import csv
with open("members/W5XYZ.csv", newline="") as f:
    member = {k: v for k, v in csv.reader(f)}
```

Contents: every form field, dues line items/total/description, and PayPal confirmation
(`paypal_order_id`, `paypal_capture_id`, `paypal_capture_status`, `paypal_amount`, `paypal_fee`,
`paypal_net_amount`, `paypal_payer_id`, `paypal_payer_email`, `paypal_payer_name`, `paypal_capture_time`,
`paypal_amount_matches`). If the e-mail is changed on the summary page, `email` is updated and the
original is kept in `email_on_application`.

## Deploying on Fly.io

See `FLY_DEPLOY.md` for step-by-step Windows/PowerShell instructions and the helper scripts `fly_setup.ps1`, `fly_upload_members.ps1` and `fly_download_members.ps1`.
