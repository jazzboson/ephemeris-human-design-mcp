"""Spec-aligned Coinbase x402 Payment Gate + Human SaaS API-Key Dual-Rail Middleware.

Supports three X402_MODE values:
- "demo" (default for local prototype): validates EIP-3009-shaped base64 X-PAYMENT payloads
  with replay protection & emits base64 X-PAYMENT-RESPONSE receipts without touching mainnet.
- "facilitator": verifies & settles live Base USDC authorizations against X402_FACILITATOR_URL
  (e.g. https://x402.roundhouseai.io), supporting both x402 v1 and v2 payload shapes.
- "disabled": bypasses payment gate for local free testing.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional, Set, Tuple

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
DEFAULT_DEMO_WALLET = "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"

EQUIVALENT_NETWORK_GROUPS = (
    frozenset({"base", "eip155:8453"}),
    frozenset({"base-sepolia", "eip155:84532"}),
)


@dataclass(frozen=True)
class PaidRouteSpec:
    path: str
    price_usd: str
    amount_atomic: str  # USDC has 6 decimals -> $0.01 = 10000
    description: str
    tool_name: str


PAID_ROUTES: Dict[str, PaidRouteSpec] = {
    "/v1/natal_exact": PaidRouteSpec(
        path="/v1/natal_exact",
        price_usd="$0.01",
        amount_atomic="10000",
        description="Exact JPL DE440s natal coordinates, declinations, OOB surprise bits, houses, Lots & harmonics",
        tool_name="natal_exact",
    ),
    "/v1/human_design": PaidRouteSpec(
        path="/v1/human_design",
        price_usd="$0.02",
        amount_atomic="20000",
        description="Deterministic Human Design BodyGraph (64 gates, -88 deg Design epoch, 36 channels, Type, Authority, Arrows & optional Composite)",
        tool_name="human_design",
    ),
    "/v1/transit_window": PaidRouteSpec(
        path="/v1/transit_window",
        price_usd="$0.02",
        amount_atomic="20000",
        description="Chronological stations, multi-pass exact-hit transit ledger & 500-run circular-shift permutation null",
        tool_name="transit_window",
    ),
    "/v1/synastry_null": PaidRouteSpec(
        path="/v1/synastry_null",
        price_usd="$0.05",
        amount_atomic="50000",
        description="Multi-chart synastry, Koch composite, Daido coherence & 500-run real-date Monte Carlo null",
        tool_name="synastry_null",
    ),
    "/v1/relationship_dossier": PaidRouteSpec(
        path="/v1/relationship_dossier",
        price_usd="$0.10",
        amount_atomic="100000",
        description="Bundled 2-person Relationship Dossier: Natal A + Natal B + 500-run Synastry Monte Carlo Null + Koch Composite + Human Design Partnership Composite",
        tool_name="relationship_dossier",
    ),
}


class PaymentTelemetry:
    """Thread-safe in-memory ledger of 402 challenges, settled calls, and latencies."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.total_402_challenges = 0
        self.total_settled_x402_calls = 0
        self.total_api_key_calls = 0
        self.settled_usdc_atomic = 0
        self.calls_by_endpoint: Dict[str, int] = {}
        self.latency_sum_ms: float = 0.0
        self.latency_count: int = 0
        self.used_nonces: Set[str] = set()

    def record_challenge(self, path: str) -> None:
        with self._lock:
            self.total_402_challenges += 1

    def record_settlement(self, path: str, atomic_amount: int, rail: str) -> None:
        with self._lock:
            if rail == "x402":
                self.total_settled_x402_calls += 1
                self.settled_usdc_atomic += int(atomic_amount)
            else:
                self.total_api_key_calls += 1
            self.calls_by_endpoint[path] = self.calls_by_endpoint.get(path, 0) + 1

    def record_latency(self, ms: float) -> None:
        with self._lock:
            self.latency_sum_ms += ms
            self.latency_count += 1

    def claim_nonce(self, nonce: str) -> bool:
        with self._lock:
            if nonce in self.used_nonces:
                return False
            self.used_nonces.add(nonce)
            if len(self.used_nonces) > 10000:
                self.used_nonces.clear()
            return True

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            avg_ms = round(self.latency_sum_ms / self.latency_count, 2) if self.latency_count else 0.0
            return {
                "total_402_challenges": self.total_402_challenges,
                "total_settled_x402_calls": self.total_settled_x402_calls,
                "total_api_key_calls": self.total_api_key_calls,
                "settled_usdc_usd": f"${self.settled_usdc_atomic / 1_000_000:.4f}",
                "calls_by_endpoint": dict(self.calls_by_endpoint),
                "avg_compute_ms": avg_ms,
            }


