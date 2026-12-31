"use client";

import { use, useEffect, useState } from "react";
import QRCode from "qrcode";
import { activityPath } from "@/lib/activityLinks";
import ActivityGate from "../ActivityGate";

type Channel = { channel: string | null; scans: number; visitors: number; applicants: number };
type Report = { title: string; state: string; channels: Channel[] };

function ChannelCode({ href, name }: { href: string; name: string }) {
  const [png, setPng] = useState("");
  useEffect(() => {
    let live = true;
    QRCode.toDataURL(href, { width: 640, margin: 4, errorCorrectionLevel: "M" })
      .then((url) => {
        if (live) setPng(url);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [href]);
  return (
    <>
      <a href={href}>{href}</a>
      {png && (
        <a href={png} download={name + ".png"}>
          {/* eslint-disable-next-line @next/next/no-img-element -- 本地生成的二维码 PNG */}
          <img src={png} width="160" height="160" alt={name + "渠道二维码"} />
          下载二维码
        </a>
      )}
    </>
  );
}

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
                <ChannelCode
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
