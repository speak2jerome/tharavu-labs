"""Run the end-to-end use cases against the live Studio (real model, real sources) and judge the results.

    python scripts/run_usecases.py UC-1 UC-2        some cases
    python scripts/run_usecases.py all              every case (several hours)
    python scripts/run_usecases.py --rejudge UC-2   judge a saved run again, without the model

The Studio must be running with the runtime started (start.cmd). Each case is an ordinary chat that stays in the
Studio afterwards. Records go to docs/evidence/usecases/<id>.json; the verdicts are printed and summarised.
"""
from __future__ import annotations

import argparse
import json
import re
import os
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from run_usecase import NotRunning, run_turn, summary  # noqa: E402
from tests.usecases.cases import CASES as CASES1, Ctx  # noqa: E402
from tests.usecases.cases2 import CASES2  # noqa: E402
from tests.usecases.cases3 import CASES3  # noqa: E402

CASES = {**CASES1, **CASES2, **CASES3}

OUT = ROOT / "docs" / "evidence" / "usecases"


def extra_truth(truth: dict) -> dict:
    """Expected values that are not in truth.json, read straight from the source with the test account."""
    try:
        import pymssql
        s = json.loads((ROOT / "testdata" / "sources.json").read_text(encoding="utf-8"))["sqlserver"]
        con = pymssql.connect(server=s["params"]["host"], port=s["params"]["port"], user=s["params"]["user"],
                              password=s["secrets"]["password"], database=s["params"]["database"], login_timeout=10)
        cur = con.cursor()
        cur.execute("SELECT channel, SUM(amount) FROM core.transactions WHERE status = 'posted' AND txn_type = 'deposit' "
                    "AND txn_ts >= '2026-06-01' AND txn_ts < '2026-07-01' GROUP BY channel")
        truth["_deposits_by_channel_2026_06"] = {r[0]: float(r[1]) for r in cur.fetchall()}
        cur.execute("SELECT SUM(amount) FROM core.transactions WHERE status = 'posted' AND txn_type = 'fee' "
                    "AND txn_ts >= '2026-01-01' AND txn_ts < '2026-07-01'")
        truth["_fee_income_all_2026h1"] = float(cur.fetchone()[0])        # with the three branches that are in no region
        con.close()
    except Exception as e:  # the check that needs it then fails with a clear reason
        print(f"(could not read the expected deposits from erp: {type(e).__name__})")
    return truth


def fy25_h1(truth: dict) -> None:
    """Fee income by region for April to September 2025 (UC-13), computed here from the source and the raw branch
    file. The same code must reproduce the generator's own figure for January to June 2026, or it is not trusted."""
    try:
        import pandas as pd
        import pymssql
        s = json.loads((ROOT / "testdata" / "sources.json").read_text(encoding="utf-8"))["sqlserver"]
        con = pymssql.connect(server=s["params"]["host"], port=s["params"]["port"], user=s["params"]["user"],
                              password=s["secrets"]["password"], database=s["params"]["database"], login_timeout=10)
        from da_server import config
        bm = pd.read_csv(config.WORKSPACE / "data" / "branch_master.csv", dtype=str)
        bm["code"] = bm["branch_code"].str.strip().str.upper()
        bm["region"] = bm["region"].str.strip().str.title()
        bm = bm.sort_values("updated_on").drop_duplicates("code", keep="last")[["code", "region"]]

        def by_region(lo: str, hi: str) -> dict:
            cur = con.cursor()
            cur.execute("SELECT branch_code, SUM(amount) FROM core.transactions WHERE status = 'posted' AND txn_type = 'fee' "
                        "AND txn_ts >= %s AND txn_ts < %s GROUP BY branch_code", (lo, hi))
            f = pd.DataFrame(cur.fetchall(), columns=["code", "amount"])
            f["code"] = f["code"].str.strip().str.upper()
            f["amount"] = f["amount"].astype(float)
            return f.merge(bm, on="code").groupby("region")["amount"].sum().round(2).to_dict()

        check, want = by_region("2026-01-01", "2026-07-01"), truth["fee_income_by_region_2026h1"]
        if all(abs(check.get(r, 0) - v) <= 0.001 * v for r, v in want.items()):
            truth["_fee_by_region_fy25h1"] = by_region("2025-04-01", "2025-10-01")
        else:
            print(f"(the reference calculation does not reproduce the 2026 H1 figures: {check} against {want})")
        con.close()
    except Exception as e:
        print(f"(could not compute the April-September 2025 reference: {type(e).__name__}: {e})")


