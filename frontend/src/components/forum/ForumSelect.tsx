"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import "./forum-select.css";

export interface ForumSelectOption {
  value: string;
  label: string;
}

interface ForumSelectProps {
  value: string;
  onChange: (value: string) => void;
  options: ForumSelectOption[];
  /** 未选中时显示在触发器上的占位文字（如「选择板块」「不关联」）。 */
  placeholder?: string;
  disabled?: boolean;
  /** 触发器按钮的 id，供 <label htmlFor> 关联与错误聚焦使用。 */
  id?: string;
  /** 触发器的无障碍标签（可见 label 文本）。 */
  ariaLabel?: string;
  /** 选项与触发器文字的对齐方式。发动态入口右对齐，写长文章左对齐。 */
  align?: "left" | "right";
  /** bare = 发动态的透明右对齐控件；fill = 写长文章的带边框整行控件。 */
  variant?: "bare" | "fill";
  className?: string;
}

// 弹层内容宽度上限：与对话框 60% 行宽、移动端视口共同约束，避免长资料库名把弹层撑爆。
const MAX_W = 320;
// 1em ≈ 一个汉字宽；用于"最长选项左右各留一个字宽"。
const PAD = 15;
// 触发器里 chevron 占的宽度估算。
const CHEVRON_W = 18;
// 弹层最大高度（内部滚动）。
const POPUP_MAX_H = 320;
// 选项行高估算，用于判断向上/向下弹出。
const ROW_H = 40;

export default function ForumSelect({
  value,
  onChange,
  options,
  placeholder = "",
  disabled = false,
  id,
  ariaLabel,
  align = "left",
  variant = "bare",
  className = "",
}: ForumSelectProps) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popupRef = useRef<HTMLUListElement>(null);
  const measureRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [contentW, setContentW] = useState(0);
  const [pos, setPos] = useState<{ left: number; top: number; width: number } | null>(null);

  const current = options.find((o) => o.value === value);
  const label = current?.label ?? placeholder;

  // 测量最长选项文本宽度，得到触发器的内容宽度（方案 A：触发器与弹层同宽）。
  useEffect(() => {
    const el = measureRef.current;
    if (!el) return;
    let max = 0;
    for (let i = 0; i < el.children.length; i++) {
      max = Math.max(max, (el.children[i] as HTMLElement).scrollWidth);
    }
    setContentW(Math.min(MAX_W, max + PAD * 2 + CHEVRON_W));
  }, [options]);

  const place = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    // 弹层宽度 = 触发器实际渲染宽度，保证两侧对齐。
    const width = Math.min(Math.max(rect.width, 96), window.innerWidth - 32);
    const estH = Math.min(options.length * ROW_H + 12, POPUP_MAX_H);
    let top = rect.bottom + 6;
    if (top + estH > window.innerHeight - 8) {
      top = Math.max(8, rect.top - 6 - estH);
    }
    let left = rect.left;
    if (left + width > window.innerWidth - 8) {
      left = window.innerWidth - 8 - width;
    }
    if (left < 8) left = 8;
    setPos({ left, top, width });
  }, [options.length]);

  const openPopup = useCallback(() => {
    if (disabled) return;
    setActive(Math.max(0, options.findIndex((o) => o.value === value)));
    setOpen(true);
    place();
  }, [disabled, options, value, place]);

  const closePopup = useCallback((restoreFocus: boolean) => {
    setOpen(false);
    setPos(null);
    if (restoreFocus) triggerRef.current?.focus();
  }, []);

  const isInside = (node: Node) =>
    !!(triggerRef.current?.contains(node) || popupRef.current?.contains(node));

  // 点击外部关闭 / Esc 关闭。
  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!isInside(e.target as Node)) closePopup(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closePopup(true);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, closePopup]);

  // 打开期间跟随滚动/缩放（capture 捕获对话框 fieldset 等容器滚动）。
  useEffect(() => {
    if (!open) return;
    place();
    const follow = () => place();
    window.addEventListener("scroll", follow, true);
    window.addEventListener("resize", follow);
    return () => {
      window.removeEventListener("scroll", follow, true);
      window.removeEventListener("resize", follow);
    };
  }, [open, place]);

  // 打开后聚焦弹层，并把当前/激活项滚入视口。
  useEffect(() => {
    if (!open) return;
    const popup = popupRef.current;
    if (popup) {
      popup.focus();
      const item = popup.querySelector<HTMLElement>(`[data-idx="${active}"]`);
      item?.scrollIntoView({ block: "nearest" });
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    popupRef.current?.querySelector<HTMLElement>(`[data-idx="${active}"]`)?.scrollIntoView({
      block: "nearest",
    });
  }, [active, open]);

  const select = (v: string) => {
    onChange(v);
    closePopup(true);
  };

  const onTriggerKey = (e: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openPopup();
    }
  };

  const onListKey = (e: ReactKeyboardEvent<HTMLUListElement>) => {
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        setActive((a) => (a + 1) % options.length);
        break;
      case "ArrowUp":
        e.preventDefault();
        setActive((a) => (a - 1 + options.length) % options.length);
        break;
      case "Home":
        e.preventDefault();
        setActive(0);
        break;
      case "End":
        e.preventDefault();
        setActive(options.length - 1);
        break;
      case "Enter":
      case " ":
        e.preventDefault();
        if (options[active]) select(options[active].value);
        break;
      case "Tab":
        closePopup(false);
        break;
    }
  };

  return (
    <>
      <button
        type="button"
        id={id}
        ref={triggerRef}
        className={`fs-trigger fs-${variant} fs-a-${align} ${className}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => (open ? closePopup(true) : openPopup())}
        onKeyDown={onTriggerKey}
        style={variant === "bare" ? { width: contentW || undefined } : undefined}
      >
        <span className="fs-value" title={label}>
          {label}
        </span>
        <svg className="fs-chevron" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
          <path
            d="M6 9l6 6 6-6"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>

      <div ref={measureRef} className="fs-measure" aria-hidden="true">
        {options.map((o) => (
          <span key={o.value}>{o.label}</span>
        ))}
      </div>

      {open && pos && (
        <ul
          ref={popupRef}
          role="listbox"
          aria-label={ariaLabel}
          tabIndex={-1}
          className={`fs-popup fs-a-${align}`}
          style={{ left: pos.left, top: pos.top, width: pos.width }}
          onKeyDown={onListKey}
        >
          {options.map((o, i) => (
            <li
              key={o.value}
              role="option"
              aria-selected={o.value === value}
              data-idx={i}
              className={"fs-option" + (i === active ? " fs-active" : "")}
              title={o.label}
              onClick={() => select(o.value)}
            >
              {o.label}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
