"use client";

/**
 * 首次进入平台的「上手说明」悬浮卡（L0 引导，2026-12-16 起不拦路）。
 *
 * ★ 为什么从全屏模态改成悬浮卡：
 *   2026-12-16 真实账号走查，新用户首屏要连撞三层（上手说明 → 全屏更新说明 →
 *   绑邮箱）才能提问。上手说明是"想知道就看"的按需信息，却占着一层带遮罩、
 *   锁焦点的全屏模态。按 oil-ux 的最小决定原则降级成一张右上角悬浮卡：
 *   **输入框始终可用**，想读的人翻四步，不想读的人点「跳过」或按 Esc 即可。
 *
 * 降级的是「拦路」，不是「读得懂」。四步内容一字未改——它们回答的是
 * "知穗是什么 / 资料放哪 / 能帮我做什么"，删了会让新用户踩坑。
 *
 * 三条硬规矩（保留，原因见下）：
 *  ① 未登录一律不渲染、不写 key。否则"已读"记到公共 key 上，这台电脑的
 *     新用户全都看不到说明。
 *  ② useDismissed + 惰性快照：服务端 snapshot 固定"已读"，水合不不一致；
 *     也避开 eslint react-hooks/set-state-in-effect。
 *  ③ portal 到 body：右栏抽屉、控制台外壳都带 transform，fixed 会被裁成
 *     那个容器大小（FilePreviewModal 同一个坑）。
 *
 * 和 AnnounceModal 的关系：
 *   公告读 `baomi.guide.v1.<uid> === "1"`（挂载时的快照）决定要不要顺延，
 *   所以这里的 key 与写入值 ("1") 不能改。引导没读完时公告先不弹，
 *   关掉引导的那一刻也不会紧接着弹下一层。
 *
 * 交互：
 *  · 卡片悬浮在右上角，不铺遮罩、不锁背景滚动、不做焦点陷阱——背景可交互，
 *    输入框随时能点。
 *  · 方向键 ←/→ 翻页、Esc 关闭；Tab 不再锁在卡片里（它不是模态了）。
 *  · 跳过 / 看完都按人记已读；设置页「账号 → 上手说明·再看一次」走
 *    GUIDE_OPEN_EVENT 重新打开（那条入口不动）。
 */

import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import CornIcon, { type CornIconName } from "../CornIcon";
import { useDismissed } from "@/lib/hooks/useDismissed";
import { GUIDE_OPEN_EVENT } from "@/lib/guide";

const KEY = "baomi.guide.v1";

interface Step {
  icon: CornIconName;
  title: string;
  lead: string;
  points: string[];
}

/**
 * 四步，一步一件事。
 * 每一步都回答「这是什么 / 我要做什么 / 有什么坑」，不写形容词堆砌的介绍 ——
 * 说明最容易犯的错是写成产品宣传页，读完还是不知道从哪下手。
 */
const STEPS: Step[] = [
  {
    icon: "corn",
    title: "知穗是个会自己动手的学习助手",
    lead: "你把问题说清楚就行，不用学怎么写提示词。它会自己判断：直接回答、翻你的资料再答，还是先给你排一个计划。",
    points: [
      "输入框上方两枚开关：「检索」会先翻你的资料再答，「智能联网」才会上网查最新信息；两个都不开就是纯对话",
      "天气、算术这类事直接问就行，不用先挑工具，它自己会决定要不要动手",
      "回答里带引用编号，点开能翻回原文那一段核对，不是凭空编的",
    ],
  },
  {
    icon: "upload",
    // ★ 这一步的措辞只能跟着「后端真能读什么」走（api/kb.py 只放行 .txt/.md/.pdf，
    //   而且 PDF 走 PyPDFLoader 抽文字层）。所以不能写"把课件放进来"——
    //   课件里大半是图片、PPT 和扫描件，用户照做会接连撞"不支持的文件格式"和
    //   "未提取到任何文字内容"。先说清楚读得了什么、读不了什么、读不了怎么办。
    title: "资料放进右侧「资料库」",
    lead: "右侧「资料库」→ 新建 → 把文件拖进去。之后问到相关内容，知穗会先翻你的资料再答，不是凭空编。",
    points: [
      "现在只读得了文字：TXT / Markdown / 文字版 PDF。图片、PPT、Word 还读不了 —— 课件要先导出成文字，或另存成带文字层的 PDF",
      "板书、教材截图这类图片不用入库：贴进输入框的「+」，视觉模型当场看；但它不进资料库，之后翻不回原文",
      "一份都不放也能用，只是回答更泛，也没法翻回原文核对",
    ],
  },
  {
    icon: "clock",
    title: "每天那几件事，可以交给它",
    lead: "每日委托按你定好的时间自动跑，跑完的结果进当天的总结；打卡把学过的内容连成一条线，还能生成图文分享出去。",
    points: [
      "委托连续失败会自动停用并写明原因，不会每天默默失败还装作正常",
      "左侧「学习路径」12 关，条件是真实数据（资料份数 / 打卡天数 / 掌握词数 / 模考分数），到线自动过",
    ],
  },
  {
    icon: "tools",
    title: "还有一堆不用配置的小工具",
    lead: "单词卡、课程表、GPA 分析、番茄钟、倒计时、群抽签 —— 点开就能用，不用填任何设置。",
    points: [
      "「工具集」不用登录也能打开，手机上也能用，收藏一下比记路径快",
      "常用功能在左侧导航和首页三张大卡里；迷路了就回到首页，从「知穗能干什么」重新挑",
    ],
  },
];

