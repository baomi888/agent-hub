"use client";

// 知识库（/knowledge）—— 独立页面。
//
// 为什么单独一页：这个入口原先指向 `/?kb=1`，和「对话」是同一个路由，
// 只是把首页右栏那个抽屉拉开（用户原话："点击对话和点击知识库都是一样的跳转"）。
// 资料管理本身是件独立的事：建库、传文件、看文件名和段数、删错的文件、重新整理。
// 塞在对话页 280px 的侧栏里，这些信息一件都放不下。
//
// 版式参考 ima 的知识库：左侧库列表，右侧当前库的文件卡片网格。
// 数据直接走后端已有的 /api/kb 一组接口（与首页资料库面板同一套），
// 不新增后端端点 —— 这里的"新"只是**摆放方式**新，能力与首页面板一致。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import BuildProgress from "@/components/console/BuildProgress";
import PageShell from "@/components/console/PageShell";
import CornIcon from "@/components/CornIcon";
import SedimentModal from "@/components/chat/SedimentModal";
import PlazaPane from "@/components/library/PlazaPane";
import { SkeletonLines, ToastHost } from "@/components/console/ui";
import { MQ } from "@/lib/breakpoints";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { useToast } from "@/lib/hooks/useToast";
import { fmtNum, fmtWhen } from "@/lib/time";
import { CHUNK_PROFILES, nearestProfileId, profileParams, type ChunkProfileId } from "@/lib/chunkProfiles";
import { loadKbChunks, saveKbChunks, type KbChunkMap } from "@/lib/kbChunkPrefs";
import { UPLOAD_ACCEPT, validateUpload } from "@/lib/uploadLimits";
import type { AccessMode, Defaults, FavoriteKbInfo, FilePreview, KbFile, KbInfo } from "@/lib/types";

/** 文件类型标：只区分"读得出来的三类 + 其它"，不追求完整 MIME */
function kindOf(name: string): "pdf" | "doc" | "text" | "other" {
  const ext = (name.split(".").pop() ?? "").toLowerCase();
  if (ext === "pdf") return "pdf";
  if (ext === "doc" || ext === "docx") return "doc";
  if (ext === "md" || ext === "markdown" || ext === "txt") return "text";
  return "other";
}

function extOf(name: string): string {
  const ext = (name.split(".").pop() ?? "").toLowerCase();
  return ext && ext !== name.toLowerCase() ? ext.slice(0, 4) : "FILE";
}

const errMsg = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

