import type { Metadata } from "next";
import Link from "next/link";
import PrivacyPolicyBody, { PRIVACY } from "@/components/legal/PrivacyPolicyBody";

/* 隐私政策独立页（/privacy）。
 *
 * 为什么要有独立路由而不是只有弹窗：
 *   ① 备案与各应用市场都要求"可公开访问的隐私政策 URL"，弹窗没有地址；
 *   ② 政策正文会被反复引用（注册页、设置页、应用商店后台），一处维护、
 *      多处链接，避免同一段话在三个地方各写一版然后互相矛盾。
 *
 * 正文在 components/legal/PrivacyPolicyBody.tsx —— 弹窗用的也是同一份，
 * 这里只负责页头（返回条）与页脚（备案号）。
 */

export const metadata: Metadata = {
  title: "隐私政策 · 知穗Agent",
  description: "知穗Agent（myzhisui.cn）如何收集、使用、保存与保护你的个人信息，以及你如何行使查阅、更正、删除与注销的权利。",
};

export default function PrivacyPage() {
  return (
    <main className="lg-stage">
      <div className="lg-wrap">
        <div className="lg-top">
          <Link href="/" className="lg-back">‹ 返回首页</Link>
          <span className="lg-top-mark">{PRIVACY.site}</span>
        </div>

        <article className="lg-sheet">
          <PrivacyPolicyBody />
        </article>

        <footer className="lg-foot">
          <p><Link href="/">返回首页</Link>{" · "}<Link href="/login">登录</Link>{" · "}<a href={`mailto:${PRIVACY.email}`}>联系我</a></p>
          {/* 备案号必须整串展示并链接工信部；公安联网备案号拿到后加在下一行 */}
          <p className="lg-foot-beian">
            <a href={PRIVACY.icpHref} target="_blank" rel="noopener noreferrer">{PRIVACY.icp}</a>
          </p>
          <p>© 2026 {PRIVACY.site}</p>
        </footer>
      </div>
    </main>
  );
}
