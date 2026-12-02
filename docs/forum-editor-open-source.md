# 论坛编辑器开源依赖

论坛写作复用成熟编辑器与解析器，项目适配部分负责图片上传、文档校验、草稿、论坛发布和对话导入。

| 依赖 | 版本 | 用途 | 许可 |
| --- | --- | --- | --- |
| [Tiptap](https://github.com/ueberdosis/tiptap) | 3.35.1 | React 编辑器、StarterKit、TableKit、Placeholder、官方 DragHandle | MIT |
| [ProseMirror](https://github.com/ProseMirror) | 由锁文件固定 | Tiptap 底层文档、选区、事务、撤销与拖动 | MIT |
| [Marked](https://github.com/markedjs/marked) | 17.0.1 | 对话 Markdown、列表、代码和 GFM 表格解析 | MIT |

富文本与 Notion 风格界面共用同一个 Tiptap 实例。项目中的工具栏、插入菜单和图片节点连接这些现成能力，未引入付费的 Notion 模板、云协作服务或 Notion 账号依赖。

依赖许可证随 npm 包安装保留在各包的 `LICENSE` / `LICENSE.md` 中；实际发布依赖版本由 `frontend/package-lock.json` 固定。

## Tiptap MIT notice

Copyright (c) 2025, Tiptap GmbH

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Marked MIT notice

Copyright (c) 2018+, MarkedJS (https://github.com/markedjs/)

Copyright (c) 2011-2018, Christopher Jeffrey (https://github.com/chjj/)

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
