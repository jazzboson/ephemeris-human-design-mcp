"""100% MIT / Public-Domain Astronomical Core powered by Skyfield + NASA JPL DE440s.

Zero Swiss Ephemeris imports. Zero network calls at runtime (uses cached local
de440s.bsp and Skyfield's builtin IERS timescale tables).
"""

from __future__ import annotations

import datetime as dt
import math
import re
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
from skyfield.api import Loader
from skyfield.elementslib import osculating_elements_of
from skyfield.framelib import ecliptic_frame, true_equator_and_equinox_of_date

PROTOTYPE_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROTOTYPE_ROOT / "data"
BSP_FILENAME = "de440s.bsp"

SIGNS = ["Ari", "Tau", "Gem", "Can", "Leo", "Vir", "Lib", "Sco", "Sag", "Cap", "Aqu", "Pis"]
SIGNS_FULL = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]

CLASSICAL_10 = [
    "Sun", "Moon", "Mercury", "Venus", "Mars",
    "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto",
]

MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def parse_flexible_date(val: Any) -> dt.date:
    """Parses ISO YYYY-MM-DD or unambiguous DD/MMM/YYYY (e.g. 14/Jun/1988)."""
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    s = str(val or "").strip()
    if not s:
        raise ValueError("Empty date value.")
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:[T\s].*)?$", s):
        return dt.date.fromisoformat(s[:10])
    norm = re.sub(r"[\s\-]+", "/", s)
    for fmt in ("%d/%b/%Y", "%d/%B/%Y"):
        try:
            return dt.datetime.strptime(norm, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Unrecognized date '{s}'. Use ISO YYYY-MM-DD or DD/MMM/YYYY.")


def format_dd_mmm_yyyy(val: Any) -> str:
    """Formats a date/datetime/ISO string unambiguously as DD/MMM/YYYY."""
    if val is None:
        return ""
    if isinstance(val, dt.datetime):
        return f"{val.day:02d}/{MONTH_ABBR[val.month - 1]}/{val.year:04d} {val.strftime('%H:%M')}"
    if isinstance(val, dt.date):
        return f"{val.day:02d}/{MONTH_ABBR[val.month - 1]}/{val.year:04d}"
    s = str(val).strip()
    if "T" in s and re.match(r"^\d{4}-\d{2}-\d{2}T", s):
        d_obj = dt.date.fromisoformat(s[:10])
        hm = s[11:16]
        return f"{d_obj.day:02d}/{MONTH_ABBR[d_obj.month - 1]}/{d_obj.year:04d} {hm}".strip()
    try:
        d_obj = parse_flexible_date(s)
        return f"{d_obj.day:02d}/{MONTH_ABBR[d_obj.month - 1]}/{d_obj.year:04d}"
    except ValueError:
        return s


def fmt_dms(lon: float) -> str:
    lon = float(lon) % 360.0
    s = int(lon // 30.0) % 12
    rem = lon % 30.0
    d = int(rem)
    m_full = (rem - d) * 60.0
    m = int(m_full)
    sec = int(round((m_full - m) * 60.0))
    if sec == 60:
        sec = 0
        m += 1
    if m == 60:
        m = 0
        d += 1
    if d == 30:
        d = 0
        s = (s + 1) % 12
    decan = "early" if d < 10 else ("mid" if d < 20 else "late")
    return f"{d:02d}°{m:02d}'{sec:02d}\" {SIGNS[s]} ({decan})"


def resolve_utc_datetime(
    *,
    utc_iso: Optional[str] = None,
    date: Optional[str] = None,
    time: Optional[str] = None,
    tz: str = "UTC",
    fold: int = 0,
    time_known: bool = True,
) -> Tuple[dt.datetime, Optional[str]]:
    """Resolves ISO-8601 or local date/time + IANA timezone into UTC datetime + DST warning."""
    if utc_iso:
        s = str(utc_iso).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        parsed = dt.datetime.fromisoformat(s)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc), None

    if not date:
        raise ValueError("Provide either 'utc_iso' or 'date'.")

    d_obj = parse_flexible_date(date)
    if not time_known or not str(time or "").strip():
        t_clean = "12:00:00"
    else:
        t_raw = str(time).strip()
        t_clean = t_raw if len(t_raw) == 8 else (f"{t_raw}:00" if len(t_raw) == 5 else t_raw)

    naive = dt.datetime.fromisoformat(f"{d_obj.isoformat()}T{t_clean}")
    z = ZoneInfo(tz or "UTC")
    dt0 = naive.replace(tzinfo=z, fold=0)
    dt1 = naive.replace(tzinfo=z, fold=1)
    rt0 = dt0.astimezone(dt.timezone.utc).astimezone(z).replace(tzinfo=None)
    rt1 = dt1.astimezone(dt.timezone.utc).astimezone(z).replace(tzinfo=None)

    warning = None
    if rt0 != naive and rt1 != naive:
        warning = f"Non-existent local time ({naive}) in {tz} (spring-forward gap)."
    elif dt0.utcoffset() != dt1.utcoffset():
        chosen_tmp = dt1 if fold == 1 else dt0
        warning = f"Ambiguous local time ({naive}) in {tz} (fall-back overlap, fold={fold} {chosen_tmp.strftime('%z')})."

    chosen = dt1 if fold == 1 else dt0
    return chosen.astimezone(dt.timezone.utc), warning


def lahiri_ayanamsha_deg(t_tt_jd: float) -> float:
    """Standard IAU-consistent Chitrapaksha (Lahiri) tropical-to-sidereal offset in degrees."""
    t_cent = (float(t_tt_jd) - 2451545.0) / 36525.0
    return 23.856994 + 1.396971278 * t_cent + 0.0003088 * (t_cent ** 2)


class SkyfieldEngine:
    """Thread-safe singleton wrapper around Skyfield + local de440s.bsp."""

    def __init__(self, data_dir: Path = DATA_DIR, bsp_name: str = BSP_FILENAME) -> None:
        self._lock = threading.RLock()
        self.data_dir = Path(data_dir)
        self.bsp_path = self.data_dir / bsp_name
        if not self.bsp_path.exists():
            raise FileNotFoundError(
                f"Missing {self.bsp_path}. Cache de440s.bsp locally before starting offline."
            )
        self.loader = Loader(str(self.data_dir))
        self.ts = self.loader.timescale(builtin=True)
        self.eph = self.loader(bsp_name)
        self.earth = self.eph["earth"]
        self.moon = self.eph["moon"]
        self.bodies = {
            "Sun": self.eph["sun"],
            "Moon": self.eph["moon"],
            "Mercury": self.eph["mercury"],
            "Venus": self.eph["venus"],
            "Mars": self.eph["mars barycenter"],
            "Jupiter": self.eph["jupiter barycenter"],
            "Saturn": self.eph["saturn barycenter"],
            "Uranus": self.eph["uranus barycenter"],
            "Neptune": self.eph["neptune barycenter"],
            "Pluto": self.eph["pluto barycenter"],
        }

    def time_from_utc(self, utc_dt: dt.datetime):
        if utc_dt.tzinfo is None:
            utc_dt = utc_dt.replace(tzinfo=dt.timezone.utc)
        else:
            utc_dt = utc_dt.astimezone(dt.timezone.utc)
        return self.ts.from_datetime(utc_dt)

    def time_from_ut1_jd(self, jd_ut: Any):
        return self.ts.ut1_jd(jd_ut)

    def time_from_tt_jd(self, jd_tt: Any):
        return self.ts.tt_jd(jd_tt)

    def compute_true_obliquity_deg(self, t: Any) -> float:
        """True obliquity of date eps (deg) from ICRS-to-ecliptic and ICRS-to-true-equator poles."""
        r_ecl = ecliptic_frame.rotation_at(t)
        r_eq = true_equator_and_equinox_of_date.rotation_at(t)
        dot = float(np.clip(np.dot(r_ecl[2], r_eq[2]), -1.0, 1.0))
        return math.degrees(math.acos(dot))

    def _osculating_lunar_nodes_and_lilith(self, t: Any) -> Dict[str, Dict[str, Any]]:
        """Computes True Node, South Node, Mean Node, and Osculating Lunar Apogee (Lilith)."""
        rel = (self.moon - self.earth).at(t)
        r_ecl = ecliptic_frame.rotation_at(t)
        elem = osculating_elements_of(rel, r_ecl)
        true_nn = float(elem.longitude_of_ascending_node.degrees) % 360.0

        # Daily speed via 0.01d central difference
        dt_half = 0.005
        t_m = self.ts.tt_jd(t.tt - dt_half)
        t_p = self.ts.tt_jd(t.tt + dt_half)
        nn_m = float(osculating_elements_of((self.moon - self.earth).at(t_m), ecliptic_frame.rotation_at(t_m)).longitude_of_ascending_node.degrees) % 360.0
        nn_p = float(osculating_elements_of((self.moon - self.earth).at(t_p), ecliptic_frame.rotation_at(t_p)).longitude_of_ascending_node.degrees) % 360.0
        nn_spd = ((nn_p - nn_m + 180.0) % 360.0 - 180.0) / (2.0 * dt_half)

        # Meeus Chap. 22 analytical Mean Lunar Ascending Node
        t_cent = (float(t.tdb) - 2451545.0) / 36525.0
        mean_nn = (
            125.04452
            - 1934.136261 * t_cent
            + 0.0020708 * (t_cent ** 2)
            + (t_cent ** 3) / 450000.0
        ) % 360.0

        # Osculating Lunar Apogee (argument of periapsis + 180 deg projected onto ecliptic & equator)
        om = math.radians(float(elem.longitude_of_ascending_node.degrees))
        u_ap = math.radians(float(elem.argument_of_periapsis.degrees)) + math.pi
        inc = math.radians(float(elem.inclination.degrees))
        vx = math.cos(u_ap) * math.cos(om) - math.sin(u_ap) * math.sin(om) * math.cos(inc)
        vy = math.cos(u_ap) * math.sin(om) + math.sin(u_ap) * math.cos(om) * math.cos(inc)
        vz = math.sin(u_ap) * math.sin(inc)
        lilith_lon = math.degrees(math.atan2(vy, vx)) % 360.0

        v_icrs = ecliptic_frame.rotation_at(t).T @ np.array([vx, vy, vz], dtype=float)
        v_eq = true_equator_and_equinox_of_date.rotation_at(t) @ v_icrs
        lilith_dec = math.degrees(math.asin(float(np.clip(v_eq[2], -1.0, 1.0))))

        # Lilith speed via central difference
        def _lilith_lon_at(t_val: Any) -> float:
            el = osculating_elements_of((self.moon - self.earth).at(t_val), ecliptic_frame.rotation_at(t_val))
            om_v = math.radians(float(el.longitude_of_ascending_node.degrees))
            u_v = math.radians(float(el.argument_of_periapsis.degrees)) + math.pi
            inc_v = math.radians(float(el.inclination.degrees))
            x_v = math.cos(u_v) * math.cos(om_v) - math.sin(u_v) * math.sin(om_v) * math.cos(inc_v)
            y_v = math.cos(u_v) * math.sin(om_v) + math.sin(u_v) * math.cos(om_v) * math.cos(inc_v)
            return math.degrees(math.atan2(y_v, x_v)) % 360.0

        l_m = _lilith_lon_at(t_m)
        l_p = _lilith_lon_at(t_p)
        lilith_spd = ((l_p - l_m + 180.0) % 360.0 - 180.0) / (2.0 * dt_half)

        return {
            "NorthNode": {
                "longitude_deg": true_nn,
                "latitude_deg": 0.0,
                "declination_deg": None,
                "speed_deg_per_day": nn_spd,
                "retrograde": bool(nn_spd < 0.0),
            },
            "SouthNode": {
                "longitude_deg": (true_nn + 180.0) % 360.0,
                "latitude_deg": 0.0,
                "declination_deg": None,
                "speed_deg_per_day": nn_spd,
                "retrograde": bool(nn_spd < 0.0),
            },
            "MeanNode": {
                "longitude_deg": mean_nn,
                "latitude_deg": 0.0,
                "declination_deg": None,
                "speed_deg_per_day": -0.0529538,
                "retrograde": True,
            },
            "Lilith": {
                "longitude_deg": lilith_lon,
                "latitude_deg": math.degrees(math.asin(float(np.clip(vz, -1.0, 1.0)))),
                "declination_deg": lilith_dec,
                "speed_deg_per_day": lilith_spd,
                "retrograde": bool(lilith_spd < 0.0),
            },
        }

    def compute_bodies_at(
        self,
        t: Any,
        *,
        zodiac: str = "tropical",
        include_lunar_points: bool = True,
    ) -> Dict[str, Any]:
        """Computes apparent tropical/sidereal ecliptic longitudes, speeds, and declinations."""
        zodiac_norm = str(zodiac or "tropical").strip().lower()
        ayanamsha = lahiri_ayanamsha_deg(float(t.tt)) if zodiac_norm == "sidereal" else 0.0
        dt_half = 0.005
        t_m = self.ts.tt_jd(t.tt - dt_half)
        t_p = self.ts.tt_jd(t.tt + dt_half)

        with self._lock:
            eps_deg = self.compute_true_obliquity_deg(t)
            obs_now = self.earth.at(t)
            obs_m = self.earth.at(t_m)
            obs_p = self.earth.at(t_p)

            bodies_out: Dict[str, Dict[str, Any]] = {}
            for name, target in self.bodies.items():
                app = obs_now.observe(target).apparent()
                lat_ecl, lon_ecl, dist = app.frame_latlon(ecliptic_frame)
                _, dec, _ = app.radec(epoch="date")

                _, lon_m, _ = obs_m.observe(target).apparent().frame_latlon(ecliptic_frame)
                _, lon_p, _ = obs_p.observe(target).apparent().frame_latlon(ecliptic_frame)

                lon_trop = float(lon_ecl.degrees) % 360.0
                lon_adj = (lon_trop - ayanamsha) % 360.0
                spd = ((float(lon_p.degrees) - float(lon_m.degrees) + 180.0) % 360.0 - 180.0) / (2.0 * dt_half)
                s_idx = int(lon_adj // 30.0) % 12
                bodies_out[name] = {
                    "longitude_deg": round(lon_adj, 6),
                    "tropical_longitude_deg": round(lon_trop, 6),
                    "zodiac_sign": SIGNS_FULL[s_idx],
                    "zodiac_abbr": SIGNS[s_idx],
                    "zodiac_deg": round(lon_adj % 30.0, 6),
                    "fmt": fmt_dms(lon_adj),
                    "latitude_deg": round(float(lat_ecl.degrees), 6),
                    "declination_deg": round(float(dec.degrees), 6),
                    "distance_au": round(float(dist.au), 6),
                    "speed_deg_per_day": round(float(spd), 6),
                    "retrograde": bool(spd < 0.0),
                }

            if include_lunar_points:
                lunar = self._osculating_lunar_nodes_and_lilith(t)
                for name, vals in lunar.items():
                    lon_trop = float(vals["longitude_deg"]) % 360.0
                    lon_adj = (lon_trop - ayanamsha) % 360.0
                    s_idx = int(lon_adj // 30.0) % 12
                    bodies_out[name] = {
                        "longitude_deg": round(lon_adj, 6),
                        "tropical_longitude_deg": round(lon_trop, 6),
                        "zodiac_sign": SIGNS_FULL[s_idx],
                        "zodiac_abbr": SIGNS[s_idx],
                        "zodiac_deg": round(lon_adj % 30.0, 6),
                        "fmt": fmt_dms(lon_adj),
                        "latitude_deg": round(float(vals["latitude_deg"]), 6),
                        "declination_deg": round(float(vals["declination_deg"]), 6) if vals["declination_deg"] is not None else None,
                        "distance_au": None,
                        "speed_deg_per_day": round(float(vals["speed_deg_per_day"]), 6),
                        "retrograde": bool(vals["retrograde"]),
                    }

        return {
            "obliquity_deg": round(eps_deg, 6),
            "zodiac": zodiac_norm,
            "ayanamsha_deg": round(ayanamsha, 6),
            "bodies": bodies_out,
        }

    def compute_sun_longitude_scalar(self, jd_tt: float) -> float:
        """Fast scalar tropical Sun ecliptic longitude for root solvers."""
        t = self.ts.tt_jd(float(jd_tt))
        with self._lock:
            _, lon, _ = self.earth.at(t).observe(self.bodies["Sun"]).apparent().frame_latlon(ecliptic_frame)
        return float(lon.degrees) % 360.0

    def compute_longitudes_speeds_batch(
        self,
        jd_tt_array: np.ndarray,
        body_names: Iterable[str],
        *,
        with_speeds: bool = True,
    ) -> Tuple[Dict[str, np.ndarray], Dict[str, np.ndarray]]:
        """Vectorized batch ephemeris evaluation for fast transit scans and Monte Carlo nulls."""
        jds = np.asarray(jd_tt_array, dtype=float)
        t_arr = self.ts.tt_jd(jds)
        dt_half = 0.005
        t_m = self.ts.tt_jd(jds - dt_half) if with_speeds else None
        t_p = self.ts.tt_jd(jds + dt_half) if with_speeds else None

        lons_out: Dict[str, np.ndarray] = {}
        spds_out: Dict[str, np.ndarray] = {}

        with self._lock:
            obs_now = self.earth.at(t_arr)
            obs_m = self.earth.at(t_m) if with_speeds else None
            obs_p = self.earth.at(t_p) if with_speeds else None

            for bname in body_names:
                if bname in self.bodies:
                    target = self.bodies[bname]
                    _, lon_ecl, _ = obs_now.observe(target).apparent().frame_latlon(ecliptic_frame)
                    lons = np.asarray(lon_ecl.degrees, dtype=float) % 360.0
                    lons_out[bname] = lons
                    if with_speeds and obs_m is not None and obs_p is not None:
                        _, lon_m, _ = obs_m.observe(target).apparent().frame_latlon(ecliptic_frame)
                        _, lon_p, _ = obs_p.observe(target).apparent().frame_latlon(ecliptic_frame)
                        spds_out[bname] = ((np.asarray(lon_p.degrees) - np.asarray(lon_m.degrees) + 180.0) % 360.0 - 180.0) / (2.0 * dt_half)
                elif bname == "NorthNode":
                    nn_vals = []
                    for jd_single in jds:
                        t_s = self.ts.tt_jd(float(jd_single))
                        el_s = osculating_elements_of((self.moon - self.earth).at(t_s), ecliptic_frame.rotation_at(t_s))
                        nn_vals.append(float(el_s.longitude_of_ascending_node.degrees) % 360.0)
                    lons_out[bname] = np.array(nn_vals, dtype=float)
                    if with_speeds:
                        spds_out[bname] = np.full(len(jds), -0.0529538, dtype=float)

        return lons_out, spds_out


_ENGINE_SINGLETON: Optional[SkyfieldEngine] = None
_SINGLETON_LOCK = threading.RLock()


def get_engine() -> SkyfieldEngine:
    global _ENGINE_SINGLETON
    with _SINGLETON_LOCK:
        if _ENGINE_SINGLETON is None:
            _ENGINE_SINGLETON = SkyfieldEngine()
        return _ENGINE_SINGLETON
