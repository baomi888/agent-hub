"use client";

// 排行榜页。S1 激励计划 · 日调用榜。
//
// 版式按设计稿 forum-rank.html 的右栏：
//   前三名 → 领奖台（2-1-3 排列，第一名最高最有存在感）
//   第 4-10 名 → 列表行
//   底部 → 说明
//
// 主人定的规矩：
//   · 只展示前 10 名
//   · 前三名要像百词斩那样凸出来
//   · 公示只放 昵称 + 名次，不放分数、不放 uid

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import { useAuth } from "@/lib/hooks/useAuth";
import { api } from "@/lib/api";

type Row = {
  uid: string;
  name: string;
  calls: number;
  rank: number;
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
    } catch {
      setErr("加载失败，请刷新重试");
    } finally {
      setLoading(false);
    }
  }, [authedId]);

  useEffect(() => {
    if (!authedId) return;
    void load();
  }, [authedId, load]);

  if (loading) return <div className="me-loading">正在加载…</div>;
  if (err) return <div className="me-loading">{err}</div>;

  const top3 = rows.slice(0, 3);
  const rest = rows.slice(3, 10);
  const p1 = top3[0];
  const p2 = top3[1];
  const p3 = top3[2];

  return (
    <div className="me-page">
      <div className="me-sec-h" style={{ marginBottom: 18 }}>
        <h1 className="me-title" style={{ margin: 0 }}>排行榜</h1>
        <Link className="me-sec-n" href="/me/assets">‹ 我的</Link>
      </div>

      {rows.length === 0 ? (
        <div className="me-empty">今天还没有人开始学习</div>
      ) : (
        <>
          {/* 前三名领奖台：按 2-1-3 摆，第一名在中间最高 */}
          <div className="me-podium">
            <PodiumItem row={p2} place={2} meId={authedId} />
            <PodiumItem row={p1} place={1} meId={authedId} />
            <PodiumItem row={p3} place={3} meId={authedId} />
          </div>

          {rest.length > 0 && (
            <div className="me-board-list">
              {rest.map((r) => (
                <div
                  key={r.uid}
                  className={`me-board-row${r.uid === authedId ? " is-me" : ""}`}
                >
                  <span className="me-board-no">{r.rank}</span>
                  <span className="me-board-name">{r.name}</span>
                  <span className="me-board-val">{r.calls} 次</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      <p className="me-hint" style={{ marginTop: 16 }}>
        日调用榜 · 本周 · 只看前 10 名
      </p>
    </div>
  );
}

/** 领奖台一格。place 决定高度、皇冠、是否金边。 */
function PodiumItem({ row, place, meId }: { row?: Row; place: 1 | 2 | 3; meId: string | null }) {
  if (!row) {
    return <div className={`pod p${place}`} />;
  }
  return (
    <div className={`pod p${place}${row.uid === meId ? " is-me" : ""}`}>
      <span className="pod-crown">{place === 1 ? "♛" : place === 2 ? "②" : "③"}</span>
      <span className="pod-ava">{Array.from(row.name || "?")[0]}</span>
      <span className="pod-name">{row.name}</span>
      <span className="pod-meta">{row.calls} 次</span>
    </div>
  );
}