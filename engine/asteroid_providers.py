"""Pluggable Asteroid Providers demonstrating Option B (MIT Horizons SPK) & Option C/A (AGPL Sidecar).

By default (Tier 1), the Option C server runs 100% MIT/Public Domain with zero minor asteroid
dependencies. Callers requesting extended minor asteroids (Chiron, Eros, Babylon, Hylonome, etc.)
can route through either:
- HorizonsSPKProvider (Option B): 100% MIT/Public-Domain NASA JPL SPK .bsp files in data/asteroids/
- HttpSweSidecarProvider (Option C Tier 2 / Option A): isolated AGPLv3 HTTP worker over JSON IPC.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Protocol

import httpx
from skyfield.api import Loader
from skyfield.framelib import ecliptic_frame

from .skyfield_core import DATA_DIR, SIGNS, fmt_dms, get_engine

ASTEROIDS_SPK_DIR = DATA_DIR / "asteroids"

ALP_HORIZONS_IDS = {
    "Ceres": "2000001",
    "Pallas": "2000002",
    "Juno": "2000003",
    "Vesta": "2000004",
    "Psyche": "2000016",
    "Ariadne": "2000043",
    "Pandora": "2000055",
    "Hekate": "2000100",
    "Hera": "2000103",
    "Medea": "2000212",
    "Nike": "2000307",
    "Persephone": "2000399",
    "Eros": "2000433",
    "Astarte": "2000672",
    "Cupido": "2000763",
    "Athene": "2000881",
    "Aphrodite": "2001388",
    "Apollo": "2001862",
    "Sisyphus": "2001866",
    "Chiron": "2002060",
    "Asmodeus": "2002174",
    "Dionysus": "2003671",
    "Lust": "2004386",
    "Pholus": "2005145",
    "Ishtar": "2007088",
    "Chariklo": "2010199",
    "Hylonome": "2010370",
    "Babylon": "2015417",
    "Hermes": "2069230",
    "Sedna": "2090377",
    "Eris": "2136199",
}


class AsteroidProvider(Protocol):
    mode_name: str

    def compute_asteroids(
        self,
        utc_iso: str,
        names: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        ...


class NullAsteroidProvider:
    mode_name = "tier1_mit_core_only"

    def compute_asteroids(self, utc_iso: str, names: Optional[List[str]] = None) -> Dict[str, Any]:
        return {
            "provider": self.mode_name,
            "license": "MIT / Public Domain",
            "asteroids": {},
            "note": "Tier 1 core omits obscure minor asteroids. Enable Option B SPK kernels or ASTEROID_SIDECAR_URL.",
        }


class HorizonsSPKProvider:
    """Option B pure MIT/Public-Domain provider reading cached JPL Small-Body SPK .bsp files."""

    mode_name = "option_b_horizons_spk_mit"

    def __init__(self, spk_dir: Path = ASTEROIDS_SPK_DIR) -> None:
        self.spk_dir = Path(spk_dir)
        self.loader = Loader(str(self.spk_dir)) if self.spk_dir.exists() else None

    def available_kernels(self) -> Dict[str, Path]:
        if not self.spk_dir.exists():
            return {}
        return {p.stem: p for p in sorted(self.spk_dir.glob("*.bsp"))}

    def compute_asteroids(self, utc_iso: str, names: Optional[List[str]] = None) -> Dict[str, Any]:
        kernels = self.available_kernels()
        if not kernels or self.loader is None:
            return {
                "provider": self.mode_name,
                "license": "MIT / NASA JPL Public Domain",
                "asteroids": {},
                "note": f"No cached .bsp files in {self.spk_dir}. Use download_horizons_spk() to fetch public-domain kernels.",
            }

        eng = get_engine()
        from .skyfield_core import resolve_utc_datetime
        utc_dt, _ = resolve_utc_datetime(utc_iso=utc_iso)
        t = eng.time_from_utc(utc_dt)
        t_m = eng.ts.tt_jd(t.tt - 0.005)
        t_p = eng.ts.tt_jd(t.tt + 0.005)

        wanted = set(names) if names else set(kernels.keys())
        out: Dict[str, Any] = {}
        for name, path in kernels.items():
            if name not in wanted:
                continue
            eph_sb = self.loader(path.name)
            # Pick the non-barycenter / highest-NAIF-ID segment in the SPK kernel
            target_code = max(
                seg.target for seg in eph_sb.segments if seg.target not in (0, 3, 10, 399)
            )
            target = eph_sb[target_code]
            app = eng.earth.at(t).observe(target).apparent()
            _, lon, _ = app.frame_latlon(ecliptic_frame)
            _, dec, _ = app.radec(epoch="date")
            _, lon_m, _ = eng.earth.at(t_m).observe(target).apparent().frame_latlon(ecliptic_frame)
            _, lon_p, _ = eng.earth.at(t_p).observe(target).apparent().frame_latlon(ecliptic_frame)
            lon_deg = float(lon.degrees) % 360.0
            spd = ((float(lon_p.degrees) - float(lon_m.degrees) + 180.0) % 360.0 - 180.0) / 0.01
            out[name] = {
                "longitude_deg": round(lon_deg, 6),
                "fmt": fmt_dms(lon_deg),
                "sign": SIGNS[int(lon_deg // 30.0) % 12],
                "declination_deg": round(float(dec.degrees), 6),
                "speed_deg_per_day": round(spd, 6),
                "retrograde": bool(spd < 0.0),
            }
        return {
            "provider": self.mode_name,
            "license": "MIT / NASA JPL Public Domain",
            "asteroids": out,
        }


class HttpSweSidecarProvider:
    """Option C Tier 2 / Option A arm's-length JSON IPC client to the standalone AGPLv3 sidecar."""

    mode_name = "option_c_tier2_agpl_sidecar"

    def __init__(self, sidecar_url: str, timeout_s: float = 2.5) -> None:
        self.sidecar_url = sidecar_url.rstrip("/")
        self.timeout_s = timeout_s

    def compute_asteroids(self, utc_iso: str, names: Optional[List[str]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"utc_iso": utc_iso}
        if names:
            payload["asteroids"] = names
        with httpx.Client(timeout=self.timeout_s) as client:
            resp = client.post(f"{self.sidecar_url}/v1/asteroids", json=payload)
            resp.raise_for_status()
            data = resp.json()
            data["provider"] = self.mode_name
            data["sidecar_license"] = resp.headers.get("X-License", "AGPL-3.0-only")
            data["sidecar_source_url"] = resp.headers.get("X-Source-Code-URL")
            return data


def download_horizons_spk(
    name: str,
    *,
    start_time: str = "1900-01-01",
    stop_time: str = "2100-01-01",
    out_dir: Path = ASTEROIDS_SPK_DIR,
) -> Path:
    """Fetches a public-domain NASA JPL Small-Body SPK .bsp kernel via Horizons API (requires network)."""
    if name not in ALP_HORIZONS_IDS:
        raise ValueError(f"Unknown asteroid '{name}'. Known: {sorted(ALP_HORIZONS_IDS)}")
    spk_id = ALP_HORIZONS_IDS[name]
    out_dir.mkdir(parents=True, exist_ok=True)
    params = {
        "format": "json",
        "COMMAND": f"'{spk_id};'",
        "EPHEM_TYPE": "SPK",
        "START_TIME": f"'{start_time}'",
        "STOP_TIME": f"'{stop_time}'",
    }
    resp = httpx.get("https://ssd.jpl.nasa.gov/api/horizons.api", params=params, timeout=30.0)
    resp.raise_for_status()
    data = resp.json()
    if "spk" not in data:
        raise RuntimeError(f"Horizons did not return binary SPK payload for {name}: {data.get('result', '')[:300]}")
    import base64
    raw_bsp = base64.b64decode(data["spk"])
    out_path = out_dir / f"{name}.bsp"
    out_path.write_bytes(raw_bsp)
    return out_path


def get_asteroid_provider() -> AsteroidProvider:
    """Selects Option C Tier 2 sidecar if ASTEROID_SIDECAR_URL is set, else Option B SPKs if cached, else Tier 1."""
    sidecar_url = os.environ.get("ASTEROID_SIDECAR_URL", "").strip()
    if sidecar_url:
        return HttpSweSidecarProvider(sidecar_url)
    spk_prov = HorizonsSPKProvider()
    if spk_prov.available_kernels():
        return spk_prov
    return NullAsteroidProvider()
