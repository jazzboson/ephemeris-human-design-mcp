"""100% MIT Pure-NumPy Spherical Trigonometry for Angles, Houses, and Hellenistic Lots."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from .skyfield_core import SIGNS, fmt_dms

DOMICILE_TRAD_MAP = {
    "Ari": "Mars", "Tau": "Venus", "Gem": "Mercury", "Can": "Moon",
    "Leo": "Sun", "Vir": "Mercury", "Lib": "Venus", "Sco": "Mars",
    "Sag": "Jupiter", "Cap": "Saturn", "Aqu": "Saturn", "Pis": "Jupiter",
}

HOUSE_SYSTEM_NAMES = {
    "O": "Porphyry",
    "P": "Placidus",
    "W": "Whole Sign",
    "E": "Equal",
}


def house_of(lon_deg: float, cusps: Optional[List[float]]) -> Optional[int]:
    if not cusps or len(cusps) != 12:
        return None
    val = float(lon_deg) % 360.0
    for h in range(12):
        c1 = float(cusps[h]) % 360.0
        c2 = float(cusps[(h + 1) % 12]) % 360.0
        span = (c2 - c1) % 360.0
        if (val - c1) % 360.0 < span:
            return h + 1
    return None


def _ecl_from_ra(ra_deg: float, eps_rad: float) -> float:
    r = math.radians(ra_deg % 360.0)
    return math.degrees(math.atan2(math.sin(r), math.cos(r) * math.cos(eps_rad))) % 360.0


def _porphyry_cusps(asc: float, mc: float) -> List[float]:
    ic = (mc + 180.0) % 360.0
    dsc = (asc + 180.0) % 360.0
    # Quadrant IV: MC (10) -> ASC (1)
    q_mc_asc = (asc - mc) % 360.0
    c10 = mc
    c11 = (mc + q_mc_asc / 3.0) % 360.0
    c12 = (mc + 2.0 * q_mc_asc / 3.0) % 360.0
    # Quadrant I: ASC (1) -> IC (4)
    q_asc_ic = (ic - asc) % 360.0
    c1 = asc
    c2 = (asc + q_asc_ic / 3.0) % 360.0
    c3 = (asc + 2.0 * q_asc_ic / 3.0) % 360.0
    return [
        c1, c2, c3, ic,
        (c11 + 180.0) % 360.0, (c12 + 180.0) % 360.0,
        dsc, (c2 + 180.0) % 360.0, (c3 + 180.0) % 360.0,
        c10, c11, c12,
    ]


def _placidus_cusps(ramc_deg: float, lat_deg: float, eps_deg: float, asc: float, mc: float) -> Tuple[List[float], bool]:
    """Iterative Placidus semi-arc solver; falls back cleanly to Porphyry above polar circle."""
    eps_rad = math.radians(eps_deg)
    tan_lat = math.tan(math.radians(lat_deg))
    ra_ic = (ramc_deg + 180.0) % 360.0

    def _solve_cusp(base_ra: float, frac: float, nocturnal: bool) -> Optional[float]:
        # Fixed-point semi-arc iteration
        lon = (mc + frac * 90.0) % 360.0 if not nocturnal else (asc + 180.0 - frac * 90.0) % 360.0
        for _ in range(32):
            sin_dec = math.sin(eps_rad) * math.sin(math.radians(lon))
            dec = math.asin(max(-0.999999, min(0.999999, sin_dec)))
            x = tan_lat * math.tan(dec)
            if abs(x) >= 0.999999:
                return None
            ad = math.asin(x)
            dsa = 90.0 + math.degrees(ad)
            nsa = 90.0 - math.degrees(ad)
            if not nocturnal:
                ra_new = (base_ra + frac * dsa) % 360.0
            else:
                ra_new = (base_ra - frac * nsa) % 360.0
            lon_new = _ecl_from_ra(ra_new, eps_rad)
            diff = abs((lon_new - lon + 180.0) % 360.0 - 180.0)
            lon = lon_new
            if diff < 1e-8:
                break
        return lon

    c11 = _solve_cusp(ramc_deg, 1.0 / 3.0, nocturnal=False)
    c12 = _solve_cusp(ramc_deg, 2.0 / 3.0, nocturnal=False)
    c2 = _solve_cusp(ra_ic, 2.0 / 3.0, nocturnal=True)
    c3 = _solve_cusp(ra_ic, 1.0 / 3.0, nocturnal=True)
    if None in (c11, c12, c2, c3):
        return _porphyry_cusps(asc, mc), True

    ic = (mc + 180.0) % 360.0
    dsc = (asc + 180.0) % 360.0
    return [
        asc, c2, c3, ic,
        (c11 + 180.0) % 360.0, (c12 + 180.0) % 360.0,
        dsc, (c2 + 180.0) % 360.0, (c3 + 180.0) % 360.0,
        mc, c11, c12,
    ], False


def compute_angles_and_houses(
    gast_hours: float,
    lat_deg: float,
    lon_deg: float,
    eps_deg: float,
    system: str = "O",
    ayanamsha_deg: float = 0.0,
) -> Dict[str, Any]:
    """Computes ASC, DSC, MC, IC, Vertex, AntiVertex, and 12 house cusps."""
    sys_code = str(system or "O").strip().upper()
    if sys_code not in HOUSE_SYSTEM_NAMES:
        sys_code = "O"

    ramc_deg = (float(gast_hours) * 15.0 + float(lon_deg)) % 360.0
    r_ramc = math.radians(ramc_deg)
    r_eps = math.radians(eps_deg)
    r_lat = math.radians(lat_deg)

    mc_trop = math.degrees(math.atan2(math.sin(r_ramc), math.cos(r_ramc) * math.cos(r_eps))) % 360.0
    asc_trop = math.degrees(
        math.atan2(math.cos(r_ramc), -(math.sin(r_ramc) * math.cos(r_eps) + math.tan(r_lat) * math.sin(r_eps)))
    ) % 360.0

    # Vertex (western intersection of prime vertical and ecliptic)
    if abs(lat_deg) < 1e-5:
        vtx_trop = (asc_trop + 180.0) % 360.0
    else:
        cot_lat = 1.0 / math.tan(r_lat)
        # Standard co-ascendant formula with lat -> 90 - lat, RAMC -> RAMC + 180
        # Equivalent direct formula: atan2(cos(ramc + pi), -(sin(ramc + pi)*cos(eps) + cot(lat)*sin(eps)))
        # Wait: let's match western horizon (colatitude = 90 - phi, RAMC_vx = RAMC + 180):
        # cos(ramc+pi) = -cos(ramc); sin(ramc+pi) = -sin(ramc); tan(90-phi) = cot(phi) ->
        # atan2(-cos(ramc), -(-sin(ramc)*cos(eps) + cot(phi)*sin(eps))) = atan2(-cos(ramc), sin(ramc)*cos(eps) - cot(phi)*sin(eps))
        vtx_trop = math.degrees(
            math.atan2(-math.cos(r_ramc), math.sin(r_ramc) * math.cos(r_eps) - cot_lat * math.sin(r_eps))
        ) % 360.0

    polar_fallback = False
    if sys_code == "P":
        cusps_trop, polar_fallback = _placidus_cusps(ramc_deg, lat_deg, eps_deg, asc_trop, mc_trop)
    elif sys_code == "W":
        c1 = math.floor(((asc_trop - ayanamsha_deg) % 360.0) / 30.0) * 30.0
        cusps_trop = [(c1 + ayanamsha_deg + 30.0 * i) % 360.0 for i in range(12)]
    elif sys_code == "E":
        cusps_trop = [(asc_trop + 30.0 * i) % 360.0 for i in range(12)]
    else:
        cusps_trop = _porphyry_cusps(asc_trop, mc_trop)

    cusps = [round((c - ayanamsha_deg) % 360.0, 6) for c in cusps_trop]
    asc = (asc_trop - ayanamsha_deg) % 360.0
    dsc = (asc + 180.0) % 360.0
    mc = (mc_trop - ayanamsha_deg) % 360.0
    ic = (mc + 180.0) % 360.0
    vtx = (vtx_trop - ayanamsha_deg) % 360.0
    avtx = (vtx + 180.0) % 360.0

    return {
        "system_code": "O" if polar_fallback else sys_code,
        "system_name": "Porphyry (polar fallback)" if polar_fallback else HOUSE_SYSTEM_NAMES[sys_code],
        "high_latitude_fallback": polar_fallback,
        "ramc_deg": round(ramc_deg, 6),
        "cusps": cusps,
        "cusps_fmt": [fmt_dms(c) for c in cusps],
        "angles": {
            "ASC": round(asc, 6),
            "DSC": round(dsc, 6),
            "MC": round(mc, 6),
            "IC": round(ic, 6),
            "Vertex": round(vtx, 6),
            "AntiVertex": round(avtx, 6),
        },
    }


def compute_lots(
    asc_deg: float,
    sun_deg: float,
    moon_deg: float,
    cusps: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Sect-verified Hellenistic Lots of Fortune, Spirit, and Rudhyar's Point of Redemption."""
    rel_sun = (sun_deg - asc_deg) % 360.0
    is_diurnal = rel_sun >= 180.0
    if is_diurnal:
        fortune = (asc_deg + moon_deg - sun_deg) % 360.0
        spirit = (asc_deg + sun_deg - moon_deg) % 360.0
    else:
        fortune = (asc_deg + sun_deg - moon_deg) % 360.0
        spirit = (asc_deg + moon_deg - sun_deg) % 360.0
    redemption = (sun_deg + moon_deg - asc_deg) % 360.0

    def _entry(lon: float, role: str) -> Dict[str, Any]:
        s = SIGNS[int(lon // 30.0) % 12]
        return {
            "lon_deg": round(lon, 4),
            "fmt": fmt_dms(lon),
            "sign": s,
            "trad_ruler": DOMICILE_TRAD_MAP[s],
            "house": house_of(lon, cusps),
            "role": role,
        }

    horizon_margin = round(min(abs(rel_sun), abs(rel_sun - 180.0), abs(360.0 - rel_sun)), 2)
    return {
        "sect": "Diurnal (Day)" if is_diurnal else "Nocturnal (Night)",
        "is_diurnal": is_diurnal,
        "horizon_margin_deg": horizon_margin,
        "near_horizon_flag": bool(horizon_margin <= 1.0),
        "LotOfFortune": _entry(fortune, "Tyche / somatic & material contingency baseline"),
        "LotOfSpirit": _entry(spirit, "Daimon / deliberate vocational agency"),
        "PointOfRedemption": _entry(redemption, "Rudhyar Sun + Moon - ASC synthesis"),
    }
