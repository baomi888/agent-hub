"use client";

// 分享我的主页：首页页头入口 + 分享面板
//
// 入口形态（设计稿 .oil-ui/theme-share-1224/design/）：
//   · ≤740 手机：首页右上角原头像位换成 36×36 圆形分享按钮（不再显示头像）
//   · ≥741 宽屏：资料库开关左侧 40×40 圆角方形图标按钮，平时只有图标，
//     悬停 / 键盘聚焦才浮出「分享主页」提示；点开是居中弹窗（760 / 600 宽）
// 面板内容三端一致：实时合成的海报预览（当前主页快照 + 二维码）、
// 「保存图片」「复制主页链接」「发给朋友」。
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { collectHomeSnapshot, renderHomePoster, SHARE_URL } from "@/lib/sharePoster";
import { copyText } from "@/lib/useCopy";

type Props = { greeting: string; name?: string };

const UPLOAD_PATH =
  "M12 15.5V4M8 7.8 12 3.8l4 4M5 12.5V18a1.6 1.6 0 0 0 1.6 1.6h10.8A1.6 1.6 0 0 0 19 18v-5.5";

export default function ShareHome({ greeting, name = "" }: Props) {
  const [open, setOpen] = useState(false);
  const [gen, setGen] = useState(0);
  const [poster, setPoster] = useState<{ url: string; blob: Blob } | null>(null);
  const [posterErr, setPosterErr] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"save" | "share" | null>(null);

  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const noteTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const flash = useCallback((msg: string) => {
    setNote(msg);
    if (noteTimer.current) clearTimeout(noteTimer.current);
    noteTimer.current = setTimeout(() => setNote(""), 2800);
  }, []);
  useEffect(
    () => () => {
      if (noteTimer.current) clearTimeout(noteTimer.current);
    },
    [],
  );

  const close = useCallback(() => {
    setOpen(false);
    requestAnimationFrame(() => triggerRef.current?.focus());
  }, []);

  // 每次打开 / 重试都重新生成海报（当前皮肤、今日安排可能已变）
  const openShare = useCallback(() => {
    setPoster(null);
    setPosterErr(null);
    setOpen(true);
  }, []);
  const retryPoster = useCallback(() => {
    setPoster(null);
    setPosterErr(null);
    setGen((n) => n + 1);
  }, []);

  // 打开时按当前皮肤 / 今日安排 / 继续学习内容重新合成海报
  useEffect(() => {
    if (!open) return;
    let alive = true;
    let made: string | null = null;
    void (async () => {
      try {
        const blob = await renderHomePoster(collectHomeSnapshot(greeting, name));
        if (!alive) return;
        made = URL.createObjectURL(blob);
        setPoster({ url: made, blob });
      } catch (e) {
        if (alive) setPosterErr(e instanceof Error ? e.message : "海报生成失败");
      }
    })();
    return () => {
      alive = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [open, gen, greeting, name]);

  // 打开期间：锁背景滚动、焦点进弹层、Esc 关闭、Tab 圈在弹层内
  useEffect(() => {
    if (!open) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const focusTimer = window.setTimeout(() => panelRef.current?.focus(), 30);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        close();
        return;
      }
      if (e.key !== "Tab") return;
      const root = panelRef.current;
      if (!root) return;
      const items = Array.from(
        root.querySelectorAll<HTMLElement>(
          'button:not([disabled]), a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((el) => el.getClientRects().length > 0);
      if (!items.length) {
        e.preventDefault();
        root.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement as HTMLElement | null;
      const inside = !!active && root.contains(active);
      if (e.shiftKey && (!inside || active === first || active === root)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (!inside || active === last)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener("keydown", onKey, true);
      document.body.style.overflow = prevOverflow;
    };
  }, [open, close]);

  const saveImage = async () => {
    if (!poster) {
      flash("海报还在生成，请稍等");
      return;
    }
    setBusy("save");
    try {
      const now = new Date();
      const stamp = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, "0")}${String(
        now.getDate(),
      ).padStart(2, "0")}`;
      const url = URL.createObjectURL(poster.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `知穗-分享主页-${stamp}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1500);
      flash("海报已保存，可以发给同学了");
    } catch {
      flash("保存失败，请长按海报图片保存");
    } finally {
      setBusy(null);
    }
  };

  const copyLink = async () => {
    const ok = await copyText(SHARE_URL);
    flash(ok ? "主页链接已复制" : "复制失败，请手动复制地址");
  };

  const shareToFriend = async () => {
    setBusy("share");
    try {
      const data: ShareData = {
        title: "我的知穗主页",
        text: "来知穗看看我的学习主页",
        url: SHARE_URL,
      };
      if (poster) {
        const file = new File([poster.blob], "知穗-分享主页.png", { type: "image/png" });
        if (typeof navigator.canShare === "function" && navigator.canShare({ ...data, files: [file] })) {
          await navigator.share({ ...data, files: [file] });
          flash("已打开系统分享");
          return;
        }
      }
      if (typeof navigator.share === "function") {
        await navigator.share(data);
        flash("已打开系统分享");
      } else {
        const ok = await copyText(SHARE_URL);
        flash(ok ? "当前浏览器不支持直接分享，已复制主页链接" : "当前浏览器不支持直接分享");
      }
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) {
        flash("分享没有成功，可以先保存图片再发送");
      }
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className="zs-share"
        aria-label="分享主页"
        aria-haspopup="dialog"
        onClick={openShare}
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d={UPLOAD_PATH} />
        </svg>
        <span className="zs-share-tip" aria-hidden="true">
          分享主页
        </span>
      </button>

      {open &&
        createPortal(
          <div className="zs-share-layer">
            <div className="zs-share-scrim" aria-hidden="true" onClick={close} />
            <div
              ref={panelRef}
              className="zs-share-panel"
              role="dialog"
              aria-modal="true"
              aria-labelledby="zs-share-title"
              tabIndex={-1}
            >
              <span className="zs-share-grip" aria-hidden="true" />
              <button type="button" className="zs-share-x" aria-label="关闭分享" onClick={close}>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" aria-hidden="true">
                  <path d="M6 6l12 12M18 6 6 18" />
                </svg>
              </button>

              <div className="zs-share-head">
                <div className="zs-share-eyebrow">SHARE MY HOME</div>
                <h2 id="zs-share-title">分享我的主页</h2>
                <p>把此刻的主页做成一张卡片：主页截图 + 扫码入口，同学扫一扫就能打开知穗。</p>
              </div>

              <div className="zs-share-preview">
                <span className="zs-share-under" aria-hidden="true" />
                {poster ? (
                  // eslint-disable-next-line @next/next/no-img-element -- 本地 Blob URL 预览，不走图片优化
                  <img src={poster.url} alt="分享海报预览：当前主页截图与二维码" width={196} height={327} />
                ) : posterErr ? (
                  <button
                    type="button"
                    className="zs-share-loading"
                    title={posterErr}
                    onClick={retryPoster}
                  >
                    生成失败，点此重试
                  </button>
                ) : (
                  <div className="zs-share-loading" role="status">
                    正在生成海报…
                  </div>
                )}
                <span className="zs-share-tag" aria-hidden="true">
                  实时截图
                  <br />
                  + 二维码
                </span>
              </div>

              <div className="zs-share-actions">
                <button
                  type="button"
                  className="zs-share-btn zs-share-save"
                  onClick={saveImage}
                  disabled={busy === "save"}
                >
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M5 19h14" />
                  </svg>
                  {busy === "save" ? "正在保存…" : "保存图片"}
                </button>
                <button type="button" className="zs-share-btn zs-share-ghost zs-share-copy" onClick={copyLink}>
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <rect x="9" y="9" width="11" height="11" rx="2" />
                    <path d="M5 15V6a2 2 0 0 1 2-2h9" />
                  </svg>
                  <span>复制主页链接</span>
                </button>
                <button
                  type="button"
                  className="zs-share-btn zs-share-ghost zs-share-send"
                  onClick={shareToFriend}
                  disabled={busy === "share"}
                >
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <circle cx="6" cy="12" r="2.4" />
                    <circle cx="17" cy="6.5" r="2.4" />
                    <circle cx="17" cy="17.5" r="2.4" />
                    <path d="m8.2 10.8 6.6-3.2M8.2 13.2l6.6 3.2" />
                  </svg>
                  发给朋友
                </button>
              </div>

              <div className="zs-share-meta">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} aria-hidden="true">
                  <circle cx="12" cy="12" r="9" />
                  <path d="M3 12h18M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 1 0 18" />
                </svg>
                <span>
                  二维码指向 <b>myzhisui.cn/?from=share</b>
                </span>
                <kbd>Esc 关闭</kbd>
              </div>

              <p className="zs-share-note" role="status" aria-live="polite">
                {note}
              </p>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
