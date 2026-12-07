"""100% MIT Deterministic Human Design Calculation Engine (Skyfield + JPL DE440s).

Zero Swiss Ephemeris dependencies. Implements:
- 64-gate Hexagram Wheel starting at 302.0000 deg (02 deg 00' 00" Aquarius, Gate 41 Line 1)
- Exact Brent root-finder for -88.0000 deg Design solar arc
- All 26 Conscious (Personality) & Unconscious (Design) activations with Line/Color/Tone/Base
- Exact 9 Centers, 36 Channels, Type, Strategy, Inner Authority, Definition Splits,
  Bridging Gates, 12 Profiles, 4 Variables (Arrows), Incarnation Cross & 2-person Composite.

Legal hygiene: Uses generic terminology ("Human Design BodyGraph", "Hexagram Wheel") and avoids
third-party registered trademarks ("Rave BodyGraph", "Rave Mandala"). Per the June 3, 2020
Court of Florence ruling, the underlying mechanics, wheel order, and calculation procedures
are uncopyrightable ideas/systems.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import deque
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set, Tuple

from scipy.optimize import brentq

from .skyfield_core import DATA_DIR, fmt_dms, format_dd_mmm_yyyy, get_engine, resolve_utc_datetime

WHEEL_START_DEG = 302.0  # Gate 41.1 begins at 02 deg 00' 00" Aquarius (302.0000 deg tropical)
GATE_SPAN_DEG = 360.0 / 64.0       # 5.625 deg
LINE_SPAN_DEG = GATE_SPAN_DEG / 6.0  # 0.9375 deg
COLOR_SPAN_DEG = LINE_SPAN_DEG / 6.0
TONE_SPAN_DEG = COLOR_SPAN_DEG / 6.0
BASE_SPAN_DEG = TONE_SPAN_DEG / 5.0

WHEEL_GATES: List[int] = [
    41, 19, 13, 49, 30, 55, 37, 63, 22, 36, 25, 17, 21, 51, 42, 3,
    27, 24, 2, 23, 8, 20, 16, 35, 45, 12, 15, 52, 39, 53, 62, 56,
    31, 33, 7, 4, 29, 59, 40, 64, 47, 6, 46, 18, 48, 57, 32, 50,
    28, 44, 1, 43, 14, 34, 9, 5, 26, 11, 10, 58, 38, 54, 61, 60,
]

CENTER_GATES: Dict[str, Tuple[int, ...]] = {
    "Head": (61, 63, 64),
    "Ajna": (4, 11, 17, 24, 43, 47),
    "Throat": (8, 12, 16, 20, 23, 31, 33, 35, 45, 56, 62),
    "G": (1, 2, 7, 10, 13, 15, 25, 46),
    "Heart": (21, 26, 40, 51),
    "Solar Plexus": (6, 22, 30, 36, 37, 49, 55),
    "Sacral": (3, 5, 9, 14, 27, 29, 34, 42, 59),
    "Spleen": (18, 28, 32, 44, 48, 50, 57),
    "Root": (19, 38, 39, 41, 52, 53, 54, 58, 60),
}

GATE_TO_CENTER: Dict[int, str] = {
    g: center for center, gates in CENTER_GATES.items() for g in gates
}

MOTORS = frozenset({"Sacral", "Solar Plexus", "Heart", "Root"})

CHANNELS: List[Dict[str, Any]] = [
    {"id": "64-47", "gates": (64, 47), "centers": ("Head", "Ajna"), "name": "Abstraction", "circuit": "Sensing"},
    {"id": "61-24", "gates": (61, 24), "centers": ("Head", "Ajna"), "name": "Awareness", "circuit": "Knowing"},
    {"id": "63-4",  "gates": (63, 4),  "centers": ("Head", "Ajna"), "name": "Logic", "circuit": "Understanding"},
    {"id": "17-62", "gates": (17, 62), "centers": ("Ajna", "Throat"), "name": "Acceptance", "circuit": "Understanding"},
    {"id": "43-23", "gates": (43, 23), "centers": ("Ajna", "Throat"), "name": "Structuring", "circuit": "Knowing"},
    {"id": "11-56", "gates": (11, 56), "centers": ("Ajna", "Throat"), "name": "Curiosity", "circuit": "Sensing"},
    {"id": "7-31",  "gates": (7, 31),  "centers": ("G", "Throat"), "name": "The Alpha", "circuit": "Understanding"},
    {"id": "1-8",   "gates": (1, 8),   "centers": ("G", "Throat"), "name": "Inspiration", "circuit": "Knowing"},
    {"id": "13-33", "gates": (13, 33), "centers": ("G", "Throat"), "name": "The Prodigal", "circuit": "Sensing"},
    {"id": "10-20", "gates": (10, 20), "centers": ("G", "Throat"), "name": "Awakening", "circuit": "Integration"},
    {"id": "21-45", "gates": (21, 45), "centers": ("Heart", "Throat"), "name": "Money Line", "circuit": "Ego"},
    {"id": "16-48", "gates": (16, 48), "centers": ("Throat", "Spleen"), "name": "Wavelength", "circuit": "Understanding"},
    {"id": "20-57", "gates": (20, 57), "centers": ("Throat", "Spleen"), "name": "The Brainwave", "circuit": "Integration"},
    {"id": "20-34", "gates": (20, 34), "centers": ("Throat", "Sacral"), "name": "Charisma", "circuit": "Integration"},
    {"id": "12-22", "gates": (12, 22), "centers": ("Throat", "Solar Plexus"), "name": "Openness", "circuit": "Knowing"},
    {"id": "35-36", "gates": (35, 36), "centers": ("Throat", "Solar Plexus"), "name": "Transitoriness", "circuit": "Sensing"},
    {"id": "25-51", "gates": (25, 51), "centers": ("G", "Heart"), "name": "Initiation", "circuit": "Centering"},
    {"id": "10-57", "gates": (10, 57), "centers": ("G", "Spleen"), "name": "Perfected Form", "circuit": "Integration"},
    {"id": "10-34", "gates": (10, 34), "centers": ("G", "Sacral"), "name": "Exploration", "circuit": "Centering"},
    {"id": "15-5",  "gates": (15, 5),  "centers": ("G", "Sacral"), "name": "Rhythm", "circuit": "Understanding"},
    {"id": "2-14",  "gates": (2, 14),  "centers": ("G", "Sacral"), "name": "The Beat", "circuit": "Knowing"},
    {"id": "46-29", "gates": (46, 29), "centers": ("G", "Sacral"), "name": "Discovery", "circuit": "Sensing"},
    {"id": "26-44", "gates": (26, 44), "centers": ("Heart", "Spleen"), "name": "Surrender", "circuit": "Ego"},
    {"id": "40-37", "gates": (40, 37), "centers": ("Heart", "Solar Plexus"), "name": "Community", "circuit": "Ego"},
    {"id": "34-57", "gates": (34, 57), "centers": ("Sacral", "Spleen"), "name": "Power", "circuit": "Integration"},
    {"id": "27-50", "gates": (27, 50), "centers": ("Sacral", "Spleen"), "name": "Preservation", "circuit": "Defense"},
    {"id": "6-59",  "gates": (6, 59),  "centers": ("Solar Plexus", "Sacral"), "name": "Mating", "circuit": "Defense"},
    {"id": "49-19", "gates": (49, 19), "centers": ("Solar Plexus", "Root"), "name": "Synthesis", "circuit": "Ego"},
    {"id": "55-39", "gates": (55, 39), "centers": ("Solar Plexus", "Root"), "name": "Emoting", "circuit": "Knowing"},
    {"id": "30-41", "gates": (30, 41), "centers": ("Solar Plexus", "Root"), "name": "Recognition", "circuit": "Sensing"},
    {"id": "42-53", "gates": (42, 53), "centers": ("Sacral", "Root"), "name": "Maturation", "circuit": "Sensing"},
    {"id": "3-60",  "gates": (3, 60),  "centers": ("Sacral", "Root"), "name": "Mutation", "circuit": "Knowing"},
    {"id": "9-52",  "gates": (9, 52),  "centers": ("Sacral", "Root"), "name": "Concentration", "circuit": "Understanding"},
    {"id": "18-58", "gates": (18, 58), "centers": ("Spleen", "Root"), "name": "Judgment", "circuit": "Understanding"},
    {"id": "28-38", "gates": (28, 38), "centers": ("Spleen", "Root"), "name": "Struggle", "circuit": "Knowing"},
    {"id": "32-54", "gates": (32, 54), "centers": ("Spleen", "Root"), "name": "Transformation", "circuit": "Ego"},
]

# Structural integrity assertions at module load time
assert len(WHEEL_GATES) == 64 and set(WHEEL_GATES) == set(range(1, 65))
assert len(GATE_TO_CENTER) == 64 and set(GATE_TO_CENTER.keys()) == set(range(1, 65))
assert len(CHANNELS) == 36
for _ch in CHANNELS:
    _ga, _gb = _ch["gates"]
    _ca, _cb = _ch["centers"]
    assert GATE_TO_CENTER[_ga] == _ca and GATE_TO_CENTER[_gb] == _cb

PROFILE_NAMES = {
    "1/3": ("Investigator / Martyr", "Right Angle"),
    "1/4": ("Investigator / Opportunist", "Right Angle"),
    "2/4": ("Hermit / Opportunist", "Right Angle"),
    "2/5": ("Hermit / Heretic", "Right Angle"),
    "3/5": ("Martyr / Heretic", "Right Angle"),
    "3/6": ("Martyr / Role Model", "Right Angle"),
    "4/6": ("Opportunist / Role Model", "Right Angle"),
    "4/1": ("Opportunist / Investigator", "Juxtaposition"),
    "5/1": ("Heretic / Investigator", "Left Angle"),
    "5/2": ("Heretic / Hermit", "Left Angle"),
    "6/2": ("Role Model / Hermit", "Left Angle"),
    "6/3": ("Role Model / Martyr", "Left Angle"),
}

QUARTERS = (
    "Quarter of Initiation (Mind / Purpose)",
    "Quarter of Civilization (Form / Manifestation)",
    "Quarter of Duality (Bonding / Relationship)",
    "Quarter of Mutation (Transformation / Transition)",
)

TYPE_METADATA = {
    "Manifestor": {
        "strategy": "Inform before acting",
        "signature": "Peace",
        "not_self": "Anger",
        "aura": "Closed & repelling",
    },
    "Generator": {
        "strategy": "Wait to respond",
        "signature": "Satisfaction",
        "not_self": "Frustration",
        "aura": "Open & enveloping",
    },
    "Manifesting Generator": {
        "strategy": "Wait to respond, then inform",
        "signature": "Satisfaction & Peace",
        "not_self": "Frustration & Anger",
        "aura": "Open & enveloping (with direct/indirect motor-to-throat expression)",
    },
    "Projector": {
        "strategy": "Wait for the invitation",
        "signature": "Success",
        "not_self": "Bitterness",
        "aura": "Focused & absorbing",
    },
    "Reflector": {
        "strategy": "Wait a full lunar cycle (~28 days)",
        "signature": "Surprise",
        "not_self": "Disappointment",
        "aura": "Resistant & sampling",
    },
}

HD_BODIES = [
    "Sun", "Earth", "NorthNode", "SouthNode", "Moon",
    "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto",
]

DETERMINATION = ["Appetite", "Taste", "Thirst", "Touch", "Sound", "Light"]
DETERMINATION_SUBTYPES: Dict[int, Tuple[str, str]] = {
    1: ("Consecutive Appetite", "Alternating Appetite"),
    2: ("Open Taste", "Closed Taste"),
    3: ("Hot Thirst", "Cold Thirst"),
    4: ("Calm Touch", "Nervous Touch"),
    5: ("High Sound", "Low Sound"),
    6: ("Direct Light", "Indirect Light"),
}

ENVIRONMENT = ["Caves", "Markets", "Kitchens", "Mountains", "Valleys", "Shores"]
ENVIRONMENT_SUBTYPES: Dict[int, Tuple[str, str]] = {
    1: ("Selective Caves", "Blending Caves"),
    2: ("Internal Markets", "External Markets"),
    3: ("Wet Kitchens", "Dry Kitchens"),
    4: ("Active Mountains", "Passive Mountains"),
    5: ("Narrow Valleys", "Wide Valleys"),
    6: ("Natural Shores", "Artificial Shores"),
}

COGNITION = ["Smell", "Taste", "Outer Vision", "Inner Vision", "Feeling", "Touch"]
MOTIVATION = ["Fear", "Hope", "Desire", "Need", "Guilt", "Innocence"]
PERSPECTIVE = ["Survival", "Possibility", "Power", "Wanting", "Probability", "Personal"]


@lru_cache(maxsize=1)
def _load_hd_data() -> Dict[str, Any]:
    path = DATA_DIR / "hd_data.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _normalize_planet_label(label: Optional[str]) -> str:
    if not label:
        return ""
    return str(label).strip().replace(" ", "")


def longitude_to_gate_substructure(tropical_lon_deg: float) -> Dict[str, Any]:
    """Maps a tropical ecliptic longitude (0..360) to Gate, Line, Color, Tone, Base, and Center."""
    offset = (float(tropical_lon_deg) - WHEEL_START_DEG) % 360.0
    gate_idx = int(offset // GATE_SPAN_DEG) % 64
    rem_gate = offset % GATE_SPAN_DEG
    line = min(6, int(rem_gate // LINE_SPAN_DEG) + 1)
    rem_line = rem_gate % LINE_SPAN_DEG
    color = min(6, int(rem_line // COLOR_SPAN_DEG) + 1)
    rem_color = rem_line % COLOR_SPAN_DEG
    tone = min(6, int(rem_color // TONE_SPAN_DEG) + 1)
    rem_tone = rem_color % TONE_SPAN_DEG
    base = min(5, int(rem_tone // BASE_SPAN_DEG) + 1)

    gate = WHEEL_GATES[gate_idx]
    return {
        "gate": gate,
        "line": line,
        "color": color,
        "tone": tone,
        "base": base,
        "gate_line": f"{gate}.{line}",
        "wheel_index": gate_idx,
        "center": GATE_TO_CENTER[gate],
    }


def _find_design_tt_jd(birth_tt_jd: float, birth_sun_lon: float) -> float:
    """Exact Brent solver for the Design epoch (-88.000000 deg solar arc prior to birth)."""
    eng = get_engine()
    target_lon = (birth_sun_lon - 88.0) % 360.0

    def _err(jd_val: float) -> float:
        sun_lon = eng.compute_sun_longitude_scalar(jd_val)
        return ((sun_lon - target_lon + 180.0) % 360.0) - 180.0

    # Solar motion ranges ~0.95..1.02 deg/day, so -88 deg lies reliably in [-94, -83] days
    return float(brentq(_err, birth_tt_jd - 94.0, birth_tt_jd - 83.0, xtol=1e-8, rtol=1e-12))


def _extract_13_activations(t: Any) -> Dict[str, Dict[str, Any]]:
    eng = get_engine()
    hd_data = _load_hd_data()
    fixings = hd_data.get("fixings") or {}
    raw = eng.compute_bodies_at(t, zodiac="tropical", include_lunar_points=True)["bodies"]
    sun_lon = float(raw["Sun"]["longitude_deg"])
    earth_lon = (sun_lon + 180.0) % 360.0

    out: Dict[str, Dict[str, Any]] = {}
    for bname in HD_BODIES:
        if bname == "Earth":
            lon = earth_lon
            spd = raw["Sun"]["speed_deg_per_day"]
            rx = False
            fmt = fmt_dms(lon)
        else:
            bdata = raw[bname]
            lon = float(bdata["longitude_deg"])
            spd = bdata["speed_deg_per_day"]
            rx = bool(bdata["retrograde"])
            fmt = bdata["fmt"]
        sub = longitude_to_gate_substructure(lon)
        gl_key = f"{sub['gate']}.{sub['line']}"
        exalt = _normalize_planet_label(fixings.get(f"{gl_key}.exaltingPlanet"))
        detrim = _normalize_planet_label(fixings.get(f"{gl_key}.detrimentingPlanet"))
        dignity = "Exalted" if exalt == bname else ("Detriment" if detrim == bname else None)
        out[bname] = {
            "body": bname,
            "longitude_deg": round(lon, 6),
            "fmt": fmt,
            "speed_deg_per_day": spd,
            "retrograde": rx,
            "dignity": dignity,
            **sub,
        }
    return out


def _connected_components(defined_centers: Set[str], adj: Dict[str, Set[str]]) -> List[List[str]]:
    visited: Set[str] = set()
    comps: List[List[str]] = []
    for c in sorted(defined_centers):
        if c in visited:
            continue
        comp: List[str] = []
        q = deque([c])
        visited.add(c)
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nxt in sorted(adj.get(cur, ())):
                if nxt in defined_centers and nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        comps.append(sorted(comp))
    return comps


def _has_path(start: str, goal: str, defined_centers: Set[str], adj: Dict[str, Set[str]]) -> bool:
    if start not in defined_centers or goal not in defined_centers:
        return False
    if start == goal:
        return True
    visited = {start}
    q = deque([start])
    while q:
        cur = q.popleft()
        for nxt in adj.get(cur, ()):
            if nxt == goal:
                return True
            if nxt in defined_centers and nxt not in visited:
                visited.add(nxt)
                q.append(nxt)
    return False


def _determine_type_and_authority(defined_centers: Set[str], adj: Dict[str, Set[str]]) -> Tuple[str, str]:
    if not defined_centers:
        return "Reflector", "Lunar (28-Day Cycle)"

    sacral_def = "Sacral" in defined_centers
    throat_def = "Throat" in defined_centers
    motor_to_throat = throat_def and any(_has_path(m, "Throat", defined_centers, adj) for m in MOTORS)

    if sacral_def:
        hd_type = "Manifesting Generator" if motor_to_throat else "Generator"
    elif motor_to_throat:
        hd_type = "Manifestor"
    else:
        hd_type = "Projector"

    # Strict 7-tier Inner Authority hierarchy
    if "Solar Plexus" in defined_centers:
        authority = "Emotional (Solar Plexus)"
    elif sacral_def:
        authority = "Sacral"
    elif "Spleen" in defined_centers:
        authority = "Splenic"
    elif "Heart" in defined_centers:
        authority = "Ego Manifested" if hd_type == "Manifestor" else "Ego Projected"
    elif "G" in defined_centers and _has_path("G", "Throat", defined_centers, adj):
        authority = "Self-Projected"
    else:
        authority = "Mental / Environmental (Sounding Board)"

    return hd_type, authority


def _build_bodygraph_metrics(active_gates: Set[int], p_gates: Set[int], d_gates: Set[int]) -> Dict[str, Any]:
    defined_channels: List[Dict[str, Any]] = []
    defined_centers: Set[str] = set()
    adj: Dict[str, Set[str]] = {c: set() for c in CENTER_GATES}

    for ch in CHANNELS:
        ga, gb = ch["gates"]
        if ga in active_gates and gb in active_gates:
            ca, cb = ch["centers"]
            defined_centers.update((ca, cb))
            adj[ca].add(cb)
            adj[cb].add(ca)
            in_p = ga in p_gates and gb in p_gates
            in_d = ga in d_gates and gb in d_gates
            if in_p and in_d:
                source = "Conscious & Unconscious"
            elif in_p:
                source = "Conscious (Personality)"
            elif in_d:
                source = "Unconscious (Design)"
            else:
                source = "Split-Layer (Personality + Design)"
            defined_channels.append({**ch, "gate_pair": [ga, gb], "definition_source": source})

    comps = _connected_components(defined_centers, adj)
    n_comp = len(comps)
    split_labels = {
        0: "No Definition (All Centers Open)",
        1: "Single Definition",
        2: "Split Definition",
        3: "Triple Split Definition",
        4: "Quadruple Split Definition",
    }
    definition_type = split_labels.get(n_comp, f"{n_comp}-Way Split Definition")

    # Bridging gates (single missing gate that reduces component count)
    bridging_gates: List[Dict[str, Any]] = []
    if n_comp >= 2:
        for ch in CHANNELS:
            ga, gb = ch["gates"]
            missing = None
            if ga in active_gates and gb not in active_gates:
                missing = gb
            elif gb in active_gates and ga not in active_gates:
                missing = ga
            if missing is not None:
                ca, cb = ch["centers"]
                test_centers = set(defined_centers) | {ca, cb}
                test_adj = {k: set(v) for k, v in adj.items()}
                test_adj[ca].add(cb)
                test_adj[cb].add(ca)
                if len(_connected_components(test_centers, test_adj)) < n_comp:
                    bridging_gates.append({"gate": missing, "completes_channel": ch["id"], "channel_name": ch["name"]})

    hd_type, authority = _determine_type_and_authority(defined_centers, adj)
    centers_status = {}
    for cname, cgates in CENTER_GATES.items():
        present = sorted(g for g in cgates if g in active_gates)
        centers_status[cname] = {
            "defined": cname in defined_centers,
            "state": "Defined" if cname in defined_centers else ("Undefined (Hanging Gates)" if present else "Completely Open"),
            "active_gates": present,
        }

    return {
        "type": hd_type,
        **TYPE_METADATA[hd_type],
        "inner_authority": authority,
        "definition": definition_type,
        "component_count": n_comp,
        "components": comps,
        "bridging_gates": bridging_gates,
        "defined_centers": sorted(defined_centers),
        "undefined_centers": sorted(set(CENTER_GATES.keys()) - defined_centers),
        "centers": centers_status,
        "defined_channels": defined_channels,
        "hanging_gates": sorted(
            g for g in active_gates
            if not any(g in ch["gates"] for ch in defined_channels)
        ),
    }


def compute_human_design_chart(
    *,
    utc_iso: Optional[str] = None,
    date: Optional[str] = None,
    time: Optional[str] = None,
    tz: str = "UTC",
    fold: int = 0,
    name: str = "Subject",
) -> Dict[str, Any]:
    """Computes full deterministic Human Design chart (Personality + -88 deg Design)."""
    eng = get_engine()
    utc_dt, tz_warn = resolve_utc_datetime(
        utc_iso=utc_iso, date=date, time=time, tz=tz, fold=fold, time_known=True
    )
    t_birth = eng.time_from_utc(utc_dt)
    birth_tt_jd = float(t_birth.tt)

    p_act = _extract_13_activations(t_birth)
    design_tt_jd = _find_design_tt_jd(birth_tt_jd, float(p_act["Sun"]["longitude_deg"]))
    t_design = eng.time_from_tt_jd(design_tt_jd)
    design_utc_dt = t_design.utc_datetime().replace(tzinfo=dt.timezone.utc)
    d_act = _extract_13_activations(t_design)

    solar_arc_err = abs((((float(p_act["Sun"]["longitude_deg"]) - float(d_act["Sun"]["longitude_deg"])) % 360.0) - 88.0))

    p_gates = {v["gate"] for v in p_act.values()}
    d_gates = {v["gate"] for v in d_act.values()}
    active_gates = p_gates | d_gates
    bg = _build_bodygraph_metrics(active_gates, p_gates, d_gates)

    profile_str = f"{p_act['Sun']['line']}/{d_act['Sun']['line']}"
    profile_title, angle_geom = PROFILE_NAMES.get(profile_str, ("Custom", "Unknown"))
    quarter_idx = min(3, p_act["Sun"]["wheel_index"] // 16)

    def _arrow(tone_val: int) -> str:
        return "L" if tone_val <= 3 else "R"

    det_c, det_t = d_act["Sun"]["color"], d_act["Sun"]["tone"]
    env_c, env_t = d_act["NorthNode"]["color"], d_act["NorthNode"]["tone"]
    mot_c, mot_t = p_act["Sun"]["color"], p_act["Sun"]["tone"]
    per_c, per_t = p_act["NorthNode"]["color"], p_act["NorthNode"]["tone"]

    d_sun_orient = _arrow(det_t)
    d_node_orient = _arrow(env_t)
    p_sun_orient = _arrow(mot_t)
    p_node_orient = _arrow(per_t)

    # Standard Human Design order: P[Top-Right Motivation][Bottom-Right Perspective] D[Top-Left Digestion][Bottom-Left Environment]
    var_code = f"P{p_sun_orient}{p_node_orient} D{d_sun_orient}{d_node_orient}"

    det_name = DETERMINATION[det_c - 1]
    det_sub = DETERMINATION_SUBTYPES[det_c][0 if d_sun_orient == "L" else 1]
    cog_name = COGNITION[det_t - 1]
    env_name = ENVIRONMENT[env_c - 1]
    env_sub = ENVIRONMENT_SUBTYPES[env_c][0 if d_node_orient == "L" else 1]
    mot_name = MOTIVATION[mot_c - 1]
    per_name = PERSPECTIVE[per_c - 1]

    variables_block = {
        "code": var_code,
        "determination": det_name,
        "determination_subtype": det_sub,
        "cognition": cog_name,
        "environment": env_name,
        "environment_subtype": env_sub,
        "motivation": mot_name,
        "perspective": per_name,
        "arrows": {
            "design_sun": f"{det_c}-{det_t}",
            "design_node": f"{env_c}-{env_t}",
            "personality_sun": f"{mot_c}-{mot_t}",
            "personality_node": f"{per_c}-{per_t}",
        },
        "arrow_details": {
            "top_left_digestion": {
                "orientation": d_sun_orient,
                "color": det_c,
                "tone": det_t,
                "determination": det_name,
                "subtype": det_sub,
                "cognition": cog_name,
            },
            "bottom_left_environment": {
                "orientation": d_node_orient,
                "color": env_c,
                "tone": env_t,
                "environment": env_name,
                "subtype": env_sub,
            },
            "top_right_motivation": {
                "orientation": p_sun_orient,
                "color": mot_c,
                "tone": mot_t,
                "motivation": mot_name,
            },
            "bottom_right_perspective": {
                "orientation": p_node_orient,
                "color": per_c,
                "tone": per_t,
                "perspective": per_name,
            },
        },
    }

    hd_data = _load_hd_data()
    crosses = hd_data.get("crosses") or {}
    p_sun_gate_str = str(p_act["Sun"]["gate"])
    if angle_geom == "Right Angle":
        suffix = (crosses.get("right_angle") or {}).get(p_sun_gate_str)
        cross_name = f"Right Angle Cross of {suffix}" if suffix else "Right Angle Cross"
    elif angle_geom == "Left Angle":
        suffix = (crosses.get("left_angle") or {}).get(p_sun_gate_str)
        cross_name = f"Left Angle Cross of {suffix}" if suffix else "Left Angle Cross"
    else:
        suffix = (crosses.get("juxtaposition") or {}).get(p_sun_gate_str)
        cross_name = f"Juxtaposition Cross of {suffix}" if suffix else "Juxtaposition Cross"

    base_cross_name = re.sub(r"\s+[234]$", "", cross_name)
    quad_notation = f"({p_act['Sun']['gate']}/{p_act['Earth']['gate']} | {d_act['Sun']['gate']}/{d_act['Earth']['gate']})"

    return {
        "engine": "skyfield-de440s-mit",
        "license": "MIT / NASA Public Domain",
        "name": name,
        "birth_utc_iso": utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "birth_display": format_dd_mmm_yyyy(utc_dt),
        "design_utc_iso": design_utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "design_display": format_dd_mmm_yyyy(design_utc_dt),
        "design_solar_arc_deg": round((float(p_act["Sun"]["longitude_deg"]) - float(d_act["Sun"]["longitude_deg"])) % 360.0, 8),
        "design_arc_error_deg": round(solar_arc_err, 10),
        "tz_warning": tz_warn,
        "profile": {
            "code": profile_str,
            "name": profile_title,
            "angle_geometry": angle_geom,
        },
        "incarnation_cross": {
            "name": cross_name,
            "base_name": base_cross_name,
            "angle": angle_geom,
            "quarter": QUARTERS[quarter_idx],
            "gates": {
                "personality_sun": p_act["Sun"]["gate"],
                "personality_earth": p_act["Earth"]["gate"],
                "design_sun": d_act["Sun"]["gate"],
                "design_earth": d_act["Earth"]["gate"],
            },
            "notation": f"{cross_name} {quad_notation}",
        },
        "variables": variables_block,
        **bg,
        "personality_activations": p_act,
        "design_activations": d_act,
        "active_gates": sorted(active_gates),
    }


def compute_human_design_partnership(hd_a: Dict[str, Any], hd_b: Dict[str, Any]) -> Dict[str, Any]:
    """Computes 2-person BodyGraph composite (Electromagnetic, Compromise, Dominance, Companionship)."""
    gates_a = set(hd_a["active_gates"])
    gates_b = set(hd_b["active_gates"])
    combined_gates = gates_a | gates_b

    p_comb = {v["gate"] for v in hd_a["personality_activations"].values()} | {v["gate"] for v in hd_b["personality_activations"].values()}
    d_comb = {v["gate"] for v in hd_a["design_activations"].values()} | {v["gate"] for v in hd_b["design_activations"].values()}
    comb_bg = _build_bodygraph_metrics(combined_gates, p_comb, d_comb)

    electromagnetic: List[Dict[str, Any]] = []
    companionship: List[Dict[str, Any]] = []
    dominance_a: List[Dict[str, Any]] = []
    dominance_b: List[Dict[str, Any]] = []
    compromise_a_over_b: List[Dict[str, Any]] = []
    compromise_b_over_a: List[Dict[str, Any]] = []

    for ch in CHANNELS:
        ga, gb = ch["gates"]
        a_full = ga in gates_a and gb in gates_a
        b_full = ga in gates_b and gb in gates_b
        a_has_one = (ga in gates_a) ^ (gb in gates_a)
        b_has_one = (ga in gates_b) ^ (gb in gates_b)

        if a_full and b_full:
            companionship.append(ch)
        elif a_full and not b_full:
            if b_has_one:
                compromise_a_over_b.append(ch)
            else:
                dominance_a.append(ch)
        elif b_full and not a_full:
            if a_has_one:
                compromise_b_over_a.append(ch)
            else:
                dominance_b.append(ch)
        elif (ga in gates_a and gb in gates_b) or (gb in gates_a and ga in gates_b):
            electromagnetic.append(ch)

    n_def = len(comb_bg["defined_centers"])
    n_open = len(comb_bg["undefined_centers"])
    theme_names = {
        "9-0": "9-0 Nowhere to Go (Self-Contained)",
        "8-1": "8-1 Have Some Fun (Single Open Window)",
        "7-2": "7-2 Work to Do",
        "6-3": "6-3 Better to Be Free",
        "5-4": "5-4 Not-Self / Conditioned Field",
    }

    return {
        "pair": f"{hd_a['name']} x {hd_b['name']}",
        "composite_center_ratio": f"{n_def}-{n_open}",
        "composite_theme": theme_names.get(f"{n_def}-{n_open}", f"{n_def}-{n_open} Composite"),
        "composite_defined_centers": comb_bg["defined_centers"],
        "composite_open_centers": comb_bg["undefined_centers"],
        "composite_definition": comb_bg["definition"],
        "electromagnetic_channels": electromagnetic,
        "companionship_channels": companionship,
        "dominance_by_a": dominance_a,
        "dominance_by_b": dominance_b,
        "compromise_a_over_b": compromise_a_over_b,
        "compromise_b_over_a": compromise_b_over_a,
    }
