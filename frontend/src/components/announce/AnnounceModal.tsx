"use client";

/**
 * 更新说明（2026-12-16 起：可关闭提示条 + 展开详情）。
 *
 * ★ 为什么从「全屏强制页」改过来：
 *   2026-12-16 用真实账号走查首屏，新用户要连撞三层拦路（上手说明 → 全屏更新
 *   说明 → 绑邮箱）才能提问。更新说明是纯告知，读不读都能提问，却占着一层
 *   没有出口的全屏。按 oil-ux 的最小决定原则，改成：首屏只给一条小提示，
 *   想看的人点开看全文，不想看的人一键关掉——但**不再拦路**。
 *
 * 形态与边界：
 *  ① 默认是一条右下角的小提示（role=status，不抢焦点、不遮输入区）；
 *     点「看看改了啥」才展开全文。全文是一个 dialog，右上角有关闭按钮，
 *     底部「知道了」也能关，Esc 随时可关——四条出口，没有一条需要滑到底。
 *  ② `?ann=<id>` 预览：直接展开全文、不需要登录（预览是拿来看版式的），
 *     仍可关闭。`?ann=1` 等价于最新一期。
 *  ③ 已读判定复用 useDismissed，key 带期号：换一期换一个 key，所有人重新看到。
 *  ④ 和 GuideModal 的关系不变：引导没读完时公告先不弹（读挂载时的快照），
 *     避免同屏叠两层；用快照而不是实时值，是为了关掉引导的那一刻不紧接着弹公告。
 *
 * 全文排版（ann-head / ann-body / ann-list / ann-minor）沿用旧版，字号层级与
 * 行内标记规则见 announce.css 顶部——降级的是「强制」，不是「读得清」。
 */

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { useDismissed } from "@/lib/hooks/useDismissed";
import { findAnnouncement, latestAnnouncement } from "@/lib/announcements";
import CornIcon from "@/components/CornIcon";
import { useAnnounceSlot } from "./AnnounceSlot";
import Rich from "./Rich";

/** 引导的已读键，和 GuideModal 里的 KEY 必须是同一个（改了要一起改） */
const GUIDE_KEY = "baomi.guide.v1";
const ANNOUNCE_KEY = "baomi.announce.v1";

const subscribe = () => () => {};
const mountedSnapshot = () => true;
const serverSnapshot = () => false;

interface Props {
  /** 当前登录用户 id；未登录不弹（记不住已读，会每次进来都弹）；?ann= 预览除外 */
  userId?: string | null;
}

