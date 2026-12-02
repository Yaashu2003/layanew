"""Gateway between the application and the decision model.

Every model request goes through here, so the backend console can show: the exact request, the raw
answers, per-step timing, cache hits, call counts and an estimated compute cost.
Latency is MEASURED for the live Laya adapter and SIMULATED (about 35 ms, log-normal) for the mock.
"""
import hashlib, json, math, os, random, sqlite3, threading, time
from collections import deque
from pathlib import Path
from .adapters import MockAdapter, make_adapter

RUNTIME = Path(__file__).resolve().parent.parent / "runtime"
GPU_USD_PER_HOUR = 0.35  # illustrative T4 rental price; compute cost = latency x price


class Gateway:
    def __init__(self, mode: str | None = None):
        RUNTIME.mkdir(exist_ok=True)
        self.requested_mode = (mode or os.getenv("DS_ADAPTER", "auto")).strip().lower()
        self.adapter, self.fallback_reason = make_adapter(self.requested_mode)
        self.cache: dict[str, dict] = {}
        self.recent = deque(maxlen=300)
        self.lat: list[float] = []
        self.calls = 0; self.hits = 0; self.errors = 0
        self.lock = threading.Lock()
        self.db = sqlite3.connect(RUNTIME / "calls.db", check_same_thread=False)
        self.db.execute("create table if not exists calls(ts real, tag text, adapter text, nq int, ms real, hit int)")
        self.rng = random.Random(7)

    @property
    def mode(self): return "mock" if self.adapter.simulated else "laya"

    @staticmethod
    def key(state, questions):
        return hashlib.sha1(json.dumps([state, questions], sort_keys=True, default=str).encode()).hexdigest()

    def decide(self, state, questions, tag="", use_cache=True):
        """One request, many questions. Returns {answers, ms, cache_hit, usage, trace}."""
        k = self.key(state, questions); t0 = time.perf_counter()
        with self.lock:
            hit = use_cache and k in self.cache
            if hit:
                self.hits += 1; res = self.cache[k]
            else:
                try:
                    res = self.adapter.predict(state, questions)
                except Exception as exc:
                    self.errors += 1
                    if self.requested_mode == "auto" and not self.adapter.simulated:
                        self.adapter = MockAdapter()
                        self.fallback_reason = f"Laya request failed ({type(exc).__name__}); using the offline stand-in"
                        res = self.adapter.predict(state, questions)
                    else:
                        raise
                self.calls += 1; self.cache[k] = res
            wall = (time.perf_counter() - t0) * 1000
            ms = 0.0 if hit else (round(math.exp(self.rng.gauss(math.log(35), 0.25)), 1) if self.adapter.simulated else round(wall, 1))
            if not hit:
                self.lat.append(ms)
            rec = dict(ts=time.time(), tag=tag, adapter=self.adapter.name, nq=len(questions), ms=ms, hit=hit)
            self.db.execute("insert into calls values(?,?,?,?,?,?)", (rec["ts"], tag, rec["adapter"], rec["nq"], ms, int(hit)))
            self.db.commit()
            self.recent.appendleft({**rec, "request": {"state": state, "questions": questions}, "answers": res["answers"]})
        return {"answers": res["answers"], "ms": ms, "cache_hit": hit, "usage": res.get("usage", {}), "routing": res.get("routing")}

    def decide_batch(self, requests, tag=""):
        """Evaluate a set of independent states in one Laya forward pass."""
        if not requests:
            return []
        t0 = time.perf_counter()
        with self.lock:
            try:
                results = self.adapter.predict_batch(requests)
            except Exception as exc:
                self.errors += 1
                if self.requested_mode == "auto" and not self.adapter.simulated:
                    self.adapter = MockAdapter()
                    self.fallback_reason = f"Laya batch failed ({type(exc).__name__}); using the offline stand-in"
                    results = self.adapter.predict_batch(requests)
                else:
                    raise
            if len(results) != len(requests):
                raise RuntimeError(f"Laya batch returned {len(results)} results for {len(requests)} payments")
            wall = (time.perf_counter() - t0) * 1000
            per_item_ms = round(wall / len(requests), 1) if not self.adapter.simulated else round(math.exp(self.rng.gauss(math.log(35), 0.25)), 1)
            now = time.time()
            self.calls += len(requests)
            self.lat.extend([per_item_ms] * len(requests))
            for request, result in zip(requests, results):
                rec = dict(ts=now, tag=tag, adapter=self.adapter.name,
                           nq=len(request["questions"]), ms=per_item_ms, hit=False)
                self.db.execute("insert into calls values(?,?,?,?,?,?)", (now, tag, rec["adapter"], rec["nq"], per_item_ms, 0))
                self.recent.appendleft({**rec, "request": request, "answers": result["answers"]})
            self.db.commit()
        return [{"answers": result["answers"], "ms": per_item_ms,
                 "cache_hit": False, "usage": result.get("usage", {}),
                 "routing": result.get("routing")} for result in results]

    def warmup(self):
        """Load only the selected Laya checkpoint before the UI accepts work."""
        warm = getattr(self.adapter, "warmup", None)
        if warm is None:
            return {"status": "ready", "adapter": self.adapter.name, "simulated": self.adapter.simulated}
        try:
            warm()
            return {"status": "ready", "adapter": self.adapter.name, "simulated": self.adapter.simulated}
        except Exception as exc:
            self.errors += 1
            if self.requested_mode == "auto":
                self.adapter = MockAdapter()
                self.fallback_reason = f"Laya could not load ({type(exc).__name__}); using the offline stand-in"
                return {"status": "fallback", "adapter": self.adapter.name, "simulated": True, "reason": self.fallback_reason}
            raise

    def stats(self):
        lat = sorted(self.lat)
        pct = lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))], 1) if lat else None
        return dict(adapter=self.adapter.name, simulated=self.adapter.simulated, ready=bool(getattr(self.adapter, "ready", self.adapter.simulated)), fallback_reason=self.fallback_reason,
                    model_calls=self.calls, cache_hits=self.hits, errors=self.errors,
                    cache_hit_rate=round(self.hits / max(1, self.hits + self.calls), 3),
                    p50_ms=pct(0.5), p95_ms=pct(0.95),
                    est_compute_cost_usd=round(sum(lat) / 3.6e6 * GPU_USD_PER_HOUR, 6),
                    latency_is="simulated (about 35 ms)" if self.adapter.simulated else "measured")

    def reset_counters(self):
        self.calls = self.hits = self.errors = 0; self.lat.clear(); self.recent.clear()


_gw: Gateway | None = None
def gateway() -> Gateway:
    global _gw
    if _gw is None:
        _gw = Gateway()
    return _gw


def stats_if_initialized():
    """Return gateway stats without constructing the adapter or preloading Laya."""
    if _gw is not None:
        return _gw.stats()
    mode = os.getenv("DS_ADAPTER", "auto").strip().lower()
    adapter = mode if mode in ("laya", "mock") else "uninitialized"
    simulated = mode == "mock"
    return dict(adapter=adapter, simulated=simulated, fallback_reason=None,
                model_calls=0, cache_hits=0, errors=0, cache_hit_rate=0.0,
                p50_ms=None, p95_ms=None, est_compute_cost_usd=0.0,
                latency_is="simulated (about 35 ms)" if simulated else "measured")
