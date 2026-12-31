"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { AuthLoading } from "@/components/boot/BootSplash";
import { useAuth } from "@/lib/hooks/useAuth";
import { activityPath, scanId } from "@/lib/activityLinks";
import { uid } from "@/lib/id";
import { request, type ApiStatusError } from "@/lib/api";
import styles from "./activity.module.css";

type Props<T> = {
  id: string;
  channel?: string;
  report?: boolean;
  children: (data: T) => ReactNode;
};

export default function ActivityGate<T>({ id, channel, report, children }: Props<T>) {
  const { me, loading } = useAuth();
  const router = useRouter();
  const path = activityPath(id, channel, report);
  const user = me?.user.id;
  const key = user + ":" + path;
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>();

  useEffect(() => {
    if (loading || path === "/") return;
    if (!user) {
      const query = new URLSearchParams({ activity: id });
      if (report) query.set("view", "channels");
      if (channel && path.includes("?")) {
        query.set("channel", channel);
        void request("/api/activities/" + id + "/scans", {
          method: "POST",
          keepalive: true,
          body: JSON.stringify({ channel, event_id: scanId(id, channel, uid()) }),
        }).catch(() => {}); // 匿名统计失败不阻塞登录
      }
      router.replace("/login?" + query);
      return;
    }
    let live = true;
    request<T>((report ? "/api/ops" : "/api") + path)
      .then((data) => {
        if (live) setResult({ key, data });
      })
      .catch((e: ApiStatusError) => {
        if (live)
          setResult({ key, error: e.status === 404 ? "活动不可用或无权查看" : "暂时无法加载，请刷新重试" });
      });
    return () => {
      live = false;
    };
  }, [id, channel, report, path, key, loading, user, router]);

  if (path !== "/" && (loading || !user || result?.key !== key)) return <AuthLoading />;
  return (
    <main className={styles.page}>
      <article>
        <header>
          <Link href="/">知穗</Link>
          <span>{report ? "渠道统计" : "招新报名"}</span>
        </header>
        {path === "/" || !result?.data ? (
          <p role="alert">{result?.error ?? "活动链接无效"}</p>
        ) : (
          children(result.data)
        )}
      </article>
    </main>
  );
}
