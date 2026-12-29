# 知穗移动端浏览器兼容性改造说明

日期：2026-12-29  
范围：Web 前端首阶段（控制台视口、独立页面滚动及诊断）；原生 APK 签名与构建流程不变。

## 1. 背景与原则

此前 iQOO Neo10 Pro+ 的安卓客户端在键盘弹出后，系统报告 IME 顶部 y=1856，WebView 仍延伸至 y=3168。原生壳已在 v0.2.2 增加键盘避让。本次 Web 改造处理浏览器、PWA 与 WebView 的可视区域差异，不依赖设备型号。厂商容器如果完全不报告遮挡，网页无法凭空计算出真实键盘位置，仍须实机定位。

## 2. 实施内容

| 文件 | 处理方式 |
| --- | --- |
| frontend/src/lib/pwa.ts | 分离 native、standalone、minimal-ui、fullscreen、browser；保留 iOS 私有 standalone 标记，排除普通网页 Fullscreen API。 |
| frontend/src/lib/viewport.ts | 抽出纯函数，取布局视口和可视视口的较小高度，保留偏移、缩放与聚焦状态；复用安全区测量。横屏阈值按高度调整。 |
| frontend/src/components/console/ViewportOcclusion.tsx | 复用计算逻辑，保持原有 CSS 变量与聊天滚动锚点；支持 Android 独立窗口各显示模式，恢复页面时重新测量。原有 Android 导航条 24px 兜底暂保留，避免未经真机验证删掉既有行为。 |
| frontend/src/app/styles/base.css | 默认允许独立文档滚动，控制台通过挂载标记锁定外层。现代浏览器用 :has 首帧匹配；旧浏览器无需支持 :has 即可滚动登录、论坛、资料库等独立页。 |
| frontend/src/components/diag/DiagProbe.tsx 等 | 扩展原 /diag 探针，保留边缘色带，提供测试输入框、聚焦时最小可见高度、输入框坐标、运行环境、API 能力、浏览器 UA token 提示与复制/手动复制报告。复制内容不含完整 UA、测试文字、账号或访问凭证；仅本地采样，不上传。 |
| frontend/tests/viewport.test.mjs | 扩展现有 Node 仿真测试，继续由现有 CI 执行。 |
| frontend/scripts/mobile-smoke.mjs | 可选 Playwright 真引擎冒烟脚本，8 个宽度、3 个引擎、4 个公开路由。 |

## 3. 验证结果

- 本地基于主分支相关文件隔离验证：18/18 视口用例通过，相关 TS 文件类型检查、ESLint 检查通过。
- 旧工作区存在其他未提交修改，未覆盖或提交这些改动。本次独立分支只包含报告所列变更。
- 本机未装 Playwright 及其浏览器内核，真实引擎冒烟脚本仅做语法检查，尚未实际运行。首轮 [PR CI](https://github.com/baomi888/agent-hub/actions/runs/52439149315) 已成功，前端完整类型检查、回归测试、ESLint 步骤与生产构建均完成，Python 3.11/3.12 离线测试及 Ruff 步骤也成功。实际设备、真实软键盘、主屏 PWA、厂商浏览器尚未逐一验证。

## 4. 浏览器测试矩阵（待实测）

| 优先级 | 环境 | 验收范围 |
| --- | --- | --- |
| P0 | iOS Safari / 主屏 PWA、Android Chrome / PWA | 登录、首页/聊天、地址栏收放、横竖屏、键盘弹出收起 |
| P0 | vivo/iQOO、小米/红米、华为/荣耀、OPPO/一加自带浏览器 | 同上；可安装的独立窗口另测 |
| P0 | 微信内置浏览器、知穗 Android APK、iOS WebView | 登录授权返回、输入、上传、底部安全区 |
| P1 | QQ、Edge、Firefox、UC、夸克、百度、三星浏览器 | 核心功能、浏览器能力降级、滚动 |
| P0 | 桌面 Chrome/Edge、平板 Safari | 三栏、抽屉、导航与原有行为回归 |

每个实机至少验证键盘从关闭到打开、切换输入法/表情、连续发送、关闭后恢复、切后台返回、旋转、缩放、长页面滚动、弹窗、文件/图片上传。记录 OS / 浏览器版本、运行模式、截图及 /diag 报告。验收要求输入框和发送按钮可见且可操作、无横向溢出、无重复让位、滚动位置稳定、独立页面可滚动、原有布局不回退。原生系统没有提供有效数据时需独立检查 Android WindowInsets / iOS 键盘通知。

## 5. 运行方法

在 frontend 目录执行：

```sh
node --test tests/viewport.test.mjs
npx tsc --noEmit
npm run lint
```

可选真引擎冒烟测试（在干净开发环境安装测试依赖，不改变应用运行依赖）：

```sh
npm install --no-save --package-lock=false playwright
npx playwright install chromium firefox webkit
node scripts/mobile-smoke.mjs
```

启动测试站点于 localhost:3000，或通过 SMOKE_BASE_URL 环境变量指定预发布网址。脚本只访问公开路由，不需要账号，不发业务写入请求。登录后聊天和真实输入法仍需人工测试。

## 6. 诊断操作

设置 → 设备与显示（/diag）。在发生问题的运行环境中打开，点击测试输入框等待键盘完全展开，收起键盘后复制诊断报告。必要时同时截取原问题页面。无法自动复制可以展开报告手工复制。探针测试的是独立页面自身的视口行为，不能以此直接认定业务页面也已修复。

## 7. 后续

实机验证通过后再视证据处理论坛/资料库编辑、文件上传、OAuth 内置浏览器限制、字体缩放与低版本浏览器的具体问题。保留现有安全区令牌和工作台断点，避免未经验证的大范围 CSS 重写。对于厂商不暴露真实可视区域的情况，优先使用原生窗口信息或提供可滚动交互回退。

参考：  
- https://developer.chrome.com/blog/viewport-resize-behavior  
- https://developer.mozilla.org/en-US/docs/Web/API/VisualViewport  
- https://web.dev/blog/viewport-units  
- https://playwright.dev/docs/emulation  
