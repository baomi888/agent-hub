"use client";

import { useId, useRef, useState } from "react";
import { CompressError, compressImage } from "@/lib/compressImage";
import { useWallpaper, useWallpaperStyle } from "@/lib/hooks/useWallpaper";
import {
  WALLPAPER_DEFAULTS,
  WALLPAPER_FITS,
  WALLPAPER_MAX_TINT,
  WALLPAPER_MIN_TINT,
  type Wallpaper,
} from "@/lib/wallpaper";

const IMAGE_TYPES: Record<string, string> = {
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
  avif: "image/avif",
};
const ACCEPT = ".jpg,.jpeg,.png,.webp,.avif,image/jpeg,image/png,image/webp,image/avif";

export default function WallpaperSettings({ owner }: { owner: string }) {
  const panelId = useId();
  const [expanded, setExpanded] = useState(false);
  const { wallpaper, loading, unavailable, save } = useWallpaper(owner);
  return (
    <>
      <button
        type="button"
        className="row wallpaper-setting-row"
        aria-expanded={expanded}
        aria-controls={panelId}
        onClick={() => setExpanded(!expanded)}
      >
        <span>背景壁纸</span>
        <small>{loading ? "读取中…" : unavailable ? null : wallpaper ? "自定义" : "主题默认"}</small>
      </button>
      {expanded ? (
        <WallpaperEditor id={panelId} wallpaper={wallpaper} loading={loading} unavailable={unavailable} save={save} />
      ) : (
        <div id={panelId} hidden />
      )}
    </>
  );
}

function WallpaperEditor({
  id,
  wallpaper,
  loading,
  unavailable,
  save,
}: {
  id: string;
  wallpaper: Wallpaper | null;
  loading: boolean;
  unavailable: boolean;
  save: (wallpaper: Wallpaper | null) => Promise<void>;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState<Wallpaper>();
  const [busy, setBusy] = useState<"image" | "storage" | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const preview = draft ?? wallpaper;
  const style = useWallpaperStyle(preview);
  const disabled = loading || !!busy;
  const dirty = !!draft && (
    draft.image !== wallpaper?.image || draft.fit !== wallpaper.fit || draft.tint !== wallpaper.tint
  );

  async function choose(file: File) {
    setError("");
    setNotice("");
    const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
    const type = file.type && file.type !== "application/octet-stream" ? file.type : IMAGE_TYPES[extension];
    if (!Object.values(IMAGE_TYPES).includes(type)) {
      setError("请选择 JPG、PNG、WebP 或 AVIF 图片。");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      setError("图片大小不能超过 20 MB。");
      return;
    }
    setBusy("image");
    try {
      const input = file.type === type ? file : new File([file], file.name, { type });
      const { file: image } = await compressImage(input);
      setDraft({ ...WALLPAPER_DEFAULTS, ...preview, name: file.name, image });
    } catch (cause) {
      setError(cause instanceof CompressError ? cause.message : "图片读取失败，请换一张试试。");
    } finally {
      setBusy(null);
    }
  }

  async function apply(next: Wallpaper | null) {
    setError("");
    setNotice("");
    setBusy("storage");
    try {
      if (next || wallpaper) await save(next);
      setDraft(undefined);
      setNotice(next ? "已应用到首页和对话" : "已恢复主题背景");
    } catch {
      setError("无法保存壁纸，请检查浏览器的站点存储后重试。");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div id={id} className="wallpaper-editor" aria-busy={disabled}>
      <div className="wallpaper-preview" style={style} role="img" aria-label="壁纸效果预览">
        <span className="wallpaper-preview-label">预览</span>
        <div className="wallpaper-preview-layout" aria-hidden="true">
          <div className="wallpaper-preview-lines"><i /><i /></div>
          <div className="wallpaper-preview-composer"><i /><i /></div>
        </div>
      </div>

      <div className="wallpaper-picture">
        <div className="wallpaper-picture-info">
          <span title={preview?.name}>{loading ? "读取中…" : preview?.name ?? "主题默认"}</span>
          <small>{preview ? "仅保存在此浏览器" : "JPG、PNG、WebP、AVIF · 最大 20 MB"}</small>
        </div>
        <button type="button" className="btn btn-ghost" disabled={disabled} onClick={() => picker.current?.click()}>
          {busy === "image" ? "读取中…" : "选择图片"}
        </button>
        <input
          ref={picker}
          type="file"
          accept={ACCEPT}
          hidden
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (file) void choose(file);
          }}
        />
      </div>

      {preview && (
        <>
          <fieldset className="wallpaper-fit" disabled={disabled}>
            <legend>显示方式</legend>
            <div className="seg">
              {WALLPAPER_FITS.map(({ value, label }) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={preview.fit === value}
                  onClick={() => {
                    setNotice("");
                    setDraft({ ...preview, fit: value });
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
          </fieldset>
          <label className="wallpaper-tint">
            <span>背景淡化 <small aria-hidden="true">{preview.tint}%</small></span>
            <input
              type="range"
              min={WALLPAPER_MIN_TINT}
              max={WALLPAPER_MAX_TINT}
              value={preview.tint}
              aria-label="背景淡化"
              aria-valuetext={`${preview.tint}%`}
              disabled={disabled}
              onChange={(event) => {
                setNotice("");
                setDraft({ ...preview, tint: event.currentTarget.valueAsNumber });
              }}
            />
          </label>
        </>
      )}

      {preview && (
        <div className="wallpaper-actions">
          <button type="button" className="btn btn-ghost" disabled={disabled} onClick={() => void apply(null)}>
            恢复默认
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={disabled || !dirty}
            onClick={() => void apply(preview)}
          >
            应用壁纸
          </button>
        </div>
      )}
      {(error || unavailable) && <p className="wallpaper-error" role="alert">{error || "无法读取此浏览器中保存的壁纸。"}</p>}
      {notice && <p className="wallpaper-notice" role="status">{notice}</p>}
    </div>
  );
}
