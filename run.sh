#!/usr/bin/env bash
# Usage: ./run.sh starts API and dashboard, trying Laya before fallback.
# Set DS_ADAPTER=mock for offline mode or DS_ADAPTER=laya to require live weights.
set -e
cd "$(dirname "$0")"
mkdir -p runtime
export DS_ADAPTER="${DS_ADAPTER:-auto}"
BUILD_DECISION_CACHE=0
[ -f data/decisions_cache.json ] || BUILD_DECISION_CACHE=1
if [ -f data/decisions_cache.json ] && [ "$DS_ADAPTER" != "mock" ]; then
  CACHE_SIMULATED=$(python3 -c 'import json; print(str(bool(json.load(open("data/decisions_cache.json", encoding="utf-8")).get("meta", {}).get("simulated"))).lower())' 2>/dev/null || echo true)
  [ "$CACHE_SIMULATED" = "true" ] && BUILD_DECISION_CACHE=1
fi
if [ "$BUILD_DECISION_CACHE" -eq 1 ]; then python3 scripts/precompute.py; fi
python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
API=$!; trap "kill $API" EXIT
sleep 3
python3 - <<'PY'
import requests
r = requests.post("http://127.0.0.1:8000/warmup", timeout=600)
r.raise_for_status()
status = r.json()
print("Decision model:", status.get("adapter"), status.get("status"))
if status.get("reason"):
    print(status["reason"])
PY
python3 -m streamlit run ui/Home.py --server.address 127.0.0.1 --server.port 8501
