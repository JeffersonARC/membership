# Deploying the JARC Membership App to Fly.io (Windows 11)

All commands are for **PowerShell**, run from the project folder (for example `C:\Users\Ham\Documents\GitHub\membership`).

## Files used for deployment

| File | Purpose |
|---|---|
| `Dockerfile` | Builds the image: Python 3.12, installs requirements, runs gunicorn on port 8080 |
| `fly.toml` | Fly app config: app name, region `dfw`, port 8080, `/healthz` check, volume `jarc_data` mounted at `/data`, `PAYPAL_ENV=sandbox` |
| `.dockerignore` | Keeps `.env`, `.venv`, local `members/` and `pending/` out of the image |
| `requirements.txt` | Flask, requests, gunicorn |
| `fly_setup.ps1` | One-time setup + first deploy (app, volume, secrets, deploy) |
| `fly_upload_members.ps1` | Uploads/replaces the current member list on the server |
| `fly_download_members.ps1` | Downloads the completed `members/*.csv` files to your PC |
| `fly_refresh_pending.ps1` | Asks PayPal for the current status of every PENDING member CSV and updates it (runs `refresh_pending.py` on the server) |

## Where data lives on Fly

Everything that must survive a redeploy is on the volume at `/data`:

```
/data/current_members.csv   member list used for call sign lookup
/data/members/*.csv         one file per completed application + payment
/data/pending/*.json        applications sent to PayPal but not yet returned
```

On first start the app copies the sample `current_members.csv` from the image to `/data` if none is there. Replace it with the real list (step 4). Deploys never overwrite files on the volume.

## 1. Install flyctl and log in (once)

```powershell
iwr https://fly.io/install.ps1 -useb | iex
```

Close and reopen PowerShell, then:

```powershell
fly auth login
```

## 2. Get PayPal API credentials

1. Go to https://developer.paypal.com and log in with the club's PayPal Business account.
2. **Apps & Credentials** > **Sandbox** tab > **Create App** (type: Merchant). Copy the **Client ID** and **Secret**.
3. Under **Testing Tools > Sandbox Accounts** you'll find a sandbox *Personal* buyer account to pay with during testing.

## 3. Run the setup script (once)

The app name becomes your URL (`https://<name>.fly.dev`) and must be unique on Fly.io.

```powershell
powershell -ExecutionPolicy Bypass -File .\fly_setup.ps1 -AppName jarc-membership
```

The script:
1. Writes the app name into `fly.toml`.
2. `fly apps create jarc-membership`
3. `fly volumes create jarc_data --region dfw --size 1`
4. Generates a random `SECRET_KEY` and asks for the PayPal Client ID and Secret, then `fly secrets set` (staged).
5. `fly deploy --ha=false` (one machine; a volume can attach to only one machine).

When it finishes, open `https://jarc-membership.fly.dev` and test a payment with the sandbox buyer account.

### Doing it by hand instead of the script

```powershell
fly apps create jarc-membership
fly volumes create jarc_data --region dfw --size 1 -a jarc-membership
fly secrets set --stage -a jarc-membership SECRET_KEY=<long-random-string> PAYPAL_CLIENT_ID=<id> PAYPAL_CLIENT_SECRET=<secret>
fly deploy --ha=false
```

## 4. Upload the real member list

The CSV needs a header row using the form field names (same columns as the sample `current_members.csv`).

```powershell
powershell -ExecutionPolicy Bypass -File .\fly_upload_members.ps1 -AppName jarc-membership -CsvPath C:\path\to\current_members.csv
```

The health check it prints shows `members_loaded` with the number of members read. The app picks up the new file without a restart.

## 5. Download completed applications

```powershell
powershell -ExecutionPolicy Bypass -File .\fly_download_members.ps1 -AppName jarc-membership
```

Files are saved to `downloads\<date_time>\members\`.

## 5a. Refresh PENDING payments

PayPal sometimes holds a payment for review (`paypal_capture_status,PENDING`). To update those files with PayPal's current status:

```powershell
powershell -ExecutionPolicy Bypass -File .\fly_refresh_pending.ps1 -AppName jarc-membership           # update
powershell -ExecutionPolicy Bypass -File .\fly_refresh_pending.ps1 -AppName jarc-membership -DryRun   # report only
```

For each changed file it updates `paypal_capture_status`, the reason, fee and net amount, adds
`paypal_status_history` (for example `PENDING->COMPLETED 2026-12-19T15:02:11Z`) and
`paypal_status_checked_at`, and updates the matching `pending/<order>.json`. Files recorded in a different
PayPal mode (for example `mock` while the app is on `sandbox`) are skipped.
Run `fly deploy` once after adding the script so it is on the server.

## 6. Going live with real payments

1. In developer.paypal.com switch to the **Live** tab, create a Live app, copy its Client ID and Secret.
2. Set the live credentials:
   ```powershell
   fly secrets set -a jarc-membership PAYPAL_CLIENT_ID=<live-id> PAYPAL_CLIENT_SECRET=<live-secret>
   ```
3. In `fly.toml` change `PAYPAL_ENV = "sandbox"` to `PAYPAL_ENV = "live"` and run `fly deploy`.

## Redeploying after code changes

```powershell
fly deploy
```

## Troubleshooting

| Symptom | Check |
|---|---|
| App won't start, log says `SECRET_KEY is not set` or `PAYPAL_CLIENT_ID ... must be set` | `fly secrets list` - set the missing secret. `.env` is **not** used on Fly. |
| "could not find a good candidate" / proxy can't reach machines | Machine is crashing or not listening on 8080. Run `fly logs`; `internal_port` in fly.toml must be 8080. |
| Deploy error about volume / mounts | `fly volumes list` - volume `jarc_data` must exist in region `dfw`. |
| Lookups find nobody | `https://<app>.fly.dev/healthz` shows `members_loaded`; re-upload the CSV (step 4). |
| SSH/sftp commands hang | Machine auto-stopped; open the site once (the scripts do this) or `fly machine start`. |
| See what's on the volume | `fly ssh console -C "ls -l /data /data/members"` |
| Live logs | `fly logs -a jarc-membership` |
