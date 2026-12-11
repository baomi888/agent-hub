import type { UploadJob } from "./api";

export type FileUploadStage = "waiting_upload" | "uploading" | "receiving" | "unknown" | NonNullable<UploadJob["stage"]>;
export interface FileUploadProgress {
  id: string;
  name: string;
  kbId: string;
  stage: FileUploadStage;
  percent: number | null;
  jobId?: string;
  chunks?: number;
  attempts?: number;
  topicsStatus?: string;
  error?: string;
}
export type UploadProgressListener = (files: FileUploadProgress[]) => void;
interface UploadClient {
  startUpload: (kbId: string, files: File[], size: number, overlap: number, progress: (percent: number | null) => void) => Promise<{ job_id: string }>;
  pollUploadJob: (jobId: string, update: (job: UploadJob) => void, signal?: AbortSignal) => Promise<{ chunks: number; error: string | null }>;
}

// Match kb.pipelines.safe_source_name before it chooses the persistent source path.
function uploadSourceKey(name: string): string {
  const base = name.trim().replaceAll("\\", "/").split("/").pop()!.trim()
    .replace(/[\p{C}\p{Zl}\p{Zp}]/gu, "").replace(/\p{Zs}/gu, char => char === " " ? char : "").trim()
    .replaceAll("..", "_");
  const dot = base.lastIndexOf(".");
  const root = dot > 0 ? base.slice(0, dot) : base;
  const ext = dot > 0 ? base.slice(dot) : "";
  const normalized = Array.from(root).slice(0, 80).join("") + ext;
  const originalDot = name.lastIndexOf(".");
  return normalized.lastIndexOf(".") > 0 || originalDot < 0 ? normalized : normalized + name.slice(originalDot).toLowerCase();
}

export function uploadStageText(file: FileUploadProgress): string {
  if (file.stage === "error") return file.error || "处理失败";
  if (file.stage === "unknown") return "状态待确认，请稍后查看资料库";
  if (file.stage === "done") return `已入库 · ${file.chunks ?? 0} 个片段`;
  if (file.stage === "retrying") return `等待自动重试${file.attempts ? ` · 已尝试 ${file.attempts} 次` : ""}`;
  const labels: Record<string, string> = {
    waiting_upload: "等待上传", uploading: "正在上传", receiving: "文件已发送，服务器接收中",
    queued: "已接收，排队处理中", waiting_lock: "等待资料库空闲", parsing: "解析文档并分段",
    indexing: "生成检索索引", registering: "保存文件记录",
  };
  return labels[file.stage] ?? "正在处理";
}

/** Submit separately for measurable file transfers; keep other file results on partial failure. */
export async function trackUploads(
  client: UploadClient, kbId: string, files: File[], size: number, overlap: number,
  onChange: UploadProgressListener, signal?: AbortSignal,
) {
  let rows: FileUploadProgress[] = files.map((file, index) => ({
    id: String(index), name: file.name, kbId, stage: "waiting_upload", percent: 0,
  }));
  const update = (index: number, patch: Partial<FileUploadProgress>) => {
    rows = rows.map((row, i) => i === index ? { ...row, ...patch } : row);
    onChange(rows);
  };
  onChange(rows);
  const monitors: Promise<void>[] = [];
  const sameName = new Map<string, Promise<void>>();
  for (const [index, file] of files.entries()) {
    // Same-name source paths are shared on the server; don't overwrite a queued source.
    const key = uploadSourceKey(file.name);
    const previous = sameName.get(key);
    if (previous) await previous;
    if (rows.some(row => uploadSourceKey(row.name) === key && row.stage === "unknown")) {
      update(index, { stage: "error", error: "同名文件仍在处理中，请稍后再上传" });
      continue;
    }
    update(index, { stage: "uploading" });
    try {
      const submit = async () => {
        for (let attempt = 0; ; attempt++) {
          try {
            return await client.startUpload(kbId, [file], size, overlap, (percent) => {
              update(index, { percent, stage: percent === 100 ? "receiving" : "uploading" });
            });
          } catch (error) {
            const { status, retryAfter } = error as { status?: number; retryAfter?: number };
            // Only an explicit rate-limit delay is safe to retry. Lost replies and
            // daily quotas must not trigger duplicate submissions or endless waits.
            if (status !== 429 || !retryAfter || !Number.isFinite(retryAfter) || retryAfter > 60 || retryAfter < 0 || attempt >= 2) throw error;
            update(index, { stage: "retrying", attempts: attempt + 1 });
            await new Promise(resolve => setTimeout(resolve, retryAfter * 1000));
            update(index, { stage: "uploading", percent: 0 });
          }
        }
      };
      const submitted = await submit();
      update(index, { jobId: submitted.job_id, stage: "queued", percent: 100 });
      const monitor = client.pollUploadJob(submitted.job_id, (job) => {
        update(index, { stage: job.stage ?? (job.status === "done" ? "done" : job.status === "error" ? "error" : "indexing"),
          attempts: job.attempts, topicsStatus: job.topics_status, chunks: job.chunks });
      }, signal).then((result) => {
        update(index, result.error ? { stage: "error", error: result.error } : { stage: "done", chunks: result.chunks });
      }).catch((error: unknown) => {
        update(index, { stage: "unknown", error: error instanceof Error ? error.message : "连接中断" });
      });
      monitors.push(monitor);
      sameName.set(key, monitor);
    } catch (error) {
      const status = (error as { status?: number })?.status;
      update(index, { stage: status && status >= 400 && status < 500 ? "error" : "unknown",
        error: error instanceof Error ? error.message : "上传失败" });
    }
  }
  await Promise.all(monitors);
  return {
    files: rows,
    chunks: rows.reduce((total, row) => total + (row.stage === "done" ? row.chunks ?? 0 : 0), 0),
    succeeded: rows.filter(row => row.stage === "done").length,
    failed: rows.filter(row => row.stage === "error").length,
    pending: rows.filter(row => row.stage === "unknown").length,
  };
}