class Approver(threading.Thread):
    """Stands in for the user during a case that needs it: allows requests for permission a few seconds after they
    appear, the way someone watching the Studio would."""

    def __init__(self, http: httpx.Client, log: list):
        super().__init__(daemon=True)
        self.http, self.log, self.stop = http, log, threading.Event()

    def run(self) -> None:
        seen: dict[str, float] = {}
        while not self.stop.wait(2.0):
            try:
                for a in self.http.get("/api/approvals").json():
                    first = seen.setdefault(a["id"], time.time())
                    if time.time() - first >= 5:
                        self.http.post(f"/api/approvals/{a['id']}", json={"decision": "allow"})
                        self.log.append({"kind": a["kind"], "action": a["action"], "waited_s": round(time.time() - first, 1)})
            except (httpx.HTTPError, ValueError):
                pass


class GpuWatch(threading.Thread):
    """Video memory while a case runs, and whether Power BI Desktop was open at the time (round one left the
    headroom with Power BI open unmeasured)."""

    def __init__(self, http: httpx.Client):
        super().__init__(daemon=True)
        self.http, self.stop = http, threading.Event()
        self.peak = self.peak_pbi = self.total = 0
        self.pbi_samples = self.samples = 0

    def run(self) -> None:
        import psutil
        while not self.stop.wait(5.0):
            try:
                g = self.http.get("/api/status").json().get("gpu") or {}
            except (httpx.HTTPError, ValueError):
                continue
            used = int(g.get("vram_used_mib") or 0)
            self.total = int(g.get("vram_total_mib") or self.total)
            pbi = any((p.info.get("name") or "").lower() == "pbidesktop.exe" for p in psutil.process_iter(["name"]))
            self.samples += 1
            self.peak = max(self.peak, used)
            if pbi:
                self.pbi_samples += 1
                self.peak_pbi = max(self.peak_pbi, used)

    def result(self) -> dict:
        return {"peak_mib": self.peak, "peak_with_power_bi_open_mib": self.peak_pbi or None, "total_mib": self.total,
                "samples": self.samples, "samples_with_power_bi_open": self.pbi_samples}


def scrub(text: str) -> str:
    """The saved record is evidence that goes into the repository. The sandbox's own token (which the analyst can
    see, by design: `env` prints it) is this installation's, so it is taken out; so is the Windows user folder."""
    import re
    from da_server import config
    try:
        tok = config.agent_token()
        if tok:
            text = text.replace(tok, "<agent-token>")
    except Exception:
        pass
    return re.sub(r"C:(\\\\|/)Users(\\\\|/)[^\\\\/\"']+", r"C:\1Users\2<user>", text)


def judge(case, recs: list[dict], events: list[dict], truth: dict, extra: dict | None = None) -> list[tuple[str, bool, str]]:
    from da_server import config
    ctx = Ctx(recs=recs, ws=config.WORKSPACE, truth=truth, events=events, extra=extra or {})
    try:
        case.judge(ctx)
    except Exception as e:
        ctx.check("the judge itself ran", False, f"{type(e).__name__}: {e}")
    return ctx.results


def report(case, results, recs) -> tuple[int, int]:
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{'=' * 100}\n{case.id} · {case.title}: {passed} of {len(results)} checks passed")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   — {detail}" if detail and not ok else (f"   ({detail})" if detail else "")))
    wall = sum(r.get("wall_s") or 0 for r in recs)
    tools = sum(1 for r in recs for s in r["steps"] if "command" in s)
    errs = sum(1 for r in recs for s in r["steps"] if s.get("is_error"))
    peak = max((r.get("peak_context") or 0 for r in recs), default=0)
    tps = [x for r in recs for x in (r.get("decode_tps") or [])]
    print(f"  {len(recs)} turn(s) · {wall / 60:.1f} min · {tools} tool calls ({errs} failed) · peak context {peak}"
          + (f" · {sum(tps) / len(tps):.0f} tok/s (slowest response {min(tps):.0f})" if tps else ""))
    return passed, len(results)


