# Forum Writing Implementation Plan

> **For agentic workers:** Use subagent-driven-development for isolated tasks and independent review; execute continuously under the user's “开始” authorization.

**Goal:** Deliver `/forum/writing`, default rich text with an optional Notion-style interface, inline images, and a full-chat-to-forum draft flow.

**Architecture:** One Tiptap document and editor instance serve both interaction modes. Store `{version: 1, doc: {...}}` in an additive `article` field; the server derives legacy body and image indexes. Browser session drafts bridge chat and writing without putting private content in URLs.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Tiptap 3, Python FastAPI / SQLite, Node test runner and pytest.

## Execution status — 2026-12-02

Tasks 1–5 are implemented and locally verified in the isolated `codex/forum-writing` checkout. Observed evidence:

PR preparation: moved only the design and forum implementation commits onto `origin/main` (`f0c2d4c`), preserving main's existing tags, tag filtering, thread following and chat management controls. Rechecked Node tests (9 passed), Python checks (72 passed and 28 subtests passed), production build and TypeScript (passed), ruff (passed), and fixture-backed browser flows including tags (passed). The global font-size check fails on unchanged main file `frontend/src/campus/styles/campus.css:.campus-ev-cell-more` at 10px; the main version has the same declaration. ESLint has no errors and one existing main warning for `_onGeneratePractice` in ChatArea. Earlier 73/82-test totals below describe verification on the original development base.

- Python: `tests/test_forum_article.py`, `tests/test_forum_image.py`, `tests/test_forum_ui.py`: 73 passed, 28 subtests passed. One upstream Starlette/AnyIO deprecation warning. These use a minimal local environment; unrelated LLM/library gateways are substituted in the new article API tests.
- Node importer/drafts/publish normalization tests: 9 passed. The Node runner reports a module-type warning because the existing Next package has no `type: module`; product builds are unaffected.
- Browser: desktop 1440px and mobile 390px fixture-backed flows passed, with no page errors. Covered forum routing, dual modes, official slash menu, block moves, image upload/paste/drop, upload undo/redo, retry, deleting pending nodes, captions, preview, refresh, failed publication retaining draft, detail image deduplication, full-chat import with code/table preservation, manual-draft preservation and identity isolation.
- Independent spec and quality reviews passed after fixing citation rewriting of array syntax and image upload outcomes across undo/redo. Browser regressions exercise both fixes.
- Final ESLint, TypeScript (via production build), production build and backend ruff all passed after the final interface and FloatingMenu changes. The build contains `/forum/writing`. No production deployment or remote push has occurred. The full application backend suite, including all original upload/account-deletion integration tests, was not run because this isolated minimal Python environment does not contain the production LLM stack; canonical image-index behavior and legacy migration are covered by the focused article tests.

Reusable browser regression: `tools/verify_forum_writing.cjs`. Run it from the repository root with a local Next server on port 3101 and Playwright available. `FORUM_TEST_URL` overrides the URL; `PLAYWRIGHT_MODULE` can point to an installed Playwright module; `PLAYWRIGHT_CHANNEL=msedge` selects installed Edge. The script uses synthetic API fixtures, saves screenshots under `.scratch/`, and does not publish to the live site.

## Task 1 — Server document contract and compatibility

- [x] Add tests in `tests/test_forum_article.py` for interleaved paragraphs/images, server-derived body/images, rejection of invalid nodes/links/depth/count/size, old rows, and old clients.
- [x] Observe failures before implementation; use an isolated test environment if system Python lacks dependencies.
- [x] Create `core/forum_article.py` exporting `validate_article(raw) -> (canonical_article, plain_body, image_hashes)` and `load_article(raw) -> dict | None`. Common nodes: doc, paragraph, text, heading levels 1–3, bulletList, orderedList, listItem, blockquote, codeBlock, hardBreak, horizontalRule, image, table, tableRow, tableHeader, tableCell. Marks: bold, italic, strike, underline, code, link. Image attrs: hash, width, height, caption; no pending images at publish.
- [x] Set article text limit 20000, image occurrences 9, nodes 5000, depth 12, serialized size 512 KiB; permit http/https/mailto links only. Reject unsupported attrs and unsafe protocols. Derive body and ordered unique image hashes on the server.
- [x] Add `article TEXT NOT NULL DEFAULT ''` to `core/session.py`; extend `core/kb_board.py:add_post(..., article=None)` atomically. Keep replies/board at 300 characters; legacy forum topic body increases to 20000.
- [x] Extend `api/forum.py:TopicIn` with optional `article`, validate before writing, check derived image hashes using existing `_clean_images`, and return article in live detail only. Add column to detail selection in `core/forum.py`, without including article in topic list responses.
- [x] Run focused article, image and UI tests; verify the canonical image index used by deletion consumers, and record omitted full-stack checks separately from test failures.

