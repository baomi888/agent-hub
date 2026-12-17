"use client";

// 全榜页。S1 激励计划 · 日调用榜。
//
// ★ 2026-12-05 主人要求：这里的版式必须和**论坛那个排行榜 tab 完全一样**，
//   不要再单独做「百词斩领奖台」那套。所以这里直接复用 forum-tb.css 的
//   .tb-rank-panel / .tb-rk-top.p1~p3 / .tb-rk-row 一整套类，
//   两边共用同一份样式 —— 以后改论坛排行榜，这里自动跟着变，不会漂。
//
// 规矩：只展示前 10 名；只放 名字 + 次数 + 佩戴的牌，不放 uid、不放分数。

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import { useAuth } from "@/lib/hooks/useAuth";
import { api } from "@/lib/api";
import { SkeletonLines } from "@/components/Skeleton";
import UserAvatar from "@/components/settings/UserAvatar";
import UserBadge from "@/components/UserBadge";

type Row = {
  uid: string;
  name: string;
  calls: number;
  rank: number;
  badge?: string;
  /** 头像三态：""/"icon:x"/"img:hash"，交给 UserAvatar 渲染 */
  avatar?: string;
};

export default function RankPage() {
  const auth = useAuth();
  const authedId = auth.me?.user.id ?? null;

  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    if (!authedId) return;
    try {
      const d = await api.getDailyBoard();
      setRows(d.rows || []);
    } catch (e) {
      setErr((e as Error)?.message || "加载失败");
    } finally {
      setLoading(false);
    }
  }, [authedId]);

  useEffect(() => {
    void load();
  }, [load]);

  const top3 = rows.slice(0, 3);
  const rest = rows.slice(3, 10);

  return (
    <div className="me-page">
      <div className="me-sec-h" style={{ marginBottom: 14 }}>
        <h1 className="me-title" style={{ margin: 0 }}>排行榜</h1>
        <Link className="me-sec-n" href="/me/assets">‹ 我的</Link>
      </div>

      {loading ? (
        <SkeletonLines widths={["54%", "84%", "68%"]} label="正在加载排行榜" />
      ) : err ? (
        <div className="me-empty">{err}</div>
      ) : rows.length === 0 ? (
        <div className="me-empty">今天还没有人开始学习</div>
      ) : (
        /* 与论坛排行榜同一套结构，逐个类对齐 */
        <div className="tb-rank-panel">
          <p className="tb-rank-cap">日调用榜 · 本周</p>
          {top3.map((r, i) => (
            <div className={"tb-rk-top p" + (i + 1)} key={r.uid}>
              <UserAvatar
                avatar={r.avatar}
                name={r.name || "匿"}
                className="tb-rk-av"
              />
              <div className="tb-rk-who">
                <div className="tb-rk-nm">
                  <span>{r.name || "匿名"}</span>
                  {r.badge && <UserBadge code={r.badge} compact />}
                </div>
                <div className="tb-rk-sub">本周 {r.calls} 次学习</div>
              </div>
              <div className="tb-rk-sc">
                <div className="tb-rk-num">{i + 1}</div>
                <div className="tb-rk-df">名次</div>
              </div>
            </div>
          ))}
          {rest.map((r, i) => (
            <div className="tb-rk-row" key={r.uid}>
              <span className="tb-rk-no">{i + 4}</span>
              <UserAvatar
                avatar={r.avatar}
                name={r.name || "匿"}
                className="tb-rk-av-sm"
              />
              <span className="tb-rk-nm2">{r.name || "匿名"}</span>
              {r.badge && <UserBadge code={r.badge} compact />}
              <span className="tb-rk-val">{r.calls} 次</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}