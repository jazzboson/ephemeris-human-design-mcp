"""Cross-validation, license-purity, Human Design, and x402/MCP integration tests."""

from __future__ import annotations

import ast
import asyncio
import base64
import datetime as dt
import io
import json
import math
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

try:
    import swisseph as swe
except ImportError:  # pyswisseph is optional outside the workstation
    swe = None  # type: ignore[assignment]

try:
    from x402_ephemeris_prototype.agpl_sidecar.swe_asteroid_worker import app as sidecar_app
except ImportError:
    sidecar_app = None  # type: ignore[assignment]

from x402_ephemeris_prototype.engine.human_design import (
    CENTER_GATES,
    CHANNELS,
    WHEEL_GATES,
    compute_human_design_chart,
    compute_human_design_partnership,
    longitude_to_gate_substructure,
)
from x402_ephemeris_prototype.engine.skyfield_core import CLASSICAL_10
from x402_ephemeris_prototype.engine.stats_harmonics import compute_natal_exact, compute_synastry_null, compute_transit_window
from x402_ephemeris_prototype.server import app
from x402_ephemeris_prototype.x402_gate import build_demo_x402_payment

PROTOTYPE_ROOT = Path(__file__).resolve().parent.parent

TEST_CHARTS = [
    {"name": "Alpha_London", "date": "1988-06-14", "time": "09:42", "tz": "Europe/London", "lat": 51.5074, "lon": -0.1278},
    {"name": "Beta_NYC",     "date": "1991-11-03", "time": "18:15", "tz": "America/New_York", "lat": 40.7128, "lon": -74.0060},
    {"name": "Gamma_BDA",    "date": "1986-02-22", "time": "04:50", "tz": "Atlantic/Bermuda", "lat": 32.2949, "lon": -64.7814},
    {"name": "South_Sydney", "date": "2005-01-19", "time": "21:10", "tz": "Australia/Sydney", "lat": -33.8688, "lon": 151.2093},
    {"name": "Paris_1994",   "date": "1994-09-09", "time": "14:25", "tz": "Europe/Paris", "lat": 48.8566, "lon": 2.3522},
]

SWE_BODIES = {
    "Sun": swe.SUN, "Moon": swe.MOON, "Mercury": swe.MERCURY, "Venus": swe.VENUS,
    "Mars": swe.MARS, "Jupiter": swe.JUPITER, "Saturn": swe.SATURN,
    "Uranus": swe.URANUS, "Neptune": swe.NEPTUNE, "Pluto": swe.PLUTO,
}


def _ang_diff(a: float, b: float) -> float:
    return abs((float(a) - float(b) + 180.0) % 360.0 - 180.0)


class TestLicensePurity(unittest.TestCase):
    def test_zero_swisseph_in_mit_core(self) -> None:
        for py_path in PROTOTYPE_ROOT.rglob("*.py"):
            rel = py_path.relative_to(PROTOTYPE_ROOT)
            if rel.parts[0] in ("agpl_sidecar", "tests"):
                continue
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn("swisseph", alias.name, f"AGPL import found in {rel}")
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotIn("swisseph", str(node.module or ""), f"AGPL import found in {rel}")


