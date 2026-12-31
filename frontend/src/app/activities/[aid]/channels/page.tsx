"use client";

import { use } from "react";
import DownloadQR from "@/components/DownloadQR";
import { activityPath } from "@/lib/activityLinks";
import ActivityGate from "../ActivityGate";

type Channel = { channel: string | null; scans: number; visitors: number; applicants: number };
type Report = { title: string; state: string; channels: Channel[] };

export default function Page({ params }: { params: Promise<{ aid: string }> }) {
  const { aid } = use(params);
  return (
    <ActivityGate<Report> id={aid} report>
      {(data) => (
        <>
          <h1>{data.title}</h1>
          <p>匿名打开按标签页计次，查看与提交按账号去重。报名含已撤回记录。</p>
          {data.channels.map((row) => (
            <section key={row.channel ?? ""}>
              <h2>{row.channel ?? "未标记渠道"}</h2>
              <p>
                匿名打开 {row.scans} · 登录查看 {row.visitors} · 提交报名 {row.applicants}
              </p>
              {row.channel && ["published", "paused"].includes(data.state) && (
                <DownloadQR
                  name={row.channel}
                  href={window.location.origin + activityPath(aid, row.channel)}
                />
              )}
            </section>
          ))}
        </>
      )}
    </ActivityGate>
  );
}
