"use client";

/**
 * 签条板：一格一个名条。
 *
 * 旧版是一整块 textarea（"像个文档"），空白占了半屏，改一个人还得在文本里找。
 * 这里改成格子：一眼看完有谁、还差谁；份数点一下就能改。
 *
 * 添加框支持直接写份数（`否 ×9`）—— 抽组长时这一句顶九次输入。
 * 批量粘贴仍然保留：群里接龙复制出来就是一整段，这个口子不能堵。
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

export default function EntryBoard({ entries, onChange }: Props) {
  const [draft, setDraft] = useState("");
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkText, setBulkText] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingText, setEditingText] = useState("");
  const [note, setNote] = useState("");

  function addDraft() {
    const parsed = parseEntryInput(draft);
    if (parsed === null) {
      setNote("先写一个名字，或者写「否 ×9」这样带份数的。");
      return;
    }

    const exists = entries.find((entry) => entry.label === parsed.label);
    if (exists !== undefined) {
      // 重名不是「再加一份」，而是「把这条改成 N 份」——
      // 用户写下「否 ×9」的意图是设成 9，不是原基础上加 9
      onChange(entries.map((entry) => (entry.id === exists.id ? { ...entry, count: parsed.count } : entry)));
      setNote(`「${parsed.label}」已经有了，份数改成 ${parsed.count}。`);
      setDraft("");
      return;
    }

    if (entries.length >= MAX_ENTRIES) {
      setNote(`最多 ${MAX_ENTRIES} 项，再多就看不清了。`);
      return;
    }

    onChange([...entries, { id: makeEntryId(), label: parsed.label, count: parsed.count }]);
    setNote(parsed.count > 1 ? `已加「${parsed.label}」 ${parsed.count} 份。` : "");
    setDraft("");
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
            还没有签条。在下面输入名字加进来；抽组长这类「是 / 否」就写<span>否 ×9</span>。
          </p>
        )}
      </div>

      <div className="campus-draw-add">
        <input
          className="campus-input"
          type="text"
          value={draft}
          placeholder="输入名字，或写「否 ×9」直接设 9 份"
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
        <button type="button" className="campus-btn is-primary" onClick={addDraft} disabled={draft.trim() === ""}>
          添加
        </button>
        <button type="button" className="campus-btn is-ghost" onClick={() => setBulkOpen((open) => !open)}>
          {bulkOpen ? "收起" : "批量粘贴"}
        </button>
      </div>

      {note !== "" && (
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
            placeholder={"每行一个，也可以带份数：\n是 ×1\n否 ×9"}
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
            覆盖会把这批名字换成贴进来的这些；追加只补新名字，同名的更新份数。
          </p>
        </div>
      )}
    </div>
  );
}
