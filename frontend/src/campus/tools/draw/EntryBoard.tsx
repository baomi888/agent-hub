"use client";

/**
 * 签条板：一格一个名条。
 *
 * 旧版是一整块 textarea（"像个文档"），空白占了半屏，改一个人还得在文本里找。
 * 这里改成格子：一眼看完有谁、还差谁；份数点一下就能改。
 *
 * 添加框旁边是**份数**：想让它占两份就写 2，不用在名字后面打「×2」——
 * 抽签的用途太多了，让用户记一套语法本身就是负担。
 * 批量粘贴仍然保留：群里接龙复制出来就是一整段，这个口子不能堵；
 * 那段文本里仍然认行尾的 `×数量`（从表格抄来的「名字 + 份数」能整段贴）。
 */

import { useState } from "react";
import {
  MAX_ENTRIES,
  MAX_ENTRY_COUNT,
  makeEntryId,
  parseEntryInput,
  parseNames,
} from "../../logic/draw";
import type { DrawEntry } from "../../types";

interface Props {
  entries: DrawEntry[];
  onChange: (next: DrawEntry[]) => void;
}

/** 把份数输入框里的字符串收成 1–上限 的整数 */
function toCount(raw: string): number {
  const value = Number.parseInt(raw, 10);
  if (!Number.isFinite(value)) return 1;
  return Math.min(MAX_ENTRY_COUNT, Math.max(1, value));
}