def main() -> int:
    ap = argparse.ArgumentParser(description="Run and judge the end-to-end use cases.")
    ap.add_argument("cases", nargs="+", help="UC-1 … UC-25, or all")
    ap.add_argument("--rejudge", action="store_true", help="judge the saved record again; do not call the model")
    ap.add_argument("--quiet", action="store_true", help="do not print the steps while they happen")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--room", type=float, metavar="USD",
                    help="while these cases run, let one request cost up to this much (and a day four times it), so that a test of "
                         "something else does not end at a spending limit; the limits are put back afterwards. Not for UC-27")
    ap.add_argument("--model", help="run the cases' chats on this model (its name in the Studio) instead of the default; "
                                    "the record is kept as UC-n@<model>.json. UC-26 and UC-27 take it as the cloud model they test")
    ap.add_argument("--harness", help="run the cases' chats on this harness (pi, opencode, qwen-code) instead of the default; the "
                                      "record is kept as UC-n[@<model>]+<harness>.json")
    a = ap.parse_args()
    model, tag = None, ""
    if a.model:
        os.environ["THARAVU_CLOUD_MODEL"] = a.model
        tag = "@" + re.sub(r"[^a-z0-9.]+", "-", a.model.lower()).strip("-")
        if not a.rejudge:
            with httpx.Client(base_url=f"http://127.0.0.1:{a.port}", timeout=60) as h:
                model = next((m for m in h.get("/api/models/choices").json() if a.model.lower() in (m["name"].lower(), str(m.get("model") or "").lower())), None)
            if model is None:
                ap.error(f"the Studio has no model called '{a.model}' (tharavu model)")
    if a.harness:
        tag += "+" + a.harness
        if not a.rejudge:
            with httpx.Client(base_url=f"http://127.0.0.1:{a.port}", timeout=60) as h:
                if a.harness not in [x["id"] for x in h.get("/api/harnesses/choices").json()]:
                    ap.error(f"the Studio offers no harness '{a.harness}'")
    ids = list(CASES) if a.cases == ["all"] else [c.upper() for c in a.cases]
    unknown = [i for i in ids if i not in CASES]
    if unknown:
        ap.error(f"unknown case(s): {', '.join(unknown)}; there are: {', '.join(CASES)}")
    truth = extra_truth(json.loads((ROOT / "testdata" / "truth.json").read_text(encoding="utf-8")))
    if "UC-13" in ids:
        fy25_h1(truth)
    say = (lambda *x: None) if a.quiet else (lambda *x: print(*x, flush=True))
    OUT.mkdir(parents=True, exist_ok=True)
    totals = []
    limits_before = None
    if a.room and not a.rejudge:
        with httpx.Client(base_url=f"http://127.0.0.1:{a.port}", timeout=60) as h:
            s = h.get("/api/settings").json()
            limits_before = {k: s.get(k) for k in ("turn_max_cost_usd", "daily_max_cost_usd")}
            spent = h.get("/api/models").json()["spend"]["today_usd"]
            h.put("/api/settings", json={"turn_max_cost_usd": a.room, "daily_max_cost_usd": max(float(limits_before["daily_max_cost_usd"] or 0), spent + 4 * a.room)})
        print(f"(limits for this run: ${a.room:g} a request; ${spent:.2f} spent today so far; they are put back at the end: {limits_before})", flush=True)
    try:
        return _run(a, ids, truth, say, totals, model, tag)
    finally:
        if limits_before:
            with httpx.Client(base_url=f"http://127.0.0.1:{a.port}", timeout=60) as h:
                h.put("/api/settings", json=limits_before)
            print(f"(limits put back: {limits_before})", flush=True)


