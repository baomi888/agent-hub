"""Run against each payment runtime backed by a fresh PostgreSQL database."""

import base64
import hashlib
import hmac
import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

BASE = os.getenv("PAY_TEST_URL", "http://127.0.0.1:8090")
IDENTITY_SECRET = os.getenv("PAY_IDENTITY_SECRET", "contract-test-identity-secret-1234")
CALLBACK_SECRET = os.getenv("PAY_CALLBACK_SECRET", "contract-test-callback-secret-1234")


def credential(uid, expires=None):
    payload = json.dumps({"sub": uid, "aud": "zhisui-pay", "exp": expires or int(time.time()) + 120})
    encoded = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return encoded + "." + hmac.new(IDENTITY_SECRET.encode(), encoded.encode(), hashlib.sha256).hexdigest()


def request(method, path, *, uid=None, data=None, signature=None, token=None):
    headers = {}
    if uid or token:
        headers["Authorization"] = "Bearer " + (token or credential(uid))
    if data is not None:
        headers["Content-Type"] = "application/json"
    if signature:
        headers["X-Pay-Signature"] = signature
    req = Request(BASE + path, method=method, data=data, headers=headers)
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        content = response.read()
        return response.status, json.loads(content) if content else None


def checkout(uid, product="vip-30d"):
    return request("POST", "/api/pay/v1/orders", uid=uid, data=json.dumps({"productId": product}).encode())


class PaymentContract(unittest.TestCase):
    def setUp(self):
        self.uid = uuid4().hex

    def test_catalog_and_identity(self):
        self.assertEqual(request("GET", "/healthz")[0], 200)
        self.assertEqual(request("GET", "/api/pay/v1/products")[0], 200)
        self.assertEqual(request("GET", "/api/pay/v1/orders")[0], 401)
        self.assertEqual(request("GET", "/api/pay/v1/orders", token=credential(self.uid, int(time.time()) - 1))[0], 401)
        self.assertEqual(checkout(self.uid, "unlisted")[0], 404)
        for body in (b'{"productId":123}', b'{"ProductId":"vip-30d"}'):
            self.assertEqual(request("POST", "/api/pay/v1/orders", uid=self.uid, data=body)[0], 400)

    def test_concurrent_checkout_reuses_order_and_form(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(checkout, [self.uid] * 12))
        self.assertEqual({status for status, _ in results}, {200})
        self.assertEqual(len({order["id"] for _, order in results}), 1)
        self.assertEqual(len({order["paymentForm"]["action"] for _, order in results}), 1)
        order = results[0][1]
        self.assertEqual(order["status"], "PENDING")
        self.assertEqual(request("GET", "/api/pay/v1/orders/" + order["id"], uid="another-user")[0], 404)

    def test_repeated_callback_and_simulation_grant_vip_once(self):
        _, order = checkout(self.uid)
        action = order["paymentForm"]["action"]
        self.assertEqual(request("POST", action, uid="another-user")[0], 404)
        callback = "/api/pay/v1/channels/mock/notify"
        notice = {"orderId": order["id"], "amountMinor": order["amountMinor"], "currency": "CNY"}
        payload = json.dumps(notice).encode()
        signature = hmac.new(CALLBACK_SECRET.encode(), payload, hashlib.sha256).hexdigest()
        incorrect_amount = json.dumps({**notice, "amountMinor": 1}).encode()
        wrong_amount_signature = hmac.new(CALLBACK_SECRET.encode(), incorrect_amount, hashlib.sha256).hexdigest()
        self.assertEqual(request("POST", callback, data=payload, signature="0" * 64)[0], 401)
        self.assertEqual(request("POST", callback, data=payload, signature=signature)[0], 409)
        self.assertEqual(request("POST", action, uid=self.uid)[1]["status"], "PAID")
        for amount in (str(order["amountMinor"]), order["amountMinor"] + 0.5):
            invalid_type = json.dumps({**notice, "amountMinor": amount}).encode()
            invalid_signature = hmac.new(CALLBACK_SECRET.encode(), invalid_type, hashlib.sha256).hexdigest()
            self.assertEqual(request("POST", callback, data=invalid_type, signature=invalid_signature)[0], 400)
        self.assertEqual(request("POST", callback, data=incorrect_amount, signature=wrong_amount_signature)[0], 409)
        self.assertEqual(request("POST", callback, data=payload, signature=signature)[0], 204)
        self.assertEqual(request("POST", action, uid=self.uid)[1]["status"], "PAID")
        _, grants = request("GET", "/api/pay/v1/entitlements", uid=self.uid)
        self.assertEqual(len(grants["purchases"]), 1)
        first = grants["vipUntil"]
        _, renewal = checkout(self.uid)
        self.assertNotEqual(order["id"], renewal["id"])
        request("POST", renewal["paymentForm"]["action"], uid=self.uid)
        _, renewed = request("GET", "/api/pay/v1/entitlements", uid=self.uid)
        self.assertEqual(renewed["vipUntil"] - first, 30 * 86400)

    def test_reconciliation_and_timeout(self):
        _, order = checkout(self.uid)
        action = order["paymentForm"]["action"]
        self.assertIn(request("POST", action + "?notify=false", uid=self.uid)[1]["status"], ("PENDING", "PAID"))
        self.await_status(order["id"], "PAID")
        _, expired = checkout(self.uid, "practice-pack")
        self.await_status(expired["id"], "CLOSED")
        self.assertEqual(request("POST", expired["paymentForm"]["action"], uid=self.uid)[0], 409)
        _, replacement = checkout(self.uid, "practice-pack")
        self.assertNotEqual(expired["id"], replacement["id"])

    def await_status(self, order_id, expected):
        path = "/api/pay/v1/orders/" + order_id
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            _, order = request("GET", path, uid=self.uid)
            if order["status"] == expected:
                return
            time.sleep(0.25)
        self.fail(f"Order {order_id} did not reach {expected}")


if __name__ == "__main__":
    unittest.main()