class TestAstronomicalCrossValidation(unittest.TestCase):
    @unittest.skipIf(swe is None, "pyswisseph not installed in MIT-only environment")
    def test_planets_declinations_houses_vs_pyswisseph(self) -> None:
        max_lon_err = 0.0
        max_dec_err = 0.0
        max_porph_err = 0.0
        max_plac_err = 0.0
        max_vtx_err = 0.0

        for ch in TEST_CHARTS:
            local_dt = dt.datetime.fromisoformat(f"{ch['date']}T{ch['time']}:00").replace(tzinfo=ZoneInfo(ch["tz"]))
            utc_dt = local_dt.astimezone(dt.timezone.utc)
            hr = utc_dt.hour + utc_dt.minute / 60.0 + utc_dt.second / 3600.0
            jd = swe.julday(utc_dt.year, utc_dt.month, utc_dt.day, hr, swe.GREG_CAL)

            # Compare against Skyfield + JPL DE440s + MIT spherical trig
            natal_o = compute_natal_exact(
                date=ch["date"], time=ch["time"], tz=ch["tz"],
                lat=ch["lat"], lon=ch["lon"], house_system="O", include_sabian=False,
            )
            natal_p = compute_natal_exact(
                date=ch["date"], time=ch["time"], tz=ch["tz"],
                lat=ch["lat"], lon=ch["lon"], house_system="P", include_sabian=False,
            )

            # Obliquity
            ecl_nut, _ = swe.calc_ut(jd, swe.ECL_NUT, swe.FLG_MOSEPH)
            self.assertLess(abs(natal_o["obliquity_deg"] - float(ecl_nut[0])), 0.001, ch["name"])

            # Classical 10 bodies
            for bname, sid in SWE_BODIES.items():
                ecl, _ = swe.calc_ut(jd, sid, swe.FLG_MOSEPH | swe.FLG_SPEED)
                equ, _ = swe.calc_ut(jd, sid, swe.FLG_MOSEPH | swe.FLG_EQUATORIAL)
                sf_b = natal_o["bodies"][bname]
                lon_err = _ang_diff(sf_b["longitude_deg"], float(ecl[0]))
                dec_err = abs(sf_b["declination_deg"] - float(equ[1]))
                max_lon_err = max(max_lon_err, lon_err)
                max_dec_err = max(max_dec_err, dec_err)
                self.assertLess(lon_err, 0.002, f"{ch['name']} {bname} lon_err={lon_err}")
                self.assertLess(dec_err, 0.002, f"{ch['name']} {bname} dec_err={dec_err}")
                self.assertEqual(sf_b["retrograde"], bool(float(ecl[3]) < 0.0), f"{ch['name']} {bname} Rx mismatch")

            # Lunar Nodes
            tn, _ = swe.calc_ut(jd, swe.TRUE_NODE, swe.FLG_MOSEPH)
            mn, _ = swe.calc_ut(jd, swe.MEAN_NODE, swe.FLG_MOSEPH)
            self.assertLess(_ang_diff(natal_o["bodies"]["NorthNode"]["longitude_deg"], float(tn[0])), 0.02)
            self.assertLess(_ang_diff(natal_o["bodies"]["MeanNode"]["longitude_deg"], float(mn[0])), 0.01)

            # Porphyry & Placidus cusps + ASC/MC/Vertex
            cusps_o, ascmc_o = swe.houses_ex(jd, ch["lat"], ch["lon"], b"O")
            cusps_p, _ = swe.houses_ex(jd, ch["lat"], ch["lon"], b"P")
            self.assertLess(_ang_diff(natal_o["bodies"]["ASC"]["longitude_deg"], float(ascmc_o[0])), 0.004)
            self.assertLess(_ang_diff(natal_o["bodies"]["MC"]["longitude_deg"], float(ascmc_o[1])), 0.004)
            vtx_err = _ang_diff(natal_o["bodies"]["Vertex"]["longitude_deg"], float(ascmc_o[3]))
            max_vtx_err = max(max_vtx_err, vtx_err)
            self.assertLess(vtx_err, 0.004, f"{ch['name']} Vertex err={vtx_err}")

            for i in range(12):
                po_err = _ang_diff(natal_o["houses"]["cusps"][i], float(cusps_o[i]))
                pp_err = _ang_diff(natal_p["houses"]["cusps"][i], float(cusps_p[i]))
                max_porph_err = max(max_porph_err, po_err)
                max_plac_err = max(max_plac_err, pp_err)
                self.assertLess(po_err, 0.004, f"{ch['name']} Porphyry cusp {i+1} err={po_err}")
                self.assertLess(pp_err, 0.005, f"{ch['name']} Placidus cusp {i+1} err={pp_err}")

        print(
            f"\n[Cross-Validation Max Deltas vs pyswisseph] "
            f"lon={max_lon_err:.5f} deg | dec={max_dec_err:.5f} deg | "
            f"vtx={max_vtx_err:.5f} deg | Porphyry={max_porph_err:.5f} deg | Placidus={max_plac_err:.5f} deg"
        )

    def test_birth_time_gate_and_oob_surprise(self) -> None:
        unk = compute_natal_exact(date="1988-06-14", time_known=False)
        self.assertNotIn("Moon", unk["bodies"])
        self.assertNotIn("ASC", unk["bodies"])
        self.assertIsNone(unk["houses"])
        self.assertIsNone(unk["lots"])
        self.assertLessEqual(unk["space_ruler"]["empty_arc_deg"], 360.0)


