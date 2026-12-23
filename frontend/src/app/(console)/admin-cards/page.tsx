"use client";

/**
 * S1 发卡后台（仅管理员）
 *
 * 设计北纬：**像一份待签的发放单，不像一个表单**。
 *   · 左栏是「人」，右栏是「发什么 + 签」，两栏并排，一眼看到全貌；
 *     窄屏自动叠成一列。
 *   · 主角只有一个：右下角那枚「确认发放」。其余全是衬托，
 *     所以选中的人用一道金色竖条 + 淡金底标出来，而不是加粗加框到处抢眼。
 *   · 数量用「− 数字 +」这种可点的刻度，不用一排按钮铺开 ——
 *     VIP 天数以后可能长出别的档位，刻度不会跟着变宽。
 *
 * 安全：后端 /api/admin/cards/* 对非管理员一律 404；
 *       橙子牌（orange）**故意不在可发范围**，只能走命令行。
 */

import NavIcon from "@/components/NavIcon";
import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { BADGE_CARDS } from "@/components/BadgeCard";
import UserAvatar from "@/components/settings/UserAvatar";

type FoundUser = { uid: string; username: string; nickname: string; avatar?: string };

/** 选人区默认最多显示几个。其余走「查看全部」弹窗手动找。 */
const PICK_LIMIT = 10;

/** 后台可发的牌。orange 是定制牌，只走命令行，这里**必须**过滤掉。 */
const GRANTABLE = BADGE_CARDS.filter((b) => b.code !== "orange");

