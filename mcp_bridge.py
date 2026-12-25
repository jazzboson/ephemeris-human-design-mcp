"""HTTP Streamable / JSON-RPC 2.0 MCP Bridge exposing all 6 tools on POST /mcp."""

from __future__ import annotations

import base64
import datetime as dt
import json
import time
from typing import Any, Dict, List

from fastapi import Request
from fastapi.responses import JSONResponse

from .engine.asteroid_providers import get_asteroid_provider
from .engine.compact_formatters import (
    compact_human_design,
    compact_natal,
    compact_synastry_null,
    compact_transit_window,
    compute_relationship_dossier,
)
from .engine.human_design import compute_human_design_chart, compute_human_design_partnership
from .engine.skyfield_core import get_engine
from .engine.stats_harmonics import compute_natal_exact, compute_synastry_null, compute_transit_window
from .x402_gate import (
    PAID_ROUTES,
    TELEMETRY,
    build_402_challenge,
    effective_base_url,
    verify_and_settle_payment,
)

MCP_PROTOCOL_VERSION = "2025-03-26"

_DETAIL_LEVEL_PROP = {
    "type": "string",
    "enum": ["compact", "full"],
    "default": "full",
    "description": "Use 'compact' (~1.5-4 KB) for LLM-optimized token efficiency or 'full' for complete coordinate arrays.",
}

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "ping_sky",
        "description": "Free discovery hook: returns current UTC Sun/Moon signs, phase angle, server health, and x402 pricing menu.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
            "x402PriceUsd": "$0.00",
        },
    },
    {
        "name": "natal_exact",
        "description": "Paid ($0.01 USDC on Base): exact JPL DE440s planetary positions, speeds, declinations, OOB surprise bits, Porphyry/Placidus/Whole-Sign/Equal houses, Lots, Space Ruler & Harmonics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "utc_iso": {"type": "string", "description": "UTC ISO-8601 timestamp (e.g. '1988-06-14T08:42:00Z')"},
                "date": {"type": "string", "description": "Date (YYYY-MM-DD or DD/MMM/YYYY) if utc_iso omitted"},
                "time": {"type": "string", "description": "Local 24h HH:MM"},
                "tz": {"type": "string", "default": "UTC"},
                "lat": {"type": "number"},
                "lon": {"type": "number"},
                "time_known": {"type": "boolean", "default": True},
                "house_system": {"type": "string", "enum": ["O", "P", "W", "E"], "default": "O"},
                "zodiac": {"type": "string", "enum": ["tropical", "sidereal"], "default": "tropical"},
                "include_asteroids": {"type": "boolean", "default": False},
                "detail_level": _DETAIL_LEVEL_PROP,
            },
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
            "x402PriceUsd": "$0.01",
        },
    },
    {
        "name": "human_design",
        "description": "Paid ($0.02 USDC on Base): deterministic Human Design BodyGraph (64 gates, exact -88 deg Design epoch, 36 channels, Type, Strategy, Inner Authority, Splits, Arrows, Incarnation Cross, optional partner Composite).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "default": "Subject"},
                "utc_iso": {"type": "string"},
                "date": {"type": "string"},
                "time": {"type": "string"},
                "tz": {"type": "string", "default": "UTC"},
                "partner": {"type": "object", "description": "Optional partner birth object for Electromagnetic/Compromise/Dominance composite"},
                "detail_level": _DETAIL_LEVEL_PROP,
            },
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
            "x402PriceUsd": "$0.02",
        },
    },
    {
        "name": "transit_window",
        "description": "Paid ($0.02 USDC on Base): chronological stations (SRx/SD), multi-pass exact-hit ledger, and 500-iteration circular-shift permutation null p-values.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "utc_iso": {"type": "string"},
                "date": {"type": "string"},
                "time": {"type": "string"},
                "tz": {"type": "string", "default": "UTC"},
                "lat": {"type": "number"},
                "lon": {"type": "number"},
                "time_known": {"type": "boolean", "default": True},
                "anchor_date": {"type": "string"},
                "days_before": {"type": "integer", "default": 180},
                "days_after": {"type": "integer", "default": 180},
                "n_perm": {"type": "integer", "default": 500},
                "detail_level": _DETAIL_LEVEL_PROP,
            },
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
            "x402PriceUsd": "$0.02",
        },
    },
    {
        "name": "synastry_null",
        "description": "Paid ($0.05 USDC on Base): multi-chart synastry, Koch composite, Daido coherence, SRM propensity residuals, and 500-iteration real-date Monte Carlo nulls.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subjects": {"type": "array", "minItems": 2, "items": {"type": "object"}},
                "null_iterations": {"type": "integer", "default": 500},
                "detail_level": _DETAIL_LEVEL_PROP,
            },
            "required": ["subjects"],
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
            "x402PriceUsd": "$0.05",
        },
    },
    {
        "name": "relationship_dossier",
        "description": "Paid ($0.10 USDC on Base): bundled 2-person dossier combining Natal A, Natal B, 500-iteration Synastry Monte Carlo Null, Koch Composite, Daido Coherence & Human Design Partnership Composite (defaults to LLM-compact output).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subject_a": {"type": "object", "description": "Person A birth input (utc_iso or date/time/tz, optional lat/lon/name)"},
                "subject_b": {"type": "object", "description": "Person B birth input (utc_iso or date/time/tz, optional lat/lon/name)"},
                "subjects": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "object"}, "description": "Alternative 2-item array [A, B]"},
                "null_iterations": {"type": "integer", "default": 500},
                "house_system": {"type": "string", "enum": ["O", "P", "W", "E"], "default": "O"},
                "detail_level": {"type": "string", "enum": ["compact", "full"], "default": "compact"},
            },
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
            "x402PriceUsd": "$0.10",
        },
    },
]