class TestHumanDesignEngine(unittest.TestCase):
    def test_wheel_and_chart_invariants(self) -> None:
        self.assertEqual(len(WHEEL_GATES), 64)
        self.assertEqual(len(CHANNELS), 36)
        self.assertEqual(sum(len(v) for v in CENTER_GATES.values()), 64)

        g41 = longitude_to_gate_substructure(302.0)
        self.assertEqual((g41["gate"], g41["line"]), (41, 1))
        g25 = longitude_to_gate_substructure(0.0)
        self.assertEqual(g25["gate"], 25)

        hd_a = compute_human_design_chart(name="Alpha", date="1988-06-14", time="09:42", tz="Europe/London")
        hd_b = compute_human_design_chart(name="Beta", date="1991-11-03", time="18:15", tz="America/New_York")
        self.assertLess(hd_a["design_arc_error_deg"], 1e-6)
        self.assertLess(hd_b["design_arc_error_deg"], 1e-6)
        self.assertEqual(len(hd_a["personality_activations"]), 13)
        self.assertEqual(len(hd_a["design_activations"]), 13)
        self.assertIn(hd_a["type"], {"Manifestor", "Generator", "Manifesting Generator", "Projector", "Reflector"})

        comp = compute_human_design_partnership(hd_a, hd_b)
        total_classified = (
            len(comp["electromagnetic_channels"])
            + len(comp["companionship_channels"])
            + len(comp["dominance_by_a"])
            + len(comp["dominance_by_b"])
            + len(comp["compromise_a_over_b"])
            + len(comp["compromise_b_over_a"])
        )
        self.assertGreaterEqual(total_classified, 1)

        # Jovian / bodygraph.py 1972-05-23T22:50:00Z exact parity benchmark
        hd_ref = compute_human_design_chart(utc_iso="1972-05-23T22:50:00Z")
        self.assertEqual(hd_ref["type"], "Manifesting Generator")
        self.assertEqual(hd_ref["inner_authority"], "Sacral")
        self.assertEqual(hd_ref["profile"]["code"], "3/6")
        self.assertEqual(hd_ref["incarnation_cross"]["name"], "Right Angle Cross of the Sleeping Phoenix 2")
        self.assertEqual(hd_ref["variables"]["code"], "PRL DLL")
        self.assertEqual(hd_ref["variables"]["determination"], "Appetite")
        self.assertEqual(hd_ref["variables"]["determination_subtype"], "Consecutive Appetite")
        self.assertEqual(hd_ref["variables"]["environment"], "Markets")
        self.assertEqual(hd_ref["variables"]["environment_subtype"], "Internal Markets")
        self.assertEqual(hd_ref["variables"]["cognition"], "Outer Vision")
        self.assertEqual(hd_ref["variables"]["motivation"], "Innocence")
        self.assertEqual(hd_ref["variables"]["perspective"], "Power")
        self.assertEqual(
            hd_ref["variables"]["arrows"],
            {"design_sun": "1-3", "design_node": "2-2", "personality_sun": "6-4", "personality_node": "3-3"},
        )


