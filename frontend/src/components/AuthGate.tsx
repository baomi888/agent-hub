"use client";

// 登录门：未登录时挡住整个工作台。
//
// 为什么要一整页而不是弹窗：工作台里所有数据（会话、知识库、用量）都是
// 按用户隔离的，弹一个"请登录"的小框、背后还留着别人的会话列表，等于把
// 隔离做了一半。整页挡住最干净，也顺带避免了首屏先渲染空列表再跳走的闪烁。
import { useState } from "react";
import Link from "next/link";
import MascotLogo from "./chat/MascotLogo";
import EmailCodeLoginFields from "./EmailCodeLoginFields";
import RegistrationEmailFields from "./RegistrationEmailFields";
import PasswordInput from "./PasswordInput";
import OAuthLoginButtons from "./OAuthLoginButtons";
import PrivacyDialog from "./legal/PrivacyDialog";
import type { RegistrationEmail } from "@/lib/types";

interface Props {
  allowSignup: boolean;
  referralCode?: string;
  /** 首屏探活中：这段先不渲染表单，免得用户填一半被告知"其实你已登录" */
  checking?: boolean;
  /**
   * 从哪一页进来的（一般是落地页 /）。
   * 传了才在卡片底部渲染"回到介绍页"—— 落地页是第二次改版后的入口，
   * 访客点进登录卡片后要有路回去，不能只靠浏览器后退。
   */
  backHref?: string;
  onLogin: (username: string, password: string) => Promise<void>;
  // ★ 2026-11-30：emailProof 改为可选 —— 用户可以先不绑邮箱直接用起来，
  //   之后再在设置页补绑（那里本来就有 bind_email 的 UI）。
  onRegister: (username: string, password: string, emailProof?: RegistrationEmail, referralCode?: string) => Promise<void>;
}

