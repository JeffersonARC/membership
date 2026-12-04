"""Minimal PayPal Orders v2 client (server-side create + capture, redirect flow).

Set PAYPAL_ENV to "sandbox" (default), "live", or "mock".
"mock" never contacts PayPal; it simulates a checkout page locally for testing.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import requests

API_BASE = {
    "sandbox": "https://api-m.sandbox.paypal.com",
    "live": "https://api-m.paypal.com",
}


class PayPalError(RuntimeError):
    pass


class PayPalClient:
    def __init__(self, env: str, client_id: str, client_secret: str,
                 brand_name: str = "Jefferson Amateur Radio Club"):
        self.env = env
        self.client_id = client_id
        self.client_secret = client_secret
        self.brand_name = brand_name
        if env != "mock":
            if env not in API_BASE:
                raise PayPalError(f"Unknown PAYPAL_ENV {env!r}")
            if not (client_id and client_secret):
                raise PayPalError("PAYPAL_CLIENT_ID and PAYPAL_CLIENT_SECRET must be set "
                                  "(or set PAYPAL_ENV=mock for local testing).")

    @classmethod
    def from_env(cls) -> "PayPalClient":
        """Build from environment variables.

        If PAYPAL_ENV is not set and no PayPal credentials are present, fall back
        to "mock" mode (with a warning) so the app still starts for local testing.
        If PAYPAL_ENV is explicitly sandbox/live, credentials are required.
        """
        client_id = os.environ.get("PAYPAL_CLIENT_ID", "").strip()
        secret = os.environ.get("PAYPAL_CLIENT_SECRET", "").strip()
        env = os.environ.get("PAYPAL_ENV", "").strip().lower()
        if not env:
            env = "sandbox" if (client_id and secret) else "mock"
            if env == "mock":
                print("WARNING: PAYPAL_ENV not set and no PayPal credentials found - "
                      "running with SIMULATED PayPal (mock mode).")
        return cls(env, client_id, secret)

    # ------------------------------------------------------------------ helpers
    @property
    def base(self) -> str:
        return API_BASE[self.env]

    def _token(self) -> str:
        r = requests.post(f"{self.base}/v1/oauth2/token",
                          auth=(self.client_id, self.client_secret),
                          data={"grant_type": "client_credentials"}, timeout=20)
        if r.status_code != 200:
            raise PayPalError(f"PayPal authentication failed ({r.status_code}): {r.text}")
        return r.json()["access_token"]

    def _headers(self, request_id: str | None = None) -> dict:
        h = {"Authorization": f"Bearer {self._token()}",
             "Content-Type": "application/json"}
        if request_id:
            h["PayPal-Request-Id"] = request_id   # makes retries idempotent
        return h

    # --------------------------------------------------------------- public API
    def create_order(self, quote, reference: str, return_url: str,
                     cancel_url: str) -> tuple[str, str]:
        """Create an order for the quote. Returns (order_id, approval_url)."""
        total = f"{quote.total:.2f}"
        if self.env == "mock":
            order_id = "MOCK-" + uuid.uuid4().hex[:17].upper()
            return order_id, None  # caller builds the local mock approval URL

        items = [{
            "name": i.name[:127],
            "description": i.description[:127],
            "quantity": str(i.quantity),
            "unit_amount": {"currency_code": "USD", "value": f"{i.unit_amount:.2f}"},
            "category": "DIGITAL_GOODS",   # no shipping address needed
        } for i in quote.items if i.unit_amount > 0]

        body = {
            "intent": "CAPTURE",
            "purchase_units": [{
                "reference_id": reference[:256],
                "custom_id": reference[:127],
                "description": quote.short_description,
                "amount": {
                    "currency_code": "USD", "value": total,
                    "breakdown": {"item_total": {"currency_code": "USD", "value": total}},
                },
                "items": items,
            }],
            "payment_source": {"paypal": {"experience_context": {
                "brand_name": self.brand_name,
                "shipping_preference": "NO_SHIPPING",
                "user_action": "PAY_NOW",
                "return_url": return_url,
                "cancel_url": cancel_url,
            }}},
        }
        r = requests.post(f"{self.base}/v2/checkout/orders", json=body,
                          headers=self._headers(str(uuid.uuid4())), timeout=30)
        if r.status_code not in (200, 201):
            raise PayPalError(f"Could not create PayPal order ({r.status_code}): {r.text}")
        data = r.json()
        link = next((l["href"] for l in data.get("links", [])
                     if l.get("rel") in ("payer-action", "approve")), None)
        if not link:
            raise PayPalError(f"PayPal did not return an approval link: {data}")
        return data["id"], link

    def capture_order(self, order_id: str, expected_total: str) -> dict:
        """Capture an approved order; return a flat dict of confirmation fields."""
        if self.env == "mock":
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return {
                "paypal_environment": "mock",
                "paypal_order_id": order_id,
                "paypal_order_status": "COMPLETED",
                "paypal_capture_id": "MOCKCAP" + uuid.uuid4().hex[:10].upper(),
                "paypal_capture_status": "COMPLETED",
                "paypal_amount": expected_total,
                "paypal_currency": "USD",
                "paypal_fee": "",
                "paypal_net_amount": "",
                "paypal_payer_id": "MOCKPAYER",
                "paypal_payer_email": "",
                "paypal_payer_name": "",
                "paypal_capture_time": now,
                "paypal_amount_matches": "Yes",
            }

        r = requests.post(f"{self.base}/v2/checkout/orders/{order_id}/capture",
                          headers=self._headers(f"capture-{order_id}"), timeout=30)
        if r.status_code not in (200, 201):
            raise PayPalError(f"PayPal capture failed ({r.status_code}): {r.text}")
        data = r.json()
        payer = data.get("payer", {}) or {}
        name = payer.get("name", {}) or {}
        cap = {}
        try:
            cap = data["purchase_units"][0]["payments"]["captures"][0]
        except (KeyError, IndexError):
            pass
        amt = cap.get("amount", {}) or {}
        srb = cap.get("seller_receivable_breakdown", {}) or {}
        captured = amt.get("value", "")
        return {
            "paypal_environment": self.env,
            "paypal_order_id": data.get("id", order_id),
            "paypal_order_status": data.get("status", ""),
            "paypal_capture_id": cap.get("id", ""),
            "paypal_capture_status": cap.get("status", ""),
            "paypal_amount": captured,
            "paypal_currency": amt.get("currency_code", ""),
            "paypal_fee": (srb.get("paypal_fee") or {}).get("value", ""),
            "paypal_net_amount": (srb.get("net_amount") or {}).get("value", ""),
            "paypal_payer_id": payer.get("payer_id", ""),
            "paypal_payer_email": payer.get("email_address", ""),
            "paypal_payer_name": " ".join(filter(None, [name.get("given_name"),
                                                        name.get("surname")])),
            "paypal_capture_time": cap.get("create_time", ""),
            "paypal_amount_matches": "Yes" if captured == expected_total else
                                     f"NO - expected {expected_total}",
        }
