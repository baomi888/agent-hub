// Read rendered strings through the TypeScript parser, excluding source comments.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(path.join(root, "frontend", "package.json"));
const ts = require("typescript");
const sourceRoot = path.join(root, "frontend", "src");
const keyFiles = new Set([
  "app/(console)/dashboard/page.tsx", "app/login/page.tsx",
  "components/chat/StudyHome.tsx", "components/chat/ShareHome.tsx",
  "components/Sidebar.tsx", "components/knowledge/KbCover.tsx",
  "components/library/PracticumPane.tsx", "components/library/PlazaPane.tsx",
  "components/library/courseThemes.tsx",
  "components/guide/GuideModal.tsx", "components/console/PageShell.tsx",
]);
const frequencies = new Map();
const fixed = new Set("知穗苞米呀，。！？：；（）【】「」《》、·—…“”‘’→←↑↓＋−×÷≥≤％℃");

function visitFile(filename) {
  const relative = path.relative(sourceRoot, filename).split(path.sep).join("/");
  const source = ts.createSourceFile(filename, fs.readFileSync(filename, "utf8"), ts.ScriptTarget.Latest, true);
  function visit(node) {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isJsxText(node)) {
      for (const char of node.text) {
        if (/\p{Script=Han}/u.test(char)) {
          frequencies.set(char, (frequencies.get(char) || 0) + 1);
          if (keyFiles.has(relative)) fixed.add(char);
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
}

function walk(folder) {
  for (const item of fs.readdirSync(folder, { withFileTypes: true })) {
    const filename = path.join(folder, item.name);
    if (item.isDirectory()) walk(filename);
    else if (/\.tsx?$/.test(item.name)) visitFile(filename);
  }
}
walk(sourceRoot);
const practice = JSON.parse(fs.readFileSync(path.join(root, "data/practice/catalog.json"), "utf8"));
for (const course of practice.courses) {
  for (const char of course.title + course.intro) fixed.add(char);
}
for (const [char] of [...frequencies].sort((a, b) => b[1] - a[1] || a[0].codePointAt(0) - b[0].codePointAt(0)).slice(0, 256)) {
  fixed.add(char);
}
for (let code = 0x20; code <= 0x7e; code++) fixed.add(String.fromCodePoint(code));
const characters = [...fixed].sort((a, b) => a.codePointAt(0) - b.codePointAt(0)).join("");
const target = path.join(root, "tools", "ui_font_characters.json");
fs.writeFileSync(target, JSON.stringify({ characters }, null, 2) + "\n");
console.log(`Selected ${characters.length} UI characters without source comments`);