export default function AuthGate({ allowSignup, referralCode, checking, backHref, onLogin, onRegister }: Props) {
  const [mode, setMode] = useState<"login" | "register">(referralCode ? "register" : "login");
  // 登录方式的二级切换：密码 或 邮箱验证码。注册页不受影响。
  const [via, setVia] = useState<"password" | "email">("password");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [emailProof, setEmailProof] = useState<RegistrationEmail | null>(null);
  /* ★ 2026-11-30：用户是否动过注册邮箱那一栏。
     用来区分两种情况：
       · 压根没填邮箱 → 走「先不绑」的轻量注册，直接放行
       · 填了邮箱但没验证成功 → 拦住并说清楚，否则他以为自己绑上了
     RegistrationEmailFields 每次发码/改邮箱时会回调，见下方 onEmailDirty。 */
  const [emailTouched, setEmailTouched] = useState(false);
  /* 注册前必须先读政策再勾选（2026-11-30 用户要求：和真实 App 的注册一致）。
     默认**不勾**：默认勾上的同意书在监管眼里等于没取得同意，而且用户会漏看。 */
  const [agreed, setAgreed] = useState(false);
  const [privacyOpen, setPrivacyOpen] = useState(false);

  // 注册被关闭时（ALLOW_SIGNUP=0）强制退回登录态。
  // 用派生值而不是 useEffect + setState：后者是"在 effect 里同步改状态"，
  // 会被 React 编译器判成级联渲染。
  const currentMode: "login" | "register" = allowSignup ? mode : "login";

  const submit = async () => {
    if (busy) return;
    const u = username.trim();
    if (!u || !password) {
      setError("请填写登录名和密码");
      return;
    }
    // 注册前先在本地拦一道，和后端 core/account.py 的规则对齐：
    // 否则用户填错一次就打一次 400，日志里全是重试（内测第一天实测如此）。
    if (currentMode === "register") {
      if (u.length < 3 || u.length > 32) {
        setError("登录名需 3~32 个字符");
        return;
      }
      // 后端正则 ^[\w.\-]+$ 按 Unicode 匹配（含中文），JS 的 \w 不含中文，
      // 用 Unicode 属性转义对齐：字母/数字 + 下划线 + 点 + 连字符
      if (!/^[\p{L}\p{N}._\-]+$/u.test(u)) {
        setError("登录名只能包含字母、数字、中文、下划线、点或连字符");
        return;
      }
      if (password.length < 8 || password.length > 128) {
        setError("密码需 8~128 位");
        return;
      }
    }
    // ★ 2026-11-30：邮箱不再必填。
    //   只在「用户动过邮箱那一栏、却没验证成功」时拦一下 —— 那种情况说明
    //   他以为绑上了，实际没有，放过去会让他丢掉找回能力还不自知。
    //   完全没碰邮箱的用户直接放行，这就是"先不绑"的路径。
    if (currentMode === "register" && referralCode && !emailProof) {
      setError("使用邀请链接注册，请先验证邮箱");
      return;
    }
    if (currentMode === "register" && emailTouched && !emailProof) {
      setError("邮箱还没验证完成；不绑邮箱的话，请清空邮箱那一栏");
      return;
    }
    // 同意书放在所有格式校验之后：先告诉用户"邮箱没验证"，再告诉"没勾同意"，
    // 顺序反了会让人觉得是被同意书挡住了注册，而不是自己漏填了东西。
    if (currentMode === "register" && !agreed) {
      setError("请先阅读并勾选同意《隐私政策》");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (currentMode === "login") await onLogin(u, password);
      // ★ 2026-11-30：emailProof 为空 = 用户选择「先不绑邮箱」，照样能注册。
      //   上面那段拦截已经保证了：只有"完全没填邮箱"才会走到这里，
      //   填了却没验证完成的早在格式校验那一步就被拦下了。
      else await onRegister(u, password, emailProof ?? undefined, referralCode);
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败，请重试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-stage">
      <div className="auth-card">
        {/* 品牌区：只有图腾和名字。
            原先这里还有一行"登录后使用你自己的会话与知识库"、卡片底部还有一行
            "每人只能看到自己的会话与知识库" —— 两句话说的都是**我们怎么做的隔离**，
            回来登录的人不需要被告知这件事，删掉后上半部留白反而把品牌托了出来。 */}
        <div className="auth-brand">
          <MascotLogo className="auth-logo" />
          <h1 className="auth-name">知穗 Agent</h1>
        </div>

        {allowSignup && (
          <div className="auth-seg" role="tablist" aria-label="登录或注册">
            {(
              [
                { v: "login", label: "登录" },
                { v: "register", label: "注册" },
              ] as const
            ).map((t) => (
              <button
                key={t.v}
                type="button"
                role="tab"
                aria-selected={currentMode === t.v}
                onClick={() => {
                  setMode(t.v);
                  setEmailProof(null);
                  setError(null);
                }}
              >
                {t.label}
              </button>
            ))}
          </div>
        )}

        {currentMode === "register" && referralCode && (
          <p className="auth-label">已收到好友邀请，请验证邮箱完成注册。</p>
        )}
        {currentMode === "login" && via === "email" ? (
          <>
            <EmailCodeLoginFields />
            {/* 链接在提交按钮之后，不能用负边距上提（会叠到按钮上，2026-11-21 用户截图） */}
            <div style={{ textAlign: "right", marginTop: 4 }}>
              <button type="button" className="auth-tlink"
                onClick={() => { setVia("password"); setError(null); }}>
                使用密码登录
              </button>
            </div>
          </>
        ) : (
        <form
          className="auth-form"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <label className="auth-label">
            <span>登录名</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              placeholder={currentMode === "register" ? "至少 3 个字符" : ""}
              // 自动聚焦放在用户名上：打开就能敲，是登录页唯一该有的体贴
              autoFocus
              className="auth-input"
            />
          </label>

          <PasswordInput key={currentMode} label="密码" value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={currentMode === "register" ? "new-password" : "current-password"}
            placeholder={currentMode === "register" ? "至少 8 位" : ""} />
        {currentMode === "login" && via === "password" && (
          <div style={{textAlign:"right",marginTop:-8}}>
            {/* 验证码登录走文字链而不是再加一排切换块：登录方式是低频切换，
                顶两排大按钮反而让页面像设置页（2026-11-20 用户拍板）。 */}
            <button type="button" className="auth-tlink"
              onClick={() => { setVia("email"); setError(null); }}>
              验证码登录
            </button>
            <span className="hint"> · </span>
            <Link href="/reset-password" className="auth-tlink">找回密码</Link>
          </div>
        )}
          {currentMode === "register" && (
            <RegistrationEmailFields onProof={setEmailProof} onDirty={setEmailTouched} />
          )}

          {/* 同意书：注册模式下必须勾。
              ★ 链接**不能**放进 <label> 里：实测 Chromium 下点按钮会把勾选框一起
                切上（label 的激活行为），等于"看一眼政策就自动同意了"，
                这种同意在监管眼里无效，而且用户会以为自己没同意过。
                所以 label 只包文字，政策入口是它的兄弟节点。 */}
          {currentMode === "register" && (
            <div className="auth-agree">
              <input
                id="auth-agree-box"
                type="checkbox"
                checked={agreed}
                onChange={(e) => setAgreed(e.target.checked)}
              />
              <label htmlFor="auth-agree-box">我已阅读并同意</label>
              <button
                type="button"
                className="auth-agree-link"
                onClick={() => setPrivacyOpen(true)}
              >
                《隐私政策》
              </button>
            </div>
          )}

          {error && (
            <p className="text-fs-sm text-red-ink" role="alert">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={busy || checking || (currentMode === "register" && !agreed)}
            className="btn-new auth-submit disabled:opacity-60"
          >
            {busy ? "请稍候..." : currentMode === "login" ? "登录" : "注册并登录"}
          </button>
        </form>
        )}

        <OAuthLoginButtons />

        {/* 注册前的安装入口。
            为什么放在这一屏：大多数人第一次是从别人发的链接或搜索结果进来，
            这时还没有账号，登录门后面什么都看不到。"装到桌面"必须在这之前讲清楚，
            否则他下次还得再搜一次网址 —— 这也是把它做成独立页 /install 的原因，
            那一页不需要登录，可以直接转发。
            做成整行链接（而不是一行小字）：拇指好点，也才像"下载页"。 */}
        <Link href="/install" className="auth-install">
          <span className="auth-install-ic" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7">
              <rect x="6.4" y="2.4" width="11.2" height="19.2" rx="3.2" />
              <path d="M12 7.6v5.2" strokeLinecap="round" />
              <path d="M9.5 10.6 12 13.1l2.5-2.5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </span>
          <span className="auth-install-txt">
            <strong>装到桌面</strong>
            {/* 这句必须短：390 宽下卡片内只剩 ~240px，写长了会折出".
                址"这种孤字（第一版就折了，实拍看到） */}
            <em>下次不用再输网址</em>
          </span>
          <span className="auth-install-go">看怎么装 ›</span>
        </Link>

        {/* 登录模式的告知行：登录不新收集信息，用一行告知即可，不再加勾选框。
            注册模式的同意在表单里（必须勾），这里不重复，否则同一屏出现两次同意。 */}
        {currentMode === "login" && (
          <p className="auth-legal">
            登录即表示你已阅读并同意
            <button type="button" className="auth-agree-link" onClick={() => setPrivacyOpen(true)}>
              《隐私政策》
            </button>
          </p>
        )}

        {backHref && (
          <p className="auth-back">
            <Link href={backHref}>‹ 回到介绍页</Link>
          </p>
        )}
      </div>

      <PrivacyDialog open={privacyOpen} onClose={() => setPrivacyOpen(false)} />
    </div>
  );
}