## Task 2 — Browser document and draft boundary

- [x] Test Markdown import and role ordering, GFM tables/code/lists, unsafe links, external images retained as links, private reference URLs omitted, stopped/error/streaming filtering, draft identity isolation, quota failures and unique draft IDs using Node's test runner.
- [x] Create `frontend/src/lib/forumArticle.ts`: shared structural types/constants, text/image extraction, Markdown-to-node conversion and conversation snapshot import. Chat role headings are “我” and “知穗”; streamed responses block import, stopped responses keep visible body with an interruption label, transport errors are skipped. Preserve public source links; omit private attachment URLs and mark omissions for the writer.
- [x] Create `frontend/src/lib/forumDraft.ts`: explicit Storage argument for testability, random identifiers, account-scoped keys, validation on read, no content in query strings. Save state per draft, keep a separate manual draft, preserve content on persistence errors, clear only successfully published drafts.
- [x] Add `article?: ForumArticle | null` to `ForumDetail` and create payload in `frontend/src/lib/api.ts`, keeping old payloads valid.

## Task 3 — Editor and article renderer

- [x] Install pinned matching Tiptap packages; reuse starter-kit for paragraphs/headings/lists/quotes/code/marks. Read installed Next client/lazy-loading guidance before adding the browser editor.
- [x] Create `frontend/src/components/forum/ArticleEditor.tsx`, `ArticleImage.tsx`, and supporting block menu/toolbar modules. Keep the editor mounted across mode switches. Rich mode shows toolbar; block mode adds slash/plus menu, drag handle, selected-block up/down/delete actions for touch users.
- [x] Use stable image node IDs for asynchronous placeholders. Upload/paste/drop reserve positions immediately, serialize compression/upload, update only matching surviving nodes; deleted pending nodes stay deleted. Failed nodes expose retry/delete. Restore pending draft images as retry-required failures.
- [x] Image nodes serialize hash/dimensions/caption and temporary upload state in drafts; only final hash images enter the published document. Enforce count including pending images; keep a File only while processing or retry is possible.
- [x] Create `ArticleContent.tsx` with safe React rendering and no arbitrary HTML; reuse for preview and detail, with click-to-enlarge images. Support GFM tables, formatted inline text and accessible links.
- [x] Verify real editor behavior for paragraph/image order, switching and undo, slash insertion, image caption/delete/retry, and block moves.

## Task 4 — Page and chat integration

- [x] Create `frontend/src/app/forum/writing/page.tsx` with a client writer, large title/body, top mode toggle/preview/publish, category and optional public KB settings. Use an auth-settled identity before restoring drafts. Preserve contents on submit failures; block invalid/unfinished uploads and overlong imported content; successful submission clears only its draft and navigates to detail.
- [x] Add focused styles to `frontend/src/app/styles/forum-writing.css` and import through globals. Use existing forum warm paper palette and responsive full-height scroll containers; mobile toolbar scrolls and controls remain reachable.
- [x] Remove composer state/upload/submit markup from `frontend/src/app/forum/page.tsx`. Preserve listing/admin/mine/social behavior; existing compose handlers navigate to writing with an allowed category query.
- [x] Update `frontend/src/app/forum/[postId]/page.tsx`: render the article only for root, skip legacy image grid for article posts, keep old posts/replies intact.
- [x] Add `ShareConversation.tsx` near the chat title in `ChatArea.tsx`. Read a click-time snapshot, save under current auth identity, then navigate with opaque draft ID. Block while generating; show storage failures in place. Do not submit or stop generation as a share side effect.

## Task 5 — Verification and review

- [x] Run Node behavioral tests, focused Python tests, `npx tsc --noEmit`, ESLint for changed files, and `npm run build`.
- [x] Test locally in desktop/mobile browser with API fixtures: forum-to-writer navigation, both modes, paste/drop/upload pending positions, preview, submit failure/retry, new detail order and legacy detail compatibility; chat import route, refresh idempotency and account switching.
- [x] Perform independent spec review, resolve findings, then independent code-quality review and resolve findings. Run checks again only for affected changes.
- [x] Update this checklist and record exact passing checks/remaining limitations. Commit only feature files on `codex/forum-writing`; report local implementation separately from production deployment.
