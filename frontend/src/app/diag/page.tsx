import type { Metadata } from "next";
import DiagProbe from "@/components/diag/DiagProbe";

/* /diag —— 设备探针页（临时，用来量 iOS 的浏览器栏与 PWA 窗口）。
 *
 * 为什么做成独立路由而不是弹窗：要发给不看代码的用户，链接必须是干净的、
 * 不需要登录、也不能被导航或守卫挡住。
 *
 * 不进 sitemap、不允许收录：这一页对搜索引擎没有任何价值，且会把设备信息
 * 暴露给爬虫。
 */

export const metadata: Metadata = {
  title: "设备探针 · 知穗Agent",
  description: "移动端浏览器、PWA 和原生 WebView 视口与键盘兼容性诊断。",
  robots: { index: false, follow: false },
};

export default function DiagPage() {
  return <DiagProbe />;
}
