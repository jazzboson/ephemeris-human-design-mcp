# Null-Calibrated Ephemeris & Human Design x402 MCP

[![M8ven Score](https://m8ven.ai/badge/mcp/jazzboson-ephemeris-human-design-mcp-ztct4h?v=af3cec5debad586452fb2b83ba7c9519)](https://m8ven.ai/mcp/jazzboson-ephemeris-human-design-mcp-ztct4h?s=readme)

100% MIT / NASA Public-Domain deterministic astronomy, statistical synastry & transit null-hypothesis calibration, and Human Design BodyGraph engine powered by **Skyfield + NASA JPL DE440s** (`de440s.bsp`), monetized per call via **Coinbase x402 (USDC on Base)** and exposed natively over **Streamable HTTP MCP** (`/mcp`) and **stdio MCP** (`mcp_stdio.py`).

- **Live Endpoint:** `https://balanced-youthfulness-production-7447efaa.up.railway.app`
- **Remote MCP URL:** `https://balanced-youthfulness-production-7447efaa.up.railway.app/mcp`
- **x402 Discovery:** `/.well-known/x402`
- **MCP Discovery:** `/.well-known/mcp.json`

---

## Pricing & Capabilities

| Endpoint / MCP Tool | Method | Price (Base USDC) | Description |
| --- | --- | --- | --- |
| `/v1/ping_sky` (`ping_sky`) | `GET` | **Free** | Current UTC Sun/Moon coordinates, lunar phase, telemetry & pricing menu |
| `/.well-known/x402`, `/.well-known/mcp.json`, `/v1/catalog` | `GET` | **Free** | Machine-readable x402 & MCP discovery manifests |
| `/v1/natal_exact` (`natal_exact`) | `POST` | **\$0.01** | JPL DE440s longitudes/speeds/declinations, Conditional OOB surprise bits, Porphyry/Placidus/Whole-Sign/Equal houses, sect-verified Lots, Sandbach Space Ruler, H5–H13 Rayleigh/Šidák harmonics & Sabian symbols |
| `/v1/human_design` (`human_design`) | `POST` | **\$0.02** | Exact `-88.0000°` Design solar arc, 26 activations with planetary dignities, 9 Centers, 36 Channels, Type, Strategy, 7-tier Authority, Split Definition & Bridging Gates, PHS/Psychology `PRL DLL` Variables, all 192 named Incarnation Crosses & optional Partnership Composite |
| `/v1/transit_window` (`transit_window`) | `POST` | **\$0.02** | Chronological `SRx`/`SD` stations, multi-pass exact-hit transit ledger & 500-iteration circular-shift permutation null `p`-values |
| `/v1/synastry_null` (`synastry_null`) | `POST` | **\$0.05** | Multi-chart synastry, Koch composite, Daido coherence (`rho_1`/`rho_2`), Kenny SRM residuals & 500-iteration vectorized real-date Monte Carlo nulls |
| `/v1/relationship_dossier` (`relationship_dossier`) | `POST` | **\$0.10** | Bundled 2-person dossier: Natal A + Natal B + Synastry Monte Carlo Null + Koch Composite + Daido Coherence + Human Design Partnership Composite (defaults to LLM-compact output) |

---

## Agent Compact Mode (`detail_level: "compact"` / `?compact=true`)

Raw ephemeris and transit outputs can span tens of kilobytes of nested JSON. Every paid endpoint and MCP tool supports **Agent Compact Mode** (`"detail_level": "compact"` in JSON body/tool arguments, or `?compact=true` in the URL query string), returning ~1.5–4 KB of token-efficient structured findings:

- Tightest exact aspects, OOB anomalies, Rayleigh-significant harmonics, Lots & Space Ruler
- Full Human Design Type, Authority, Channels, Variables (`PRL DLL`) & Incarnation Cross
- Outer-planet & nearest-anchor transit hits plus `anchor_pointwise_p` / `window_maxstat_p`
- Koch composite placements, synastry `z`-scores / `p`-values, and partnership electromagnetic channels

*(Note: `/v1/relationship_dossier` defaults to `"compact"`; pass `"detail_level": "full"` if you need every raw ephemeris sub-array.)*

---

## Quickstart

### 1. Call via x402 (`@roundhouseai/x402`)

```bash
# Probe price ($0.00)
npx -y -p @roundhouseai/x402@latest rh-x402 probe https://balanced-youthfulness-production-7447efaa.up.railway.app/v1/relationship_dossier

# Pay $0.02 USDC on Base for compact Human Design BodyGraph
npx -y -p @roundhouseai/x402@latest rh-x402 call "https://balanced-youthfulness-production-7447efaa.up.railway.app/v1/human_design?compact=true" --max 0.02 --data.name "Subject" --data.utc_iso "1972-05-23T22:50:00Z"
```

### 2. Free Curl Discovery

```bash
curl -s https://balanced-youthfulness-production-7447efaa.up.railway.app/v1/ping_sky
curl -s https://balanced-youthfulness-production-7447efaa.up.railway.app/.well-known/x402
```

### 3. Connect as a Remote MCP Server

```json
{
  "mcpServers": {
    "ephemeris-human-design": {
      "serverUrl": "https://balanced-youthfulness-production-7447efaa.up.railway.app/mcp"
    }
  }
}
```

Or run locally over stdio:

```bash
pip install -r requirements.txt
python -m x402_ephemeris_prototype.mcp_stdio
```

---

## Run Locally & Test

```bash
pip install -r requirements.txt
# Download JPL DE440s ephemeris kernel (~32.7 MB) once:
python -c "import httpx, pathlib; p = pathlib.Path('data/de440s.bsp'); p.parent.mkdir(exist_ok=True); r = httpx.get('https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440s.bsp', follow_redirects=True, timeout=120.0); r.raise_for_status(); p.write_bytes(r.content)"

uvicorn x402_ephemeris_prototype.server:app --host 127.0.0.1 --port 8790
python -m unittest discover -s tests -v
```