TELEMETRY = PaymentTelemetry()


def _clean_env_str(val: str) -> str:
    return val.strip().strip('"').strip("'").strip()


def get_x402_config() -> Dict[str, Any]:
    mode = _clean_env_str(os.environ.get("X402_MODE", "demo")).lower()
    if mode not in ("demo", "facilitator", "disabled"):
        mode = "demo"
    wallet = _clean_env_str(os.environ.get("USDC_WALLET_ADDRESS", DEFAULT_DEMO_WALLET))
    network = _clean_env_str(os.environ.get("X402_NETWORK", "base")) or "base"
    facilitator_url = _clean_env_str(
        os.environ.get("X402_FACILITATOR_URL", "https://x402.org/facilitator")
    ).rstrip("/")
    facilitator_api_key = _clean_env_str(os.environ.get("X402_FACILITATOR_API_KEY", ""))
    raw_keys = os.environ.get("SAAS_API_KEYS", "demo-rapidapi-key").strip()
    api_keys = {k.strip() for k in raw_keys.split(",") if k.strip()}
    return {
        "mode": mode,
        "wallet": wallet,
        "network": network,
        "facilitator_url": facilitator_url,
        "facilitator_api_key": facilitator_api_key,
        "api_keys": api_keys,
    }


def _networks_equivalent(net_a: Optional[str], net_b: Optional[str]) -> bool:
    a = (net_a or "").strip().lower()
    b = (net_b or "").strip().lower()
    if not a or not b:
        return False
    if a == b:
        return True
    return any(a in grp and b in grp for grp in EQUIVALENT_NETWORK_GROUPS)


def build_payment_requirements(
    spec: PaidRouteSpec,
    resource_url: str,
    cfg: Dict[str, Any],
    network_override: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "scheme": "exact",
        "network": network_override or cfg["network"],
        "maxAmountRequired": spec.amount_atomic,
        "amount": spec.amount_atomic,
        "resource": resource_url,
        "description": spec.description,
        "mimeType": "application/json",
        "payTo": cfg["wallet"],
        "maxTimeoutSeconds": 300,
        "asset": BASE_USDC_CONTRACT,
        "outputSchema": {
            "input": {"type": "http", "method": "POST", "discoverable": True},
        },
        "extra": {
            "name": "USD Coin",
            "version": "2",
            "price_usd": spec.price_usd,
            "tool_name": spec.tool_name,
        },
    }


def build_402_challenge(spec: PaidRouteSpec, resource_url: str, error: str = "X-PAYMENT header is required") -> Dict[str, Any]:
    cfg = get_x402_config()
    accepts = [build_payment_requirements(spec, resource_url, cfg)]
    net_low = cfg["network"].lower()
    if net_low == "base":
        accepts.append(build_payment_requirements(spec, resource_url, cfg, network_override="eip155:8453"))
    elif net_low == "eip155:8453":
        accepts.append(build_payment_requirements(spec, resource_url, cfg, network_override="base"))
    return {
        "x402Version": 1,
        "error": error,
        "accepts": accepts,
    }


