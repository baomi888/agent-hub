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
        if not content or response.headers.get_content_type() != "application/json":
            return response.status, None
        return response.status, json.loads(content)


def checkout(uid, product="vip-30d"):
    return request("POST", "/api/pay/v1/orders", uid=uid, data=json.dumps({"productId": product}).encode())


class PaymentContract(unittest.TestCase):
    def setUp(self):
        self.uid = uuid4().hex

    def test_both_storefront_versions_are_served(self):
        for path, marker in [
            ("/", '<title>知穗商城</title>'),
            ("/v2/shop.html", '<title>知穗商城 · 新版</title>'),
        ]:
            with self.subTest(path=path), urlopen(BASE + path, timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), "text/html")
                html = response.read().decode("utf-8")
                self.assertIn(marker, html)
                self.assertIn('src="/app.js"', html)
        for path in ("/v2/shop.css", "/v2/shop.js", "/v2/brand.png"):
            with self.subTest(path=path), urlopen(BASE + path, timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertTrue(response.read(1))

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
        _, closed = request("GET", f"/api/pay/v1/orders/{expired['id']}", uid=self.uid)
        self.assertEqual(closed["closeReason"], "EXPIRED")
        status, conflict = request("POST", expired["paymentForm"]["action"], uid=self.uid)
        self.assertEqual(status, 409)
        self.assertEqual(conflict.get("code"), "ORDER_EXPIRED")
        _, replacement = checkout(self.uid, "practice-pack")
        self.assertNotEqual(expired["id"], replacement["id"])

    def test_cancel_is_owner_scoped_and_disables_the_old_payment_form(self):
        _, order = checkout(self.uid)
        path = f"/api/pay/v1/orders/{order['id']}"
        cancel = path + "/cancel"
        self.assertEqual(request("POST", cancel)[0], 401)
        self.assertEqual(request("POST", cancel, uid="another-user")[0], 404)
        self.assertEqual(request("POST", cancel, uid=self.uid, data=b"{}")[0], 400)

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda _: request("POST", cancel, uid=self.uid), range(6)))
        self.assertEqual({status for status, _ in responses}, {200})
        self.assertEqual({result["id"] for _, result in responses}, {order["id"]})
        self.assertEqual(len({result["cancelRequestedAt"] for _, result in responses}), 1)
        self.assertTrue(all(result["cancelRequestedAt"] and result["paymentForm"] is None for _, result in responses))
        status, conflict = request("POST", order["paymentForm"]["action"], uid=self.uid)
        self.assertEqual(status, 409)
        self.assertIn(conflict.get("code"), ("CANCELLATION_PENDING", "ORDER_CANCELLED"))

        self.await_status(order["id"], "CLOSED")
        _, cancelled = request("GET", path, uid=self.uid)
        self.assertEqual(cancelled["closeReason"], "USER_CANCELLED")
        self.assertEqual(request("POST", cancel, uid=self.uid), (200, cancelled))
        _, rights = request("GET", "/api/pay/v1/entitlements", uid=self.uid)
        self.assertEqual(rights["purchases"], [])
        _, replacement = checkout(self.uid)
        self.assertNotEqual(replacement["id"], order["id"])

    def test_cancel_preserves_a_payment_recorded_before_notification(self):
        _, order = checkout(self.uid)
        action = order["paymentForm"]["action"]
        self.assertEqual(request("POST", action + "?notify=false", uid=self.uid)[0], 200)
        path = f"/api/pay/v1/orders/{order['id']}"
        self.assertEqual(request("POST", path + "/cancel", uid=self.uid)[0], 200)
        self.await_status(order["id"], "PAID")
        _, paid = request("GET", path, uid=self.uid)
        self.assertIsNone(paid["closeReason"])
        self.assertIsNone(paid["refund"])
        self.assertEqual(request("POST", path + "/cancel", uid=self.uid), (200, paid))
        _, rights = request("GET", "/api/pay/v1/entitlements", uid=self.uid)
        self.assertEqual([purchase["orderId"] for purchase in rights["purchases"]], [order["id"]])

    def test_full_refund_is_owned_idempotent_and_preserves_renewal(self):
        _, first = checkout(self.uid)
        first_path = f"/api/pay/v1/orders/{first['id']}"
        self.assertEqual(request("POST", first_path + "/refunds", uid=self.uid)[0], 409)
        self.assertEqual(request("POST", first["paymentForm"]["action"], uid=self.uid)[0], 200)
        _, second = checkout(self.uid)
        self.assertEqual(request("POST", second["paymentForm"]["action"], uid=self.uid)[0], 200)
        self.assertEqual(request("POST", first_path + "/refunds", uid="another-user")[0], 404)

        with ThreadPoolExecutor(max_workers=4) as pool:
            attempts = list(pool.map(lambda _: request("POST", first_path + "/refunds", uid=self.uid), range(6)))
        self.assertEqual({status for status, _ in attempts}, {200})
        self.assertEqual(len({refund["id"] for _, refund in attempts}), 1)
        refund = attempts[0][1]
        self.assertEqual(refund["orderId"], first["id"])
        self.assertEqual(refund["amountMinor"], first["amountMinor"])
        refund_path = f"/api/pay/v1/refunds/{refund['id']}"
        self.assertEqual(request("GET", refund_path, uid="another-user")[0], 404)
        completed = self.await_refund(refund_path)

        callback = "/api/pay/v1/channels/mock/refund-notify"
        notice = {"refundId": refund["id"], "amountMinor": refund["amountMinor"], "currency": "CNY"}
        payload = json.dumps(notice).encode()
        signature = hmac.new(CALLBACK_SECRET.encode(), payload, hashlib.sha256).hexdigest()
        bad_amount = json.dumps({**notice, "amountMinor": 1}).encode()
        bad_signature = hmac.new(CALLBACK_SECRET.encode(), bad_amount, hashlib.sha256).hexdigest()
        self.assertEqual(request("POST", callback, data=payload, signature="0" * 64)[0], 401)
        self.assertEqual(request("POST", callback, data=bad_amount, signature=bad_signature)[0], 409)
        self.assertEqual(request("POST", callback, data=payload, signature=signature)[0], 204)
        _, order = request("GET", first_path, uid=self.uid)
        self.assertEqual(order["status"], "PAID")
        self.assertEqual(order["refund"]["status"], "SUCCEEDED")
        _, rights = request("GET", "/api/pay/v1/entitlements", uid=self.uid)
        self.assertEqual(rights["vipUntil"], completed["completedAt"] + 30 * 86400)
        self.assertEqual({p["orderId"] for p in rights["purchases"] if p["refundedAt"]}, {first["id"]})

    def await_refund(self, path):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            status, refund = request("GET", path, uid=self.uid)
            self.assertEqual(status, 200)
            if refund["status"] == "SUCCEEDED":
                return refund
            self.assertIn(refund["status"], ("REQUESTED", "PROCESSING"))
            time.sleep(0.25)
        self.fail(f"Refund {path} did not reach SUCCEEDED")

    def test_order_feedback_is_private_validated_and_tracks_open_tickets(self):
        _, order = checkout(self.uid)
        path = f"/api/pay/v1/orders/{order['id']}/feedback"
        self.assertEqual(request("GET", path, uid=self.uid), (200, []))
        feedback = {"category": "PAYMENT_STATUS", "message": "付款后仍显示待支付"}
        message = json.dumps(feedback, ensure_ascii=False).encode()
        self.assertEqual(request("GET", path, uid="another-user")[0], 404)
        self.assertEqual(request("POST", path, uid="another-user", data=message)[0], 404)
        for body in (b'{"category":"INVALID","message":"x"}', b'{"category":"OTHER","message":" "}'):
            self.assertEqual(request("POST", path, uid=self.uid, data=body)[0], 400)
        status, ticket = request("POST", path, uid=self.uid, data=message)
        self.assertEqual(status, 200)
        self.assertEqual(ticket["orderId"], order["id"])
        self.assertEqual(ticket["status"], "OPEN")
        self.assertEqual(ticket["message"], "付款后仍显示待支付")
        status, duplicate = request("POST", path, uid=self.uid, data=message)
        self.assertEqual((status, duplicate["id"]), (200, ticket["id"]))
        self.assertEqual(request("GET", path, uid=self.uid), (200, [ticket]))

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
