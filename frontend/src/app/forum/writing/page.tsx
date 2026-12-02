"use client";

import dynamic from "next/dynamic";

const ForumWriter = dynamic(() => import("@/components/forum/ForumWriter"), { ssr: false, loading: () => <main className="fw-root"><p className="fw-loading">正在准备写作空间…</p></main> });

export default function WritingPage() { return <ForumWriter />; }
