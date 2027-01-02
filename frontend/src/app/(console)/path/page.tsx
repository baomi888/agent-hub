"use client";

// 学习地图（申报书 3.4「关卡式学习路径」+ 2.8 输出层「学习路径进度」）
//
// 这一屏是一张**课程地图**：32 门课按 MIT Course 6-3（2026–27）的学位课程图
// 分成四个分支铺开，其中 12 门课挂了通关线。每关的完成条件都绑定到真实数据表
// （服务端 service/path.py 读时现算），所以卡片上那个「已掌握 84 / 100 词」
// 是当场算出来的，不是写死的文案 —— 点开任意一门有通关线的课，看到的都是真数。
//
// 形态照 life-map 的「学习地图」：分支标签 / 站点卡（徽章、课程号、状态、四步轨）/
// 顶部聚焦卡 / 层级视图。页面只负责取数，地图本体在 components/path/StudyMap。

import { useCallback, useEffect, useState } from "react";
import PageShell from "@/components/console/PageShell";
import StudyMap from "@/components/path/StudyMap";
import type { PathOverview } from "@/components/path/StudyMap";
import { useAuth } from "@/lib/hooks/useAuth";
import { useDismissed } from "@/lib/hooks/useDismissed";

async function jfetch<T>(url: string): Promise<T> {
  const res = await fetch(url, { credentials: "include" });
  if (!res.ok) {
    let msg = `请求失败（${res.status}）`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") msg = body.detail;
    } catch {
      /* 非 JSON 错误体，保留默认文案 */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

const card: React.CSSProperties = {
  background: "var(--card-bg)",
  border: "1px solid var(--line)",
  borderRadius: 14,
  padding: 18,
};

export default function PathPage() {
  // 身份用 useAuth 自己查一份（不读外壳的 Context）：这一页挂着带鉴权的请求，
  // 自己掌握 me 的时序更好排。它与外壳那份是独立实例，挂载时还没确认完 ——
  // 所以下面的加载必须等 authedId，否则首发是 401，页面会停在「正在读取…」。
  const auth = useAuth();
  const authedId = auth.me?.user.id ?? null;
  const [ov, setOv] = useState<PathOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  // 「这张图怎么读」：按用户记住关闭状态。首进必看，看过之后页头留一个「这是什么」能再翻开
  const [introGone, dismissIntro, reopenIntro] = useDismissed(
    `baomi.path.intro.v2.${authedId ?? "anon"}`
  );

  const load = useCallback(async () => {
    setErr("");
    try {
      setOv(await jfetch<PathOverview>("/api/path/overview"));
    } catch (e) {
      setErr(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  // 登录态守卫：身份确认前不发请求（与 /checkin 同一套写法）
  useEffect(() => {
    if (!authedId) return;
    // 同 /cet：load 首行同步置 loading 是有意的（骨架屏立刻出现），
    // 拉接口本体在 await 之后。见该页 load 的注释。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [authedId, load]);

  const p = ov?.progress;

  return (
    <PageShell
      title="学习地图"
      actions={
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {p && (
            <span style={{ fontSize: "var(--fs-xs)", color: "var(--text-2)" }}>
              已过 {p.done} / {p.total} 关 · {p.percent}%
            </span>
          )}
          {introGone && (
            <button type="button" onClick={reopenIntro} className="path-intro-btn">
              这是什么？
            </button>
          )}
        </div>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 16, paddingBottom: 24 }}>
        {err && (
          <div style={{ ...card, borderColor: "var(--red-ink)", color: "var(--red-ink)", fontSize: "var(--fs-xs)" }}>
            {err}
          </div>
        )}

        {/* 新用户第一眼看到的是「32 门课」「12 关」——数字有了，但两者的关系没人讲。
            这段说明只在第一次进来看得见，关掉后页头留「这是什么？」可以再翻开。 */}
        {!introGone && (
          <section className="onboard path-note" role="note" aria-label="学习地图说明">
            <div className="onboard-head">
              <span className="onboard-title">这张图怎么读？</span>
              <button type="button" className="onboard-close" onClick={dismissIntro}>
                知道了
              </button>
            </div>
            <ol className="smap-intro">
              <li>
                <b>32 门课，四个分支。</b>
                按 MIT Course 6-3 的学位课程图排：GIR 先修 → 6-3 核心 → 系统主干 → 高级选修收口，上面的标签切分支。
              </li>
              <li>
                <b>其中 12 门挂了通关线。</b>
                资料份数、连续打卡、掌握词数、测评分数……系统自己算，到线就自动亮，你什么都不用填；没挂关卡的课只是地图内容。
              </li>
              <li>
                <b>标着「下一门」的就是现在该走的那门。</b>
                点开任意一门能看到它的四步学习法和这一关凭什么算过。
              </li>
            </ol>
          </section>
        )}

        {loading && !ov && (
          <div style={{ ...card, color: "var(--text-2)", fontSize: "var(--fs-xs)" }}>正在读取你的学习记录…</div>
        )}

        {ov && <StudyMap ov={ov} />}
      </div>
    </PageShell>
  );
}
