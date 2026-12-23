"use client";

// 「我的」= 身份牌 + 权益 + 我的排名。S1 激励计划的个人主页。
//
// ★ 版式完全按设计稿 profile.html 的顺序来：
//     我的排名 → 身份牌 → 权益（VIP）→ 重置卡
//   上一版我按「身份牌 → VIP → 重置卡」排，把排行榜整个漏了，
//   主人一眼看出「和设计稿一点都不一样、也看不到排行榜」。
//
// 与「设置」的分工（主人特意问过）：
//   设置 = 改配置（密码 / 主题 / 通知 / 隐私）
//   我的 = 看自己有什么（身份牌 / 会员 / 重置卡 / 排名）
// 权益是"资产"不是"配置"，混进设置会让人以为要改什么。

import NavIcon from "@/components/NavIcon";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import BadgeCard, { BADGE_CARDS, badgeCard } from "@/components/BadgeCard";
import CardReceive from "@/components/CardReceive";
import { SkeletonLines } from "@/components/Skeleton";
import { useAuth } from "@/lib/hooks/useAuth";
import { api } from "@/lib/api";

type VipCard = {
  id: number;
  days: number;
  source: string;
  status: "idle" | "active" | "expired";
  starts_at: number | null;
  ends_at: number | null;
  days_left: number;
  created_at: number;
};

type Assets = {
  vip: VipCard[];
  vip_until: number;
  reset_cards: number;
  badges: { code: string; event_code: string; granted_at: number }[];
  wearing: string | null;
};

function fmtDate(ts: number | null): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** 「我的」里常驻显示几张身份牌，超出收进「更多卡片」。主人定的：6 张。 */
const BADGE_VISIBLE = 6;

