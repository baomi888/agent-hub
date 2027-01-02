"use client";

/* 登录 / 注册页。
 *
 * 为什么从 app/page.tsx 里拆出来：`/` 现在是落地页（未登录访客看到的那一屏），
 * 登录卡片挪到单独的路由，两件事各有各的地址、也各有各的 metadata 余地。
 * 已登录用户默认进入工作台，招新入口只允许回到已校验的活动路径。
 */

import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import AuthGate from "@/components/AuthGate";
import { AuthLoading } from "@/components/boot/BootSplash";
import InstallBanner from "@/components/InstallBanner";
import { useAuth } from "@/lib/hooks/useAuth";
import { loginDestination, takeActivity } from "@/lib/activityLinks";

export default function LoginPage() {
  return <Suspense fallback={<AuthLoading />}><LoginForm /></Suspense>;
}

function LoginForm() {
  const ref = useSearchParams().get("ref") ?? "";
  const referralCode = /^[A-Za-z0-9_-]{32}$/.test(ref) ? ref : undefined;
  const auth = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!auth.loading && auth.me) {
      const target = loginDestination(window.location.search);
      const pending = takeActivity();
      const failed = /[?&](wechat|alipay)_result=failed/.test(window.location.search);
      router.replace(failed && pending ? pending : target);
    }
  }, [auth.loading, auth.me, router]);

  if (auth.loading) {
    return <AuthLoading />;
  }

  // 登录成功到路由替换之间会有一帧：不渲染卡片，免得表单闪一下再消失
  if (auth.me) return null;

  return (
    <>
      <AuthGate
        key={referralCode ?? "login"}
        referralCode={referralCode}
        allowSignup={auth.allowSignup}
        backHref="/"
        onLogin={auth.login}
        onRegister={auth.register}
      />
      {/* 手机端首次进站的「装到桌面」提示。
          挂在登录门这一屏（而不是落地页）：落地页里已经有一整段教程，
          再弹一条就成了重复；这一屏才是"准备开始用了"的那一刻。 */}
      <InstallBanner />
    </>
  );
}