def build_demo_x402_payment(
    accept_item: Dict[str, Any],
    payer: str = "0xAgentClient00000000000000000000000000000001",
) -> str:
    """Helper used by autonomous demo clients & tests to construct a signed EIP-3009-shaped X-PAYMENT token."""
    now_s = int(time.time())
    nonce = "0x" + uuid.uuid4().hex + uuid.uuid4().hex
    amount_val = str(accept_item.get("maxAmountRequired") or accept_item.get("amount"))
    auth = {
        "from": payer,
        "to": accept_item["payTo"],
        "value": amount_val,
        "validAfter": str(now_s - 30),
        "validBefore": str(now_s + 300),
        "nonce": nonce,
    }
    digest = hashlib.sha256(json.dumps(auth, sort_keys=True).encode("utf-8")).hexdigest()
    payload = {
        "x402Version": 1,
        "scheme": accept_item.get("scheme", "exact"),
        "network": accept_item.get("network", "base"),
        "payload": {
            "signature": "0xdemo_" + digest,
            "authorization": auth,
        },
    }
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")


def decode_payment_header(raw_header: str) -> Dict[str, Any]:
    """Decodes X-PAYMENT / PAYMENT-SIGNATURE from base64, base64url, or raw JSON."""
    token = raw_header.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()

    if token.startswith("{"):
        parsed = json.loads(token)
    else:
        padded = token + "=" * ((4 - len(token) % 4) % 4)
        if "-" in padded or "_" in padded:
            raw_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
        else:
            raw_bytes = base64.b64decode(padded.encode("ascii"))
        parsed = json.loads(raw_bytes.decode("utf-8"))

    if not isinstance(parsed, dict):
        raise ValueError("Decoded payment header must be a JSON object")
    return parsed


def normalize_facilitator_request(
    decoded: Dict[str, Any],
    req_obj: Dict[str, Any],
) -> Tuple[int, Dict[str, Any], Dict[str, Any]]:
    """Normalizes x402 v1 or v2 payment payloads & aligns equivalent Base network IDs."""
    inner = decoded.get("paymentPayload")
    if isinstance(inner, dict):
        decoded = inner

    if "payload" not in decoded and "signature" in decoded and "authorization" in decoded:
        decoded = {
            "x402Version": 1,
            "scheme": req_obj["scheme"],
            "network": req_obj["network"],
            "payload": decoded,
        }

    x402_version = int(decoded.get("x402Version") or (2 if "accepted" in decoded else 1))
    payment_payload = dict(decoded)
    payment_payload["x402Version"] = x402_version

    accepted_block = payment_payload.get("accepted")
    client_net = payment_payload.get("network")
    if not client_net and isinstance(accepted_block, dict):
        client_net = accepted_block.get("network")

    req_matched = dict(req_obj)
    if client_net and _networks_equivalent(client_net, req_obj.get("network")):
        req_matched["network"] = client_net

    if x402_version == 1:
        payment_payload.setdefault("scheme", req_matched["scheme"])
        payment_payload.setdefault("network", req_matched["network"])
    else:
        if not isinstance(accepted_block, dict):
            payment_payload["accepted"] = {
                k: req_matched[k]
                for k in ("scheme", "network", "amount", "payTo", "asset", "maxTimeoutSeconds", "extra")
                if k in req_matched
            }

    return x402_version, payment_payload, req_matched


def _extract_error_reason(data: Dict[str, Any], raw_text: str) -> str:
    return str(
        data.get("invalidMessage")
        or data.get("invalidReason")
        or data.get("errorReason")
        or data.get("error")
        or data.get("message")
        or raw_text
        or "unknown"
    )


