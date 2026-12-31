"use client";

import { use, useRef, useState, type FormEvent } from "react";
import { request } from "@/lib/api";
import { uid } from "@/lib/id";
import ActivityGate from "./ActivityGate";

const states = {
  submitted: "已提交",
  interview: "面试中",
  accepted: "已录取",
  waitlisted: "候补",
  rejected: "未入选",
  withdrawn: "已撤回",
};
type Receipt = { id: string; job: string; status: keyof typeof states };
type Activity = {
  activity_id: string;
  title: string;
  state: string;
  has_opened: boolean;
  closes_at: number;
  jobs: Record<string, number>;
  purpose: string;
  retention_days: number;
  feedback: string;
  can_submit: boolean;
  form_version: number;
  channel: string | null;
  receipt: Receipt | null;
};
type Props = { params: Promise<{ aid: string }>; searchParams: Promise<{ channel?: string | string[] }> };

export default function Page({ params, searchParams }: Props) {
  const { aid } = use(params);
  const { channel } = use(searchParams);
  return (
    <ActivityGate<Activity> id={aid} channel={typeof channel === "string" ? channel : undefined}>
      {(activity) => <Registration activity={activity} />}
    </ActivityGate>
  );
}

function Registration({ activity: a }: { activity: Activity }) {
  const [receipt, setReceipt] = useState(a.receipt);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = useRef("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    key.current ||= uid();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    try {
      setReceipt(
        await request<Receipt>("/api/activities/" + a.activity_id + "/applications", {
          method: "POST",
          body: JSON.stringify({
            ...form,
            form_version: a.form_version,
            idempotency_key: key.current,
            channel: a.channel,
          }),
        }),
      );
    } catch (e) {
      const message = e instanceof Error ? e.message : "";
      const hints: Record<string, string> = {
        full: "该岗位已满，请选择其他岗位",
        closed: "当前不在报名时间内",
        submissions_paused: "报名已暂停",
      };
      setError(hints[message] ?? "请检查填写内容。网络中断时可刷新查看回执或重试。");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h1>{a.title}</h1>
      <p>截止时间 · {new Date(a.closes_at * 1000).toLocaleString("zh-CN")}</p>
      {receipt ? (
        <section role="status">
          <h2>
            {receipt.job} · {states[receipt.status]}
          </h2>
          <p>申请编号 {receipt.id}</p>
          <p>再次打开本活动链接即可查看进度。</p>
        </section>
      ) : !a.can_submit ? (
        <h2>{a.state === "paused" ? "报名已暂停" : a.has_opened ? "报名已截止" : "报名尚未开始"}</h2>
      ) : (
        <form onSubmit={submit}>
          <label>
            意向岗位
            <select name="job">
              {Object.keys(a.jobs).map((job) => (
                <option key={job}>{job}</option>
              ))}
            </select>
          </label>
          <label>
            联系方式
            <input name="contact" required maxLength={100} placeholder="填写可联系到你的方式" />
          </label>
          <label>
            可投入时间
            <input name="availability" required maxLength={100} placeholder="例如，每周末 4 小时" />
          </label>
          <label>
            兴趣方向（选填）
            <input name="interests" maxLength={500} />
          </label>
          <label>
            作品链接（选填）
            <input name="portfolio" type="url" pattern="https://.+" placeholder="https://" maxLength={500} />
          </label>
          <p>
            信息用途 · {a.purpose}
            <br />
            表单保留至报名截止后 {a.retention_days} 天
          </p>
          {error && <p role="alert">{error}</p>}
          <button disabled={busy}>{busy ? "正在提交…" : "提交报名"}</button>
        </form>
      )}
      <p>问题反馈 · {a.feedback}</p>
    </>
  );
}