export default function KnowledgePage() {
  const auth = useAuth();
  const authedId = auth.me?.user.id ?? null;
  const { toasts, showToast } = useToast();
  /**
   * 当前 tab：我的资料库 / 公开资料库（2026-11-23）。
   *
   * 两者是同一个页面的平级分类，**数据不合并** —— 左边是自己的库（能上传/删/分享），
   * 右边是别人的只读库。切换只换内容区，路由不变，所以不存在"点 tab 像跳页"。
   * 公开那一栏直接复用 components/library/PlazaPane（/library 也是它）。
   */
  const [tab, setTab] = useState<"mine" | "public">("mine");

  const [kbs, setKbs] = useState<KbInfo[]>([]);
  /**
   * 我收藏的公开库。
   *
   * 用户原话："二级导航的知识库那块也要有收藏知识库"。
   * 这些库不是自己的 —— 不能在这里传文件、删资料，所以点一下跳去
   * 公开详情页 /library/{kb_id}（那边能看清单、能预览），而不是在右侧面板里
   * 假装它是自己的库。混在一起编辑，迟早会有人以为改了别人的东西。
   */
  const [favKbs, setFavKbs] = useState<FavoriteKbInfo[]>([]);
  const [loading, setLoading] = useState(true);
  /** 建库进度；null = 没在建。用户反馈"灰屏等多久不知道"，改成常驻小卡。 */
  const [build, setBuild] = useState<{ percent: number; stage: string; elapsed: number } | null>(null);
  /** 取消建库等待用的中断信号（只停前端轮询，后端任务照跑） */
  const buildAbort = useRef<AbortController | null>(null);
  /**
   * 收起进度后仍需在后台跑完的任务（2026-12-18）。
   * 存 job_id + 库名到 localStorage：后端 job 是持久化在 worker 的，收起/刷新
   * 都不影响它继续；前端记住它，回来才有「去哪看结果」的固定入口，而不是
   * 让用户靠数文件猜好了没。逐文件失败后端没有明细接口，所以结果按整体给
   * （含 warnings），不画"只重试某一份"这种做不到的假入口。
   */
  const [pendingJob, setPendingJob] = useState<{ jobId: string; kbName: string } | null>(null);
  const [checkingJob, setCheckingJob] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  /**
   * 手机上现在是"哪一屏"（2026-11-16 P1：资料库改 push）。
   *
   * 原来两栏在 ≤900 只是竖着堆：上面库列表、下边同一个库的详情，
   * 库名连着出现两次，要滑过整张列表才看得见详情，也分不清"我在列表里还是在库里"。
   * 现在列表点进库 = 整屏切换，左上角「‹ 我的资料库」退回。
   * 桌面端这个 state 不影响布局（两栏并排本来就都在）。
   */
  const [mobilePane, setMobilePane] = useState<"list" | "detail">("list");
  const [defaults, setDefaults] = useState<Defaults | null>(null);
  /** 正在进行的操作：upload / rebuild / import / create / delete */
  const [busy, setBusy] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  /** 删库的二次确认（库 id）；删文件用下面那个 */
  const [confirmDelKb, setConfirmDelKb] = useState<string | null>(null);
  const [confirmDelFile, setConfirmDelFile] = useState<string | null>(null);
  /** 「分享到广场」的二次确认（库 id）。分享是把库交出去给人看，点一下就生效太草率：
   *  简历、成绩单这类库，用户未必意识到「全站登录用户都能检索」是什么概念。
   *  收回不设确认 —— 收回是止损，多一步只会拖慢。
   *  改简介复用同一个确认条（区别只在按钮文案与 toast），所以下面还有一份草稿。 */
  const [confirmPub, setConfirmPub] = useState<string | null>(null);
  /** 确认条里那句简介的草稿。打开确认条时用 public_desc 预填，收进 state 才能编辑 */
  const [pubDesc, setPubDesc] = useState("");
  /** 公开期间别人能做什么：仅观看 / 可下载（2026-11-13） */
  const [pubAccess, setPubAccess] = useState<AccessMode>("preview");
  const [dragging, setDragging] = useState(false);
  /** 每个库上次用的切法（kb_id → 参数）。后端不记这件事，存在本地，
      和首页资料库面板共用同一份 baomi.kbChunk.v1 —— 两个入口改的是同一件事，
      不能各存一套。 */
  const [chunkMap, setChunkMap] = useState<KbChunkMap>({});
  const [urlOpen, setUrlOpen] = useState(false);
  const [url, setUrl] = useState("");
  // 从对话里收几条：这一页进来时不知道是哪段对话，弹层第一步会让用户挑
  const [sedimentOpen, setSedimentOpen] = useState(false);
  /** 正在预览的资料正文；previewBusy 是"正在读哪一条"，两者独立：
      卡片上要能立刻显示"在读"，而弹层只在拿到正文后才出现（避免空壳闪一下） */
  const [preview, setPreview] = useState<FilePreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);
  const detailRef = useRef<HTMLDivElement | null>(null);
  const previewCloseRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setChunkMap(loadKbChunks()), 0);
    return () => window.clearTimeout(t);
  }, []);

  const active = useMemo(() => kbs.find((k) => k.kb_id === activeId) ?? null, [kbs, activeId]);

  // 库被删掉后详情是空的：手机上要退回列表，否则会停在一张空卡片上（什么都点不了）
  useEffect(() => {
    // 条件回退：库没了就退回列表。状态已是 "list" 时 React 对同值 setState
    // 直接 bail out，不会级联渲染；这是一次性的防御动作，不是派生状态。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (!active) setMobilePane("list");
  }, [active]);

  /** 当前库的切法：这张表记过就用它，没记过才回落到全局默认值 */
  const fallbackParams = useMemo(
    () => ({ size: defaults?.chunk_size ?? 500, overlap: defaults?.chunk_overlap ?? 50 }),
    [defaults]
  );
  const activeParams = (active && chunkMap[active.kb_id]) || fallbackParams;
  const size = activeParams.size;
  const overlap = activeParams.overlap;
  const modeId = nearestProfileId(size, overlap);

  const refresh = useCallback(
    async (select?: string) => {
      try {
        const { kbs: list } = await api.listKbs();
        setKbs(list);
        // 选中项：优先用刚建的，其次保留原选中，最后退回第一个
        setActiveId((prev) => {
          if (select && list.some((k) => k.kb_id === select)) return select;
          if (prev && list.some((k) => k.kb_id === prev)) return prev;
          return list[0]?.kb_id ?? null;
        });
      } catch (e) {
        showToast("error", errMsg(e, "资料库列表读不到，请稍后重试"));
      } finally {
        setLoading(false);
      }
    },
    [showToast],
  );

  // 未登录不发请求：登录前必然是 401，且登录成功后不会自动重来
  useEffect(() => {
    if (!authedId) return;
    // 同 /cet：refresh 首行同步置 loading（骨架屏），拉接口在 await 之后。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh();
    // 收藏库：辅助列表，读不到就当空（不该因为广场接口抽风把整页拖垮）
    api
      .listFavoriteKbs()
      .then((r) => setFavKbs(r.kbs))
      .catch(() => {});
    // 切块默认值：后端是唯一权威，前端不硬编码 500/50
    api
      .defaults()
      .then(setDefaults)
      .catch(() => {
        /* 读不到就用兜底值，不阻断上传 */
      });
  }, [authedId, refresh]);

  /** 清掉"后台收集中"的记录（成功或明确失败时调用） */
  const clearPendingUpload = useCallback(() => {
    setPendingJob(null);
    try {
      window.localStorage.removeItem("kb_pending_upload");
    } catch {
      /* 隐私模式忽略 */
    }
  }, []);

  // 回到页面时把上次收起的后台任务读出来，提供固定的「查看结果」入口
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem("kb_pending_upload");
      if (!raw) return;
      const p = JSON.parse(raw) as { jobId?: string; kbName?: string };
      if (p.jobId) setPendingJob({ jobId: p.jobId, kbName: p.kbName || "资料库" });
    } catch {
      /* 读不到就不显示，不影响主流程 */
    }
  }, []);

  /**
   * 「查看结果」：重新挂到那个 job 上等到终态。
   * 后端 job 持久化在 worker，收起/刷新都不影响它继续跑，所以这里能拿到真实结果；
   * 逐文件失败后端没有明细，warnings 按整体展示，不硬造单份重试。
   */
  const checkPendingJob = useCallback(async () => {
    if (!pendingJob || checkingJob) return;
    setCheckingJob(true);
    try {
      const job = await api.uploadJob(pendingJob.jobId);
      // job 仍在跑：告诉用户再等等，保留入口
      if (job.status === "processing") {
        showToast("info", `「${pendingJob.kbName}」还在后台整理，稍后再点「查看结果」`);
        return;
      }
      if (job.status === "done") {
        const chunks = Number(job.chunks ?? 0);
        clearPendingUpload();
        await refresh();
        showToast("success", `「${pendingJob.kbName}」已收进 ${fmtNum(chunks)} 段，去列表里看`);
      } else if (job.status === "error") {
        clearPendingUpload();
        showToast("error", job.error || "后台整理失败，请重新上传");
      }
    } catch (e) {
      showToast("error", errMsg(e, "暂时查不到结果，请稍后重试"));
    } finally {
      setCheckingJob(false);
    }
  }, [pendingJob, checkingJob, clearPendingUpload, refresh, showToast]);

  /**
   * 窄屏从"把详情滚进视野"改成"推进去"（2026-11-16 P1：资料库改 push）。
   *
   * 原来两栏竖堆时，点了库只能平滑滚到下面那张卡 —— 用户要滑过一整张列表，
   * 返回还得自己往上滚，而且库名在两处同时出现，看着像重复渲染。
   * 现在点库 = 换一屏，返回用详情左上角那个「‹ 我的资料库」。
   * 桌面两栏并排，本来就在眼前，不做任何切换。
   */
  const pickKb = (id: string) => {
    setActiveId(id);
    setConfirmDelKb(null);
    setConfirmDelFile(null);
    if (window.matchMedia(MQ.phone).matches) setMobilePane("detail");
  };

  const create = async () => {
    const name = newName.trim();
    if (!name || busy) return;
    setBusy("create");
    try {
      const r = await api.createKb(name);
      setNewName("");
      setCreating(false);
      await refresh(r.kb_id);
      showToast("success", `建好了「${r.name}」，往里放点资料吧`);
    } catch (e) {
      showToast("error", errMsg(e, "建库失败，请稍后重试"));
    } finally {
      setBusy(null);
    }
  };

  const upload = async (files: FileList | File[] | null) => {
    if (!active || !files) return;
    const arr = Array.from(files);
    if (arr.length === 0) return;
    // ★ 2026-12-03：库可能已经被删了，但页面还停在旧快照上
    //   （用户实测：删库后上传，报 InvalidCollectionException: Collection xxx does not exist，
    //    而且换成别的格式也一样传不上去 —— 因为坏的是库，不是文件）。
    //   这里先确认库还在，不在就提示刷新，而不是把后端的原始异常甩给用户。
    try {
      const fresh = await api.listKbs();
      if (!fresh.kbs.some((k) => k.kb_id === active.kb_id)) {
        showToast("error", "这个资料库已经不存在了，已为你刷新列表，请重新选择要上传的库");
        await refresh();
        return;
      }
    } catch {
      /* 校验本身失败不挡上传：后端还会再兜一层 */
    }
    // 选完当场挡掉格式/单文件大小/总量超限，别等传完 + 建完库才被后端拒绝。
    // 校验失败时保留文件选择框的清空，让用户能立刻重选合规文件。
    const invalid = validateUpload(arr);
    if (invalid) {
      showToast("error", invalid);
      if (fileInput.current) fileInput.current.value = "";
      return;
    }
    setBusy("upload");
    try {
      // P2 异步上传：提交即返回，建库在 worker 后台做；这里轮询到终态。
      // 失败原因由 job.error 带回，用户能看到具体原因而不是泛化文案。
      const submitted = await api.startUpload(active.kb_id, arr, size, overlap);
      // 记住这次 job：收起/刷新后仍能查结果
      try {
        window.localStorage.setItem(
          "kb_pending_upload",
          JSON.stringify({ jobId: submitted.job_id, kbName: active.name }),
        );
        setPendingJob({ jobId: submitted.job_id, kbName: active.name });
      } catch {
        /* 隐私模式写不了 localStorage：本次仍可在内存里查 */
      }
      const ac = new AbortController();
      buildAbort.current = ac;
      const result = await api.pollUploadJob(
        submitted.job_id,
        ({ percent, stage, elapsed }) => setBuild({ percent, stage, elapsed }),
        ac.signal,
      );
      if (result.error) throw new Error(result.error);
      clearPendingUpload();
      await refresh(active.kb_id);
      showToast("success", `收进 ${fmtNum(result.chunks)} 段`);
      // 扫描版 PDF 这类「只转写了少量图、内容可能不全」的提示：留够阅读时间
      for (const w of result.warnings) showToast("info", w, 9000);
    } catch (e) {
      // 用户点了取消：不是错误，告诉他后台还在跑，并留下"查看结果"入口
      if (e instanceof DOMException && e.name === "AbortError") {
        showToast("info", "已收起进度。资料还在后台收，去资料库顶部点「查看结果」就知道好了没");
      } else {
        clearPendingUpload();
        showToast("error", errMsg(e, "上传失败，请稍后重试"));
      }
    } finally {
      buildAbort.current = null;
      setBusy(null);
      setBuild(null);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const removeFile = async (name: string) => {
    if (!active) return;
    setBusy("delete");
    try {
      const r = await api.deleteKbFile(active.kb_id, name);
      setConfirmDelFile(null);
      await refresh(active.kb_id);
      showToast("info", r.removed > 0 ? `已移除「${name}」` : `已移除「${name}」`);
    } catch (e) {
      showToast("error", errMsg(e, "删除失败，请稍后重试"));
    } finally {
      setBusy(null);
    }
  };

  const removeKb = async (id: string) => {
    setBusy("delete");
    try {
      await api.deleteKb(id);
      setConfirmDelKb(null);
      // 删掉的是当前选中的库时，refresh 会自动退回第一个
      await refresh();
      showToast("info", "资料库已删除");
    } catch (e) {
      showToast("error", errMsg(e, "删除失败，请稍后重试"));
    } finally {
      setBusy(null);
    }
  };

  const rebuild = async () => {
    if (!active) return;
    setBusy("rebuild");
    try {
      const r = await api.rebuildKb(active.kb_id, size, overlap);
      await refresh(active.kb_id);
      showToast("success", `重新整理好了，共 ${fmtNum(r.chunks)} 段`);
    } catch (e) {
      showToast("error", errMsg(e, "重新整理失败，请稍后重试"));
    } finally {
      setBusy(null);
    }
  };

  /** 换切法只记下来，不自动重切：重切要重算向量，几秒到几十秒，
   *  用户只是想先选好再动手时不该被卡住。文件卡片下面那行提示会说清这件事。 */
  const pickMode = (id: ChunkProfileId) => {
    if (!active) return;
    const p = profileParams(id);
    const next: KbChunkMap = { ...chunkMap, [active.kb_id]: p };
    setChunkMap(next);
    saveKbChunks(next);
  };

  /** 分享到广场 / 从广场收回 / 改简介。
   *
   *  2026-11-13 广场化：原来这里叫「设为公开」，现在这个动作的结果是
   *  「出现在公开知识库广场上等别人挑」。同一件事，但说「分享」用户才知道
   *  它的结果长什么样。
   *  放开的仍然只有「他人只读检索」：文件清单、上传、删除只有库主能动。
   *  收回立即生效，别人对话里挂着的这个库下一轮就检索不到了。 */
  const shareToPlaza = async () => {
    if (!active || busy) return;
    setBusy("public");
    try {
      await api.setKbPublic(active.kb_id, true, pubDesc.trim(), pubAccess);
      await refresh(active.kb_id);
      // 成功才收起确认条；失败时留着，用户可以直接再点一次
      setConfirmPub(null);
      showToast(
        "success",
        `「${active.name}」已分享到广场，其他用户可以在对话里检索它${
          pubAccess === "download" ? "并下载原件" : "、在线预览（不提供下载）"
        }`,
      );
    } catch (e) {
      showToast("error", errMsg(e, "分享失败，请稍后重试"));
    } finally {
      setBusy(null);
    }
  };

  const withdrawFromPlaza = async () => {
    if (!active || busy) return;
    setBusy("public");
    try {
      await api.setKbPublic(active.kb_id, false);
      await refresh(active.kb_id);
      showToast("success", "已从广场收回：其他用户不再能检索这个库");
    } catch (e) {
      showToast("error", errMsg(e, "收回失败，请稍后重试"));
    } finally {
      setBusy(null);
    }
  };

  const importUrl = async () => {
    if (!active || !url.trim()) return;
    setBusy("import");
    try {
      const r = await api.importUrl(active.kb_id, url.trim(), size, overlap);
      setUrl("");
      setUrlOpen(false);
      await refresh(active.kb_id);
      showToast("success", `已收进「${r.title}」，${fmtNum(r.chunks)} 段`);
    } catch (e) {
      showToast("error", errMsg(e, "这个网址抓不下来，换个页面或稍后再试"));
    } finally {
      setBusy(null);
    }
  };

  /** 看正文：以前这一页只能看到文件名和段数，对话沉淀进来的东西更是连条目都没有。
   *  后端 /file-content 对两种来源都兜得住 —— 有留档读原始文件，没有就从向量片段拼回来。 */
  const openPreview = async (name: string) => {
    if (!active || previewBusy) return;
    setPreviewBusy(name);
    try {
      const data = await api.getFileContent(active.kb_id, name);
      setPreview(data);
    } catch (e) {
      showToast("error", errMsg(e, "这份资料的正文读不出来，可能还没入库完整"));
    } finally {
      setPreviewBusy(null);
    }
  };

  // 预览弹层：Esc 关闭 + 打开时把焦点交给关闭键（键盘用户不至于被关在里面）
  useEffect(() => {
    if (!preview) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPreview(null);
    };
    window.addEventListener("keydown", onKey);
    previewCloseRef.current?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [preview]);

  const files: KbFile[] = active?.files ?? [];
  // 后端接口给出权威白名单；接口暂不可用时用 UPLOAD_ACCEPT 兜底。
  // ★ 2026-11-23：这里原来手写了一份 ['pdf','md','txt','docx',...] 的副本，没有图片，
  //   而且和后端白名单脱钩。改成复用 lib/uploadLimits 的同一份常量 ——
  //   「后端权威 / 接口挂了用本地兜底」仍然是两层，但两层不再各写一份会漂移的清单。
  const exts = defaults?.supported_extensions ?? [...UPLOAD_ACCEPT];

  return (
    <PageShell
      title="资料库"
      // 页头说明退场（2026-11-17）：「课件、笔记、论文都能放进来。」
      // 与「上传文件」按钮说的是同一件事；detail 那句（选中一个库、回答先从这里找依据）
      // 也一并删掉 —— 它讲的是选库之后发生什么，而选库这个动作本身就在左栏。
      // ★ 2026-11-23：上传按钮只在「我的资料库」这一栏出现 —— 公开库是别人的，
      //   这里没有"上传给它"这回事。
      actions={
        tab === "mine" ? (
          <>
            {/* 页头只放"对当前这个库的主操作"。原来这里还有一个「+ 新建」，
                和左栏标题栏那个「新建」是同一件事 —— 同屏两个同级按钮，用户
                第一反应是"这俩有什么区别"，所以库管理统一收进左栏。 */}
            <button
              type="button"
              className="btn btn-primary"
              disabled={!active || busy !== null}
              onClick={() => fileInput.current?.click()}
            >
              <CornIcon name="upload" />
              {busy === "upload" ? "收集中…" : "上传文件"}
            </button>
          </>
        ) : undefined
      }
    >
      {/* 两个 tab 是同一个页面的平级分类（2026-11-23）。
          数据不合并：一边是自己的库（可上传、可删、可分享），一边是别人的只读库。
          切换只换内容区，不换路由 —— 所以不存在"点 tab 像跳了页"。 */}
      <div className="lib-tabs" role="tablist" aria-label="资料库分类">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "mine"}
          className={tab === "mine" ? "is-on" : ""}
          onClick={() => setTab("mine")}
        >
          我的资料库
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "public"}
          className={tab === "public" ? "is-on" : ""}
          onClick={() => setTab("public")}
        >
          公开资料库
        </button>
      </div>

      {tab === "mine" ? (
        <>
      <input
        ref={fileInput}
        type="file"
        multiple
        accept={exts.join(",")}
        style={{ display: "none" }}
        onChange={(e) => void upload(e.target.files)}
      />

      {/* 建库进度：常驻右下角小卡。不做全屏遮罩 —— 建库是后台任务，
          用户可以一边等一边翻页，满屏灰反而更像卡死。 */}
      {build && (
        <BuildProgress
          percent={build.percent}
          stage={build.stage}
          elapsed={build.elapsed}
          onCancel={() => buildAbort.current?.abort()}
        />
      )}

      {/* 收起进度或刷新回来后，后台任务仍可能在跑。留一个固定的「查看结果」入口，
          不用靠数文件猜好了没（真机反馈：收起后回来只看到旧段数，以为没传成功）。 */}
      {!build && pendingJob && (
        <div className="kb-pending" role="status">
          <span className="kb-pending-dot" aria-hidden="true" />
          <span className="kb-pending-text">
            「{pendingJob.kbName}」可能还在后台整理
          </span>
          <button
            type="button"
            className="kb-pending-check"
            onClick={() => void checkPendingJob()}
            disabled={checkingJob}
          >
            {checkingJob ? "查询中…" : "查看结果"}
          </button>
          <button
            type="button"
            className="kb-pending-x"
            onClick={clearPendingUpload}
            aria-label="不再提示这个后台任务"
            title="不计较结果，关闭这条提示"
          >
            ×
          </button>
        </div>
      )}

      {loading ? (
        <div className="card card-pad">
          <SkeletonLines widths={["40%", "100%", "86%"]} />
        </div>
      ) : kbs.length === 0 ? (
        <div className="card kbp-empty">
          <CornIcon name="book" className="h-10 w-10" />
          <b>还没有资料库</b>
          <p>
            建一个库，把这一门课的课件、笔记、往年题放进去 ——
            之后问的时候，回答会先从这里找依据，再补自己的话。
          </p>
          {/* 空态下的新建**必须在这里就地长出输入框**：左侧栏这时根本没渲染
              （kbs.length === 0 走的是这个分支），把 creating 只挂在左栏上，
              用户点「建第一个资料库」会看到毫无反应。 */}
          {creating ? (
            <div className="kbp-newrow" style={{ width: "100%", maxWidth: 380 }}>
              <input
                autoFocus
                value={newName}
                placeholder="给它起个名字，比如「数据结构」"
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void create();
                  if (e.key === "Escape") {
                    setCreating(false);
                    setNewName("");
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!newName.trim() || busy === "create"}
                onClick={() => void create()}
              >
                建
              </button>
            </div>
          ) : (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreating(true)}>
              建第一个资料库
            </button>
          )}
        </div>
      ) : (
        <div className={mobilePane === "detail" ? "kbp kbp--detail" : "kbp"}>
          {/* ---------- 左：库列表 ---------- */}
          <aside className="card kbp-side">
            <div className="kbp-side-head">
              <span className="t">全部资料库</span>
              <button type="button" className="kbp-new" onClick={() => setCreating((v) => !v)}>
                <CornIcon name="plus" />
                新建
              </button>
            </div>

            {creating && (
              <div className="kbp-newrow">
                <input
                  autoFocus
                  value={newName}
                  placeholder="给它起个名字，比如「数据结构」"
                  onChange={(e) => setNewName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void create();
                    if (e.key === "Escape") {
                      setCreating(false);
                      setNewName("");
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={!newName.trim() || busy === "create"}
                  onClick={() => void create()}
                >
                  建
                </button>
              </div>
            )}

            {kbs.map((k) => (
              <button
                key={k.kb_id}
                type="button"
                className="kbp-item"
                aria-current={k.kb_id === activeId ? "true" : undefined}
                onClick={() => pickKb(k.kb_id)}
              >
                <CornIcon name="book" className="ico" />
                <span className="nm">
                  <b title={k.name}>{k.name}</b>
                  <span>
                    {k.files.length} 份资料 · {fmtNum(k.chunks)} 段
                    {k.public && <em className="kbp-pub">公开</em>}
                  </span>
                </span>
              </button>
            ))}

            {/* 收藏的公开库：不是自己的库，所以只能"去查看"，不能在这里编辑。
                单独一组而不是混进上面的列表 —— 上面的每一行都能传文件、能删，
                混在一起用户会以为收藏的库也能改。 */}
            {favKbs.length > 0 && (
              <div className="kbp-favs">
                <p className="kbp-favs-head">
                  收藏的公开库
                  <span>{favKbs.length}</span>
                </p>
                {favKbs.map((k) => (
                  <Link key={k.kb_id} href={`/library/${encodeURIComponent(k.kb_id)}`} className="kbp-fav">
                    <CornIcon name="star" className="ico" />
                    <span className="nm">
                      <b title={k.name}>{k.name}</b>
                      <span>
                        {/* 来源与作者：官方库由后端拼成「官方课程库」，同学的是「某某 的库」 */}
                        来源{k.source}
                        {k.at > 0 && ` · ${fmtWhen(k.at)}上传`}
                      </span>
                    </span>
                  </Link>
                ))}
                <Link href="/library" className="kbp-fav-more">
                  去广场挑更多
                  <CornIcon name="arrow" className="ico" />
                </Link>
              </div>
            )}
          </aside>

          {/* ---------- 右：当前库 ---------- */}
          <section className="card kbp-main" ref={detailRef}>
            {active ? (
              <>
                {/* 手机上是"推进去"的一屏，不是堆在列表下面的一段：
                    左上角给一个返回，回到全部资料库。桌面端两栏并排，这个按钮不显示。 */}
                <button
                  type="button"
                  className="kbp-back"
                  onClick={() => setMobilePane("list")}
                  aria-label="返回全部资料库"
                >
                  <CornIcon name="back" className="ico" />
                  全部资料库
                </button>
                <div className="kbp-main-head">
                  <div style={{ minWidth: 0 }}>
                    <h3 className="kbp-title">{active.name}</h3>
                    <p className="kbp-sub">
                      {files.length} 份资料 · 切成 {fmtNum(active.chunks)} 段
                    </p>
                  </div>
                  <div className="kbp-acts">
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={busy !== null}
                      title={
                        active.public
                          ? "从广场收回：其他用户将不能再检索这个库"
                          : "分享后其他登录用户可以在广场上看到并在对话里检索它（只读）；文件清单与修改仍只有你能做"
                      }
                      onClick={() => {
                        // 分享要先过确认条（分享=把库交出去）；收回是止损，直接执行
                        if (active.public) {
                          void withdrawFromPlaza();
                        } else {
                          setPubDesc(active.public_desc ?? "");
                          setPubAccess(active.public_access ?? "preview");
                          setConfirmPub(active.kb_id);
                        }
                      }}
                    >
                      <CornIcon name="globe" />
                      {busy === "public" ? "处理中…" : active.public ? "从广场收回" : "分享到广场"}
                    </button>
                    {active.public && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={busy !== null}
                        title="改广场卡片上那句简介，不影响谁能检索"
                        onClick={() => {
                          setPubDesc(active.public_desc ?? "");
                          setPubAccess(active.public_access ?? "preview");
                          setConfirmPub(active.kb_id);
                        }}
                      >
                        <CornIcon name="pencil" />
                        改简介
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={busy !== null || files.length === 0}
                      title="按当前读法把整个库重新切一遍（要重新算向量，会慢一点）"
                      onClick={() => void rebuild()}
                    >
                      <CornIcon name="refresh" />
                      {busy === "rebuild" ? "整理中…" : "重新整理"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm kbp-del"
                      onClick={() => setConfirmDelKb(active.kb_id)}
                    >
                      <CornIcon name="trash" />
                      删除
                    </button>
                  </div>
                </div>

                {confirmPub === active.kb_id && (
                  <div className="kbp-confirm kbp-confirm-info">
                    <span>
                      {active.public
                        ? `改一下「${active.name}」在广场上的简介。改简介不影响谁能检索它。`
                        : `分享「${active.name}」到广场？其他登录用户都能在对话里检索这 ${files.length} 份资料，
                           也能点进去看清单。上传和删除仍然只有你能做，随时可以收回。`}
                    </span>
                    <label className="kbp-pub-desc" htmlFor="kbp-pub-desc">
                      <span>一句话简介（选填）</span>
                      <textarea
                        id="kbp-pub-desc"
                        value={pubDesc}
                        maxLength={200}
                        rows={2}
                        placeholder="例：考研数学一，近十年真题按章节整理，含错题标注"
                        onChange={(e) => setPubDesc(e.target.value)}
                      />
                      <em>{pubDesc.length}/200</em>
                    </label>
                    <div className="kbp-access">
                      <span>别人能做什么</span>
                      <div className="kbp-access-pick" role="radiogroup" aria-label="访问方式">
                        <button
                          type="button"
                          role="radio"
                          aria-checked={pubAccess === "preview"}
                          className={"kbp-access-opt" + (pubAccess === "preview" ? " on" : "")}
                          onClick={() => setPubAccess("preview")}
                        >
                          仅观看<span>能看清单和预览，不能下载</span>
                        </button>
                        <button
                          type="button"
                          role="radio"
                          aria-checked={pubAccess === "download"}
                          className={"kbp-access-opt" + (pubAccess === "download" ? " on" : "")}
                          onClick={() => setPubAccess("download")}
                        >
                          可以下载<span>还能把原件存到本地</span>
                        </button>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={busy === "public"}
                      onClick={() => void shareToPlaza()}
                    >
                      {busy === "public" ? "处理中…" : active.public ? "保存设置" : "确认分享"}
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirmPub(null)}>
                      {active.public ? "取消" : "先不分享"}
                    </button>
                  </div>
                )}

                {confirmDelKb === active.kb_id && (
                  <div className="kbp-confirm">
                    <span>删掉「{active.name}」连同里面的 {files.length} 份资料？这一步不可撤销。</span>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={busy === "delete"}
                      onClick={() => void removeKb(active.kb_id)}
                    >
                      确认删除
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirmDelKb(null)}>
                      先留着
                    </button>
                  </div>
                )}

                {/* 上传区：可点可拖。限制写在下面一行，并给出出路 */}
                {/* 这份资料怎么切。原先这个选项只在首页右栏的小面板里有，
                    用户从「知识库」进来就找不到了 —— 而设置页恰好写着"在资料库里给每个库单独选"。
                    三档用的是同一套 lib/chunkProfiles，改的是同一个本地映射。 */}
                <div className="kbp-read">
                  <span className="kbp-read-l">怎么切</span>
                  <div className="kbp-read-seg" role="group" aria-label="这份资料怎么切">
                    {CHUNK_PROFILES.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        aria-pressed={modeId === p.id}
                        title={`${p.examples} — ${p.benefit}`}
                        onClick={() => pickMode(p.id)}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                  <span className="kbp-read-n">每段约 {size} 字</span>
                  {files.length > 0 && (
                    <span className="kbp-read-tip">换了记得点「重新整理」</span>
                  )}
                </div>

                <label
                  className={`kbp-drop${dragging ? " drag" : ""}`}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragging(true);
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragging(false);
                    void upload(e.dataTransfer.files);
                  }}
                >
                  <CornIcon name="upload" />
                  <span>
                    {busy === "upload" ? "正在上传并整理…" : "上传文件，或把文件拖到这里"}
                    <small>
                      {busy === "upload"
                        ? "正在解析文档、生成向量，这一步较慢，请勿重复点击或关闭页面"
                        : `支持 ${exts.join(" / ")}；Word、PPT 和图片里的字读不出来 —— 先把它们另存为 PDF 再放进来。`}
                    </small>
                  </span>
                  <input
                    type="file"
                    multiple
                    accept={exts.join(",")}
                    style={{ display: "none" }}
                    disabled={busy !== null}
                    onChange={(e) => void upload(e.target.files)}
                  />
                </label>

                {/* 网址入库：走的是同一个库的 import-url，不影响本地上传 */}
                <div style={{ marginTop: 10 }}>
                  {urlOpen ? (
                    <div className="kbp-newrow" style={{ padding: 0 }}>
                      <input
                        autoFocus
                        value={url}
                        placeholder="粘贴一个网页地址，比如某篇博客或文档页"
                        onChange={(e) => setUrl(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") void importUrl();
                          if (e.key === "Escape") setUrlOpen(false);
                        }}
                      />
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={!url.trim() || busy === "import"}
                        onClick={() => void importUrl()}
                      >
                        {busy === "import" ? "抓取中…" : "收进来"}
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="kbp-url"
                      onClick={() => setUrlOpen(true)}
                    >
                      <CornIcon name="link" />
                      或者从一个网址收进来
                    </button>
                  )}
                  {/* 第二个入料口：从对话里挑几条。跟上面那条并列而不是另起一块，
                      因为用户在这一片的心智就是「往这个库再放点东西」。
                      display:flex 是因为 .kbp-url 本身是 inline-flex，
                      两个 inline 元素会挤在同一行。 */}
                  <button
                    type="button"
                    className="kbp-url"
                    style={{ display: "flex" }}
                    onClick={() => setSedimentOpen(true)}
                  >
                    <CornIcon name="plus" />
                    或者从对话里收几条
                  </button>
                </div>

                {files.length === 0 ? (
                  <p className="kbp-hint">
                    这个库还是空的 —— 放一份课件或笔记进来，里面第一段话就能被问到。
                  </p>
                ) : (
                  <div className="kbp-files">
                    {files.map((f) => {
                      const fromDialogue = f.origin === "dialogue";
                      return (
                        <div
                          className="kbp-file"
                          key={f.name}
                          role="button"
                          tabIndex={0}
                          aria-label={`查看 ${f.name}`}
                          onClick={() => void openPreview(f.name)}
                          onKeyDown={(e) => {
                            if (e.key !== "Enter" && e.key !== " ") return;
                            e.preventDefault();
                            void openPreview(f.name);
                          }}
                        >
                          <span
                            className="kbp-ext"
                            data-kind={fromDialogue ? "dialogue" : kindOf(f.name)}
                          >
                            {fromDialogue ? "对话" : extOf(f.name)}
                          </span>
                          <div className="fn" title={f.name}>
                            {f.name}
                          </div>
                          <div className="fm">
                            {previewBusy === f.name
                              ? "正在读…"
                              : f.chunks != null
                                ? `${fmtNum(f.chunks)} 段`
                                : "已入库"}
                            {f.added_at ? ` · ${fmtWhen(f.added_at)}` : ""}
                            {f.origin === "web" ? " · 来自网页" : ""}
                            {fromDialogue ? " · 来自对话" : ""}
                          </div>
                          {confirmDelFile === f.name ? (
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              style={{ marginTop: 8 }}
                              disabled={busy === "delete"}
                              onClick={(e) => {
                                e.stopPropagation();
                                void removeFile(f.name);
                              }}
                            >
                              确认删掉
                            </button>
                          ) : (
                            <button
                              type="button"
                              className="x"
                              aria-label={`删除 ${f.name}`}
                              title={`删除 ${f.name}`}
                              onClick={(e) => {
                                // 卡片本身是"看正文"，删除不能连带触发它
                                e.stopPropagation();
                                setConfirmDelFile(f.name);
                              }}
                            >
                              <CornIcon name="close" />
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            ) : (
              <div className="kbp-empty">
                <b>左边挑一个库</b>
                <p>选中之后，这里会列出它装了什么、每份资料被切成了几段。</p>
              </div>
            )}
          </section>
        </div>
      )}

      {sedimentOpen && (
        <SedimentModal
          defaultKbId={activeId}
          onClose={() => setSedimentOpen(false)}
          onImported={(kbId) => {
            // 存进了别的库就顺手切过去 —— 用户刚决定把东西放那儿，
            // 结果界面还停在原来的库上，会以为没生效
            void refresh(kbId);
            const name = kbs.find((k) => k.kb_id === kbId)?.name ?? "资料库";
            showToast("success", `已存进「${name}」`);
          }}
        />
      )}

      {preview && (
        <div className="kbp-prev-mask" onClick={() => setPreview(null)}>
          <div
            className="kbp-prev"
            role="dialog"
            aria-modal="true"
            aria-label={`${preview.name} 正文`}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="kbp-prev-head">
              <div>
                <div className="kbp-prev-t">{preview.name}</div>
                <div className="kbp-prev-m">
                  {preview.origin === "chunks" ? "从库里的片段拼回来的正文" : "库内留档的原文"}
                  {preview.truncated ? " · 只显示前 3 万字" : ""}
                </div>
              </div>
              <button
                type="button"
                ref={previewCloseRef}
                className="kbp-prev-x"
                aria-label="关闭预览"
                onClick={() => setPreview(null)}
              >
                <CornIcon name="close" />
              </button>
            </div>
            <div className="kbp-prev-body">{preview.content}</div>
          </div>
        </div>
      )}
        </>
      ) : (
        <PlazaPane embedded />
      )}

      <ToastHost toasts={toasts} />
    </PageShell>
  );
}