def verify_and_settle_payment(
    *,
    payment_header: Optional[str],
    api_key: Optional[str],
    spec: PaidRouteSpec,
    resource_url: str,
) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """Validates either X-API-Key (human SaaS rail) or X-PAYMENT / PAYMENT-SIGNATURE (x402 Base USDC rail)."""
    cfg = get_x402_config()
    if cfg["mode"] == "disabled":
        return True, {"rail": "disabled"}, None

    if api_key and api_key.strip() in cfg["api_keys"]:
        TELEMETRY.record_settlement(spec.path, 0, rail="api_key")
        receipt = {
            "success": True,
            "rail": "saas_api_key",
            "endpoint": spec.path,
            "note": "Authorized via X-API-Key (RapidAPI / Lemon Squeezy tier)",
        }
        return True, receipt, None

    if not payment_header:
        TELEMETRY.record_challenge(spec.path)
        return False, None, "X-PAYMENT header (or valid X-API-Key) is required"

    req_obj = build_payment_requirements(spec, resource_url, cfg)

    if cfg["mode"] == "facilitator":
        try:
            decoded_payload = decode_payment_header(payment_header)
            x402_version, payment_payload, req_matched = normalize_facilitator_request(
                decoded_payload, req_obj
            )
        except Exception as exc:
            print(f"[x402 decode failed] path={spec.path} err={exc}", flush=True)
            TELEMETRY.record_challenge(spec.path)
            return False, None, f"Invalid X-PAYMENT header: {exc}"

        facilitator_body = {
            "x402Version": x402_version,
            "paymentPayload": payment_payload,
            "paymentRequirements": req_matched,
        }
        headers = {"Content-Type": "application/json"}
        if cfg["facilitator_api_key"]:
            headers["Authorization"] = f"Bearer {cfg['facilitator_api_key']}"

        try:
            with httpx.Client(timeout=15.0, trust_env=False) as client:
                v_resp = client.post(
                    f"{cfg['facilitator_url']}/verify",
                    json=facilitator_body,
                    headers=headers,
                )
                try:
                    v_data = v_resp.json()
                except Exception:
                    v_data = {"raw": v_resp.text}

                if not v_resp.is_success or not v_data.get("isValid"):
                    print(
                        f"[x402 /verify failed] status={v_resp.status_code} body={v_resp.text}",
                        flush=True,
                    )
                    reason = _extract_error_reason(v_data, v_resp.text)
                    TELEMETRY.record_challenge(spec.path)
                    return False, None, f"Facilitator verification failed: {reason}"

                s_resp = client.post(
                    f"{cfg['facilitator_url']}/settle",
                    json=facilitator_body,
                    headers=headers,
                )
                try:
                    s_data = s_resp.json()
                except Exception:
                    s_data = {"raw": s_resp.text}

                if not s_resp.is_success or not s_data.get("success"):
                    print(
                        f"[x402 /settle failed] status={s_resp.status_code} body={s_resp.text}",
                        flush=True,
                    )
                    reason = _extract_error_reason(s_data, s_resp.text)
                    TELEMETRY.record_challenge(spec.path)
                    return False, None, f"Facilitator settlement failed: {reason}"

                tx_val = str(s_data.get("transaction") or s_data.get("txHash") or s_data.get("tx_hash") or "").strip()
                if tx_val:
                    s_data["transaction"] = tx_val
                    s_data["txHash"] = tx_val
                else:
                    s_data.setdefault("txHash", s_data.get("transaction", ""))
                print(f"[x402 /settle ok] path={spec.path} tx={tx_val or 'none'} body={s_resp.text}", flush=True)

                TELEMETRY.record_settlement(spec.path, int(spec.amount_atomic), rail="x402")
                return True, s_data, None
        except Exception as exc:
            print(f"[x402 facilitator error] {exc}", flush=True)
            TELEMETRY.record_challenge(spec.path)
            return False, None, f"Facilitator unreachable: {exc}"

    # Demo verification mode (local cryptographic-shape + anti-replay + amount/recipient checks)
    try:
        decoded = decode_payment_header(payment_header)
        x402_ver = int(decoded.get("x402Version") or 1)
        accepted_blk = decoded.get("accepted") if isinstance(decoded.get("accepted"), dict) else {}
        scheme = decoded.get("scheme") or accepted_blk.get("scheme")
        net = decoded.get("network") or accepted_blk.get("network")
        if x402_ver not in (1, 2) or scheme != "exact":
            raise ValueError("Unsupported x402Version or scheme")
        if not _networks_equivalent(net, cfg["network"]):
            raise ValueError(f"Network mismatch: expected {cfg['network']}")
        pl = decoded.get("payload") or {}
        sig = str(pl.get("signature") or "")
        auth = pl.get("authorization") or {}
        if not sig or len(sig) < 16:
            raise ValueError("Missing payment signature")
        if str(auth.get("to") or "").lower() != cfg["wallet"].lower():
            raise ValueError("Recipient payTo address mismatch")
        val = int(auth.get("value") or 0)
        if val < int(spec.amount_atomic):
            raise ValueError(f"Insufficient amount: {val} < {spec.amount_atomic}")
        now_s = int(time.time())
        if int(auth.get("validBefore") or 0) < now_s:
            raise ValueError("Payment authorization expired")
        nonce = str(auth.get("nonce") or "")
        if not nonce or not TELEMETRY.claim_nonce(nonce):
            raise ValueError("Missing or replayed payment nonce")

        tx_hash = "0xdemo_tx_" + hashlib.sha256((nonce + spec.path).encode("utf-8")).hexdigest()[:32]
        TELEMETRY.record_settlement(spec.path, int(spec.amount_atomic), rail="x402")
        receipt = {
            "success": True,
            "mode": "demo",
            "transaction": tx_hash,
            "txHash": tx_hash,
            "network": cfg["network"],
            "payer": auth.get("from"),
            "payTo": cfg["wallet"],
            "settledAmountAtomic": str(spec.amount_atomic),
            "settledAmountUsd": spec.price_usd,
        }
        return True, receipt, None
    except Exception as exc:
        TELEMETRY.record_challenge(spec.path)
        return False, None, f"Invalid X-PAYMENT payload: {exc}"