export default function MeAssetsPage() {
  const auth = useAuth();
  const authedId = auth.me?.user.id ?? null;

  const [data, setData] = useState<Assets | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  /** 正在播放收卡开机动画的那张牌（2.75s 后自动卸载） */
  const [receiving, setReceiving] = useState<string | null>(null);
  /** 重置卡是否翻到了确认面 */
  const [resetFlipped, setResetFlipped] = useState(false);
  /** VIP 卡是否翻到了确认面 */
  const [vipFlipped, setVipFlipped] = useState(false);
  /** 身份牌超过 6 张时，「更多卡片」展开状态 */
  const [showAllBadges, setShowAllBadges] = useState(false);

  const load = useCallback(async () => {
    if (!authedId) return;
    try {
      setData(await api.getAssets());
    } catch {
      setMsg("加载失败，请刷新重试");
    } finally {
      setLoading(false);
    }
  }, [authedId]);

  useEffect(() => {
    if (!authedId) return;
    void load();
  }, [authedId, load]);

  async function onActivate(g: VipCard) {
    setBusy(`vip-${g.id}`);
    setMsg("");
    try {
      await api.activateVip(g.id);
      await load();
      setVipFlipped(false);
      setMsg(`已启用 ${g.days} 天 VIP，从现在开始计时`);
    } catch (e) {
      setMsg((e as Error)?.message || "启用失败");
    } finally {
      setBusy(null);
    }
  }

  async function onUseCard() {
    setBusy("reset");
    setMsg("");
    try {
      const r = await api.useResetCard();
      await load();
      // 用完把票翻回正面，否则背面的确认面会一直贴在墙上
      setResetFlipped(false);
      setMsg(`已用掉一张重置卡，还剩 ${r.reset_cards} 张`);
    } catch (e) {
      setMsg((e as Error)?.message || "使用失败");
    } finally {
      setBusy(null);
    }
  }

  async function onWear(code: string) {
    setBusy(`wear-${code}`);
    setMsg("");
    const wasWorn = data?.wearing === code;
    try {
      // 再点一次已佩戴的牌 = 取下
      await api.wearBadge(wasWorn ? null : code);
      await load();
      // 戴上（不是取下）才放收卡动画 —— 取下是回收，不该有庆祝效果
      if (!wasWorn) setReceiving(code);
    } catch (e) {
      setMsg((e as Error)?.message || "佩戴失败");
    } finally {
      setBusy(null);
    }
  }

  // 骨架而不是「正在加载…」：首帧就摆出卡片形状，数据到了只换颜色不跳布局。
  // 这一页主体是「我的排名 + 身份牌」，所以用 4 条宽窄不同的灰条铺出卡片位。
  if (loading)
    return (
      <div className="me-page">
        <SkeletonLines widths={["62%", "88%", "74%", "80%"]} label="正在加载我的卡片" />
      </div>
    );
  if (!data) return <div className="me-loading">{msg || "加载失败"}</div>;

  const owned = new Set(data.badges.map((b) => b.code));
  const activeVip = data.vip.find((v) => v.status === "active");
  const idleVips = data.vip.filter((v) => v.status === "idle");

  // 「更多卡片」折叠：超过 6 张时只显示前 6 张。
  // 佩戴中的那张必须可见 —— 否则用户点开「我的」看不到自己在戴什么，
  // 所以把它挪到第一位，保证一定落在前 6 张里。
  const ownedCodeSet = new Set(data.badges.map((b) => b.code));
  // 「橙子」是定制牌：后端只对持有者 + 三个管理员返回它。
  // 前端再兜一层 —— 万一拿到旧缓存，也不要把这一格画出来。
  const visibleBadgeCards = BADGE_CARDS.filter(
    (b) => b.code !== "orange" || ownedCodeSet.has("orange"),
  );
  const orderedBadges = [
    ...visibleBadgeCards.filter((b) => b.code === data.wearing),
    ...visibleBadgeCards.filter((b) => b.code !== data.wearing),
  ];
  const shownBadges =
    showAllBadges || orderedBadges.length <= BADGE_VISIBLE
      ? orderedBadges
      : orderedBadges.slice(0, BADGE_VISIBLE);

  // 会员卡上的名字和编号。编号取 uid 前 4 位（够区分，不暴露完整 id）
  const meName = auth.me?.user.username || "同学";
  const shortId = String(auth.me?.user.id || "").slice(0, 4).toUpperCase() || "0000";
  const wearingMeta = badgeCard(data.wearing);

  return (
    <div className="me-page">
      <h1 className="me-title"><NavIcon name="profile" className="nav-heading" />我的</h1>

      {msg && <div className="me-toast">{msg}</div>}

      {/* ---------- 我的排名（设计稿第一节） ---------- */}
      <section className="me-sec">
        <div className="me-sec-h">
          <h2>我的排名</h2>
          {/* 指向真实存在的完整榜单页 /me/rank。
              之前写的是 /forum-rank —— 那个路由不存在，点了必 404。 */}
          <Link className="me-sec-n" href="/me/rank">
            看全榜 ›
          </Link>
        </div>
        <div className="me-rank">
          <div className="me-rank-main">
            <div className="me-rank-no is-empty">—</div>
            <div className="me-rank-txt">
              <div className="me-rank-t1">日调用榜 · 本周</div>
              <div className="me-rank-t2">还没有上榜，去学点什么就有了</div>
            </div>
          </div>
          <div className="me-rank-foot">
            榜单在论坛右侧，前 10 名可见
          </div>
        </div>
      </section>

      {/* ---------- 身份牌（真卡面） ---------- */}
      <section className="me-sec">
        <div className="me-sec-h">
          <h2>身份牌</h2>
          <span className="me-sec-n">
            已获得 {data.badges.length} / {BADGE_CARDS.length}
          </span>
        </div>

        <div className="me-card-grid">
          {/* ★ 超过 6 张就折叠：前 6 张常驻，第 7 张起收进「更多卡片」。
              主人定的规矩 —— 以后再加新牌，也不要让这一区无限变长。
              佩戴中的那张若被折进去，会自动提到前面，不然「看不见自己在戴什么」。 */}
          {shownBadges.map((b) => (
            <BadgeCard
              key={b.code}
              code={b.code}
              small
              width={148}
              locked={!owned.has(b.code)}
              worn={data.wearing === b.code}
              onClick={owned.has(b.code) ? () => void onWear(b.code) : undefined}
            />
          ))}
        </div>

        {BADGE_CARDS.length > BADGE_VISIBLE && (
          <button
            type="button"
            className={"me-more-cards" + (showAllBadges ? " open" : "")}
            onClick={() => setShowAllBadges((v) => !v)}
            aria-expanded={showAllBadges}
          >
            <span>
              {showAllBadges
                ? "收起"
                : `更多卡片 · 还有 ${BADGE_CARDS.length - BADGE_VISIBLE} 张`}
            </span>
            <span className="me-more-arrow">{showAllBadges ? "▲" : "▼"}</span>
          </button>
        )}

        <div className="me-wear-bar">
          <span className="me-wear-lbl">当前佩戴</span>
          <span className="me-wear-name">
            {wearingMeta ? wearingMeta.name : "未佩戴"}
          </span>
          {data.wearing && (
            <button
              type="button"
              className="me-btn"
              disabled={busy !== null}
              onClick={() => void onWear(data.wearing as string)}
            >
              取下
            </button>
          )}
        </div>
        <p className="me-hint">同一时间只能戴一块，点已佩戴的牌可取下</p>
      </section>

      {/* ---------- 权益：VIP 会员主卡 ----------
          照设计稿 wallet.html 的 .mc 结构：深色卡面 + MEMBER 抬头 +
          身份牌角标 + 用户名 + 会员编号 + 红色「余 N 天」印章。
          之前我拍了块「30 天 生效中」的白方框，不是设计稿的东西。 */}
      <section className="me-sec">
        <div className="me-sec-t">权 益</div>

        {/* ★ 一张卡，别放两张（2026-12-05 主人指出重复）。
            已启用 → 直接显示会员主卡（带余 N 天印章）
            待启用 → 显示同一张卡，点它翻面出确认，确认后才启用
            两种状态共用这一个位置，页面里永远只有一张 VIP 卡。 */}
        {activeVip ? (
          <div className="mc">
            <div className="mc-t">
              <div className="mc-vip">MEMBER · 芒种计划</div>
              {data.wearing && (
                <div className="mc-badge">
                  <svg
                    width="11" height="11" viewBox="0 0 24 24" fill="none"
                    stroke="currentColor" strokeWidth="2" strokeLinecap="round"
                    aria-hidden="true"
                  >
                    <path d="M2 22L16 8" />
                    <path d="M20 2h2v2a4 4 0 0 1-4 4h-2V6a4 4 0 0 1 4-4" />
                  </svg>
                  {BADGE_CARDS.find((b) => b.code === data.wearing)?.name || "成员"}
                </div>
              )}
            </div>
            <div className="mc-nm">VIP</div>
            <div className="mc-no">ZS · {shortId} 2026 · S1</div>
            <div className="mc-seal">
              余<b>{activeVip.days_left}</b>天
            </div>
          </div>
        ) : idleVips.length > 0 ? (
          <div className="mc-flip">
            <div className={"mc-flip-inner" + (vipFlipped ? " flipped" : "")}>
              {/* 正面：待启用 */}
              <div className="mc-flip-face mc-flip-front">
                <button
                  type="button"
                  className="mc"
                  style={{
                    width: "100%",
                    border: 0,
                    font: "inherit",
                    cursor: "pointer",
                    textAlign: "left",
                    display: "block",
                  }}
                  disabled={busy !== null || !!activeVip}
                  onClick={() => setVipFlipped(true)}
                  aria-label="点击翻面确认启用 VIP 卡"
                >
                  <div className="mc-t">
                    <div className="mc-vip">MEMBER · 芒种计划</div>
                  </div>
                  <div className="mc-nm">VIP</div>
                  <div className="mc-no">
                    {idleVips[0].days} 天全权限 · 点击翻面启用
                  </div>
                </button>
              </div>
              {/* 背面：确认面。文字层要再转 180° 抵消父级翻转，
                  否则会看到镜像字（主人截图里那个乱码就是这么来的）。 */}
              <div className="mc-flip-face mc-flip-back">
                <div className="mc-back-in">
                  <div className="mc-back-t">启用 {idleVips[0].days} 天 VIP？</div>
                  <div className="mc-back-s">启用后开始计时，到期恢复每日限次</div>
                  <button
                    type="button"
                    className="mc-back-btn"
                    disabled={busy !== null}
                    onClick={() => void onActivate(idleVips[0])}
                  >
                    {busy === `vip-${idleVips[0].id}`
                      ? "启用中…"
                      : `确认启用 ${idleVips[0].days} 天`}
                  </button>
                  <button
                    type="button"
                    className="mc-back-cancel"
                    onClick={() => setVipFlipped(false)}
                  >
                    取消
                  </button>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <div className="me-empty">还没有 VIP 卡</div>
        )}

        {/* 权益清单：设计稿是三条固定项，这里按实际状态显示 */}
        <div className="me-li">
          <div className="me-ic me-ic-gold">
            <svg
              width="17" height="17" viewBox="0 0 24 24" fill="none"
              stroke="currentColor" strokeWidth="1.9" strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M18.178 8c5.096 0 5.096 8 0 8s-5.096-8 0-8" />
              <path d="M5.822 16C.726 16 .726 8 5.822 8s5.096 8 0 8" />
              <path d="M12 2v3M12 19v3" />
            </svg>
          </div>
          <div className="me-lt">
            <div className="me-l1">无限提问</div>
            <div className="me-l2">到期后恢复每日限次</div>
          </div>
          <div className="me-rt">
            <div className="me-val">
              {activeVip ? <>{activeVip.days_left}<small>天</small></> : "—"}
            </div>
          </div>
        </div>

        <div className="me-li">
          <div className="me-ic me-ic-ink">
            <svg
              width="17" height="17" viewBox="0 0 24 24" fill="none"
              stroke="currentColor" strokeWidth="1.9" strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
              <path d="M3 3v5h5" />
            </svg>
          </div>
          <div className="me-lt">
            <div className="me-l1">额度重置卡</div>
            <div className="me-l2">用一张补满当日全部额度</div>
          </div>
          <div className="me-rt">
            <div className="me-val">{data.reset_cards}<small>张</small></div>
            {data.reset_cards > 0 && (
              <button
                type="button"
                className="me-li-btn"
                disabled={busy !== null}
                onClick={() => void onUseCard()}
              >
                {busy === "reset" ? "使用中…" : "去使用"}
              </button>
            )}
          </div>
        </div>

        <div className="me-li">
          <div className="me-ic me-ic-jade">
            <svg
              width="17" height="17" viewBox="0 0 24 24" fill="none"
              stroke="currentColor" strokeWidth="1.9" strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M14 9.536V7a4 4 0 0 1 4-4h1.5a.5.5 0 0 1 .5.5V5a4 4 0 0 1-4 4a4 4 0 0 0-4 4c0 2 1 3 1 5a5 5 0 0 1-1 3M4 9a5 5 0 0 1 8 4a5 5 0 0 1-8-4m1 12h14" />
            </svg>
          </div>
          <div className="me-lt">
            <div className="me-l1">上传额度</div>
            <div className="me-l2">不限份数 · 不限格式</div>
          </div>
          <div className="me-rt">
            <div className="me-val">{activeVip ? "不限" : "—"}</div>
          </div>
        </div>

        {/* VIP 卡已在上面「权益」顶部渲染，这里不再重复出一张
            （2026-12-05 主人指出同页出现两张 VIP 卡）。 */}
      </section>

      {/* ---------- 重置卡 ---------- */}
      <section className="me-sec">
        <div className="me-sec-h">
          <h2>重置卡</h2>
          <span className="me-sec-n">{data.reset_cards} 张</span>
        </div>

        {data.reset_cards === 0 ? (
          <div className="me-empty">没有可用重置卡</div>
        ) : (
          <>
            {/* 重置卡做成设计稿的**票券**：深色票面 + 上下两个打孔缺口 +
                中间图标 + 底部标签。之前我做成了普通列表行，不是设计稿的样子。
                张数多时横排，超过 3 张折叠成第一张 + 「+N」。 */}
            <div className="tickets">
              {Array.from({ length: Math.min(data.reset_cards, 2) }).map((_, i) => (
                <div className="tk-flip" key={i}>
                  <div className={"tk-inner" + (resetFlipped ? " flipped" : "")}>
                    {/* 正面：点一下翻到确认面，不直接消耗 */}
                    <div className="tk-face tk-front">
                      <button
                        type="button"
                        className="tk"
                        disabled={busy !== null}
                        onClick={() => setResetFlipped(true)}
                        aria-label="点击翻面确认使用重置卡"
                      >
                        <span className="tk-no">
                          ZS · {String(data.reset_cards - i).padStart(2, "0")}
                        </span>
                        <span className="tk-ic">
                          <svg
                            width="22" height="22" viewBox="0 0 24 24" fill="none"
                            stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
                            aria-hidden="true"
                          >
                            <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                            <path d="M3 3v5h5" />
                          </svg>
                        </span>
                        <span className="tk-lb">额度重置</span>
                      </button>
                    </div>
                    {/* 背面：确认面，点「用掉」才真扣。
                        内层 .tk-confirm-in 再转 180° 抵消父级，字才不倒。 */}
                    <div className="tk-face tk-confirm">
                      <div className="tk-confirm-in">
                        <div className="tk-confirm-t">用掉 1 张？</div>
                        <div className="tk-confirm-s">补满当日全部额度</div>
                        <button
                          type="button"
                          className="tk-confirm-btn"
                          disabled={busy !== null}
                          onClick={() => void onUseCard()}
                        >
                          {busy === "reset" ? "使用中…" : "确认用掉"}
                        </button>
                        <button
                          type="button"
                          className="tk-cancel"
                          onClick={() => setResetFlipped(false)}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
              {/* 数量多于 2 张时，给一张金色的「+N」票收尾 */}
              {data.reset_cards > 2 && (
                <div className="tk tk-next">
                  <span className="tk-no">还有</span>
                  <span className="tk-ic">
                    <b style={{ fontSize: 20, fontFamily: "Georgia, serif" }}>
                      +{data.reset_cards - 2}
                    </b>
                  </span>
                  <span className="tk-lb">张待用</span>
                </div>
              )}
            </div>
            <p className="me-hint">用一张补满当日全部额度 · 不限使用日期</p>
          </>
        )}
      </section>

      {/* 收卡开机动画：佩戴身份牌时全屏播放 2.75s */}
      {receiving && (
        <CardReceive
          code={receiving}
          name={BADGE_CARDS.find((b) => b.code === receiving)?.name || "身份牌"}
          onDone={() => setReceiving(null)}
        />
      )}
    </div>
  );
}