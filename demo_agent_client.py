"""Autonomous AI Agent Client Demo exercising the full Option C x402 + MCP lifecycle.

Run standalone (spawns local uvicorn server automatically and terminates cleanly):
    python -m x402_ephemeris_prototype.demo_agent_client --spawn-server
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .x402_gate import build_demo_x402_payment


def _wait_ready(client: httpx.Client, base_url: str, timeout_s: float = 15.0, proc: subprocess.Popen | None = None) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            out, err = proc.communicate()
            raise RuntimeError(f"Server exited early ({proc.returncode}): {err.decode('utf-8', 'replace')} {out.decode('utf-8', 'replace')}")
        try:
            r = client.get(f"{base_url}/v1/ping_sky")
            if r.status_code == 200:
                return
            last_err = f"HTTP {r.status_code}: {r.text[:200]}"
        except Exception as exc:
            last_err = exc
        time.sleep(0.25)
    raise RuntimeError(f"Server did not become ready in time. last_err={last_err}")


def run_demo(base_url: str) -> None:
    with httpx.Client(timeout=30.0, trust_env=False) as client:
        # 1. Free discovery hooks
        ping = client.get(f"{base_url}/v1/ping_sky").json()
        print(f"[1] GET /v1/ping_sky (FREE) -> Sun: {ping['sun_fmt']} | Moon: {ping['moon_fmt']} ({ping['lunar_phase']})")

        mcp_list = client.post(
            f"{base_url}/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        ).json()
        tool_names = [t["name"] for t in mcp_list["result"]["tools"]]
        print(f"[2] POST /mcp tools/list (FREE) -> Discovered {len(tool_names)} MCP tools: {tool_names}")

        # 2. x402 Handshake helper
        def _call_paid_x402(path: str, payload: dict) -> dict:
            r_unpaid = client.post(f"{base_url}{path}", json=payload)
            assert r_unpaid.status_code == 402, f"Expected 402 on {path}, got {r_unpaid.status_code}"
            challenge = r_unpaid.json()
            accept = challenge["accepts"][0]
            print(f"\n[402 Challenge] {path} -> {accept['extra']['price_usd']} USDC ({accept['maxAmountRequired']} atomic) to {accept['payTo']} on {accept['network']}")
            token = build_demo_x402_payment(accept)
            t0 = time.perf_counter()
            r_paid = client.post(f"{base_url}{path}", json=payload, headers={"X-PAYMENT": token})
            dt_ms = (time.perf_counter() - t0) * 1000.0
            assert r_paid.status_code == 200, f"Expected 200 after payment on {path}, got {r_paid.status_code}: {r_paid.text}"
            receipt = json.loads(base64.b64decode(r_paid.headers["X-PAYMENT-RESPONSE"]).decode("utf-8"))
            print(f"[200 Settled]   {path} in {dt_ms:.1f} ms | tx={receipt['transaction'][:22]}... | settled={receipt['settledAmountUsd']}")
            return r_paid.json()

        # 3. Call /v1/natal_exact ($0.01)
        natal_res = _call_paid_x402("/v1/natal_exact", {
            "name": "Alpha",
            "date": "1988-06-14",
            "time": "09:42",
            "tz": "Europe/London",
            "lat": 51.5074,
            "lon": -0.1278,
            "house_system": "O",
        })
        print(f"    Sun: {natal_res['bodies']['Sun']['fmt']} | ASC: {natal_res['bodies']['ASC']['fmt']} | Space Ruler: {natal_res['space_ruler']['space_ruler']}")
        if natal_res["oob_audit"]["oob"]:
            top_oob = natal_res["oob_audit"]["oob"][0]
            print(f"    Top OOB: {top_oob['body']} dec={top_oob['declination_deg']} deg (surprise={top_oob['surprise_bits']} bits, redundant={top_oob['redundant_with_longitude']})")

        # 4. Call /v1/human_design ($0.02)
        hd_res = _call_paid_x402("/v1/human_design", {
            "name": "Alpha",
            "date": "1988-06-14",
            "time": "09:42",
            "tz": "Europe/London",
            "partner": {
                "name": "Beta",
                "date": "1991-11-03",
                "time": "18:15",
                "tz": "America/New_York",
            },
        })
        s_hd = hd_res["subject"]
        comp = hd_res["partnership_composite"]
        print(
            f"    HD Type: {s_hd['type']} | Authority: {s_hd['inner_authority']} | Profile: {s_hd['profile']['code']} ({s_hd['profile']['name']})"
            f" | Arrows: {s_hd['variables']['code']} | Design arc err: {s_hd['design_arc_error_deg']:.2e} deg"
        )
        print(f"    Composite: {comp['composite_theme']} | Electromagnetic channels: {[c['id'] for c in comp['electromagnetic_channels']]}")

        # 5. Call /v1/transit_window ($0.02)
        tr_res = _call_paid_x402("/v1/transit_window", {
            "date": "1988-06-14",
            "time": "09:42",
            "tz": "Europe/London",
            "lat": 51.5074,
            "lon": -0.1278,
            "anchor_date": "2026-12-06",
        })
        nc = tr_res["null_calibration"]
        print(f"    Stations in +/-180d: {len(tr_res['stations'])} | Exact hits: {tr_res['exact_hits_count']} | Anchor p={nc['anchor_pointwise_p']} | MaxStat p={nc['window_maxstat_p']}")

        # 6. Call /v1/synastry_null ($0.05)
        syn_res = _call_paid_x402("/v1/synastry_null", {
            "subjects": [
                {"name": "Alpha", "date": "1988-06-14", "time": "09:42", "tz": "Europe/London", "lat": 51.5074, "lon": -0.1278},
                {"name": "Beta",  "date": "1991-11-03", "time": "18:15", "tz": "America/New_York", "lat": 40.7128, "lon": -74.0060},
            ],
            "null_iterations": 500,
        })
        rn = syn_res["monte_carlo_real_date_null"]["rigid_epoch_shift_null"]["tight_05deg"]
        print(f"    Synastry <0.5 deg: obs={rn['observed']}, rigid-shift null mean={rn['null_mean']} (z={rn['z_score']}, p={rn['p_value_davison_hinkley']})")

        # 7. Final telemetry check
        ping_end = client.get(f"{base_url}/v1/ping_sky").json()
        print(f"\n[Telemetry] {json.dumps(ping_end['telemetry'])}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8790")
    parser.add_argument("--spawn-server", action="store_true")
    args = parser.parse_args()

    proc = None
    try:
        if args.spawn_server:
            repo_root = str(Path(__file__).resolve().parent.parent)
            proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "x402_ephemeris_prototype.server:app", "--host", "127.0.0.1", "--port", "8790", "--log-level", "warning"],
                cwd=repo_root,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        with httpx.Client(timeout=5.0, trust_env=False) as c:
            _wait_ready(c, args.url, proc=proc)
        run_demo(args.url)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
