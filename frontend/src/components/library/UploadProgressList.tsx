"use client";

import { uploadStageText, type FileUploadProgress } from "@/lib/uploadProgress";

export default function UploadProgressList({ files }: { files: FileUploadProgress[] }) {
  if (!files.length) return null;
  return (
    <ul className="my-3 grid gap-3 rounded-xl border border-line bg-bg p-3" aria-label="文件上传进度">
      {files.map((file) => {
        const transferring = file.stage === "uploading" || file.stage === "waiting_upload";
        const done = file.stage === "done";
        const stopped = file.stage === "error" || file.stage === "unknown";
        const value = done ? 100 : transferring ? file.percent : stopped ? file.percent : null;
        const text = uploadStageText(file);
        return (
          <li key={file.id} className="min-w-0">
            <div className="flex items-baseline justify-between gap-3 text-fs-xs">
              <span className="truncate text-ink" title={file.name}>{file.name}</span>
              <span className="shrink-0 tabular-nums text-muted">{done ? "完成" : transferring && value !== null ? `${value}%` : stopped ? "待处理" : "处理中"}</span>
            </div>
            <progress
              className={`mt-1 block h-1.5 w-full overflow-hidden rounded-full accent-[var(--accent)] ${stopped ? "opacity-40" : ""}`}
              aria-label={`${file.name} 上传进度`}
              aria-valuetext={text}
              max={100}
              {...(value === null ? {} : { value })}
            />
            <small className={`mt-1 block text-fs-xs ${file.stage === "error" ? "text-red-600" : "text-muted"}`} role="status">{text}</small>
          </li>
        );
      })}
    </ul>
  );
}
