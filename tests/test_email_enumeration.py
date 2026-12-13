"""账号枚举反证：verify 阶段对已注册/未注册邮箱必须逐字同形（清单0，2026-12-13）。

send 阶段已把响应字段和文案抹平；若 verify 还拿 request_id 反查账号，
「验证请求不存在」和「验证码不正确」两句话就够了 —— 无需登录即可批量判断
某个邮箱有没有知穗账号。这里用 SecurityEmailService + 临时库 + 假发信实测，
不 import main/config（避免隔离器拦 .env）。

反证：把 core/verification.py 或 core/security_email.py 的文案改回分叉，
test_verify_does_not_reveal_account_existence 必然变红（已实测）。
"""

import os
import sqlite3
import tempfile
import unittest

from core import verification
from core.security_email import SecurityEmailError, SecurityEmailService

SEC_EMAIL = "core/security_email.py"
VERIFY = "core/verification.py"


class _Clock:
    def __init__(self, now=1_800_000_000):
        self.now = now

    def __call__(self):
        return self.now


def _service():
    """临时库 + 假发信，不碰真实账号、不读 .env。"""
    d = tempfile.mkdtemp(prefix="enum_")
    path = os.path.join(d, "v.db")
    store = verification.VerificationStore(path, b"x" * 32, clock=_Clock())
    store.migrate()
    # _reset_context/_login_context 会查 users；verification.migrate 只建验证表，
    # 这里补一张最小 users 表（纯临时库，不碰真实账号库）。
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, status INTEGER, token_valid_after INTEGER)"
        )
    messages = []

    def sender(address, code, purpose):
        messages.append((address, code, purpose))
        return {"ok": True}

    return SecurityEmailService(store, sender=sender, ready=lambda: True), messages


def _bind_account(service, uid, address):
    """在库里造一个「已绑定可用账号」的地址，用于对照未注册路径。"""
    now = int(service.store.clock())
    with sqlite3.connect(service.store.path) as db:
        db.execute("INSERT OR IGNORE INTO users(id,status,token_valid_after) VALUES (?,1,0)", (uid,))
        db.execute("INSERT INTO security_emails VALUES (?,?,?,1)", (uid, address, now))


def _verify_failure(service, method, nonce, address, subject):
    """发码->用错误验证码验证->返回对外文案。

    只比文案，不比异常类型：api.security_email.call() 会把 SecurityEmailError
    和 VerificationError 都归一成 HTTP 400 + str(exc)，类型差异到 HTTP 层就没了。
    未注册地址的 subject 用 unknown: 前缀（send_reset/send_login 的口径），
    这样 verify 时 _reset_context/_login_context 查不到绑定，正好走归一分支。
    """
    ctx = verification.Context(
        "reset_password" if method == "verify_reset" else "login_email",
        address,
        subject,
        nonce,
    )
    reservation = service.store.reserve(ctx, "1.1.1.1", charge_address=False)
    try:
        getattr(service, method)(nonce, reservation.request_id, "000000")
    except (SecurityEmailError, verification.VerificationError) as exc:
        return str(exc)
    raise AssertionError("错误验证码竟然验证通过 —— 测试前提不成立")


class TestVerifyDoesNotRevealAccount(unittest.TestCase):
    def test_reset_known_unknown_same(self):
        """★ 找回路径：已注册/未注册的失败 (类型, 文案) 逐字相同。"""
        svc, _ = _service()
        _bind_account(svc, "uid-known", "known@example.com")
        known = _verify_failure(svc, "verify_reset", "n1", "known@example.com", "uid-known")
        unknown = _verify_failure(
            svc, "verify_reset", "n2", "unknown@example.com", "unknown:abc"
        )
        self.assertTrue(known, "文案为空 —— 守空气式通过")
        self.assertEqual(known, unknown, "找回 verify 泄漏了账号存在性")

    def test_login_known_unknown_same(self):
        """★ 登录路径：已绑定/未绑定的失败 (类型, 文案) 逐字相同。"""
        svc, _ = _service()
        _bind_account(svc, "uid-known2", "bound@example.com")
        known = _verify_failure(svc, "login_by_email", "n3", "bound@example.com", "uid-known2")
        unknown = _verify_failure(
            svc, "login_by_email", "n4", "free@example.com", "unknown:xyz"
        )
        self.assertTrue(known, "文案为空 —— 守空气式通过")
        self.assertEqual(known, unknown, "登录 verify 泄漏了账号存在性")

    def test_bad_request_id_same_as_bad_code(self):
        """★ 不存在的 request_id 与验证码错误必须同文案（防 request_id 探测）。"""
        svc, _ = _service()
        bad_id = _verify_failure(svc, "verify_reset", "n5", "known@example.com", "uid-known")
        try:
            svc.verify_reset("n5", "nonexistent_request_id_xxxx", "000000")
        except (SecurityEmailError, verification.VerificationError) as exc:
            missing = str(exc)
        else:
            self.fail("不存在的 request_id 竟然通过了")
        self.assertTrue(bad_id, "文案为空 —— 守空气式通过")
        self.assertEqual(bad_id, missing, "不存在的 request_id 与验证码错误文案不同 —— 可探测")


class TestNoForkedMessageInSource(unittest.TestCase):
    def test_constants_and_no_forked_text(self):
        """★ 源码守卫：verify 出口不得残留分叉文案，且必须是同一常量。"""
        core_src = open(VERIFY, encoding="utf-8").read()
        email_src = open(SEC_EMAIL, encoding="utf-8").read()
        self.assertIn("INVALID_PROOF =", core_src, "缺少统一文案常量")
        self.assertIn("raise VerificationError(INVALID_PROOF)", core_src)
        self.assertIn("from core.verification import INVALID_PROOF", email_src)
        for name in ("verify_reset", "login_by_email"):
            body = email_src.split(f"def {name}(", 1)[1]
            body = body.split("\n    def ", 1)[0]
            self.assertNotIn("验证请求不存在或已失效", body, f"{name} 仍有分叉文案")
            self.assertIn("INVALID_PROOF", body, f"{name} 未归一")
        verify_body = core_src.split("def verify(", 1)[1].split("\n    def ", 1)[0]
        self.assertGreaterEqual(verify_body.count("INVALID_PROOF"), 2, "store.verify 有出口未归一")
        self.assertNotIn("验证请求不存在或已失效", verify_body)


if __name__ == "__main__":
    unittest.main()
