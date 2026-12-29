# 知穗学习研究

**学生能教会小穗，自己也能独立做对吗？** 教小穗把这两个问题分开了。学生先找出小穗的误解，设计反例并讲清理由，再独立解一道换了情境的新题。隔天还可以回来做一道题。

[下载离线练习本](Teach-Xiaosui.html) · [跟着示例走完第一课](../教小穗.md) · [读论文](papers/README.md) · [查看前期研究](archive/README.md)

![教小穗第一课。小穗把两个班的均分各算一半，学生需要在三步推理里找到第一处错误。](classroom.png)

## 先试一课

在 GitHub 打开 [Teach-Xiaosui.html](Teach-Xiaosui.html)，点击右上角 **Download raw file**，保存后用浏览器打开。四节课共用这一个文件，无需登录或配置模型。进度保存在当前浏览器，重要记录可在课内导出。

先选“合并均分”。甲班 2 人、均分 60，乙班 6 人、均分 80。小穗算出 70 分。你能指出它最早在哪一步想错了吗？试着再给出一组人数和均分，让同一种错法更容易被发现。

| 想做什么 | 从哪里开始 |
| --- | --- |
| 看四节课、追问方式和进度保存规则 | [教小穗使用说明](../教小穗.md) |
| 了解为什么要给小穗出第二道题 | [选题原理和结果](../教小穗.md#机制实验) · [逐课数据](results.json) |
| 按问题读论文 | [四条阅读路线与 24 篇导读](papers/README.md) · [六个研究结论辨析](papers/evidence.md) |
| 查找题名、作者、DOI 或原文 | [在线浏览 CSV](papers/catalog.csv) · [下载离线检索页](papers/catalog.html) · [Excel](papers/catalog.xlsx) |
| 导入文献管理器 | [BibTeX](papers/catalog.bib) · [RIS](papers/catalog.ris) |
| 回看先前的练习批阅研究 | [实验报告](archive/README.md) · [含候选补丁和七份 JSON 的原始包](archive/practice-study.zip) |

## 这些结果说明了什么

**题池实验**　程序枚举了 23,048 组输入。排除错误算法碰巧答对和最快路线并列的情况，剩下 13,548 个有效反例。在本项目预设的候选规则和题池内，给定正确的数值反馈，按反例选出的第二题每次都能区分剩余规则。这个结果只描述选题器。学生能否在新题和隔日题中保持正确，仍需真实学习数据。

**文献范围**　500 条题录分为 10 个方向，其中 342 条有在线 PDF 入口。预印本和发表版可能重叠。24 篇重点论文附中文导读和原文页码，其他条目主要供检索。下载检索页后可以离线搜索，阅读原文需要联网。

**前期实验**　练习批阅研究用合成数据复现了补答后返回旧批阅的现象。报告与补丁对应当时的固定提交，补丁仅存于归档压缩包中。

## 开发入口

在运行此分支的知穗中，登录后从 **工具集 → 教小穗** 进入。站内版可按服务端配置使用模型追问，离线版仅提供本机追问。

[课程和规则](../../frontend/src/lib/teach/) · [课堂界面](../../frontend/src/components/teach/) · [追问接口](../../api/teach.py) · [枚举脚本](../../frontend/scripts/teach-study.mjs) · [离线构建脚本](offline/build.mjs)

需要重建离线文件时，在仓库根目录执行以下命令。已有前端依赖时可省去第一行。构建工具的依赖放在本目录下，与站内应用分开。

```sh
npm ci --prefix frontend
npm ci --prefix docs/learning-lab/offline
npm run build --prefix docs/learning-lab/offline
```

输出文件为 `docs/learning-lab/Teach-Xiaosui.html`。