class TestX402FastAPIAndMCP(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_free_and_paid_x402_handshake(self) -> None:
        r_ping = self.client.get("/v1/ping_sky")
        self.assertEqual(r_ping.status_code, 200)
        self.assertTrue(r_ping.json()["ok"])

        r_root = self.client.get("/")
        self.assertEqual(r_root.status_code, 200)
        self.assertEqual(r_root.json()["version"], "1.1.0")
        self.assertIn("/v1/relationship_dossier", r_root.json()["pricing_menu"])

        r_wk_x402 = self.client.get("/.well-known/x402")
        self.assertEqual(r_wk_x402.status_code, 200)
        self.assertGreaterEqual(len(r_wk_x402.json()["resources"]), 5)

        r_wk_mcp = self.client.get("/.well-known/mcp.json")
        self.assertEqual(r_wk_mcp.status_code, 200)
        self.assertEqual(len(r_wk_mcp.json()["tools"]), 6)

        r_cat = self.client.get("/v1/catalog")
        self.assertEqual(r_cat.status_code, 200)
        self.assertGreaterEqual(len(r_cat.json()["endpoints"]), 5)

        r_probe = self.client.get("/v1/human_design")
        self.assertEqual(r_probe.status_code, 402)
        self.assertIn("PAYMENT-REQUIRED", r_probe.headers)
        self.assertEqual(r_probe.json()["accepts"][0]["amount"], "20000")

        payload = {"date": "1988-06-14", "time": "09:42", "tz": "Europe/London", "lat": 51.5074, "lon": -0.1278}
        r_402 = self.client.post("/v1/natal_exact", json=payload)
        self.assertEqual(r_402.status_code, 402)
        self.assertIn("PAYMENT-REQUIRED", r_402.headers)
        accept = r_402.json()["accepts"][0]
        token = build_demo_x402_payment(accept)

        r_200 = self.client.post("/v1/natal_exact", json=payload, headers={"X-PAYMENT": token})
        self.assertEqual(r_200.status_code, 200)
        self.assertIn("X-PAYMENT-RESPONSE", r_200.headers)
        receipt = json.loads(base64.b64decode(r_200.headers["X-PAYMENT-RESPONSE"]).decode("utf-8"))
        self.assertTrue(receipt["success"])

        # Replay attack using identical nonce must be rejected with 402
        r_replay = self.client.post("/v1/natal_exact", json=payload, headers={"X-PAYMENT": token})
        self.assertEqual(r_replay.status_code, 402)

        # Dual-rail X-API-Key (human SaaS RapidAPI / Lemon Squeezy tier)
        r_key = self.client.post("/v1/human_design", json=payload, headers={"X-API-Key": "demo-rapidapi-key"})
        self.assertEqual(r_key.status_code, 200)
        self.assertIn("inner_authority", r_key.json())

        # Compact mode (?compact=true and body detail_level="compact") stays < 6000 bytes
        for route, body in (
            ("/v1/natal_exact?compact=true", payload),
            ("/v1/human_design", {**payload, "detail_level": "compact"}),
            ("/v1/transit_window?compact=true", {**payload, "anchor_date": "2026-12-07", "n_perm": 100}),
            ("/v1/synastry_null?compact=true", {"subjects": TEST_CHARTS[:2], "null_iterations": 100}),
        ):
            rc = self.client.post(route, json=body, headers={"X-API-Key": "demo-rapidapi-key"})
            self.assertEqual(rc.status_code, 200, route)
            cj = rc.json()
            self.assertEqual(cj["detail_level"], "compact", route)
            self.assertLess(len(json.dumps(cj)), 6000, f"{route} compact output unexpectedly large")

        # Bundled Relationship Dossier ($0.10 = 100000 atomic) supports both {subject_a, subject_b} and {subjects}
        dossier_req_ab = {
            "subject_a": {"name": "Alpha", **payload},
            "subject_b": TEST_CHARTS[1],
            "null_iterations": 100,
        }
        r_dos_402 = self.client.post("/v1/relationship_dossier", json=dossier_req_ab)
        self.assertEqual(r_dos_402.status_code, 402)
        self.assertEqual(r_dos_402.json()["accepts"][0]["amount"], "100000")
        dos_tok = build_demo_x402_payment(r_dos_402.json()["accepts"][0])
        r_dos_ok = self.client.post("/v1/relationship_dossier", json=dossier_req_ab, headers={"X-PAYMENT": dos_tok})
        self.assertEqual(r_dos_ok.status_code, 200)
        dos_data = r_dos_ok.json()
        self.assertEqual(dos_data["detail_level"], "compact")
        self.assertIn("dossier_highlights", dos_data)
        self.assertIn("hd_electromagnetic_channels", dos_data["dossier_highlights"])
        self.assertIn("synastry_rigid_null", dos_data["dossier_highlights"])

        r_dos_arr = self.client.post(
            "/v1/relationship_dossier",
            json={"subjects": TEST_CHARTS[:2], "null_iterations": 100},
            headers={"X-API-Key": "demo-rapidapi-key"},
        )
        self.assertEqual(r_dos_arr.status_code, 200)
        self.assertEqual(r_dos_arr.json()["dossier_highlights"]["pair"], "Alpha_London x Beta_NYC")

    def test_facilitator_mode_v1_v2_and_failure_logging(self) -> None:
        payload = {"date": "1988-06-14", "time": "09:42", "tz": "Europe/London", "lat": 51.5074, "lon": -0.1278}
        captured_calls = []

        def _fake_post(self_client, url, json=None, headers=None, **kwargs):
            captured_calls.append((url, json))
            if url.endswith("/verify"):
                return httpx.Response(200, json={"isValid": True, "payer": "0xBankrbotClient"})
            if url.endswith("/settle"):
                return httpx.Response(
                    200,
                    json={"success": True, "transaction": "0xsettled_tx_123", "network": json["paymentRequirements"]["network"], "payer": "0xBankrbotClient"},
                )
            return httpx.Response(404, json={"error": "not found"})

        env_cfg = {
            "X402_MODE": "facilitator",
            "X402_FACILITATOR_URL": "https://x402.roundhouseai.io",
            "X402_NETWORK": "base",
            "USDC_WALLET_ADDRESS": "0x742d35Cc6634C0532925a3b844Bc454e4438f44e",
        }
        with mock.patch.dict(os.environ, env_cfg):
            # 1. v1 X-PAYMENT (unpadded base64url)
            r_402 = self.client.post("/v1/natal_exact", json=payload)
            self.assertEqual(r_402.status_code, 402)
            accept_v1 = r_402.json()["accepts"][0]
            self.assertEqual(accept_v1["amount"], "10000")
            self.assertEqual(accept_v1["maxAmountRequired"], "10000")
            v1_raw = base64.b64decode(build_demo_x402_payment(accept_v1))
            v1_b64url_unpadded = base64.urlsafe_b64encode(v1_raw).decode("ascii").rstrip("=")

            with mock.patch.object(httpx.Client, "post", _fake_post):
                r_v1 = self.client.post("/v1/natal_exact", json=payload, headers={"X-PAYMENT": v1_b64url_unpadded})
                self.assertEqual(r_v1.status_code, 200)
                self.assertIn("X-PAYMENT-RESPONSE", r_v1.headers)
                self.assertIn("PAYMENT-RESPONSE", r_v1.headers)
                self.assertEqual(r_v1.headers.get("X-Transaction-Hash"), "0xsettled_tx_123")
                rec_v1 = json.loads(base64.b64decode(r_v1.headers["X-PAYMENT-RESPONSE"]).decode("utf-8"))
                self.assertEqual(rec_v1["transaction"], "0xsettled_tx_123")
                self.assertEqual(rec_v1["txHash"], "0xsettled_tx_123")

            # Verify server.json points to live Railway /mcp URL cleanly & passes registry length check
            srv_meta = json.loads((PROTOTYPE_ROOT / "server.json").read_text(encoding="utf-8"))
            self.assertLessEqual(len(srv_meta["description"]), 100)
            self.assertEqual(
                srv_meta["remotes"][0]["url"],
                "https://balanced-youthfulness-production-7447efaa.up.railway.app/mcp",
            )

            # 2. v2 PAYMENT-SIGNATURE with CAIP-2 eip155:8453
            v2_obj = {
                "x402Version": 2,
                "accepted": {
                    "scheme": "exact",
                    "network": "eip155:8453",
                    "amount": "10000",
                    "payTo": env_cfg["USDC_WALLET_ADDRESS"],
                    "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
                },
                "payload": json.loads(v1_raw.decode("utf-8"))["payload"],
            }
            v2_hdr = base64.b64encode(json.dumps(v2_obj).encode("utf-8")).decode("ascii")
            with mock.patch.object(httpx.Client, "post", _fake_post):
                r_v2 = self.client.post("/v1/natal_exact", json=payload, headers={"PAYMENT-SIGNATURE": v2_hdr})
                self.assertEqual(r_v2.status_code, 200)

            self.assertEqual(len(captured_calls), 4)
            # Check v1 verify payload
            self.assertEqual(captured_calls[0][1]["x402Version"], 1)
            self.assertIn("paymentPayload", captured_calls[0][1])
            self.assertEqual(captured_calls[0][1]["paymentRequirements"]["network"], "base")
            # Check v2 verify payload aligned network to eip155:8453
            self.assertEqual(captured_calls[2][1]["x402Version"], 2)
            self.assertEqual(captured_calls[2][1]["paymentRequirements"]["network"], "eip155:8453")

            # 3. Verify failure logs exact status & body to stdout
            def _fake_fail(self_client, url, json=None, headers=None, **kwargs):
                return httpx.Response(400, json={"isValid": False, "invalidReason": "missing_parameters", "error": "test err"})

            stdout_buf = io.StringIO()
            with mock.patch.object(httpx.Client, "post", _fake_fail), redirect_stdout(stdout_buf):
                r_fail = self.client.post("/v1/natal_exact", json=payload, headers={"X-PAYMENT": v1_b64url_unpadded})
            self.assertEqual(r_fail.status_code, 402)
            self.assertIn("status=400", stdout_buf.getvalue())
            self.assertIn("missing_parameters", stdout_buf.getvalue())

    def test_mcp_jsonrpc_and_sidecar_isolation(self) -> None:
        r_init = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(r_init.status_code, 200)

        r_list = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        self.assertEqual(r_list.status_code, 200)
        tools = {t["name"] for t in r_list.json()["result"]["tools"]}
        self.assertEqual(
            tools,
            {"ping_sky", "natal_exact", "human_design", "transit_window", "synastry_null", "relationship_dossier"},
        )

        r_free = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "ping_sky", "arguments": {}}})
        self.assertEqual(r_free.status_code, 200)

        r_unpaid = self.client.post("/mcp", json={
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "natal_exact", "arguments": {"date": "1988-06-14", "time": "09:42", "tz": "Europe/London"}},
        })
        self.assertEqual(r_unpaid.status_code, 402)
        accept = r_unpaid.json()["error"]["data"]["accepts"][0]
        token = build_demo_x402_payment(accept)

        r_paid = self.client.post("/mcp", headers={"X-PAYMENT": token}, json={
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "natal_exact", "arguments": {"date": "1988-06-14", "time": "09:42", "tz": "Europe/London"}},
        })
        self.assertEqual(r_paid.status_code, 200)
        self.assertIn("Sun", r_paid.json()["result"]["structuredContent"]["bodies"])

        # Paid MCP call on relationship_dossier ($0.10)
        r_dos_mcp = self.client.post("/mcp", headers={"X-API-Key": "demo-rapidapi-key"}, json={
            "jsonrpc": "2.0", "id": 6, "method": "tools/call",
            "params": {
                "name": "relationship_dossier",
                "arguments": {"subject_a": TEST_CHARTS[0], "subject_b": TEST_CHARTS[1], "null_iterations": 100},
            },
        })
        self.assertEqual(r_dos_mcp.status_code, 200)
        self.assertIn("dossier_highlights", r_dos_mcp.json()["result"]["structuredContent"])

        # Isolated AGPL sidecar verification (Option A / Tier 2 boundary)
        if sidecar_app is not None:
            sc_client = TestClient(sidecar_app)
            h_sc = sc_client.get("/health").json()
            r_sc = sc_client.post("/v1/asteroids", json={"utc_iso": "1988-06-14T08:42:00Z", "asteroids": ["Chiron", "Ceres", "Juno"]})
            self.assertEqual(r_sc.status_code, 200)
            self.assertEqual(r_sc.headers.get("X-License"), "AGPL-3.0-only")
            self.assertTrue(r_sc.headers.get("X-Source-Code-URL"))
            sc_body = r_sc.json()
            if h_sc.get("ephe_accessible") and not sc_body.get("unavailable"):
                self.assertIn("Chiron", sc_body["asteroids"])
            else:
                self.assertEqual(set(sc_body["unavailable"]), {"Chiron", "Ceres", "Juno"})

    def test_mcp_tool_annotations_complete_and_boolean(self) -> None:
        expected_tools = {
            "ping_sky",
            "natal_exact",
            "human_design",
            "transit_window",
            "synastry_null",
            "relationship_dossier",
        }
        expected_hints = {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }

        def _assert_tools_annotated(tools_list: list, source_label: str) -> None:
            self.assertEqual({t["name"] for t in tools_list}, expected_tools, source_label)
            for tool in tools_list:
                ann = tool.get("annotations")
                self.assertIsInstance(ann, dict, f"{source_label} {tool['name']} missing annotations")
                for key, expected_val in expected_hints.items():
                    self.assertIn(key, ann, f"{source_label} {tool['name']} missing {key}")
                    self.assertIs(type(ann[key]), bool, f"{source_label} {tool['name']} {key} must be bool")
                    self.assertIs(ann[key], expected_val, f"{source_label} {tool['name']} {key} mismatch")

        r_list = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {}})
        self.assertEqual(r_list.status_code, 200)
        _assert_tools_annotated(r_list.json()["result"]["tools"], "http /mcp tools/list")

        r_wk = self.client.get("/.well-known/mcp.json")
        self.assertEqual(r_wk.status_code, 200)
        _assert_tools_annotated(r_wk.json()["tools"], "/.well-known/mcp.json")

        from x402_ephemeris_prototype.mcp_stdio import mcp as stdio_mcp

        stdio_tools = [
            t.model_dump(by_alias=True, exclude_none=True)
            for t in asyncio.run(stdio_mcp.list_tools())
        ]
        _assert_tools_annotated(stdio_tools, "stdio mcp.list_tools()")


class TestTransitAndSynastryNullSpeed(unittest.TestCase):
    def test_transit_and_synastry_null_execute_cleanly(self) -> None:
        natal = compute_natal_exact(date="1988-06-14", time="09:42", tz="Europe/London", lat=51.5074, lon=-0.1278)
        tr = compute_transit_window(natal, anchor_date="2026-12-06", n_perm=200)
        self.assertGreater(tr["exact_hits_count"], 0)
        self.assertGreaterEqual(tr["null_calibration"]["anchor_pointwise_p"], 0.0)

        syn = compute_synastry_null(TEST_CHARTS[:3], null_iterations=200)
        self.assertEqual(len(syn["pairs"]), 3)
        self.assertIsNotNone(syn["srm_propensity"])
        self.assertIn("rigid_epoch_shift_null", syn["monte_carlo_real_date_null"])


if __name__ == "__main__":
    unittest.main()
