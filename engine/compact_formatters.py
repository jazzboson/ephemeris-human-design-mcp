"""LLM-optimized Compact Formatters & Bundled Relationship Dossier Engine (100% MIT).

Reduces full multi-kilobyte/50-page ephemeris payloads into ~1.5-4 KB summaries
without sacrificing statistical precision, exact dates, or Human Design labels.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List

from .human_design import compute_human_design_chart, compute_human_design_partnership
from .stats_harmonics import (
    compute_natal_exact,
    compute_synastry_null,
)

NATAL_BODY_ORDER = (
    "Sun",
    "Moon",
    "Mercury",
    "Venus",
    "Mars",
    "Jupiter",
    "Saturn",
    "Uranus",
    "Neptune",
    "Pluto",
    "NorthNode",
    "Lilith",
    "ASC",
    "MC",
    "Vertex",
)


def _fmt_placement(b: Dict[str, Any]) -> str:
    rx = " Rx" if b.get("retrograde") else ""
    house = f" (H{b['house']})" if b.get("house") else ""
    return f"{b['fmt']}{rx}{house}"


def compact_natal(res: Dict[str, Any]) -> Dict[str, Any]:
    """Compacts compute_natal_exact() output to ~1.5-2.5 KB for autonomous agents."""
    bodies = res.get("bodies") or {}
    placements = {
        k: _fmt_placement(bodies[k])
        for k in NATAL_BODY_ORDER
        if k in bodies
    }

    lots_raw = res.get("lots")
    lots_compact = None
    if isinstance(lots_raw, dict):
        lots_compact = {}
        for lkey in ("LotOfFortune", "LotOfSpirit", "PointOfRedemption"):
            lot = lots_raw.get(lkey)
            if isinstance(lot, dict):
                h_str = f"H{lot['house']}, " if lot.get("house") else ""
                lots_compact[lkey] = f"{lot['fmt']} ({h_str}ruler {lot['trad_ruler']})"

    sr = res.get("space_ruler") or {}
    sr_compact = {
        k: sr[k]
        for k in ("space_ruler", "empty_arc_deg", "largest_single_gap_deg", "largest_single_gap_pair")
        if k in sr
    }

    oob_raw = res.get("oob_audit") or {}
    oob_highlights = {
        "obliquity_deg": oob_raw.get("obliquity_deg"),
        "oob": oob_raw.get("oob") or [],
        "top_parallels": (oob_raw.get("parallels") or [])[:5],
    }

    # Deduplicate tightest contacts across full_05deg and classical_2deg
    seen_pairs = set()
    tight_aspects: List[Dict[str, Any]] = []
    full_contacts = (res.get("aspects_full_05deg") or {}).get("contacts") or []
    class_contacts = (res.get("aspects_classical_2deg") or {}).get("contacts") or []
    for c in sorted(full_contacts + class_contacts, key=lambda x: x["orb_deg"]):
        sig = (tuple(sorted((c["a"], c["b"]))), c["aspect"])
        if sig in seen_pairs:
            continue
        seen_pairs.add(sig)
        tight_aspects.append({
            "aspect": f"{c['a']} {c['aspect']} {c['b']}",
            "orb_deg": c["orb_deg"],
            "applying": c.get("applying"),
            "rudhyar_label": c.get("rudhyar_label"),
        })
        if len(tight_aspects) >= 10:
            break

    harm_raw = res.get("harmonics") or {}
    sig_harms = {
        k: {
            "order": v["order"],
            "R_n": v["R_n"],
            "rayleigh_95": v["rayleigh_95"],
            "clears_rayleigh_95": v["clears_rayleigh_95"],
            "clears_sidak_95": v["clears_sidak_95"],
            "top_contacts": [
                {
                    "a": hc["a"],
                    "b": hc["b"],
                    "aspect": hc["aspect"],
                    "ecl_equiv_orb_min": hc.get("ecl_equiv_orb_min"),
                }
                for hc in (v.get("contacts") or [])[:3]
            ],
        }
        for k, v in harm_raw.items()
        if v.get("clears_rayleigh_95")
    }
    if not sig_harms and harm_raw:
        top_k = max(harm_raw.keys(), key=lambda hk: harm_raw[hk]["R_n"])
        v = harm_raw[top_k]
        sig_harms = {
            top_k: {
                "order": v["order"],
                "R_n": v["R_n"],
                "rayleigh_95": v["rayleigh_95"],
                "clears_rayleigh_95": v["clears_rayleigh_95"],
                "clears_sidak_95": v["clears_sidak_95"],
                "top_contacts": [
                    {
                        "a": hc["a"],
                        "b": hc["b"],
                        "aspect": hc["aspect"],
                        "ecl_equiv_orb_min": hc.get("ecl_equiv_orb_min"),
                    }
                    for hc in (v.get("contacts") or [])[:3]
                ],
            }
        }

    sabian_raw = res.get("sabian_highlights") or {}
    sabian_compact = (
        {k: f"{v['degree_label']}: {v['symbol']}" for k, v in sabian_raw.items() if v}
        if sabian_raw
        else None
    )

    out: Dict[str, Any] = {
        "engine": res.get("engine"),
        "detail_level": "compact",
        "utc_iso": res.get("utc_iso"),
        "birth_display": res.get("birth_display"),
        "time_known": res.get("time_known"),
        "zodiac": res.get("zodiac"),
        "withheld_points": res.get("withheld_points") or [],
        "house_system": (res.get("houses") or {}).get("system_name"),
        "sect": (lots_raw or {}).get("sect"),
        "placements": placements,
        "lots": lots_compact,
        "space_ruler": sr_compact,
        "oob_highlights": oob_highlights,
        "tight_aspects": tight_aspects,
        "classical_2deg_obs_exp_ratio": (res.get("aspects_classical_2deg") or {}).get("obs_exp_ratio"),
        "significant_harmonics": sig_harms,
        "sabian_highlights": sabian_compact,
    }
    if "extended_asteroids" in res:
        out["extended_asteroids"] = res["extended_asteroids"]
    return out


def _compact_single_hd(hd: Dict[str, Any]) -> Dict[str, Any]:
    prof = hd.get("profile") or {}
    cross = hd.get("incarnation_cross") or {}
    vars_raw = hd.get("variables") or {}
    vars_compact = {
        k: vars_raw[k]
        for k in (
            "code",
            "determination",
            "determination_subtype",
            "cognition",
            "environment",
            "environment_subtype",
            "motivation",
            "perspective",
            "arrows",
        )
        if k in vars_raw
    }

    def _fmt_act(act_map: Dict[str, Any]) -> Dict[str, str]:
        res_act: Dict[str, str] = {}
        for b in ("Sun", "Earth", "NorthNode", "Moon"):
            if b in act_map:
                a = act_map[b]
                dig = f" {a['dignity']}" if a.get("dignity") else ""
                res_act[b] = f"{a['gate']}.{a['line']}{dig}"
        return res_act

    return {
        "engine": hd.get("engine"),
        "detail_level": "compact",
        "name": hd.get("name"),
        "birth_utc_iso": hd.get("birth_utc_iso"),
        "birth_display": hd.get("birth_display"),
        "design_utc_iso": hd.get("design_utc_iso"),
        "type": hd.get("type"),
        "strategy": hd.get("strategy"),
        "inner_authority": hd.get("inner_authority"),
        "definition": hd.get("definition"),
        "profile": f"{prof.get('code')} {prof.get('name')}".strip(),
        "incarnation_cross": cross.get("notation"),
        "quarter": cross.get("quarter"),
        "variables": vars_compact,
        "defined_centers": hd.get("defined_centers") or [],
        "undefined_centers": hd.get("undefined_centers") or [],
        "defined_channels": [
            {"id": c["id"], "name": c["name"], "source": c["definition_source"]}
            for c in (hd.get("defined_channels") or [])
        ],
        "bridging_gates": hd.get("bridging_gates") or [],
        "sun_earth_nodes": {
            "personality": _fmt_act(hd.get("personality_activations") or {}),
            "design": _fmt_act(hd.get("design_activations") or {}),
        },
        "active_gates": hd.get("active_gates") or [],
    }


def _compact_hd_partnership(comp: Dict[str, Any]) -> Dict[str, Any]:
    def _ch_list(key: str) -> List[str]:
        return [f"{c['id']} ({c['name']})" for c in (comp.get(key) or [])]

    return {
        "pair": comp.get("pair"),
        "composite_center_ratio": comp.get("composite_center_ratio"),
        "composite_theme": comp.get("composite_theme"),
        "composite_defined_centers": comp.get("composite_defined_centers") or [],
        "composite_open_centers": comp.get("composite_open_centers") or [],
        "composite_definition": comp.get("composite_definition"),
        "electromagnetic_channels": _ch_list("electromagnetic_channels"),
        "companionship_channels": _ch_list("companionship_channels"),
        "dominance_by_a": _ch_list("dominance_by_a"),
        "dominance_by_b": _ch_list("dominance_by_b"),
        "compromise_a_over_b": _ch_list("compromise_a_over_b"),
        "compromise_b_over_a": _ch_list("compromise_b_over_a"),
    }


def compact_human_design(res: Dict[str, Any]) -> Dict[str, Any]:
    """Compacts compute_human_design_chart() (single or partner composite) to ~1.5-3 KB."""
    if "partnership_composite" in res:
        return {
            "detail_level": "compact",
            "subject": _compact_single_hd(res["subject"]),
            "partner": _compact_single_hd(res["partner"]),
            "partnership_composite": _compact_hd_partnership(res["partnership_composite"]),
        }
    return _compact_single_hd(res)


def _fmt_transit_hit(h: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "hit": f"{h['transiting']} {h['aspect']} {h['natal_target']} (pass {h['pass_number']}/{h['total_passes_in_window']})",
        "peak_date": h["peak_date"],
        "window": f"{h['window_start']}..{h['window_end']}",
        "min_orb_deg": h["min_orb_deg"],
        "motion": h["motion"],
    }


def compact_transit_window(res: Dict[str, Any]) -> Dict[str, Any]:
    """Compacts compute_transit_window() exact hits while preserving null p-values and stations."""
    hits = list(res.get("exact_hits") or [])
    outer = [
        _fmt_transit_hit(h)
        for h in sorted(
            (x for x in hits if x.get("transiting") in ("Saturn", "Uranus", "Neptune", "Pluto")),
            key=lambda x: (x["peak_utc_iso"], x["min_orb_deg"]),
        )[:15]
    ]

    anchor_iso = str(res.get("anchor_utc_iso") or "")
    try:
        anc_dt = dt.datetime.fromisoformat(anchor_iso.replace("Z", "+00:00"))
    except ValueError:
        anc_dt = None

    if anc_dt is not None:
        nearest_raw = sorted(
            hits,
            key=lambda x: (
                abs((dt.datetime.fromisoformat(x["peak_utc_iso"].replace("Z", "+00:00")) - anc_dt).total_seconds()),
                x["min_orb_deg"],
            ),
        )[:12]
    else:
        nearest_raw = hits[:12]

    return {
        "engine": res.get("engine"),
        "detail_level": "compact",
        "anchor_utc_iso": res.get("anchor_utc_iso"),
        "span_days": res.get("span_days"),
        "null_calibration": res.get("null_calibration"),
        "stations": res.get("stations") or [],
        "exact_hits_count": res.get("exact_hits_count", len(hits)),
        "outer_planet_exact_hits": outer,
        "nearest_anchor_hits": [_fmt_transit_hit(h) for h in nearest_raw],
    }


def compact_synastry_null(res: Dict[str, Any]) -> Dict[str, Any]:
    """Compacts compute_synastry_null() output to ~2-3.5 KB while keeping MC nulls & Koch composite."""
    daido_all = list(res.get("daido_and_koch_composite") or [])
    koch_placements = {d["body"]: d["balance_point_fmt"] for d in daido_all}
    top_coherent = sorted(daido_all, key=lambda d: -max(d["rho_1"], d["rho_2"]))[:5]

    pairs_summary = []
    for p in res.get("pairs") or []:
        t_blk = p.get("full_tight_05deg") or {}
        w_blk = p.get("full_wide_2deg") or {}
        pairs_summary.append({
            "pair": p["pair"],
            "tight_05deg_observed": t_blk.get("observed", 0),
            "wide_2deg_observed": w_blk.get("observed", 0),
            "wide_2deg_obs_exp_ratio": w_blk.get("obs_exp_ratio"),
            "top_contacts": [
                {
                    "contact": f"{c['a']} {c['aspect']} {c['b']}",
                    "orb_deg": c["orb_deg"],
                    "applying": c.get("applying"),
                    "rudhyar_label": c.get("rudhyar_label"),
                }
                for c in (w_blk.get("contacts") or [])[:10]
            ],
        })

    return {
        "engine": res.get("engine"),
        "detail_level": "compact",
        "subject_count": res.get("subject_count"),
        "subjects": res.get("subjects") or [],
        "monte_carlo_real_date_null": res.get("monte_carlo_real_date_null"),
        "srm_propensity": res.get("srm_propensity"),
        "koch_composite_placements": koch_placements,
        "top_coherent_bodies": top_coherent,
        "pairs_summary": pairs_summary,
    }


def compute_relationship_dossier(
    subject_a: Dict[str, Any],
    subject_b: Dict[str, Any],
    *,
    null_iterations: int = 500,
    house_system: str = "O",
    detail_level: str = "compact",
) -> Dict[str, Any]:
    """Bundles Natal A + Natal B + Synastry Monte Carlo Null + Koch Composite + HD Partnership."""
    sa_name = str(subject_a.get("name") or "Subject_A")
    sb_name = str(subject_b.get("name") or "Subject_B")

    natal_a = compute_natal_exact(
        utc_iso=subject_a.get("utc_iso"),
        date=subject_a.get("date"),
        time=subject_a.get("time"),
        tz=subject_a.get("tz") or "UTC",
        fold=int(subject_a.get("fold") or 0),
        lat=subject_a.get("lat"),
        lon=subject_a.get("lon"),
        time_known=bool(subject_a.get("time_known", True)),
        house_system=house_system,
        include_sabian=True,
    )
    natal_b = compute_natal_exact(
        utc_iso=subject_b.get("utc_iso"),
        date=subject_b.get("date"),
        time=subject_b.get("time"),
        tz=subject_b.get("tz") or "UTC",
        fold=int(subject_b.get("fold") or 0),
        lat=subject_b.get("lat"),
        lon=subject_b.get("lon"),
        time_known=bool(subject_b.get("time_known", True)),
        house_system=house_system,
        include_sabian=True,
    )

    syn_a = {**subject_a, "name": sa_name}
    syn_b = {**subject_b, "name": sb_name}
    syn = compute_synastry_null([syn_a, syn_b], null_iterations=null_iterations)

    hd_a = compute_human_design_chart(
        utc_iso=subject_a.get("utc_iso"),
        date=subject_a.get("date"),
        time=subject_a.get("time"),
        tz=subject_a.get("tz") or "UTC",
        fold=int(subject_a.get("fold") or 0),
        name=sa_name,
    )
    hd_b = compute_human_design_chart(
        utc_iso=subject_b.get("utc_iso"),
        date=subject_b.get("date"),
        time=subject_b.get("time"),
        tz=subject_b.get("tz") or "UTC",
        fold=int(subject_b.get("fold") or 0),
        name=sb_name,
    )
    hd_comp = compute_human_design_partnership(hd_a, hd_b)

    hd_caveats: List[str] = []
    if not bool(subject_a.get("time_known", True)):
        hd_caveats.append(f"{sa_name}: time_known=False (HD computed at Noon UTC; Moon/Lines may shift)")
    if not bool(subject_b.get("time_known", True)):
        hd_caveats.append(f"{sb_name}: time_known=False (HD computed at Noon UTC; Moon/Lines may shift)")

    top_5_cross = [
        {
            "contact": f"{c['a']} {c['aspect']} {c['b']}",
            "orb_deg": c["orb_deg"],
            "applying": c.get("applying"),
            "rudhyar_label": c.get("rudhyar_label"),
        }
        for c in ((syn.get("pairs") or [{}])[0].get("full_wide_2deg") or {}).get("contacts", [])[:5]
    ]
    top_3_coherent = sorted(
        syn.get("daido_and_koch_composite") or [],
        key=lambda d: -max(d["rho_1"], d["rho_2"]),
    )[:3]

    highlights: Dict[str, Any] = {
        "pair": f"{sa_name} x {sb_name}",
        "type_pairing": f"{hd_a['type']} ({hd_a['profile']['code']}) + {hd_b['type']} ({hd_b['profile']['code']})",
        "hd_composite_theme": hd_comp["composite_theme"],
        "hd_electromagnetic_channels": [
            f"{c['id']} ({c['name']})" for c in hd_comp["electromagnetic_channels"]
        ],
        "hd_companionship_channels": [
            f"{c['id']} ({c['name']})" for c in hd_comp["companionship_channels"]
        ],
        "hd_compromise_count": len(hd_comp["compromise_a_over_b"]) + len(hd_comp["compromise_b_over_a"]),
        "synastry_rigid_null": (syn.get("monte_carlo_real_date_null") or {}).get("rigid_epoch_shift_null"),
        "top_5_cross_aspects": top_5_cross,
        "top_3_coherent_bodies": top_3_coherent,
    }
    if hd_caveats:
        highlights["hd_caveats"] = hd_caveats

    if detail_level == "compact":
        hd_block = compact_human_design({
            "subject": hd_a,
            "partner": hd_b,
            "partnership_composite": hd_comp,
        })
        return {
            "engine": "skyfield-de440s-mit",
            "license": "MIT / NASA Public Domain",
            "detail_level": "compact",
            "dossier_highlights": highlights,
            "natal_a": compact_natal(natal_a),
            "natal_b": compact_natal(natal_b),
            "synastry_null": compact_synastry_null(syn),
            "human_design_partnership": hd_block,
        }

    return {
        "engine": "skyfield-de440s-mit",
        "license": "MIT / NASA Public Domain",
        "detail_level": "full",
        "dossier_highlights": highlights,
        "natal_a": natal_a,
        "natal_b": natal_b,
        "synastry_null": syn,
        "human_design_partnership": {
            "subject": hd_a,
            "partner": hd_b,
            "partnership_composite": hd_comp,
        },
    }