// 只在客户端 portal：SSR 阶段没有 document，用 getServerSnapshot 给 false 避免水合不一致
const subscribe = () => () => {};
const mountedSnapshot = () => true;
const serverSnapshot = () => false;

interface Props {
  /** 当前登录用户 id；为空（未登录 / 身份未确认）时不弹 */
  userId?: string | null;
}

export default function GuideModal({ userId = null }: Props) {
  const key = userId ? `${KEY}.${userId}` : KEY;
  const [dismissed, dismiss, restore] = useDismissed(key);
  const [step, setStep] = useState(0);
  const mounted = useSyncExternalStore(subscribe, mountedSnapshot, serverSnapshot);

  const open = mounted && !!userId && !dismissed;
  const last = step === STEPS.length - 1;

  // ←/→ 翻页、Esc 关闭。Tab 不再锁在卡片里：它不是模态，背景要能正常用。
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        dismiss();
        return;
      }
      if (e.key === "ArrowRight") {
        e.preventDefault();
        setStep((s) => Math.min(s + 1, STEPS.length - 1));
        return;
      }
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        setStep((s) => Math.max(s - 1, 0));
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open, dismiss]);

  // 设置页的「再看一次」：清掉已读标记，并从第一步开始
  useEffect(() => {
    const onOpen = () => {
      setStep(0);
      restore();
    };
    window.addEventListener(GUIDE_OPEN_EVENT, onOpen);
    return () => window.removeEventListener(GUIDE_OPEN_EVENT, onOpen);
  }, [restore]);

  const close = useCallback(() => dismiss(), [dismiss]);

  if (!open) return null;

  const s = STEPS[step];

  return createPortal(
    /* 悬浮卡：role=dialog（读屏能认出这是说明），但**没有** aria-modal——
       背景输入框始终可用，这是这次降级的核心。 */
    <div className="guide-float" role="presentation">
      <div
        className="guide-card"
        role="dialog"
        aria-labelledby="guide-title"
        tabIndex={-1}
      >
        <div className="guide-head">
          <span className="guide-eyebrow">上手说明</span>
          <span className="guide-brand">苞米地 · 知穗</span>
          <button
            type="button"
            className="guide-skip"
            onClick={close}
            title="关闭，之后不再自动弹出（设置里可以再看）"
          >
            跳过
          </button>
        </div>

        <div className="guide-body">
          <div className="guide-figure">
            <span className="guide-icon">
              <CornIcon name={s.icon} />
            </span>
            <span className="guide-dots" aria-hidden="true">
              {STEPS.map((_, i) => (
                <i key={i} className={i === step ? "on" : i < step ? "done" : ""} />
              ))}
            </span>
          </div>

          <h3 id="guide-title" className="guide-title">
            {s.title}
          </h3>
          <p className="guide-lead">{s.lead}</p>
          <ul className="guide-points">
            {s.points.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>

        <div className="guide-foot">
          <p className="guide-count">
            第 {step + 1} 步 · 共 {STEPS.length} 步
            <span>跳过也记住，下次不再自动弹</span>
          </p>
          <div className="guide-acts">
            {step > 0 && (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setStep((v) => Math.max(0, v - 1))}
              >
                上一步
              </button>
            )}
            {last ? (
              <button type="button" className="btn btn-primary btn-sm" onClick={close}>
                开始使用
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => setStep((v) => Math.min(STEPS.length - 1, v + 1))}
              >
                下一步
              </button>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}
