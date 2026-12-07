"""Option C FastAPI + x402 + MCP Server Entrypoint (100% MIT / Public-Domain Core).

Run locally:
    uvicorn x402_ephemeris_prototype.server:app --host 127.0.0.1 --port 8790
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, Request
from pydantic import BaseModel, Field, model_validator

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
from .mcp_bridge import MCP_TOOLS, execute_ping_sky, handle_mcp_jsonrpc
from .x402_gate import (
    PAID_ROUTES,
    build_payment_requirements,
    effective_base_url,
    get_x402_config,
    x402_middleware,
)

PROTOTYPE_ROOT = Path(__file__).resolve().parent

app = FastAPI(
    title="Null-Calibrated Ephemeris & Human Design x402 MCP",
    version="1.1.0",
    description="Option C Hybrid Tiered deterministic astronomy, null-calibrated synastry, Human Design, and 2-person Relationship Dossier API/MCP gated by Coinbase x402 (USDC on Base).",
)


@app.on_event("startup")
def _warmup_ephemeris() -> None:
    get_engine()


app.middleware("http")(x402_middleware)


def _resolve_detail_level(
    request: Request,
    body_level: str,
    body_compact: bool,
) -> str:
    q_compact = (request.query_params.get("compact") or "").strip().lower()
    if q_compact in ("1", "true", "yes"):
        return "compact"
    q_level = (request.query_params.get("detail_level") or "").strip().lower()
    if q_level in ("compact", "full"):
        return q_level
    if body_compact:
        return "compact"
    return body_level


class SubjectInput(BaseModel):
    name: str = "Subject"
    utc_iso: Optional[str] = None
    date: Optional[str] = None
    time: Optional[str] = None
    tz: str = "UTC"
    fold: int = 0
    lat: Optional[float] = None
    lon: Optional[float] = None
    time_known: bool = True


class NatalRequest(SubjectInput):
    house_system: str = Field(default="O", description="O=Porphyry, P=Placidus, W=Whole Sign, E=Equal")
    zodiac: str = Field(default="tropical", description="tropical or sidereal (Lahiri)")
    include_sabian: bool = True
    include_asteroids: bool = False
    asteroid_names: Optional[List[str]] = None
    detail_level: Literal["compact", "full"] = "full"
    compact: bool = False


class TransitRequest(SubjectInput):
    anchor_date: Optional[str] = None
    days_before: int = 180
    days_after: int = 180
    step_hours: int = 12
    max_orb: float = 1.0
    n_perm: int = 500
    detail_level: Literal["compact", "full"] = "full"
    compact: bool = False


class SynastryRequest(BaseModel):
    subjects: List[SubjectInput] = Field(..., min_length=2, max_length=12)
    null_iterations: int = Field(default=500, ge=50, le=2000)
    max_orb_tight: float = 0.5
    max_orb_wide: float = 2.0
    detail_level: Literal["compact", "full"] = "full"
    compact: bool = False


class HumanDesignRequest(BaseModel):
    name: str = "Subject"
    utc_iso: Optional[str] = None
    date: Optional[str] = None
    time: Optional[str] = None
    tz: str = "UTC"
    fold: int = 0
    partner: Optional[SubjectInput] = None
    detail_level: Literal["compact", "full"] = "full"
    compact: bool = False


class RelationshipDossierRequest(BaseModel):
    subject_a: Optional[SubjectInput] = None
    subject_b: Optional[SubjectInput] = None
    subjects: Optional[List[SubjectInput]] = Field(default=None, min_length=2, max_length=2)
    null_iterations: int = Field(default=500, ge=50, le=2000)
    house_system: str = Field(default="O", description="O=Porphyry, P=Placidus, W=Whole Sign, E=Equal")
    detail_level: Literal["compact", "full"] = "compact"
    compact: bool = False

    @model_validator(mode="after")
    def _ensure_two_subjects(self) -> "RelationshipDossierRequest":
        if self.subject_a is not None and self.subject_b is not None:
            return self
        if self.subjects is not None and len(self.subjects) == 2:
            self.subject_a = self.subjects[0]
            self.subject_b = self.subjects[1]
            return self
        raise ValueError("Provide either subject_a & subject_b, or subjects=[A, B].")


@app.get("/")
def root_info() -> Dict[str, Any]:
    """Root landing metadata with discovery links and pricing menu."""
    cfg = get_x402_config()
    return {
        "name": "Null-Calibrated Ephemeris & Human Design x402 MCP",
        "version": "1.1.0",
        "license": "MIT / NASA Public Domain",
        "engine": "skyfield-de440s-mit",
        "x402_mode": cfg["mode"],
        "network": cfg["network"],
        "pay_to": cfg["wallet"],
        "pricing_menu": {path: spec.price_usd for path, spec in PAID_ROUTES.items()},
        "discovery": {
            "ping_sky": "/v1/ping_sky",
            "catalog": "/v1/catalog",
            "x402_well_known": "/.well-known/x402",
            "mcp_well_known": "/.well-known/mcp.json",
            "mcp": "/mcp",
            "openapi_docs": "/docs",
        },
    }


@app.get("/.well-known/x402")
def well_known_x402(request: Request) -> Dict[str, Any]:
    """Standard x402 crawler discovery manifest listing all paid resources and requirements."""
    cfg = get_x402_config()
    base = effective_base_url(request)
    resources = []
    for path, spec in PAID_ROUTES.items():
        url = f"{base}{path}"
        accepts = [build_payment_requirements(spec, url, cfg)]
        if cfg["network"].lower() == "base":
            accepts.append(build_payment_requirements(spec, url, cfg, network_override="eip155:8453"))
        resources.append({
            "path": path,
            "url": url,
            "method": "POST",
            "priceUsd": spec.price_usd,
            "toolName": spec.tool_name,
            "description": spec.description,
            "accepts": accepts,
        })
    return {
        "x402Version": 1,
        "name": "Null-Calibrated Ephemeris & Human Design x402 MCP",
        "version": "1.1.0",
        "mode": cfg["mode"],
        "network": cfg["network"],
        "payTo": cfg["wallet"],
        "facilitator": cfg["facilitator_url"] if cfg["mode"] == "facilitator" else None,
        "mcpEndpoint": f"{base}/mcp",
        "resources": resources,
    }


@app.get("/.well-known/mcp.json")
def well_known_mcp(request: Request) -> Dict[str, Any]:
    """Serves server.json metadata alongside MCP tool definitions."""
    base = effective_base_url(request)
    meta_path = PROTOTYPE_ROOT / "server.json"
    meta: Dict[str, Any] = {}
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.setdefault("name", "io.github.jazzboson/ephemeris-human-design-mcp")
    meta.setdefault("version", "1.1.0")
    meta["endpoint"] = f"{base}/mcp"
    meta["tools"] = MCP_TOOLS
    return meta


@app.get("/v1/ping_sky")
def ping_sky() -> Dict[str, Any]:
    """Free health & sky discovery hook."""
    return execute_ping_sky()


@app.get("/v1/catalog")
def catalog() -> Dict[str, Any]:
    """Machine-readable x402 Bazaar / MCP discovery catalog."""
    cfg = get_x402_config()
    return {
        "name": "Null-Calibrated Ephemeris & Human Design MCP",
        "version": "1.1.0",
        "architecture": "Option C (100% MIT Skyfield + JPL DE440s core; optional isolated AGPL asteroid sidecar)",
        "x402_mode": cfg["mode"],
        "network": cfg["network"],
        "pay_to": cfg["wallet"],
        "endpoints": [
            {
                "path": spec.path,
                "method": "POST",
                "price_usd": spec.price_usd,
                "amount_usdc_atomic": spec.amount_atomic,
                "description": spec.description,
                "discoverable": True,
                "supports_compact": True,
            }
            for spec in PAID_ROUTES.values()
        ],
        "mcp_endpoint": "/mcp",
        "mcp_tools": MCP_TOOLS,
    }


@app.post("/v1/natal_exact")
def natal_exact_endpoint(req: NatalRequest, request: Request) -> Dict[str, Any]:
    res = compute_natal_exact(
        utc_iso=req.utc_iso,
        date=req.date,
        time=req.time,
        tz=req.tz,
        fold=req.fold,
        lat=req.lat,
        lon=req.lon,
        time_known=req.time_known,
        house_system=req.house_system,
        zodiac=req.zodiac,
        include_sabian=req.include_sabian,
    )
    if req.include_asteroids:
        prov = get_asteroid_provider()
        res["extended_asteroids"] = prov.compute_asteroids(res["utc_iso"], req.asteroid_names)
    if _resolve_detail_level(request, req.detail_level, req.compact) == "compact":
        return compact_natal(res)
    return res


@app.post("/v1/human_design")
def human_design_endpoint(req: HumanDesignRequest, request: Request) -> Dict[str, Any]:
    hd_main = compute_human_design_chart(
        utc_iso=req.utc_iso,
        date=req.date,
        time=req.time,
        tz=req.tz,
        fold=req.fold,
        name=req.name,
    )
    if req.partner is not None:
        hd_partner = compute_human_design_chart(
            utc_iso=req.partner.utc_iso,
            date=req.partner.date,
            time=req.partner.time,
            tz=req.partner.tz,
            fold=req.partner.fold,
            name=req.partner.name,
        )
        res: Dict[str, Any] = {
            "subject": hd_main,
            "partner": hd_partner,
            "partnership_composite": compute_human_design_partnership(hd_main, hd_partner),
        }
    else:
        res = hd_main
    if _resolve_detail_level(request, req.detail_level, req.compact) == "compact":
        return compact_human_design(res)
    return res


@app.post("/v1/transit_window")
def transit_window_endpoint(req: TransitRequest, request: Request) -> Dict[str, Any]:
    natal = compute_natal_exact(
        utc_iso=req.utc_iso,
        date=req.date,
        time=req.time,
        tz=req.tz,
        fold=req.fold,
        lat=req.lat,
        lon=req.lon,
        time_known=req.time_known,
        include_sabian=False,
    )
    res = compute_transit_window(
        natal,
        anchor_date=req.anchor_date,
        days_before=req.days_before,
        days_after=req.days_after,
        step_hours=req.step_hours,
        max_orb=req.max_orb,
        n_perm=req.n_perm,
    )
    if _resolve_detail_level(request, req.detail_level, req.compact) == "compact":
        return compact_transit_window(res)
    return res


@app.post("/v1/synastry_null")
def synastry_null_endpoint(req: SynastryRequest, request: Request) -> Dict[str, Any]:
    res = compute_synastry_null(
        subjects=[s.model_dump() for s in req.subjects],
        null_iterations=req.null_iterations,
        max_orb_tight=req.max_orb_tight,
        max_orb_wide=req.max_orb_wide,
    )
    if _resolve_detail_level(request, req.detail_level, req.compact) == "compact":
        return compact_synastry_null(res)
    return res


@app.post("/v1/relationship_dossier")
def relationship_dossier_endpoint(req: RelationshipDossierRequest, request: Request) -> Dict[str, Any]:
    assert req.subject_a is not None and req.subject_b is not None
    level = _resolve_detail_level(request, req.detail_level, req.compact)
    return compute_relationship_dossier(
        req.subject_a.model_dump(),
        req.subject_b.model_dump(),
        null_iterations=req.null_iterations,
        house_system=req.house_system,
        detail_level=level,
    )


@app.post("/mcp")
async def mcp_endpoint(request: Request):
    return await handle_mcp_jsonrpc(request)