export default function EntryBoard({ entries, onChange }: Props) {
  const [draft, setDraft] = useState("");
  const [draftCount, setDraftCount] = useState("1");
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkText, setBulkText] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingText, setEditingText] = useState("");
  const [note, setNote] = useState("");

  function stepDraft(delta: number) {
    const next = Math.min(MAX_ENTRY_COUNT, Math.max(1, toCount(draftCount) + delta));
    setDraftCount(String(next));
  }

  function addDraft() {
    const parsed = parseEntryInput(draft);
    if (parsed === null) {
      setNote("先写一个名字或选项。");
      return;
    }

    // 份数输入框说话更算数：它就在旁边、看得见，用户刚按过它
    const picked = toCount(draftCount);
    const count = picked > 1 ? picked : parsed.count;

    const exists = entries.find((entry) => entry.label === parsed.label);
    if (exists !== undefined) {
      // 重名不是「再加一份」，而是「把这条改成 N 份」——
      // 用户把份数调成 9 的意图是设成 9，不是原基础上加 9
      onChange(entries.map((entry) => (entry.id === exists.id ? { ...entry, count } : entry)));
      setNote(`「${parsed.label}」已经有了，份数改成 ${count}。`);
      setDraft("");
      setDraftCount("1");
      return;
    }

    if (entries.length >= MAX_ENTRIES) {
      setNote(`最多 ${MAX_ENTRIES} 项，再多就看不清了。`);
      return;
    }

    onChange([...entries, { id: makeEntryId(), label: parsed.label, count }]);
    setNote(count > 1 ? `已加「${parsed.label}」，占 ${count} 份。` : "");
    setDraft("");
    setDraftCount("1");
  }

  function removeEntry(id: string) {
    onChange(entries.filter((entry) => entry.id !== id));
    setNote("");
  }

  function startEdit(entry: DrawEntry) {
    setEditingId(entry.id);
    setEditingText(String(entry.count));
  }

  function commitEdit() {
    if (editingId === null) return;
    const next = Math.min(MAX_ENTRY_COUNT, Math.max(1, Math.floor(Number(editingText)) || 1));
    onChange(entries.map((entry) => (entry.id === editingId ? { ...entry, count: next } : entry)));
    setEditingId(null);
    setEditingText("");
  }

  function applyBulk(mode: "replace" | "append") {
    const rows = parseNames(bulkText);
    if (rows.length === 0) {
      setNote("这段里没有解析出名字。");
      return;
    }

    if (mode === "replace") {
      onChange(rows.slice(0, MAX_ENTRIES).map((row) => ({ id: makeEntryId(), ...row })));
      setNote(`名单已换成 ${Math.min(rows.length, MAX_ENTRIES)} 项。`);
    } else {
      let next = entries;
      let added = 0;
      for (const row of rows) {
        const hit = next.find((entry) => entry.label === row.label);
        if (hit !== undefined) {
          next = next.map((entry) =>
            entry.id === hit.id ? { ...entry, count: Math.max(entry.count, row.count) } : entry,
          );
          continue;
        }
        if (next.length >= MAX_ENTRIES) {
          setNote(`到 ${MAX_ENTRIES} 项上限了，后面的没加进去。`);
          break;
        }
        next = [...next, { id: makeEntryId(), label: row.label, count: row.count }];
        added += 1;
      }
      onChange(next);
      setNote(added === 0 ? "没有新名字，重复的都只更新了份数。" : `追加了 ${added} 项。`);
    }

    setBulkText("");
    setBulkOpen(false);
  }

  return (
    <div>
      <div className="campus-draw-grid">
        {entries.map((entry) => (
          <span key={entry.id} className="campus-draw-chip">
            <span className="campus-draw-chip-name" title={entry.label}>
              {entry.label}
            </span>

            {editingId === entry.id ? (
              <input
                className="campus-draw-chip-input"
                type="number"
                min={1}
                max={MAX_ENTRY_COUNT}
                value={editingText}
                autoFocus
                aria-label={`${entry.label} 的份数`}
                onChange={(event) => setEditingText(event.target.value)}
                onBlur={commitEdit}
                onKeyDown={(event) => {
                  if (event.key === "Enter") commitEdit();
                  if (event.key === "Escape") {
                    setEditingId(null);
                    setEditingText("");
                  }
                }}
              />
            ) : (
              <button
                type="button"
                className={`campus-draw-chip-count${entry.count > 1 ? " is-multi" : ""}`}
                onClick={() => startEdit(entry)}
                title={`份数 ${entry.count}，点一下可以改`}
              >
                ×{entry.count}
              </button>
            )}

            <button
              type="button"
              className="campus-draw-chip-del"
              aria-label={`删除 ${entry.label}`}
              onClick={() => removeEntry(entry.id)}
            >
              {/* 用画的叉，不用 ✕ 字符：这个符号在部分系统字体里缺字形，
                  会渲染成一个空方框，看着像页面坏了 */}
              <svg viewBox="0 0 10 10" width="9" height="9" aria-hidden="true">
                <path
                  d="M1.4 1.4 L8.6 8.6 M8.6 1.4 L1.4 8.6"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  strokeLinecap="round"
                  fill="none"
                />
              </svg>
            </button>
          </span>
        ))}

        {entries.length === 0 && (
          <p className="campus-draw-blank">
            还没有签条。在下面输入内容加进来；同一项要占多份，把右边的<span>×1</span>调大就行。
          </p>
        )}
      </div>

      <div className="campus-draw-add">
        <input
          className="campus-input"
          type="text"
          value={draft}
          placeholder="输入名字或选项，回车添加"
          aria-label="添加签条"
          onChange={(event) => {
            setDraft(event.target.value);
            if (note !== "") setNote("");
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              addDraft();
            }
          }}
        />
        <div className="campus-draw-count-stepper">
          <button
            type="button"
            aria-label="少一份"
            disabled={toCount(draftCount) <= 1}
            onClick={() => stepDraft(-1)}
          >
            −
          </button>
          <label className="campus-draw-count">
            <span aria-hidden="true">×</span>
            <input
              type="number"
              inputMode="numeric"
              min={1}
              max={MAX_ENTRY_COUNT}
              value={draftCount}
              aria-label="这一项占几份"
              title="这个条目在签池里占几份"
              onChange={(event) => setDraftCount(event.target.value)}
              onBlur={() => setDraftCount(String(toCount(draftCount)))}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  addDraft();
                }
              }}
            />
          </label>
          <button
            type="button"
            aria-label="多一份"
            disabled={toCount(draftCount) >= MAX_ENTRY_COUNT}
            onClick={() => stepDraft(1)}
          >
            +
          </button>
        </div>
        <button type="button" className="campus-btn is-primary" onClick={addDraft} disabled={draft.trim() === ""}>
          添加
        </button>
        <button type="button" className="campus-btn is-ghost" onClick={() => setBulkOpen((open) => !open)}>
          {bulkOpen ? "收起" : "批量粘贴"}
        </button>
      </div>

      {/* 名单被清空时这条回执就过期了 —— 「已换成 30 项」写在空名单下面只会让人困惑 */}
      {note !== "" && entries.length > 0 && (
        <p className="campus-draw-note" role="status">
          {note}
        </p>
      )}

      {bulkOpen && (
        <div className="campus-draw-bulk">
          <textarea
            className="campus-textarea"
            rows={5}
            value={bulkText}
            placeholder={"每行一个，贴进来就行\n想让某一项占多份，在行尾写上 ×数量"}
            aria-label="批量粘贴名单"
            onChange={(event) => setBulkText(event.target.value)}
          />
          <div className="campus-add-row">
            <button type="button" className="campus-btn is-primary" onClick={() => applyBulk("replace")}>
              覆盖名单
            </button>
            <button type="button" className="campus-btn" onClick={() => applyBulk("append")}>
              追加到末尾
            </button>
          </div>
          <p className="campus-draw-tip">
            覆盖会把这些内容换成贴进来的这些；追加只补新条目，同名的更新份数。
          </p>
        </div>
      )}
    </div>
  );
}