def execute_ping_sky() -> Dict[str, Any]:
    eng = get_engine()
    now_utc = dt.datetime.now(dt.timezone.utc)
    t = eng.time_from_utc(now_utc)
    eph = eng.compute_bodies_at(t, zodiac="tropical", include_lunar_points=False)
    sun = eph["bodies"]["Sun"]
    moon = eph["bodies"]["Moon"]
    elong = (moon["longitude_deg"] - sun["longitude_deg"]) % 360.0
    phase_idx = int(((elong + 22.5) % 360.0) // 45.0)
    phase_names = [
        "New Moon", "Waxing Crescent", "First Quarter", "Waxing Gibbous",
        "Full Moon", "Waning Gibbous", "Last Quarter", "Waning Crescent",
    ]
    return {
        "ok": True,
        "engine": "skyfield-de440s-mit",
        "license": "MIT / NASA Public Domain",
        "utc_iso": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sun_sign": sun["zodiac_sign"],
        "sun_fmt": sun["fmt"],
        "moon_sign": moon["zodiac_sign"],
        "moon_fmt": moon["fmt"],
        "lunar_elongation_deg": round(elong, 2),
        "lunar_phase": phase_names[phase_idx],
        "pricing_menu": {k: v.price_usd for k, v in PAID_ROUTES.items()},
        "telemetry": TELEMETRY.snapshot(),
    }


def _wants_compact(args: Dict[str, Any], default: str = "full") -> bool:
    if args.get("compact") is True:
        return True
    lvl = str(args.get("detail_level") or default).strip().lower()
    return lvl == "compact"


def dispatch_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if name == "ping_sky":
        return execute_ping_sky()
    if name == "natal_exact":
        res = compute_natal_exact(
            utc_iso=args.get("utc_iso"),
            date=args.get("date"),
            time=args.get("time"),
            tz=args.get("tz") or "UTC",
            fold=int(args.get("fold") or 0),
            lat=args.get("lat"),
            lon=args.get("lon"),
            time_known=bool(args.get("time_known", True)),
            house_system=args.get("house_system") or "O",
            zodiac=args.get("zodiac") or "tropical",
            include_sabian=bool(args.get("include_sabian", True)),
        )
        if args.get("include_asteroids"):
            prov = get_asteroid_provider()
            res["extended_asteroids"] = prov.compute_asteroids(res["utc_iso"], args.get("asteroid_names"))
        return compact_natal(res) if _wants_compact(args) else res
    if name == "human_design":
        hd_main = compute_human_design_chart(
            utc_iso=args.get("utc_iso"),
            date=args.get("date"),
            time=args.get("time"),
            tz=args.get("tz") or "UTC",
            fold=int(args.get("fold") or 0),
            name=str(args.get("name") or "Subject"),
        )
        partner = args.get("partner")
        if isinstance(partner, dict) and (partner.get("utc_iso") or partner.get("date")):
            hd_partner = compute_human_design_chart(
                utc_iso=partner.get("utc_iso"),
                date=partner.get("date"),
                time=partner.get("time"),
                tz=partner.get("tz") or "UTC",
                fold=int(partner.get("fold") or 0),
                name=str(partner.get("name") or "Partner"),
            )
            res: Dict[str, Any] = {
                "subject": hd_main,
                "partner": hd_partner,
                "partnership_composite": compute_human_design_partnership(hd_main, hd_partner),
            }
        else:
            res = hd_main
        return compact_human_design(res) if _wants_compact(args) else res
    if name == "transit_window":
        natal = compute_natal_exact(
            utc_iso=args.get("utc_iso"),
            date=args.get("date"),
            time=args.get("time"),
            tz=args.get("tz") or "UTC",
            lat=args.get("lat"),
            lon=args.get("lon"),
            time_known=bool(args.get("time_known", True)),
            include_sabian=False,
        )
        res = compute_transit_window(
            natal,
            anchor_date=args.get("anchor_date"),
            days_before=int(args.get("days_before") or 180),
            days_after=int(args.get("days_after") or 180),
            step_hours=int(args.get("step_hours") or 12),
            max_orb=float(args.get("max_orb") or 1.0),
            n_perm=int(args.get("n_perm") or 500),
        )
        return compact_transit_window(res) if _wants_compact(args) else res
    if name == "synastry_null":
        res = compute_synastry_null(
            subjects=list(args.get("subjects") or []),
            null_iterations=int(args.get("null_iterations") or 500),
            max_orb_tight=float(args.get("max_orb_tight") or 0.5),
            max_orb_wide=float(args.get("max_orb_wide") or 2.0),
        )
        return compact_synastry_null(res) if _wants_compact(args) else res
    if name == "relationship_dossier":
        sa = args.get("subject_a")
        sb = args.get("subject_b")
        if (sa is None or sb is None) and isinstance(args.get("subjects"), list) and len(args["subjects"]) == 2:
            sa, sb = args["subjects"][0], args["subjects"][1]
        if not isinstance(sa, dict) or not isinstance(sb, dict):
            raise ValueError("relationship_dossier requires subject_a & subject_b, or subjects=[A, B].")
        level = "compact" if _wants_compact(args, default="compact") else "full"
        return compute_relationship_dossier(
            sa,
            sb,
            null_iterations=int(args.get("null_iterations") or 500),
            house_system=str(args.get("house_system") or "O"),
            detail_level=level,
        )
    raise KeyError(f"Unknown MCP tool: {name}")


async def handle_mcp_jsonrpc(request: Request) -> JSONResponse:
    body = await request.json()
    rpc_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}

    if method == "initialize":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "null-calibrated-ephemeris-hd-mcp", "version": "1.1.0"},
            },
        })

    if method == "notifications/initialized":
        return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": {}})

    if method == "ping":
        return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": {}})

    if method == "tools/list":
        return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": {"tools": MCP_TOOLS}})

    if method == "tools/call":
        t_name = params.get("name")
        t_args = dict(params.get("arguments") or {})
        embedded_x402 = t_args.pop("_x402_payment", None)

        tool_route_map = {spec.tool_name: spec for spec in PAID_ROUTES.values()}
        spec = tool_route_map.get(t_name)
        receipt = None

        if spec is not None:
            payment_hdr = request.headers.get("X-PAYMENT") or request.headers.get("PAYMENT-SIGNATURE") or embedded_x402
            api_key = request.headers.get("X-API-Key")
            resource_url = effective_base_url(request) + spec.path
            ok, receipt, err = verify_and_settle_payment(
                payment_header=payment_hdr,
                api_key=api_key,
                spec=spec,
                resource_url=resource_url,
            )
            if not ok:
                challenge = build_402_challenge(spec, resource_url, error=err or "Payment required")
                return JSONResponse(
                    status_code=402,
                    content={
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "error": {"code": -32002, "message": "402 Payment Required", "data": challenge},
                    },
                )

        try:
            t0 = time.perf_counter()
            result_obj = dispatch_tool(t_name, t_args)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            TELEMETRY.record_latency(dt_ms)
            headers = {}
            if receipt:
                encoded_receipt = base64.b64encode(json.dumps(receipt).encode("utf-8")).decode("ascii")
                headers["X-PAYMENT-RESPONSE"] = encoded_receipt
                headers["PAYMENT-RESPONSE"] = encoded_receipt
                tx_val = str(receipt.get("txHash") or receipt.get("transaction") or "").strip()
                if tx_val:
                    headers["X-Transaction-Hash"] = tx_val
                headers["Access-Control-Expose-Headers"] = (
                    "X-PAYMENT-RESPONSE, PAYMENT-RESPONSE, X-Transaction-Hash"
                )
            return JSONResponse(
                content={
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result_obj, ensure_ascii=False)}],
                        "structuredContent": result_obj,
                        "isError": False,
                    },
                },
                headers=headers,
            )
        except Exception as exc:
            return JSONResponse(
                status_code=400,
                content={
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32602, "message": str(exc)},
                },
            )

    return JSONResponse(
        status_code=404,
        content={"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": f"Method not found: {method}"}},
    )
