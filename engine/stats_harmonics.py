"""100% MIT Statistical Geometry, Harmonics, OOB Surprise, Transits & Real-Date Nulls.

Zero Swiss Ephemeris dependencies: operates purely on float coordinates and
Skyfield's vectorized JPL DE440s evaluator.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .houses_lots import compute_angles_and_houses, compute_lots, house_of
from .skyfield_core import (
    CLASSICAL_10,
    DATA_DIR,
    SIGNS,
    fmt_dms,
    format_dd_mmm_yyyy,
    get_engine,
    parse_flexible_date,
    resolve_utc_datetime,
)

MAJOR_ASPECTS = {
    "Conjunction": 0.0,
    "Sextile": 60.0,
    "Square": 90.0,
    "Trine": 120.0,
    "Opposition": 180.0,
}

NOT_OOB = {"Sun", "NorthNode", "SouthNode", "MeanNode", "ASC", "DSC", "MC", "IC", "Vertex", "AntiVertex"}
ANTIPODAL_MIRRORS = frozenset({"SouthNode", "DSC", "IC", "AntiVertex"})
TAUTOLOGICAL_AXES = frozenset({
    frozenset({"NorthNode", "SouthNode"}),
    frozenset({"ASC", "DSC"}),
    frozenset({"MC", "IC"}),
    frozenset({"Vertex", "AntiVertex"}),
})

RUDHYAR_PHASES = [
    (1, "Phase 1 (0-30 deg): Waxing Conjunction"),
    (2, "Phase 2 (30-60 deg): Initial Focusing"),
    (3, "Phase 3 (60-90 deg): Waxing Sextile"),
    (4, "Phase 4 (90-120 deg): First-Quarter Square"),
    (5, "Phase 5 (120-150 deg): Waxing Trine"),
    (6, "Phase 6 (150-180 deg): Waxing Quincunx"),
    (7, "Phase 7 (180-210 deg): Objective Culmination"),
    (8, "Phase 8 (210-240 deg): Waning Quincunx"),
    (9, "Phase 9 (240-270 deg): Waning Trine"),
    (10, "Phase 10 (270-300 deg): Last-Quarter Square"),
    (11, "Phase 11 (300-330 deg): Waning Sextile"),
    (12, "Phase 12 (330-360 deg): Balsamic Conjunction"),
]


@lru_cache(maxsize=1)
def _load_oob_table() -> Dict[str, Any]:
    path = DATA_DIR / "oob_conditional.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _load_sabian_table() -> List[Dict[str, Any]]:
    path = DATA_DIR / "sabian_symbols_360.json"
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, list) else raw.get("symbols", [])


def circ_sep(a: Any, b: Any) -> Any:
    return np.abs((np.asarray(a) - np.asarray(b) + 180.0) % 360.0 - 180.0)


def lookup_sabian(lon_deg: float) -> Optional[Dict[str, Any]]:
    tbl = _load_sabian_table()
    if not tbl:
        return None
    idx = int(float(lon_deg) % 360.0)
    if 0 <= idx < len(tbl):
        row = tbl[idx]
        return {
            "deg_index": idx,
            "degree_label": row.get("degree_label") or f"{(idx % 30) + 1} {SIGNS[idx // 30]}",
            "symbol": row.get("symbol") or row.get("text") or row.get("title"),
            "keynote": row.get("keynote"),
        }
    return None


def compute_oob_audit(
    longitudes: Dict[str, float],
    declinations: Dict[str, Optional[float]],
    eps_deg: float,
    decl_orb: float = 1.0,
) -> Dict[str, Any]:
    """Flags OOB & Cusp_OOB bodies with conditional surprise bits + declination parallels."""
    oob_tbl = (_load_oob_table().get("bodies") or {})
    oob_items: List[Dict[str, Any]] = []
    valid_dec: Dict[str, float] = {
        k: float(v) for k, v in declinations.items()
        if isinstance(v, (int, float)) and math.isfinite(float(v))
    }

    for body, dec in valid_dec.items():
        if body in NOT_OOB:
            continue
        ad = abs(dec)
        status = "OOB" if ad > eps_deg else ("Cusp_OOB" if ad >= 22.5 else "In")
        if status == "In":
            continue
        cond_rate = None
        bits = None
        redundant = False
        b_tbl = oob_tbl.get(body)
        if b_tbl and body in longitudes:
            bin_idx = int((float(longitudes[body]) % 360.0) // 10.0) % len(b_tbl["bin_rate"])
            rate = float(b_tbl["bin_rate"][bin_idx])
            eff_rate = max(rate, 1e-6)
            cond_rate = round(rate, 5)
            bits = round(-math.log2(eff_rate), 2)
            redundant = bool(rate > 0.50)

        oob_items.append({
            "body": body,
            "declination_deg": round(dec, 4),
            "excess_deg": round(ad - eps_deg, 4),
            "pct_max_solar": round((ad / eps_deg) * 100.0, 2),
            "status": status,
            "conditional_rate": cond_rate,
            "surprise_bits": bits,
            "redundant_with_longitude": redundant,
        })

    oob_items.sort(key=lambda x: (-(x["surprise_bits"] if x["surprise_bits"] is not None else -1.0), -abs(x["declination_deg"])))

    parallels: List[Dict[str, Any]] = []
    keys = list(valid_dec.keys())
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = keys[i], keys[j]
            if {a, b} == {"NorthNode", "SouthNode"}:
                continue
            da, db = valid_dec[a], valid_dec[b]
            same = (da >= 0) == (db >= 0)
            dev = abs(da - db) if same else abs(abs(da) - abs(db))
            if dev <= decl_orb:
                parallels.append({
                    "a": a,
                    "b": b,
                    "type": "Parallel" if same else "ContraParallel",
                    "orb_deg": round(dev, 4),
                    "orb_min": round(dev * 60.0, 1),
                })
    parallels.sort(key=lambda x: x["orb_deg"])
    return {"obliquity_deg": round(eps_deg, 5), "oob": oob_items, "parallels": parallels}


def compute_space_ruler(longitudes: Dict[str, float]) -> Dict[str, Any]:
    """Sandbach Space Ruler across Classical 10 sorted strictly by ecliptic longitude."""
    items = sorted(
        ((k, float(v) % 360.0) for k, v in longitudes.items() if k in CLASSICAL_10),
        key=lambda kv: kv[1],
    )
    if not items:
        return {"space_ruler": None, "empty_arc_deg": 0.0}
    vals = [v for _, v in items]
    names = [k for k, _ in items]
    n = len(vals)
    gaps = [(vals[(i + 1) % n] - vals[i]) % 360.0 for i in range(n)]
    spans = {names[i]: round(gaps[(i - 1) % n] + gaps[i], 2) for i in range(n)}
    sr = max(spans, key=spans.get)  # type: ignore[arg-type]
    sr_idx = names.index(sr)
    max_gap_idx = int(np.argmax(gaps))
    return {
        "space_ruler": sr,
        "empty_arc_deg": spans[sr],
        "gap_behind_deg": round(gaps[(sr_idx - 1) % n], 2),
        "gap_ahead_deg": round(gaps[sr_idx], 2),
        "neighbor_behind": names[(sr_idx - 1) % n],
        "neighbor_ahead": names[(sr_idx + 1) % n],
        "largest_single_gap_deg": round(gaps[max_gap_idx], 2),
        "largest_single_gap_pair": f"{names[max_gap_idx]} -> {names[(max_gap_idx + 1) % n]}",
        "spans": spans,
    }


def aspect_scan(
    lon_a: Dict[str, float],
    lon_b: Optional[Dict[str, float]] = None,
    speeds_a: Optional[Dict[str, float]] = None,
    speeds_b: Optional[Dict[str, float]] = None,
    aspects: Optional[Dict[str, float]] = None,
    max_orb: float = 2.0,
) -> Dict[str, Any]:
    """Wraparound-safe aspect scan with Rudhyar phase, applying/separating, and uniform expectation."""
    aspects = aspects or MAJOR_ASPECTS
    self_mode = lon_b is None
    map_b = lon_a if self_mode else lon_b
    spd_a = speeds_a or {}
    spd_b = spd_a if self_mode else (speeds_b or {})

    ka_list = list(lon_a.keys())
    kb_list = list(map_b.keys())
    hits: List[Dict[str, Any]] = []
    skipped_tautologies = 0

    for i, ka in enumerate(ka_list):
        for j, kb in enumerate(kb_list):
            if self_mode and j <= i:
                continue
            if self_mode and frozenset({ka, kb}) in TAUTOLOGICAL_AXES:
                skipped_tautologies += 1
                continue
            la = float(lon_a[ka]) % 360.0
            lb = float(map_b[kb]) % 360.0
            sa = float(spd_a.get(ka, 0.0) or 0.0)
            sb = float(spd_b.get(kb, 0.0) or 0.0)
            phase_deg = (la - lb) % 360.0
            hemi = "Waxing" if phase_deg < 180.0 else "Waning"
            r_idx = min(11, int(phase_deg // 30.0))
            sep = float(circ_sep(la, lb))

            for aname, ang in aspects.items():
                orb = abs(sep - ang)
                if orb <= max_orb:
                    next_sep = float(circ_sep((la + sa * 0.01) % 360.0, (lb + sb * 0.01) % 360.0))
                    applying = abs(next_sep - ang) < orb if (sa != 0.0 or sb != 0.0) else None
                    hits.append({
                        "a": ka,
                        "b": kb,
                        "aspect": aname,
                        "orb_deg": round(orb, 4),
                        "orb_min": round(orb * 60.0, 1),
                        "hemicycle": hemi,
                        "phase_deg": round(phase_deg, 2),
                        "rudhyar_phase": RUDHYAR_PHASES[r_idx][0],
                        "rudhyar_label": RUDHYAR_PHASES[r_idx][1],
                        "applying": applying,
                        "gaussian_kernel": round(math.exp(-0.5 * orb * orb), 4),
                    })

    if self_mode:
        n_pairs = max(0.0, (len(ka_list) * (len(ka_list) - 1) / 2.0) - skipped_tautologies)
    else:
        n_pairs = float(len(ka_list) * len(kb_list))
    exp = n_pairs * len(aspects) * (2.0 * max_orb) / 360.0
    hits.sort(key=lambda x: x["orb_deg"])
    return {
        "observed": len(hits),
        "expected_uniform": round(exp, 2),
        "obs_exp_ratio": round(len(hits) / exp, 3) if exp > 0 else None,
        "contacts": hits,
    }


def harmonic_audit(
    lon_a: Dict[str, float],
    lon_b: Optional[Dict[str, float]] = None,
    orders: Tuple[int, ...] = (5, 7, 8, 9, 11, 13),
    harm_orb_deg: float = 5.0,
) -> Dict[str, Dict[str, Any]]:
    """Audits H5, H7, H8, H9, H11, H13 resultants with Rayleigh P95 and k-test Sidak correction."""
    m = max(len(lon_a), 1)
    k_tests = max(len(orders), 1)
    exp_r = round(math.sqrt(math.pi) / (2.0 * math.sqrt(m)), 4)
    p95_r = round(math.sqrt(-math.log(0.05) / m), 4)
    alpha_sidak = 1.0 - (0.95 ** (1.0 / k_tests))
    p95_sidak = round(math.sqrt(-math.log(alpha_sidak) / m), 4)

    out: Dict[str, Dict[str, Any]] = {}
    for n in orders:
        ha = {k: (float(v) * n) % 360.0 for k, v in lon_a.items()}
        z_a = np.mean([np.exp(1j * math.radians(v)) for v in ha.values()]) if ha else 0.0
        r_n = round(float(np.abs(z_a)), 4)
        mean_ang = round(float(math.degrees(np.angle(z_a)) % 360.0), 2) if ha else 0.0
        hb = {k: (float(v) * n) % 360.0 for k, v in lon_b.items()} if lon_b else None
        scan = aspect_scan(ha, hb, aspects={"H_Conj": 0.0, "H_Opp": 180.0}, max_orb=harm_orb_deg)
        for c in scan["contacts"]:
            c["ecl_equiv_orb_min"] = round((c["orb_deg"] / n) * 60.0, 1)

        out[f"H{n}"] = {
            "order": n,
            "R_n": r_n,
            "mean_angle_deg": mean_ang,
            "expected_R_uniform": exp_r,
            "rayleigh_95": p95_r,
            "sidak_95": p95_sidak,
            "clears_rayleigh_95": bool(r_n >= p95_r),
            "clears_sidak_95": bool(r_n >= p95_sidak),
            "observed_hits": scan["observed"],
            "expected_hits": scan["expected_uniform"],
            "contacts": scan["contacts"],
        }
    return out


def compute_natal_exact(
    *,
    utc_iso: Optional[str] = None,
    date: Optional[str] = None,
    time: Optional[str] = None,
    tz: str = "UTC",
    fold: int = 0,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    time_known: bool = True,
    house_system: str = "O",
    zodiac: str = "tropical",
    include_sabian: bool = True,
) -> Dict[str, Any]:
    """Computes full deterministic natal chart on MIT Skyfield + JPL DE440s."""
    eng = get_engine()
    utc_dt, tz_warn = resolve_utc_datetime(
        utc_iso=utc_iso, date=date, time=time, tz=tz, fold=fold, time_known=time_known
    )
    t = eng.time_from_utc(utc_dt)
    ephem = eng.compute_bodies_at(t, zodiac=zodiac, include_lunar_points=True)
    bodies = ephem["bodies"]

    # Enforce strict Birth-Time Gate on Moon when time_known=False
    withheld: List[str] = []
    if not time_known:
        withheld.extend(["Moon", "ASC", "DSC", "MC", "IC", "Vertex", "AntiVertex", "Houses", "Lots"])
        bodies.pop("Moon", None)

    houses = None
    lots = None
    if time_known and lat is not None and lon is not None:
        houses = compute_angles_and_houses(
            gast_hours=float(t.gast),
            lat_deg=float(lat),
            lon_deg=float(lon),
            eps_deg=float(ephem["obliquity_deg"]),
            system=house_system,
            ayanamsha_deg=float(ephem["ayanamsha_deg"]),
        )
        for ang_name, ang_lon in houses["angles"].items():
            s_idx = int(ang_lon // 30.0) % 12
            bodies[ang_name] = {
                "longitude_deg": ang_lon,
                "tropical_longitude_deg": round((ang_lon + ephem["ayanamsha_deg"]) % 360.0, 6),
                "zodiac_sign": ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
                                "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"][s_idx],
                "zodiac_abbr": SIGNS[s_idx],
                "zodiac_deg": round(ang_lon % 30.0, 6),
                "fmt": fmt_dms(ang_lon),
                "latitude_deg": 0.0,
                "declination_deg": None,
                "distance_au": None,
                "speed_deg_per_day": None,
                "retrograde": False,
            }
        for bname, bdata in bodies.items():
            bdata["house"] = house_of(bdata["longitude_deg"], houses["cusps"])
        lots = compute_lots(
            asc_deg=houses["angles"]["ASC"],
            sun_deg=bodies["Sun"]["longitude_deg"],
            moon_deg=bodies["Moon"]["longitude_deg"],
            cusps=houses["cusps"],
        )
    elif time_known:
        withheld.extend(["ASC", "DSC", "MC", "IC", "Vertex", "AntiVertex", "Houses", "Lots"])

    longitudes = {k: v["longitude_deg"] for k, v in bodies.items()}
    speeds = {k: v["speed_deg_per_day"] for k, v in bodies.items() if v.get("speed_deg_per_day") is not None}
    declinations = {k: v.get("declination_deg") for k, v in bodies.items()}

    c10_lons = {k: longitudes[k] for k in CLASSICAL_10 if k in longitudes}
    active_lons = {k: v for k, v in longitudes.items() if k not in ANTIPODAL_MIRRORS}

    sabian = None
    if include_sabian:
        sab_keys = [k for k in ("Sun", "Moon", "ASC", "MC", "Saturn", "NorthNode") if k in longitudes]
        sabian = {k: lookup_sabian(longitudes[k]) for k in sab_keys}
        if lots:
            sabian["LotOfFortune"] = lookup_sabian(lots["LotOfFortune"]["lon_deg"])
            sabian["LotOfSpirit"] = lookup_sabian(lots["LotOfSpirit"]["lon_deg"])

    return {
        "engine": "skyfield-de440s-mit",
        "license": "MIT / NASA Public Domain",
        "utc_iso": utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "birth_display": format_dd_mmm_yyyy(utc_dt) if time_known else f"{format_dd_mmm_yyyy(utc_dt.date())} (Noon UTC, time unknown)",
        "tz_warning": tz_warn,
        "time_known": time_known,
        "withheld_points": withheld,
        "obliquity_deg": ephem["obliquity_deg"],
        "zodiac": ephem["zodiac"],
        "ayanamsha_deg": ephem["ayanamsha_deg"],
        "bodies": bodies,
        "houses": houses,
        "lots": lots,
        "space_ruler": compute_space_ruler(longitudes),
        "oob_audit": compute_oob_audit(longitudes, declinations, eps_deg=ephem["obliquity_deg"]),
        "aspects_classical_2deg": aspect_scan(c10_lons, None, speeds, None, max_orb=2.0),
        "aspects_full_05deg": aspect_scan(active_lons, None, speeds, None, max_orb=0.5),
        "harmonics": harmonic_audit(c10_lons),
        "sabian_highlights": sabian,
    }


def compute_transit_window(
    natal: Dict[str, Any],
    *,
    anchor_date: Optional[str] = None,
    days_before: int = 180,
    days_after: int = 180,
    step_hours: int = 12,
    max_orb: float = 1.0,
    n_perm: int = 500,
) -> Dict[str, Any]:
    """Chronological station + multi-pass exact-hit transit ledger + 500-run circular-shift null."""
    eng = get_engine()
    if anchor_date:
        d_anc = parse_flexible_date(anchor_date)
        anchor_dt = dt.datetime(d_anc.year, d_anc.month, d_anc.day, 12, 0, tzinfo=dt.timezone.utc)
    else:
        now = dt.datetime.now(dt.timezone.utc)
        anchor_dt = now.replace(hour=12, minute=0, second=0, microsecond=0)

    t_anc = eng.time_from_utc(anchor_dt)
    total_hours = (int(days_before) + int(days_after)) * 24
    n_steps = max(3, int(total_hours // step_hours) + 1)
    offsets_days = np.linspace(-float(days_before), float(days_after), n_steps)
    jd_tt_arr = float(t_anc.tt) + offsets_days
    anchor_idx = int(np.argmin(np.abs(offsets_days)))
    times = [anchor_dt + dt.timedelta(days=float(d)) for d in offsets_days]

    transit_bodies = ("Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto")
    local_catalysts = ("Mars", "Jupiter", "Saturn")
    lons_map, spds_map = eng.compute_longitudes_speeds_batch(jd_tt_arr, transit_bodies, with_speeds=True)

    # Targets from natal chart
    natal_bodies = natal["bodies"]
    targets: List[Tuple[str, float]] = [
        (k, float(v["longitude_deg"]))
        for k, v in natal_bodies.items()
        if k in ("Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "NorthNode", "ASC", "MC")
    ]
    if natal.get("lots"):
        targets.append(("LotOfFortune", float(natal["lots"]["LotOfFortune"]["lon_deg"])))
        targets.append(("LotOfSpirit", float(natal["lots"]["LotOfSpirit"]["lon_deg"])))

    stations: List[Dict[str, Any]] = []
    exact_hits: List[Dict[str, Any]] = []
    cat_curves: Dict[str, np.ndarray] = {}
    total_catalyst_load = np.zeros(n_steps, dtype=float)
    total_slow_load = np.zeros(n_steps, dtype=float)

    aspect_weights = {
        "Conjunction": (0.0, 1.0),
        "Opposition": (180.0, 1.0),
        "Square": (90.0, 0.9),
        "Trine": (120.0, 0.65),
        "Sextile": (60.0, 0.55),
    }

    for body in transit_bodies:
        lons = lons_map[body]
        spds = spds_map[body]

        # Station detection via speed zero-crossings
        for i in range(1, len(spds)):
            s0, s1 = spds[i - 1], spds[i]
            if (s0 > 0 and s1 <= 0) or (s0 < 0 and s1 >= 0):
                frac = abs(s0) / max(abs(s0 - s1), 1e-12)
                t_st = times[i - 1] + (times[i] - times[i - 1]) * frac
                lon_st = (lons[i - 1] + ((lons[i] - lons[i - 1] + 180.0) % 360.0 - 180.0) * frac) % 360.0
                stations.append({
                    "body": body,
                    "kind": "SRx" if s1 <= 0 else "SD",
                    "utc_iso": t_st.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "date": format_dd_mmm_yyyy(t_st.date()),
                    "longitude_deg": round(float(lon_st), 4),
                    "fmt": fmt_dms(float(lon_st)),
                })

        abs_spd = np.abs(spds)
        med_spd = max(float(np.median(abs_spd)), 1e-4)
        st_boost = np.clip(1.0 + np.exp(-abs_spd / (0.25 * med_spd)), 1.0, 2.0) if body in local_catalysts else 1.0
        body_load = np.zeros(n_steps, dtype=float)

        for t_name, t_lon in targets:
            sep = circ_sep(lons, t_lon)
            for aname, (ang, wt) in aspect_weights.items():
                orb = np.abs(sep - ang)
                inside = orb <= max_orb
                if not np.any(inside):
                    continue
                k = np.zeros(n_steps, dtype=float)
                k[inside] = 0.5 * (1.0 + np.cos(math.pi * orb[inside] / max_orb)) * wt
                body_load += k * st_boost

                # Contiguous multi-pass extraction (keeps 3-pass Rx loops separated)
                idx_on = np.where(inside)[0]
                groups: List[np.ndarray] = []
                start = 0
                for m in range(1, len(idx_on)):
                    if idx_on[m] - idx_on[m - 1] > 2:
                        groups.append(idx_on[start:m])
                        start = m
                groups.append(idx_on[start:])

                for p_num, grp in enumerate(groups, start=1):
                    best_i = int(grp[np.argmin(orb[grp])])
                    phase_deg = float((lons[best_i] - t_lon) % 360.0)
                    r_idx = min(11, int(phase_deg // 30.0))
                    exact_hits.append({
                        "transiting": body,
                        "aspect": aname,
                        "natal_target": t_name,
                        "pass_number": p_num,
                        "total_passes_in_window": len(groups),
                        "peak_utc_iso": times[best_i].strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "peak_date": format_dd_mmm_yyyy(times[best_i].date()),
                        "window_start": format_dd_mmm_yyyy(times[int(grp[0])].date()),
                        "window_end": format_dd_mmm_yyyy(times[int(grp[-1])].date()),
                        "min_orb_deg": round(float(orb[best_i]), 4),
                        "motion": "Rx" if spds[best_i] < 0 else "Dir",
                        "hemicycle": "Waxing" if phase_deg < 180.0 else "Waning",
                        "rudhyar_phase": RUDHYAR_PHASES[r_idx][0],
                        "rudhyar_label": RUDHYAR_PHASES[r_idx][1],
                    })

        if body in local_catalysts:
            cat_curves[body] = body_load
            total_catalyst_load += body_load
        else:
            total_slow_load += body_load

    # 500-iteration circular-shift permutation null
    rng = np.random.default_rng(20261206)
    obs_anchor = float(total_catalyst_load[anchor_idx])
    obs_peak = float(np.max(total_catalyst_load))
    null_anchor = np.empty(n_perm, dtype=float)
    null_peak = np.empty(n_perm, dtype=float)
    for b_i in range(n_perm):
        sim = np.zeros(n_steps, dtype=float)
        for body in local_catalysts:
            sim += np.roll(cat_curves[body], int(rng.integers(0, n_steps)))
        null_anchor[b_i] = sim[anchor_idx]
        null_peak[b_i] = np.max(sim)

    stations.sort(key=lambda x: x["utc_iso"])
    exact_hits.sort(key=lambda x: (x["peak_utc_iso"], x["min_orb_deg"]))

    return {
        "engine": "skyfield-de440s-mit",
        "anchor_utc_iso": anchor_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "span_days": [-int(days_before), int(days_after)],
        "step_hours": step_hours,
        "max_orb_deg": max_orb,
        "stations": stations,
        "exact_hits_count": len(exact_hits),
        "exact_hits": exact_hits,
        "null_calibration": {
            "n_perm": n_perm,
            "catalyst_bodies": list(local_catalysts),
            "observed_anchor_load": round(obs_anchor, 3),
            "null_anchor_mean": round(float(np.mean(null_anchor)), 3),
            "anchor_pointwise_p": round(float((np.sum(null_anchor >= obs_anchor) + 1) / (n_perm + 1)), 4),
            "observed_window_peak_load": round(obs_peak, 3),
            "null_peak_mean": round(float(np.mean(null_peak)), 3),
            "window_maxstat_p": round(float((np.sum(null_peak >= obs_peak) + 1) / (n_perm + 1)), 4),
            "slow_background_mean_load": round(float(np.mean(total_slow_load)), 3),
        },
    }


def _koch_balance_point(lons: List[float]) -> float:
    n = len(lons)
    if n == 0:
        return 0.0
    s_lons = sorted(float(x) % 360.0 for x in lons)
    mean0 = sum(s_lons) / n
    best_mu = mean0 % 360.0
    best_ssd = float("inf")
    arr = np.array(s_lons)
    for k in range(n):
        cand = (mean0 + (360.0 * k) / n) % 360.0
        diffs = np.abs((arr - cand + 180.0) % 360.0 - 180.0)
        ssd = float(np.sum(diffs * diffs))
        if ssd < best_ssd - 1e-9:
            best_ssd = ssd
            best_mu = cand
    return round(best_mu, 4)


def compute_synastry_null(
    subjects: List[Dict[str, Any]],
    *,
    null_iterations: int = 500,
    max_orb_tight: float = 0.5,
    max_orb_wide: float = 2.0,
) -> Dict[str, Any]:
    """Multi-chart synastry + Koch composite + Daido coherence + 500-run real-date Monte Carlo null."""
    if len(subjects) < 2:
        raise ValueError("synastry_null requires at least 2 subjects.")

    eng = get_engine()
    charts: List[Dict[str, Any]] = []
    birth_jds: List[float] = []
    for idx, s in enumerate(subjects):
        name = str(s.get("name") or f"Subject_{idx + 1}")
        natal = compute_natal_exact(
            utc_iso=s.get("utc_iso"),
            date=s.get("date"),
            time=s.get("time"),
            tz=s.get("tz") or "UTC",
            lat=s.get("lat"),
            lon=s.get("lon"),
            time_known=bool(s.get("time_known", True)),
            include_sabian=False,
        )
        utc_dt, _ = resolve_utc_datetime(
            utc_iso=s.get("utc_iso"),
            date=s.get("date"),
            time=s.get("time"),
            tz=s.get("tz") or "UTC",
            time_known=bool(s.get("time_known", True)),
        )
        birth_jds.append(float(eng.time_from_utc(utc_dt).tt))
        charts.append({"name": name, "natal": natal})

    # Classical-10 longitudes (time-independent planets for exact real-date Monte Carlo comparability)
    c10_active = [b for b in CLASSICAL_10 if all(b in ch["natal"]["bodies"] for ch in charts)]
    c10_maps = [{b: ch["natal"]["bodies"][b]["longitude_deg"] for b in c10_active} for ch in charts]
    full_maps = [
        {k: v["longitude_deg"] for k, v in ch["natal"]["bodies"].items() if k not in ANTIPODAL_MIRRORS}
        for ch in charts
    ]
    full_speeds = [
        {k: v["speed_deg_per_day"] for k, v in ch["natal"]["bodies"].items() if v.get("speed_deg_per_day") is not None}
        for ch in charts
    ]

    pairs: List[Dict[str, Any]] = []
    obs_c10_tight = 0
    obs_c10_wide = 0
    pair_tight_map: Dict[Tuple[str, str], int] = {}

    for i in range(len(charts)):
        for j in range(i + 1, len(charts)):
            na, nb = charts[i]["name"], charts[j]["name"]
            scan_full_tight = aspect_scan(full_maps[i], full_maps[j], full_speeds[i], full_speeds[j], max_orb=max_orb_tight)
            scan_full_wide = aspect_scan(full_maps[i], full_maps[j], full_speeds[i], full_speeds[j], max_orb=max_orb_wide)
            scan_c10_tight = aspect_scan(c10_maps[i], c10_maps[j], max_orb=max_orb_tight)
            scan_c10_wide = aspect_scan(c10_maps[i], c10_maps[j], max_orb=max_orb_wide)

            obs_c10_tight += scan_c10_tight["observed"]
            obs_c10_wide += scan_c10_wide["observed"]
            pair_tight_map[(na, nb)] = scan_full_tight["observed"]
            pair_tight_map[(nb, na)] = scan_full_tight["observed"]

            pairs.append({
                "pair": f"{na} x {nb}",
                "full_tight_05deg": scan_full_tight,
                "full_wide_2deg": scan_full_wide,
                "classical10_tight_count": scan_c10_tight["observed"],
                "classical10_wide_count": scan_c10_wide["observed"],
            })

    # Vectorized Real-Date Monte Carlo Nulls on Classical-10 (valid DE440s bounds: JD 2396760..2506340)
    jd_min_safe, jd_max_safe = 2396760.0, 2506340.0
    n_iter = max(50, int(null_iterations))
    rng = np.random.default_rng(20261206)
    n_subj = len(charts)
    base_jds = np.array(birth_jds, dtype=float)
    span_days = 365.25 * 30.0  # +/-30 yr real-date window

    # Null A: rigid epoch shifts (preserves exact pairwise age differences)
    min_shift = max(-span_days, jd_min_safe - float(np.min(base_jds)))
    max_shift = min(span_days, jd_max_safe - float(np.max(base_jds)))
    if min_shift >= max_shift:
        min_shift, max_shift = -365.25, 365.25
    rigid_shifts = rng.uniform(min_shift, max_shift, size=n_iter)
    rigid_jds = (base_jds[:, None] + rigid_shifts[None, :]).reshape(-1)  # (n_subj * n_iter,)

    # Null B: independent cohort dates around group birth span
    lo_ind = max(jd_min_safe, float(np.min(base_jds)) - 365.25 * 15.0)
    hi_ind = min(jd_max_safe, float(np.max(base_jds)) + 365.25 * 15.0)
    indep_jds = rng.uniform(lo_ind, hi_ind, size=n_subj * n_iter)

    def _eval_null_batch(flat_jds: np.ndarray) -> Dict[str, Any]:
        lons_dict, _ = eng.compute_longitudes_speeds_batch(flat_jds, c10_active, with_speeds=False)
        # Shape: (n_subj, n_iter, n_bodies)
        cube = np.stack([lons_dict[b].reshape(n_subj, n_iter) for b in c10_active], axis=-1)
        counts_tight = np.zeros(n_iter, dtype=int)
        counts_wide = np.zeros(n_iter, dtype=int)
        asp_angles = np.array([0.0, 60.0, 90.0, 120.0, 180.0])
        for i in range(n_subj):
            for j in range(i + 1, n_subj):
                # Pairwise body differences: (n_iter, n_b, n_b)
                diff = np.abs((cube[i, :, :, None] - cube[j, :, None, :] + 180.0) % 360.0 - 180.0)
                # Closest aspect distance: (n_iter, n_b, n_b)
                orb = np.min(np.abs(diff[..., None] - asp_angles[None, None, None, :]), axis=-1)
                counts_tight += np.sum(orb <= max_orb_tight, axis=(1, 2))
                counts_wide += np.sum(orb <= max_orb_wide, axis=(1, 2))

        def _summary(arr: np.ndarray, obs: int) -> Dict[str, Any]:
            mu = float(np.mean(arr))
            sd = float(np.std(arr))
            z = (obs - mu) / sd if sd > 1e-9 else 0.0
            p_val = float((np.sum(arr >= obs) + 1) / (n_iter + 1))
            pct = float(np.mean(arr <= obs) * 100.0)
            return {
                "observed": int(obs),
                "null_mean": round(mu, 2),
                "null_sd": round(sd, 2),
                "z_score": round(z, 2),
                "percentile": round(pct, 1),
                "p_value_davison_hinkley": round(p_val, 4),
            }

        return {
            "tight_05deg": _summary(counts_tight, obs_c10_tight),
            "wide_2deg": _summary(counts_wide, obs_c10_wide),
        }

    null_rigid = _eval_null_batch(rigid_jds)
    null_indep = _eval_null_batch(indep_jds)

    # Daido coherence & Koch composite
    daido = []
    composite_lons: Dict[str, float] = {}
    for b in c10_active:
        vals = [m[b] for m in c10_maps]
        rads = np.radians(vals)
        rho1 = round(float(np.abs(np.mean(np.exp(1j * rads)))), 4)
        rho2 = round(float(np.abs(np.mean(np.exp(2j * rads)))), 4)
        composite_lons[b] = _koch_balance_point(vals)
        daido.append({
            "body": b,
            "rho_1": rho1,
            "rho_2": rho2,
            "uniform_floor": round(1.0 / math.sqrt(n_subj), 4),
            "balance_point_deg": composite_lons[b],
            "balance_point_fmt": fmt_dms(composite_lons[b]),
        })

    # Kenny SRM Propensity Subtraction (when n >= 3)
    srm = None
    if n_subj >= 3:
        names = [ch["name"] for ch in charts]
        all_cnts = [pair_tight_map[(names[i], names[j])] for i in range(n_subj) for j in range(i + 1, n_subj)]
        grand_mean = float(np.mean(all_cnts)) if all_cnts else 0.0
        prop = {nm: float(np.mean([pair_tight_map[(nm, o)] for o in names if o != nm])) for nm in names}
        residuals = []
        for i in range(n_subj):
            for j in range(i + 1, n_subj):
                a, b = names[i], names[j]
                obs = pair_tight_map[(a, b)]
                exp_srm = prop[a] + prop[b] - grand_mean
                residuals.append({
                    "pair": f"{a} x {b}",
                    "observed_05deg": obs,
                    "srm_expected": round(exp_srm, 2),
                    "srm_residual": round(obs - exp_srm, 2),
                })
        srm = {
            "grand_mean_05deg": round(grand_mean, 2),
            "member_propensity": {k: round(v, 2) for k, v in prop.items()},
            "pair_residuals": residuals,
        }

    return {
        "engine": "skyfield-de440s-mit",
        "subject_count": n_subj,
        "subjects": [ch["name"] for ch in charts],
        "pairs": pairs,
        "monte_carlo_real_date_null": {
            "n_iterations": n_iter,
            "bodies_tested": c10_active,
            "rigid_epoch_shift_null": null_rigid,
            "independent_cohort_date_null": null_indep,
        },
        "daido_and_koch_composite": daido,
        "srm_propensity": srm,
    }
