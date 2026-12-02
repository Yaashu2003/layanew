# Laya Decision Desk

An operations console for payment review, customer concerns, blocked-payment investigation, and settled-outcome learning. The local FastAPI service connects the dashboard to the Laya model and stores reviewer actions. It is a local bridge, not a hosted Laya API.

## Run on Windows

```powershell
python -m pip install -r requirements.txt
.\run.ps1
```

Run these commands from the downloaded `Laya-Banking-main` project folder. The launcher starts FastAPI at `http://127.0.0.1:8000`, checks `/health`, warms the English Laya checkpoint, then opens Streamlit at `http://localhost:8501`. The first run may download about 800 MB of model weights and build a local decision cache using bounded Laya batches. Startup details are written to `runtime\api-error.log`.

The default `auto` mode connects to Laya and visibly falls back to the offline stand-in if the model cannot load. Use `$env:DS_ADAPTER="laya"` to require Laya and stop on connection errors, or `$env:DS_ADAPTER="mock"` for offline mode. Python 3.11+ and PowerShell are required on Windows. macOS/Linux can use `./run.sh` after installing `requirements.txt`.

## Workspace

- **Overview:** historical trend and risk charts plus the current synthetic payment flow.
- **Payments:** separate review, blocked, and approved queues; Laya decision checks, counterfactual analysis, customer history, and saved reviewer actions.
- **Ticket desk:** payment, card safety, loans, and customer-support queues; Laya department/action/urgency suggestions with confidence, accept/reject/escalate/reroute/note actions, and customer history.
- **Blocked:** blocked-payment reasons, customer profiles and history, release notes, and account watch/hold/freeze/contact actions.
- **Transaction flow:** start and pause the shared synthetic payment stream from the sidebar, with traffic profile, rate, and clear-session controls under Transaction flow settings. Overview shows the same live decisions and route counts.
- **Reports and learning:** daily summaries, three reference versions, candidate training, approval, rollback, feedback, and CSV tools.
- **Audit log:** durable human action history with filters and CSV export.

Sample records and live stream traffic are synthetic. Do not use this prototype to make production banking decisions or upload real customer information.

## Architecture

FastAPI and SQLite provide ticket, blocked-payment, payment-decision, and audit endpoints. Streamlit renders the operator console. The Laya model adapter is isolated in `app/adapters.py`. Version artifacts are under `models/`. Runtime databases, logs, and generated caches are excluded from Git.