export default function AnnounceModal({ userId = null }: Props) {
  const slot = useAnnounceSlot();
  const mounted = useSyncExternalStore(subscribe, mountedSnapshot, serverSnapshot);

  /**
   * `?ann=<id>` 强制展开某一期全文，忽略已读。走 URL 而不是 prop：组件挂在两处
   * （首页 / 控制台），走 prop 要开两条参数通道；"再看看那次公告"本来就该能靠链接复现。
   */
  const [debug] = useState(() => {
    if (typeof window === "undefined") return "";
    return new URLSearchParams(window.location.search).get("ann") ?? "";
  });

  const ann = (debug && findAnnouncement(debug)) || latestAnnouncement();
  const isDebug = !!debug && !!ann;

  /**
   * 挂载那一刻引导读完没有。惰性初始值在客户端首次渲染时求值；SSR 阶段没有
   * window，返回 true，但那时 `mounted` 是 false、整块不渲染，不会水合不一致。
   */
  const [guideDone] = useState(() => {
    if (typeof window === "undefined") return true;
    try {
      return localStorage.getItem(`${GUIDE_KEY}.${userId ?? ""}`) === "1";
    } catch {
      return true; // 隐私模式读不到：放行公告，别把功能锁死在存储上
    }
  });

  const key = `${ANNOUNCE_KEY}.${userId ?? ""}.${ann?.id ?? ""}`;
  const [dismissed, dismiss] = useDismissed(key);

  /** 默认只给小提示；?ann= 预览直接展开全文（预览的用途就是看版式）。 */
  const [expanded, setExpanded] = useState(isDebug);
  const detailRef = useRef<HTMLDivElement>(null);
  /**
   * 本次会话里是否关掉了。预览态（isDebug）下 open 恒为真，光靠 useDismissed
   * 写 localStorage 关不掉当前面板 —— 必须有一份本地状态收口关闭动作，
   * 否则 ?ann= 预览点 × 没反应（2026-12-16 真机走查抓到）。
   */
  const [closed, setClosed] = useState(false);

  /**
   * 什么时候弹：预览不需要登录；正常路径要求登录（没 uid 记不住已读）。
   * guideDone 是挂载快照：本次会话里关掉引导，公告也不会紧接着弹出来。
   * closed 收口所有关闭路径（含预览）——关掉当次会话就不再回来。
   */
  const open = mounted && !!ann && !closed && (isDebug || (!!userId && !dismissed && guideDone));

  /** 统一关闭：既记已读（换期不重弹），也关掉当次面板（预览态也能关）。 */
  const close = useCallback(() => {
    setClosed(true);
    dismiss();
  }, [dismiss]);

  /** Esc 随时能关——这是从「全屏强制」改过来最要紧的一条：不留任何读到底的前置。 */
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      close();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open, close]);

  /** 展开全文时焦点给容器，读屏从标题念起；不做焦点陷阱——背景仍可用。 */
  useEffect(() => {
    if (!open || !expanded) return;
    detailRef.current?.focus({ preventScroll: true });
  }, [open, expanded]);

  if (!open || !ann) return null;

  const counts = `共 ${ann.changes.length} 条主要更新${ann.minors?.length ? ` · ${ann.minors.length} 处细修` : ""}`;

  return createPortal(
    <div className="ann-page">
      {!expanded ? (
        /* 小提示：role=status，不抢焦点、不遮输入区，一眼能关 */
        <div className="ann-tip" role="status" aria-label="有新更新">
          <CornIcon name="corn" className="ann-tip-ico" />
          <div className="ann-tip-txt">
            <p className="ann-tip-t">{ann.label} · {ann.changes.length} 项主要变更</p>
            <p className="ann-tip-d">{counts}</p>
          </div>
          <div className="ann-tip-act">
            <button type="button" className="ann-tip-go" onClick={() => setExpanded(true)}>
              看看改了啥
            </button>
            <button type="button" className="ann-x" onClick={close} aria-label="关闭更新提示">
              ×
            </button>
          </div>
        </div>
      ) : (
        /* 全文：可关闭的 dialog。四条出口（× / 知道了 / Esc / 预览也能关），
           没有一条要求「滑到底」——这是 B 方案与旧强制版的根本差别。 */
        <div
          className="ann-shell"
          role="dialog"
          aria-labelledby="ann-title"
          aria-describedby="ann-lead"
          ref={detailRef}
          tabIndex={-1}
        >
          <button
            type="button"
            className="ann-x ann-x-detail"
            onClick={close}
            aria-label="关闭更新说明"
          >
            ×
          </button>

          <header className="ann-head">
            <span className="ann-eyebrow">
              {ann.label} · {ann.date}
            </span>
            <span className="ann-brand">
              <CornIcon name="corn" className="ann-brand-corn" />
              苞米地 · 知穗
            </span>
          </header>

          <div
            className="ann-body"
            aria-label={`${ann.title}，共 ${ann.changes.length} 条主要更新`}
          >
            <div className="ann-inner">
              <p className="ann-kicker">更新说明</p>
              <h1 id="ann-title" className="ann-title">
                {ann.title}
              </h1>
              {/* 摘要框带一枚自家玉米：整篇公告里唯一的图形元素 */}
              <div className="ann-lead">
                <CornIcon name="corn" className="ann-lead-icon" />
                <p id="ann-lead" className="ann-lead-text">
                  <Rich text={ann.lead} />
                </p>
              </div>

              <ol className="ann-list">
                {ann.changes.map((c) => (
                  <li key={c.no} className="ann-item">
                    <span className="ann-no" aria-hidden="true">
                      {c.no}
                    </span>
                    <div className="ann-item-main">
                      <h2 className="ann-item-title">{c.title}</h2>
                      <p className="ann-item-body">
                        <Rich text={c.body} />
                      </p>
                      {c.points && c.points.length > 0 && (
                        <ul className="ann-points">
                          {c.points.map((p) => (
                            <li key={p}>
                              <Rich text={p} />
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </li>
                ))}
              </ol>

              {ann.minors && ann.minors.length > 0 && (
                <section className="ann-minor">
                  <h3 className="ann-minor-title">还有些小地方</h3>
                  <ul className="ann-minor-list">
                    {ann.minors.map((m) => (
                      <li key={m}>
                        <Rich text={m} />
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <p className="ann-sign">
                有不顺手的，点输入框上面那枚「反馈」说两句就行。下一期改什么，很多就是从那儿来的。
              </p>
            </div>
          </div>

          <footer className="ann-foot">
            <p className="ann-hint" aria-live="polite">
              <span className="ann-hint-ok">{ann.label}</span>
              <span>{counts}</span>
            </p>
            <button type="button" className="btn btn-primary ann-go" onClick={close}>
              知道了
            </button>
          </footer>
        </div>
      )}
    </div>,
    !expanded && slot ? slot : document.body
  );
}
