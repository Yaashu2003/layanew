"""Run the active adapter over every synthetic event and save data/decisions_cache.json.
   DS_ADAPTER=laya python scripts/precompute.py        (needs `pip install laya` and Hugging Face access)
   DS_ADAPTER=mock python scripts/precompute.py        (offline stand-in)"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app import sim
from app.gateway import gateway
limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
print("adapter:", gateway().adapter.name, gateway().fallback_reason or "")
print(sim.precompute(limit, progress=lambda i, n: print(f"  {i}/{n}")))