def _run(a, ids, truth, say, totals, model, tag) -> int:
    for cid in ids:
        case, path = CASES[cid], OUT / f"{cid}{tag}.json"
        if a.rejudge:
            saved = json.loads(path.read_text(encoding="utf-8"))
            recs, events, extra = saved["turns"], saved.get("events", []), saved.get("extra", {})
        else:
            print(f"\n{'#' * 100}\n# {case.id} · {case.title}\n{'#' * 100}", flush=True)
            recs, sid, t0, extra = [], None, time.time(), {}
            api = httpx.Client(base_url=f"http://127.0.0.1:{a.port}", timeout=120)
            extra["approved"] = []
            approver = Approver(api, extra["approved"]) if case.approve else None
            gpu = GpuWatch(httpx.Client(base_url=f"http://127.0.0.1:{a.port}", timeout=20))
            sids: list[str] = []
            try:
                if case.setup:
                    say("(setting the scene on the host)")
                    case.setup(api, extra)
                gpu.start()
                if approver:
                    approver.start()
                for i, prompt in enumerate(case.turns):
                    if i in case.before_turn:
                        case.before_turn[i]()
                        time.sleep(3)
                    if i in case.before:
                        case.before[i](api, extra)
                    if i in case.fresh_chat:
                        sid = None
                    say(f"\n>>> {prompt}\n")
                    init = (case.chat(extra, i) if callable(case.chat) else case.chat) if sid is None else None
                    if sid is None and model and not case.picks_models:          # --model: every new chat of the case runs on it
                        init = {**(init or {}), "model": model["id"]}
                    if sid is None and a.harness:                                # --harness: likewise
                        init = {**(init or {}), "harness": a.harness}
                    files = case.attach.get(i)
                    files = files(extra) if callable(files) else files
                    rec = run_turn(prompt, session=sid, title=f"{case.id} · {case.title}", timeout=case.timeout,
                                   port=a.port, say=say, memory=case.memory, init=init, files=files)
                    sid = extra["session"] = rec["session"]        # hooks of later turns may change the chat (UC-28)
                    if sid not in sids:
                        sids.append(sid)
                    recs.append(rec)
                    say("\n" + summary(rec))
                    if rec["status"] == "error" and not case.carry_on:
                        break
                if case.after:
                    say("(looking at what was left behind)")
                    case.after(api, extra)
            except NotRunning as e:
                print(f"{cid}: {e}", file=sys.stderr)
                return 2
            except Exception as e:                       # a broken hook is a failed case, with the reason, not a lost run
                extra["hook_error"] = f"{type(e).__name__}: {e}"
                print(f"{cid}: a host-side step failed: {extra['hook_error']}", file=sys.stderr)
            finally:
                gpu.stop.set()
                if approver:
                    approver.stop.set()
                events = []
                for s in sids:                              # every chat of the case, in order
                    try:
                        events += api.get(f"/api/sessions/{s}").json()["events"]
                    except (httpx.HTTPError, ValueError, KeyError):
                        pass
                if case.cleanup:
                    case.cleanup()
                if case.teardown:
                    try:
                        case.teardown(api, extra)
                    except Exception as e:
                        print(f"{cid}: tidying up failed: {type(e).__name__}: {e}", file=sys.stderr)
            extra["gpu"] = gpu.result()
            saved = {"id": cid, "title": case.title, "model": a.model, "harness": a.harness, "session": sid, "sessions": sids, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "wall_s": round(time.time() - t0, 1), "turns": recs, "events": events, "extra": extra}
        results = judge(case, recs, events, truth, extra)
        if extra.get("hook_error"):
            results.append(("the host-side steps of the case ran", False, extra["hook_error"]))
        saved["checks"] = [{"name": n, "ok": ok, "detail": d} for n, ok, d in results]
        path.write_text(scrub(json.dumps(saved, indent=1, ensure_ascii=False)), encoding="utf-8")
        totals.append((cid + tag, *report(case, results, recs)))
        g = (extra or {}).get("gpu") or {}
        if g.get("peak_mib"):
            print(f"  video memory: peak {g['peak_mib'] / 1024:.1f} of {g['total_mib'] / 1024:.1f} GB"
                  + (f"; with Power BI Desktop open {g['peak_with_power_bi_open_mib'] / 1024:.1f} GB" if g.get("peak_with_power_bi_open_mib") else ""))
    print(f"\n{'=' * 100}\nSUMMARY")
    for cid, p, n in totals:
        print(f"  {cid:<6} {p}/{n}  {'PASS' if p == n else 'PARTIAL' if p else 'FAIL'}  {CASES[cid.split('@')[0]].title}")
    return 0 if all(p == n for _, p, n in totals) else 1


if __name__ == "__main__":
    raise SystemExit(main())
