import type { Metadata } from "next";
import Link from "next/link";
import PageShell from "@/components/console/PageShell";
import CornIcon from "@/components/CornIcon";
import TeachPage from "@/components/teach/TeachPage";
import "@/components/teach/teach.css";

export const metadata: Metadata = {
  title: "教小穗 · 知穗",
  description: "找出小穗的误解，设计一个反例，再独立解决新的问题。",
};

export default function Teach() {
  return (
    <PageShell
      title="教小穗"
      width={1024}
      actions={
        <Link className="btn btn-ghost btn-sm" href="/tools">
          <CornIcon name="back" className="h-4 w-4" />
          工具集
        </Link>
      }
    >
      <TeachPage />
    </PageShell>
  );
}
