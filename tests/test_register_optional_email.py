"""注册邮箱选填的守卫（2026-11-30）。

用户要求：注册不再强制绑邮箱，可以先用起来，之后再在设置页补绑。

要守的两件事：
1. **不带邮箱也能注册成功**，且落库的账号没有邮箱绑定（不会凭空多出一条）。
2. **带了邮箱就必须成对**：只给 email、不给验证凭证（或反之）要报错，
   不能静默降级成免验证注册 —— 那样用户以为自己绑上了，实际没有。

第 2 条是这次最该守的：静默丢字段的后果是用户失去找回能力还不自知。
"""

import unittest

from api.auth import RegisterCredentials


class TestRegisterCredentials(unittest.TestCase):
    def test_no_email_is_allowed(self):
        """★ 核心：完全不传邮箱是合法的（走轻量注册）。"""
        c = RegisterCredentials(username="小苞米呀", password="12345678")
        self.assertIsNone(c.email)
        self.assertIsNone(c.email_grant)

    def test_empty_strings_are_treated_as_absent(self):
        """前端可能传空串而不是省略字段，二者语义要一致。"""
        c = RegisterCredentials(username="a", password="12345678", email="", email_grant="")
        self.assertFalse((c.email or "").strip())

    def test_email_without_grant_rejected(self):
        """★ 反向守卫：只给邮箱不给凭证必须报错，不能当成"没填邮箱"。"""
        with self.assertRaises(ValueError):
            RegisterCredentials(username="a", password="12345678", email="a@b.com")

    def test_grant_without_email_rejected(self):
        with self.assertRaises(ValueError):
            RegisterCredentials(
                username="a", password="12345678", email_grant="x" * 20
            )

    def test_both_present_ok(self):
        c = RegisterCredentials(
            username="a", password="12345678", email="a@b.com", email_grant="x" * 20
        )
        self.assertEqual(c.email, "a@b.com")

    def test_whitespace_only_email_with_grant_rejected(self):
        """只有空格的邮箱也算"没有邮箱"，此时给凭证同样是错配。"""
        with self.assertRaises(ValueError):
            RegisterCredentials(
                username="a", password="12345678", email="   ", email_grant="x" * 20
            )


class TestRegisterEndpointSource(unittest.TestCase):
    """端点必须真的分叉，而不是只有 schema 支持。"""

    def test_endpoint_branches_on_email(self):
        src = open("api/auth.py", encoding="utf-8").read()
        self.assertIn("account.create_user", src, "缺少不绑邮箱的注册分支")
        # 分流必须发生在邮箱注册之前
        no_email = src.index("account.create_user")
        with_email = src.index("service.register_signup")
        self.assertLess(no_email, with_email, "没邮箱的分支写在邮箱注册后面，等于不可达")


if __name__ == "__main__":
    unittest.main()