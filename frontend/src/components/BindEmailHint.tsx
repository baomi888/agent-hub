"use client";

// 注册后的一次性轻提示：建议补绑邮箱（2026-11-30）。
//
// 为什么要有它：
//   注册时的邮箱由「必填」改成「选填」之后，会有一批人选择先不绑。
//   这批人的账号**一旦忘记密码就找不回来** —— 只能人工处理。
//   补救的最好时机是刚注册完、还有印象的那一刻，而不是等出事了再说。
//
// 设计口径：
//   · 只提示一次，关掉就永久不再出现（localStorage 记住用户的选择）
//   · 不拦路：不用遮罩、不改滚动，只是右下角一张小卡片，划走就算了
//   · 只有**确实没绑邮箱**时才出现 —— 已绑的人再看一遍是噪音
//   · 指向设置页的绑定区，而不是自己再造一个表单

import { useEffect, useState } from "react";
import Link from "next/link";
import CornIcon from "@/components/CornIcon";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";

/** 关掉的记录。带用户名：同一台电脑换账号时，新账号仍应有资格被提醒一次。 */
const DISMISS_KEY = "baomi:bind-email-dismissed";

export default function BindEmailHint() {
  const { me } = useAuth();
  const [show, setShow] = useState(false);
  const [bound, setBound] = useState<boolean | null>(null);

  const uid = me?.user.id ?? null;
  const username = me?.user.username ?? "";

  // 查一次绑定状态。拿不到就当"不知道"，不弹 —— 宁可少提醒，也不要骗人。
  useEffect(() => {
    if (!uid) return;
    let alive = true;
    void (async () => {
      try {
        const s = await api.securityEmail.state();
        if (alive) setBound(Boolean(s.bound));
      } catch {
        if (alive) setBound(null);
      }
    })();
    return () => {
      alive = false;
    };
  }, [uid]);

  useEffect(() => {
    if (!uid || bound !== false) return;
    try {
      if (window.localStorage.getItem(DISMISS_KEY) === username) return;
    } catch {
      /* 隐私模式读不到 localStorage：照常提示，只是关不掉，可接受 */
    }
    // 稍等一下再出现：刚注册完页面还在跳转/初始化，立刻弹会显得突兀
    const t = window.setTimeout(() => setShow(true), 1500);
    return () => window.clearTimeout(t);
  }, [uid, bound, username]);

  if (!show) return null;

  const dismiss = () => {
    setShow(false);
    try {
      window.localStorage.setItem(DISMISS_KEY, username);
    } catch {
      /* 存不上就只是下次还会提示，不影响主流程 */
    }
  };

  return (
    <div className="bindhint" role="status">
      <CornIcon name="bell" className="bindhint-ico" />
      <div className="bindhint-txt">
        <p className="bindhint-t">建议绑一下邮箱</p>
        <p className="bindhint-d">
          现在没绑邮箱。忘了密码就找不回来了 —— 花一分钟补上，以后能自助找回。
        </p>
      </div>
      <div className="bindhint-act">
        <Link href="/settings" className="bindhint-go" onClick={dismiss}>
          去绑定
        </Link>
        <button type="button" className="bindhint-x" onClick={dismiss} aria-label="以后再说">
          以后再说
        </button>
      </div>
    </div>
  );
}