export default function AdminCardsPage() {
  const { me, loading: authLoading } = useAuth();
  const meId = me?.user?.id || "";

  const [q, setQ] = useState("");
  const [users, setUsers] = useState<FoundUser[]>([]);
  const [picked, setPicked] = useState<FoundUser | null>(null);
  const [searching, setSearching] = useState(false);

  const [badge, setBadge] = useState("gold");
  const [vipDays, setVipDays] = useState(30);
  const [resetCards, setResetCards] = useState(1);

  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  /** 二次确认：点「确认发放」先开这张核对单，再点「确定发放」才真发 */
  const [confirming, setConfirming] = useState(false);
  /** 「查看全部用户」弹窗：主列表只放 10 人，找不到了再开这个 */
  const [allOpen, setAllOpen] = useState(false);
  const [allQ, setAllQ] = useState("");
  /** 弹窗里的全量列表（单独拉一次，不受主列表 50 条的限制） */
  const [allRows, setAllRows] = useState<FoundUser[]>([]);
  const [allLoading, setAllLoading] = useState(false);

  /** 防抖：输入时不要每敲一个字就打一次接口 */
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const search = useCallback(async (kw: string) => {
    setSearching(true);
    setErr("");
    try {
      // 主列表只需要前十来个，所以只取 50 条做预览；
      // 「查看全部」弹窗另外拉一次全量（allUsers），别让弹窗里也只有 10 条。
      const d = await api.adminFindUsers(kw, 50);
      setUsers(d.users || []);
    } catch (e) {
      const m = (e as Error)?.message || "";
      setErr(m.includes("404") ? "页面不存在" : m || "搜索失败");
      setUsers([]);
    } finally {
      setSearching(false);
    }
  }, []);

  useEffect(() => {
    if (!meId) return;
    void search("");
  }, [meId, search]);

  /** 弹窗用：拉全量用户（上限放高，够 300+ 人的库用） */
  const loadAll = useCallback(async (kw: string) => {
    setAllLoading(true);
    try {
      const d = await api.adminFindUsers(kw, 1000);
      setAllRows(d.users || []);
    } catch {
      setAllRows([]);
    } finally {
      setAllLoading(false);
    }
  }, []);

  function onQuery(v: string) {
    setQ(v);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void search(v), 220);
  }

  async function onGrant() {
    if (!picked) return;
    setBusy(true);
    setMsg("");
    setErr("");
    try {
      const r = await api.adminGrantCards({
        uid: picked.uid,
        username: picked.username,
        badge,
        vip_days: vipDays,
        reset_cards: resetCards,
      });
      setMsg(
        `${r.username}（uid ${r.uid}）：${r.granted.join("、") || "什么都没选"}`
      );
      setConfirming(false);
    } catch (e) {
      setErr((e as Error)?.message || "发放失败");
    } finally {
      setBusy(false);
    }
  }

  if (authLoading) return <div className="ac-page">正在确认身份…</div>;
  if (!meId) return <div className="ac-page">请先登录。</div>;

  const shown = picked ? picked.username || picked.nickname || "(未命名)" : "";
  // 主列表只放前 10 个；要找全部就开弹窗手动搜
  const shownUsers = users.slice(0, PICK_LIMIT);
  const allUsers = allRows.filter((u) => {
    const kw = allQ.trim().toLowerCase();
    if (!kw) return true;
    return (
      (u.username || "").toLowerCase().includes(kw) ||
      (u.nickname || "").toLowerCase().includes(kw) ||
      u.uid.includes(kw)
    );
  });
  const nothingPicked = !badge && vipDays === 0 && resetCards === 0;

  return (
    <div className="ac-page">
      <header className="ac-head">
        <h1 className="ac-title"><NavIcon name="cards" className="nav-heading" />发卡后台</h1>
        <p className="ac-sub">S1 芒种计划 · 身份牌 / VIP 卡 / 重置卡</p>
      </header>

      <div className="ac-cols">
        {/* ---------- 左：找人 ---------- */}
        <section className="ac-sec ac-sec-pick">
          <div className="ac-sec-h">
            <span className="ac-step">1</span>
            <span className="ac-sec-t">选人</span>
            {searching && <span className="ac-tip">搜索中…</span>}
          </div>

          <input
            className="ac-input"
            value={q}
            onChange={(e) => onQuery(e.target.value)}
            placeholder="输入登录名或昵称"
            spellCheck={false}
          />

          <div className="ac-list">
            {shownUsers.map((u) => {
              const on = picked?.uid === u.uid;
              return (
                <button
                  key={u.uid}
                  type="button"
                  className={"ac-row" + (on ? " on" : "")}
                  onClick={() => {
                    setPicked(u);
                    setMsg("");
                    setErr("");
                  }}
                >
                  <UserAvatar
                    avatar={u.avatar}
                    name={u.username || u.nickname || "?"}
                    className="ac-avatar"
                  />
                  <span className="ac-row-txt">
                    <span className="ac-row-main">
                      <span className="ac-key">账号名</span>
                      <b>{u.username || "(无登录名)"}</b>
                      {u.nickname && u.nickname !== u.username && (
                        <>
                          <span className="ac-key">昵称</span>
                          <span className="ac-nick">{u.nickname}</span>
                        </>
                      )}
                    </span>
                    <span className="ac-uid">
                      <span className="ac-key">uid：</span>
                      {u.uid}
                    </span>
                  </span>
                </button>
              );
            })}
            {shownUsers.length === 0 && !searching && (
              <p className="ac-empty">没找到这个人</p>
            )}
          </div>

          {users.length > PICK_LIMIT && (
            <button
              type="button"
              className="ac-more-users"
              onClick={() => {
                setAllQ(q);
                setAllOpen(true);
                void loadAll(q);
              }}
            >
              查看全部 {users.length} 人 ▸
            </button>
          )}
        </section>

        {/* ---------- 右：发什么 + 签 ---------- */}
        <div className="ac-right">
          <section className="ac-sec">
            <div className="ac-sec-h">
              <span className="ac-step">2</span>
              <span className="ac-sec-t">发什么</span>
            </div>

            <div className="ac-field">
              <span className="ac-lbl">身份牌</span>
              <div className="ac-chips">
                <button
                  type="button"
                  className={"ac-chip" + (badge === "" ? " on" : "")}
                  onClick={() => setBadge("")}
                >
                  不发
                </button>
                {GRANTABLE.map((b) => (
                  <button
                    key={b.code}
                    type="button"
                    className={"ac-chip" + (badge === b.code ? " on" : "")}
                    onClick={() => setBadge(b.code)}
                  >
                    {b.name}
                  </button>
                ))}
              </div>
            </div>

            <div className="ac-field">
              <span className="ac-lbl">VIP 天数</span>
              <Stepper
                value={vipDays}
                min={0}
                max={3650}
                step={1}
                unit="天"
                onChange={setVipDays}
              />
            </div>

            <div className="ac-field">
              <span className="ac-lbl">重置卡</span>
              <Stepper
                value={resetCards}
                min={0}
                max={99}
                step={1}
                unit="张"
                onChange={setResetCards}
              />
            </div>
          </section>

          <section className="ac-sec ac-sec-sign">
            <div className="ac-sec-h">
              <span className="ac-step">3</span>
              <span className="ac-sec-t">确认发放</span>
            </div>

            {picked ? (
              <div className="ac-confirm">
                <UserAvatar
                  avatar={picked.avatar}
                  name={shown}
                  className="ac-avatar ac-avatar-lg"
                />
                <div className="ac-target">
                  {/* 确认框里名字本身就是主角，不再挂「账号名」标签；
                      只保留 uid 前缀，因为那串 32 位字符不标一下没人认得。 */}
                  <div className="ac-target-nm">{picked.username || "(无登录名)"}</div>
                  {picked.nickname && picked.nickname !== picked.username && (
                    <div className="ac-target-nick">
                      <span className="ac-key">昵称</span>
                      {picked.nickname}
                    </div>
                  )}
                  <div className="ac-target-uid">
                    <span className="ac-key">uid：</span>
                    {picked.uid}
                  </div>
                </div>
                <button
                  type="button"
                  className="ac-go"
                  disabled={busy || nothingPicked}
                  onClick={() => setConfirming(true)}
                >
                  {busy ? "发放中…" : nothingPicked ? "还没选卡" : "确认发放"}
                </button>
              </div>
            ) : (
              <p className="ac-empty">先在左边选一个人</p>
            )}

            {msg && <p className="ac-ok">已发放 · {msg}</p>}
            {err && <p className="ac-err">{err}</p>}
          </section>
        </div>
      </div>

      {/* ---------- 查看全部用户 ----------
          主列表只放 10 个人，再往下翻太长。要精确找人时开这个弹窗，
          它带自己的搜索框（不必回到页面上重新搜）。 */}
      {allOpen && (
        <div
          className="ac-veil"
          role="dialog"
          aria-modal="true"
          aria-label="查看全部用户"
          onClick={(e) => {
            if (e.target === e.currentTarget) setAllOpen(false);
          }}
        >
          <div className="ac-sheet ac-sheet-wide">
            <div className="ac-sheet-h">
              <span className="ac-sheet-t">
                全部用户{allLoading ? " · 加载中…" : ` · ${allRows.length} 人`}
              </span>
            </div>

            <input
              className="ac-input"
              value={allQ}
              onChange={(e) => setAllQ(e.target.value)}
              placeholder="搜账号名 / 昵称 / uid"
              spellCheck={false}
              autoFocus
            />

            <div className="ac-list ac-list-tall">
              {allUsers.map((u) => (
                <button
                  key={u.uid}
                  type="button"
                  className={"ac-row" + (picked?.uid === u.uid ? " on" : "")}
                  onClick={() => {
                    setPicked(u);
                    setMsg("");
                    setErr("");
                    setAllOpen(false);
                  }}
                >
                  <UserAvatar
                    avatar={u.avatar}
                    name={u.username || u.nickname || "?"}
                    className="ac-avatar"
                  />
                  <span className="ac-row-txt">
                    <span className="ac-row-main">
                      <span className="ac-key">账号名</span>
                      <b>{u.username || "(无登录名)"}</b>
                      {u.nickname && u.nickname !== u.username && (
                        <>
                          <span className="ac-key">昵称</span>
                          <span className="ac-nick">{u.nickname}</span>
                        </>
                      )}
                    </span>
                    <span className="ac-uid">
                      <span className="ac-key">uid：</span>
                      {u.uid}
                    </span>
                  </span>
                </button>
              ))}
              {allUsers.length === 0 && (
                <p className="ac-empty">没找到这个人</p>
              )}
            </div>

            <div className="ac-sheet-act">
              <button
                type="button"
                className="ac-cancel"
                onClick={() => setAllOpen(false)}
              >
                关闭
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ---------- 二次确认核对单 ----------
          发放是不可撤销的对外动作，点错人/点错卡都收不回来，
          所以在「确认发放」和真正发出去之间插一张核对单。
          核对单把这个操作会造成的后果逐条列出来，让人再读一遍。 */}
      {confirming && picked && (
        <div
          className="ac-veil"
          role="dialog"
          aria-modal="true"
          aria-label="核对发放内容"
          onClick={(e) => {
            if (e.target === e.currentTarget && !busy) setConfirming(false);
          }}
        >
          <div className="ac-sheet">
            <div className="ac-sheet-h">
              <span className="ac-sheet-t">核对后发放</span>
            </div>

            <div className="ac-sheet-who">
              <UserAvatar
                avatar={picked.avatar}
                name={shown}
                className="ac-avatar ac-avatar-lg"
              />
              <div className="ac-target">
                <div className="ac-target-nm">{picked.username || "(无登录名)"}</div>
                <div className="ac-target-uid">
                  <span className="ac-key">uid：</span>
                  {picked.uid}
                </div>
              </div>
            </div>

            {/* 逐条列出将要发生什么，而不是重复一遍表单 */}
            <ul className="ac-sheet-list">
              {badge && (
                <li>
                  发放身份牌 <b>{BADGE_CARDS.find((b) => b.code === badge)?.name}</b>
                  <span className="ac-sheet-note">永久，不会过期</span>
                </li>
              )}
              {vipDays > 0 && (
                <li>
                  发放 VIP <b>{vipDays} 天</b>
                  <span className="ac-sheet-note">对方需自己启用后才开始计时</span>
                </li>
              )}
              {resetCards > 0 && (
                <li>
                  发放重置卡 <b>{resetCards} 张</b>
                  <span className="ac-sheet-note">用一张回满一次当日额度</span>
                </li>
              )}
            </ul>

            <p className="ac-sheet-warn">发出后不可撤回。</p>

            <div className="ac-sheet-act">
              <button
                type="button"
                className="ac-cancel"
                disabled={busy}
                onClick={() => setConfirming(false)}
              >
                再想想
              </button>
              <button
                type="button"
                className="ac-go"
                disabled={busy}
                onClick={() => void onGrant()}
              >
                {busy ? "发放中…" : "确定发放"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/** 「− 数字 +」刻度。数量类字段用它，比一排按钮更稳，也更好点。 */
function Stepper({
  value,
  min,
  max,
  step,
  unit,
  onChange,
}: {
  value: number;
  min: number;
  max: number;
  step: number;
  unit: string;
  onChange: (v: number) => void;
}) {
  // 常用档位点一下就到位，不必连按
  const presets = unit === "天" ? [0, 7, 20, 25, 30] : [0, 1, 2, 3];
  return (
    <div className="ac-step-wrap">
      <div className="ac-stepper">
        <button
          type="button"
          className="ac-step-btn"
          aria-label="减"
          disabled={value <= min}
          onClick={() => onChange(Math.max(min, value - step))}
        >
          −
        </button>
        <span className="ac-step-val">
          {value === 0 ? "不发" : `${value} ${unit}`}
        </span>
        <button
          type="button"
          className="ac-step-btn"
          aria-label="加"
          disabled={value >= max}
          onClick={() => onChange(Math.min(max, value + step))}
        >
          +
        </button>
      </div>
      <div className="ac-presets">
        {presets.map((n) => (
          <button
            key={n}
            type="button"
            className={"ac-preset" + (value === n ? " on" : "")}
            onClick={() => onChange(n)}
          >
            {n === 0 ? "不发" : n}
          </button>
        ))}
      </div>
    </div>
  );
}