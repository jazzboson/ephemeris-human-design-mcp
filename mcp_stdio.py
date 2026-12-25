"""Official FastMCP stdio entrypoint for local Claude Desktop / Cursor / Antigravity mounting.

Run with:
    python -m x402_ephemeris_prototype.mcp_stdio
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:  # mcp 1.x fallback
    from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .mcp_bridge import dispatch_tool

mcp = FastMCP("Null-Calibrated Ephemeris & Human Design MCP")


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def ping_sky() -> Dict[str, Any]:
    """Free sky health check returning current UTC Sun/Moon positions and x402 pricing."""
    return dispatch_tool("ping_sky", {})


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def natal_exact(
    utc_iso: Optional[str] = None,
    date: Optional[str] = None,
    time: Optional[str] = None,
    tz: str = "UTC",
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    time_known: bool = True,
    house_system: str = "O",
    zodiac: str = "tropical",
    include_asteroids: bool = False,
    detail_level: str = "full",
) -> Dict[str, Any]:
    """Exact JPL DE440s natal chart, declinations, OOB surprise bits, houses, Lots & Harmonics."""
    return dispatch_tool("natal_exact", {
        "utc_iso": utc_iso, "date": date, "time": time, "tz": tz,
        "lat": lat, "lon": lon, "time_known": time_known,
        "house_system": house_system, "zodiac": zodiac,
        "include_asteroids": include_asteroids,
        "detail_level": detail_level,
    })


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def human_design(
    name: str = "Subject",
    utc_iso: Optional[str] = None,
    date: Optional[str] = None,
    time: Optional[str] = None,
    tz: str = "UTC",
    partner: Optional[Dict[str, Any]] = None,
    detail_level: str = "full",
) -> Dict[str, Any]:
    """Deterministic Human Design BodyGraph (26 activations, -88 deg Design arc, Type, Authority, Arrows, Composite)."""
    return dispatch_tool("human_design", {
        "name": name, "utc_iso": utc_iso, "date": date, "time": time, "tz": tz,
        "partner": partner, "detail_level": detail_level,
    })


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def transit_window(
    utc_iso: Optional[str] = None,
    date: Optional[str] = None,
    time: Optional[str] = None,
    tz: str = "UTC",
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    time_known: bool = True,
    anchor_date: Optional[str] = None,
    days_before: int = 180,
    days_after: int = 180,
    n_perm: int = 500,
    detail_level: str = "full",
) -> Dict[str, Any]:
    """Chronological stations, multi-pass exact-hit transit ledger & 500-run permutation null."""
    return dispatch_tool("transit_window", {
        "utc_iso": utc_iso, "date": date, "time": time, "tz": tz,
        "lat": lat, "lon": lon, "time_known": time_known,
        "anchor_date": anchor_date, "days_before": days_before, "days_after": days_after,
        "n_perm": n_perm, "detail_level": detail_level,
    })


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def synastry_null(
    subjects: List[Dict[str, Any]],
    null_iterations: int = 500,
    detail_level: str = "full",
) -> Dict[str, Any]:
    """Multi-chart synastry, Koch composite, Daido coherence & 500-run real-date Monte Carlo nulls."""
    return dispatch_tool("synastry_null", {
        "subjects": subjects,
        "null_iterations": null_iterations,
        "detail_level": detail_level,
    })


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def relationship_dossier(
    subject_a: Optional[Dict[str, Any]] = None,
    subject_b: Optional[Dict[str, Any]] = None,
    subjects: Optional[List[Dict[str, Any]]] = None,
    null_iterations: int = 500,
    house_system: str = "O",
    detail_level: str = "compact",
) -> Dict[str, Any]:
    """Bundled 2-person Relationship Dossier: Natal A + B + Synastry Monte Carlo Null + Koch Composite + HD Partnership."""
    return dispatch_tool("relationship_dossier", {
        "subject_a": subject_a,
        "subject_b": subject_b,
        "subjects": subjects,
        "null_iterations": null_iterations,
        "house_system": house_system,
        "detail_level": detail_level,
    })


if __name__ == "__main__":
    mcp.run()
