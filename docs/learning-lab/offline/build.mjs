import { build, transform } from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const here = path.dirname(fileURLToPath(import.meta.url));
const base = path.resolve(here, "../../../frontend");
const output = path.resolve(here, "../Teach-Xiaosui.html");
const read = (p) => fs.readFileSync(path.join(base, p), "utf8");
const app = await build({
  stdin: {
    loader: "tsx",
    resolveDir: base,
    contents: `
    import {createRoot} from "react-dom/client";
    import {useState} from "react";
    import TeachRoom from "@/components/teach/TeachRoom";
    import CornIcon from "@/components/CornIcon";
    const dark=window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.classList.toggle("dark",dark);
    function Notebook(){
      const [night,theme]=useState(dark);
      return <>
        <header><div className="brand"><CornIcon name="corn" className="brand-mark"/> 知穗 <span>学习实验室</span></div>
          <button className="theme" aria-label={night?"切换浅色":"切换深色"} onClick={()=>{document.documentElement.classList.toggle("dark",!night);theme(!night)}}>
            <i aria-hidden="true"/>{night?"浅色":"深色"}
          </button>
        </header>
        <main>
          <div className="title"><h1>教小穗</h1><span>离线练习本</span></div>
          <TeachRoom account="standalone"/>
        </main>
      </>
    }
    createRoot(document.getElementById("app")).render(<Notebook/>);
  `,
  },
  bundle: true,
  minify: true,
  write: false,
  jsx: "automatic",
  target: "es2020",
  platform: "browser",
  alias: { "@": path.join(base, "src") },
  define: { "process.env.NODE_ENV": '"production"' },
  legalComments: "inline",
});
const tokens = read("src/app/styles/tokens.css");
const style =
  tokens.slice(0, tokens.indexOf("@theme inline")) +
  ":root{" +
  tokens.match(/--font-sans:[\s\S]*?;/)[0] +
  tokens.match(/--font-serif:[\s\S]*?;/)[0] +
  "}" +
  read("src/app/styles/mascot.css") +
  read("src/components/teach/teach.css") +
  `
  *{box-sizing:border-box}
  body{background-color:var(--bg-canvas);background-image:var(--noise);color:var(--ink);font:var(--fs-md)/1.64 var(--font-sans);margin:0}
  #app{width:min(1024px,94%);margin:auto;padding:0 0 var(--space-24)}
  header,.title,.brand,.theme{display:flex;align-items:center;gap:var(--space-10)}
  header{min-height:4.5rem;justify-content:space-between;border-bottom:1px solid var(--line-strong)}
  .brand{font-size:var(--fs-xl);font-weight:700;letter-spacing:.04em}
  .brand span{font-size:var(--fs-sm);font-weight:500;color:var(--text-3);border-left:1px solid var(--line-strong);padding-left:var(--space-12)}
  .brand-mark{width:2.1rem;height:2.1rem}
  .theme{font:inherit;font-size:var(--fs-sm);background:none;color:var(--text-2);border:0;min-height:44px;cursor:pointer}
  .theme i{width:1em;height:1em;border:1.5px solid currentColor;border-radius:100%;box-shadow:inset .4em 0 0 currentColor}
  .title{margin:var(--space-24) 0 var(--space-16);gap:var(--space-16)}
  .title h1{font-size:var(--fs-page);line-height:var(--lh-tight);margin:0;font-family:var(--font-serif)}
  .title span{font-size:var(--fs-xs);color:var(--text-3)}
  .teach-room .teach-confidence input{margin:0 var(--space-4) 0 0;}
  @media(max-width:690px){header{min-height:3.5rem}.title{margin:var(--space-16) 0 var(--space-8)}.title h1{font-size:1.62rem}}
  `;
const css = (await transform(style, { loader: "css", minify: true })).code;
const licenses = [
  "../LICENSE",
  "node_modules/react/LICENSE",
  "node_modules/react-dom/LICENSE",
]
  .map(read)
  .join("\n");
fs.mkdirSync(path.dirname(output), { recursive: true });
fs.writeFileSync(
  output,
  `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>教小穗 · 知穗学习实验室</title><style>${css}</style></head>
<body><div id="app"></div><noscript>需要在浏览器中启用 JavaScript 才能完成互动练习。</noscript>
<script>${app.outputFiles[0].text.replace(/<\/script/gi, "<\\/script")}</script><!--${licenses}--></body></html>`,
);
console.log(output, fs.statSync(output).size);