def effective_base_url(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_proto == "https" and base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base


def _effective_resource_url(request: Request) -> str:
    url_str = str(request.url)
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_proto == "https" and url_str.startswith("http://"):
        url_str = "https://" + url_str[len("http://"):]
    return url_str


async def x402_middleware(request: Request, call_next: Any):
    """FastAPI HTTP middleware gating paid /v1/* routes with HTTP 402 Payment Required."""
    path = request.url.path
    spec = PAID_ROUTES.get(path)
    method = request.method.upper()
    if spec is None:
        return await call_next(request)
    if method in ("GET", "HEAD"):
        cfg = get_x402_config()
        if cfg["mode"] != "disabled":
            TELEMETRY.record_challenge(spec.path)
            resource_url = _effective_resource_url(request)
            challenge = build_402_challenge(
                spec,
                resource_url,
                error="POST with X-PAYMENT header (or valid X-API-Key) is required",
            )
            encoded_req = base64.b64encode(json.dumps(challenge).encode("utf-8")).decode("ascii")
            return JSONResponse(
                status_code=402,
                content=challenge,
                headers={
                    "PAYMENT-REQUIRED": encoded_req,
                    "Access-Control-Expose-Headers": "PAYMENT-REQUIRED",
                },
            )
        return await call_next(request)
    if method != "POST":
        return await call_next(request)

    payment_hdr = request.headers.get("X-PAYMENT") or request.headers.get("PAYMENT-SIGNATURE")
    api_key = request.headers.get("X-API-Key")
    resource_url = _effective_resource_url(request)
    ok, receipt, err = verify_and_settle_payment(
        payment_header=payment_hdr,
        api_key=api_key,
        spec=spec,
        resource_url=resource_url,
    )
    if not ok:
        challenge = build_402_challenge(spec, resource_url, error=err or "Payment required")
        encoded_req = base64.b64encode(json.dumps(challenge).encode("utf-8")).decode("ascii")
        return JSONResponse(
            status_code=402,
            content=challenge,
            headers={
                "PAYMENT-REQUIRED": encoded_req,
                "Access-Control-Expose-Headers": "PAYMENT-REQUIRED",
            },
        )

    t0 = time.perf_counter()
    response = await call_next(request)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    TELEMETRY.record_latency(dt_ms)
    if receipt:
        encoded_receipt = base64.b64encode(json.dumps(receipt).encode("utf-8")).decode("ascii")
        response.headers["X-PAYMENT-RESPONSE"] = encoded_receipt
        response.headers["PAYMENT-RESPONSE"] = encoded_receipt
        tx_val = str(receipt.get("txHash") or receipt.get("transaction") or "").strip()
        if tx_val:
            response.headers["X-Transaction-Hash"] = tx_val
        response.headers["Access-Control-Expose-Headers"] = (
            "X-PAYMENT-RESPONSE, PAYMENT-RESPONSE, X-Transaction-Hash, X-Compute-Ms"
        )
        response.headers["X-Compute-Ms"] = f"{dt_ms:.2f}"
    return response
