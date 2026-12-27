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
import AnnounceSlot from "@/components/announce/AnnounceSlot";
import NavIcon from "@/components/NavIcon";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import BuildProgress from "@/components/console/BuildProgress";
import PageShell from "@/components/console/PageShell";
import CornIcon from "@/components/CornIcon";
import { preparePage } from "@/lib/pageQuestion";
import FilePreviewModal from "@/components/FilePreviewModal";
import { useLibraryPins } from "@/lib/libraryPins";
import LibraryPicker from "@/components/knowledge/LibraryPicker";
import UploadFilesDialog from "@/components/knowledge/UploadFilesDialog";
import TemplatePickerDialog from "@/components/knowledge/TemplatePickerDialog";
import KbCover from "@/components/knowledge/KbCover";
import { findCourseTemplate } from "@/lib/kbCover";
import InputToolsMenu from "@/components/chat/InputToolsMenu";
import SedimentModal from "@/components/chat/SedimentModal";
import PlazaPane from "@/components/library/PlazaPane";
import { SkeletonLines, ToastHost } from "@/components/console/ui";

import { api } from "@/lib/api";
import { useRouter } from "next/navigation";
import { useChatStore } from "@/components/shell/ChatProvider";
import { useAuth } from "@/lib/hooks/useAuth";
import { useToast } from "@/lib/hooks/useToast";
import { fmtNum, fmtWhen } from "@/lib/time";
import { CHUNK_PROFILES, nearestProfileId, profileParams, type ChunkProfileId } from "@/lib/chunkProfiles";
import { loadKbChunks, saveKbChunks, type KbChunkMap } from "@/lib/kbChunkPrefs";
import { UPLOAD_ACCEPT, validateUpload } from "@/lib/uploadLimits";
import type { AccessMode, Defaults, FavoriteKbInfo, KbFile, KbInfo } from "@/lib/types";

/** 文件类型标：只区分"读得出来的三类 + 其它"，不追求完整 MIME */
function kindOf(name: string): "pdf" | "doc" | "slides" | "text" | "other" {
  const ext = (name.split(".").pop() ?? "").toLowerCase();
  if (ext === "ppt" || ext === "pptx") return "slides";
  if (ext === "pdf") return "pdf";
  if (ext === "doc" || ext === "docx") return "doc";
  if (ext === "md" || ext === "markdown" || ext === "txt") return "text";
  return "other";
}

function extOf(name: string): string {
  const ext = (name.split(".").pop() ?? "").toLowerCase();
  return ext && ext !== name.toLowerCase() ? ext.slice(0, 4).toUpperCase() : "FILE";
}

function libraryUpdate(files: KbFile[]) {
  const latest = files.reduce((max, f) => Math.max(max, f.added_at ?? 0), 0);
  return latest ? fmtWhen(latest) + " 更新" : "";
}

const errMsg = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

export default function KnowledgePage() {
  const auth = useAuth();
  const router = useRouter();
  const { setSessions, sending, kbNames, setKbNames } = useChatStore();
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

  const [pickerOpen, setPickerOpen] = useState(false);
  const [fileQuery, setFileQuery] = useState("");
  const [fileOrder, setFileOrder] = useState("recent");
  const [space,setSpace] = useState<{used:number;limit:number|null}>();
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
  const { pins, ordered, save } = useLibraryPins(authedId, kbs);
  const openedFor = useRef<string | null>(null);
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
  const renameDialog = useRef<HTMLDialogElement>(null);
  const [renaming, setRenaming] = useState<KbInfo | null>(null);
  const [draft, setDraft] = useState("");
  const [renameError, setRenameError] = useState("");
  const duplicate = kbs.some(k => k.kb_id !== renaming?.kb_id && k.name.trim() === draft.trim());
  function startRename(k: KbInfo) {
    setRenaming(k);
    setDraft(k.name);
    setRenameError("");
  }
  useEffect(() => {
    if (!renaming) return;
    const dialog = renameDialog.current;
    dialog?.showModal();
    dialog?.querySelector("input")?.select();
  }, [renaming]);
  async function renameLibrary() {
    if (!renaming || busy || duplicate || !draft.trim() || draft.trim() === renaming.name) return;
    setBusy("rename");
    try {
      const { kb_id, name } = await api.renameKb(renaming.kb_id, draft.trim());
      setKbs(list => list.map(k => k.kb_id === kb_id ? { ...k, name } : k));
      setKbNames({ ...kbNames, [kb_id]: name });
      renameDialog.current?.close();
      showToast("success", `已改名为「${name}」`);
    } catch (e) {
      setRenameError(errMsg(e, "保存失败，请重试"));
    } finally {
      setBusy(null);
    }
  }
  /** 新建资料库弹层（课程模板 + 自定义命名） */
  const [tplOpen, setTplOpen] = useState(false);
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
  const [uploadOpen, setUploadOpen] = useState(false);
  /** 每个库上次用的切法（kb_id → 参数）。后端不记这件事，存在本地，
      和首页资料库面板共用同一份 baomi.kbChunk.v1 —— 两个入口改的是同一件事，
      不能各存一套。 */
  const [chunkMap, setChunkMap] = useState<KbChunkMap>({});
  const [urlOpen, setUrlOpen] = useState(false);
  const [url, setUrl] = useState("");
  // 从对话里收几条：这一页进来时不知道是哪段对话，弹层第一步会让用户挑
  const [sedimentOpen, setSedimentOpen] = useState(false);
  const [preview, setPreview] = useState<{kbId:string;name:string} | null>(null);
  const detailRef = useRef<HTMLDivElement | null>(null);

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

  const refresh = useCallback(
    async (select?: string) => {
      try {
        const { kbs: list, storage } = await api.listKbs();
        setSpace(storage);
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

  // 已完成的任务无需重复显示“可能还在整理”，先向现有接口确认状态。
  useEffect(() => {
    if (!authedId) return;
    let alive = true;
    try {
      const raw = window.localStorage.getItem("kb_pending_upload");
      const saved = raw ? JSON.parse(raw) as {jobId?:string; kbName?:string} : null;
      if (!saved?.jobId) return;
      const pending = {jobId:saved.jobId, kbName:saved.kbName || "资料库"};
      void api.uploadJob(pending.jobId).then(job => {
        if (!alive) return;
        if (job.status === "done") {
          window.localStorage.removeItem("kb_pending_upload");
          return;
        }
        setPendingJob(pending);
      }).catch(error => {
        if (!alive) return;
        if ((error as {status?:number}).status === 404) window.localStorage.removeItem("kb_pending_upload");
        else setPendingJob(pending);
      });
    } catch { /* 本地记录损坏时不影响资料管理。 */ }
    return () => {alive = false;};
  }, [authedId]);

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
    setFileQuery("");
    setConfirmDelKb(null);
    setConfirmDelFile(null);
    if (window.matchMedia("(max-width: 900px)").matches) setMobilePane("detail");
  };

  // 对话入口只在首次加载时定位。后续刷新、换库、置顶都不重新抢走焦点。
  useEffect(() => {
    if (!authedId || loading || openedFor.current === authedId) return;
    const id = new URLSearchParams(window.location.search).get("kb");
    if (!id || kbs.some(k => k.kb_id === id)) {
      openedFor.current = authedId;
      if (id) pickKb(id);
      else if (pins.length) setActiveId(pins[0]);
      return;
    }
    let stale = false;
    // 只读公开库不能进入本人的管理面板。
    api.listPublicKbs().then(({kbs: available}) => {
      if (stale) return;
      openedFor.current = authedId;
      if (available.some(k => k.kb_id === id)) router.replace("/library/" + encodeURIComponent(id));
      else showToast("info", "该资料库已删除或无法访问，请选择其他资料库");
    }).catch(() => {
      if (!stale) showToast("error", "暂时无法打开指定资料库");
    });
    return () => { stale = true; };
  }, [authedId, loading, kbs, pins, router, showToast]);

  /** 用给定名字建库：模板课名或自定义库名都走这里，封面按库名自动生成 */
  const createNamed = async (raw: string): Promise<boolean> => {
    const name = raw.trim();
    if (!name || busy) return false;
    setBusy("create");
    try {
      const r = await api.createKb(name);
      await refresh(r.kb_id);
      showToast("success", `建好了「${r.name}」，往里放点资料吧`);
      return true;
    } catch (e) {
      showToast("error", errMsg(e, "建库失败，请稍后重试"));
      return false;
    } finally {
      setBusy(null);
    }
  };

  /** 新建关联此库的对话：详情头按钮与手机底部「选资料提问」共用 */
  const askWithActive = async (file?:File, prompt?:string) => {
    if (!active) return;
    setBusy("ask");
    try {
      const conv = await api.createSession("新对话", active.kb_id);
      if (file && prompt && authedId) preparePage(authedId,conv.id,file,prompt);
      setSessions(prev => [conv, ...prev.filter(item => item.id !== conv.id)]);
      router.push("/?sid=" + encodeURIComponent(conv.id) + "&fromKb=1&kbname=" + encodeURIComponent(active.name));
    } catch (e) {
      setBusy(null);
      showToast("error", errMsg(e, "暂时无法打开对话，请重试"));
    }
  };

  const upload = async (files: FileList | File[] | null, targetId = active?.kb_id) => {
    const target = kbs.find((library) => library.kb_id === targetId);
    if (!target || !files) return;
    const arr = Array.from(files);
    if (arr.length === 0) return;
    // ★ 2026-12-03：库可能已经被删了，但页面还停在旧快照上
    //   （用户实测：删库后上传，报 InvalidCollectionException: Collection xxx does not exist，
    //    而且换成别的格式也一样传不上去 —— 因为坏的是库，不是文件）。
    //   这里先确认库还在，不在就提示刷新，而不是把后端的原始异常甩给用户。
    try {
      const fresh = await api.listKbs();
      if (!fresh.kbs.some((k) => k.kb_id === target.kb_id)) {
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
      return;
    }
    const targetParams = chunkMap[target.kb_id] || fallbackParams;
    setBusy("upload");
    try {
      // P2 异步上传：提交即返回，建库在 worker 后台做；这里轮询到终态。
      // 失败原因由 job.error 带回，用户能看到具体原因而不是泛化文案。
      const submitted = await api.startUpload(target.kb_id, arr, targetParams.size, targetParams.overlap);
      // 记住这次 job：收起/刷新后仍能查结果
      try {
        window.localStorage.setItem(
          "kb_pending_upload",
          JSON.stringify({ jobId: submitted.job_id, kbName: target.name }),
        );
        setPendingJob({ jobId: submitted.job_id, kbName: target.name });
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
      await refresh(target.kb_id);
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
  const pickMode = (id: ChunkProfileId, libraryId = active?.kb_id) => {
    if (!libraryId) return;
    const p = profileParams(id);
    const next: KbChunkMap = { ...chunkMap, [libraryId]: p };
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
  const openPreview = (name: string) => { if (active) setPreview({kbId:active.kb_id,name}); };

  const files: KbFile[] = active?.files ?? [];
  const featured = ordered.slice(0, 3);
  /** 最近添加：跨库取最新 3 份资料（手机资料库列表下方） */
  const recentFiles = kbs
    .flatMap((k) => k.files.map((f) => ({ ...f, kb_id: k.kb_id, kb_name: k.name })))
    .sort((a, b) => (b.added_at ?? 0) - (a.added_at ?? 0))
    .slice(0, 3);
  const shownFiles = files.filter(f => f.name.toLocaleLowerCase().includes(fileQuery.trim().toLocaleLowerCase())).slice()
    .sort((a,b) => fileOrder === "name" ? a.name.localeCompare(b.name,"zh-CN") : (b.added_at ?? 0) - (a.added_at ?? 0));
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
            {/* 手机页头：搜索资料库 + 新建（对齐设计稿的两个圆形图标钮） */}
            <button type="button" className="lib-head-ico" aria-label="搜索资料库" title="选择资料库" onClick={() => setPickerOpen(true)}>
              <CornIcon name="search" />
            </button>
            <button type="button" className="lib-head-ico lib-head-add" aria-label="新建资料库" title="从课程模板新建资料库" onClick={() => setTplOpen(true)}>
              <CornIcon name="plus" />
            </button>
          </>
        ) : undefined
      }
    >
      {/* 两个 tab 是同一个页面的平级分类（2026-11-23）。
          数据不合并：一边是自己的库（可上传、可删、可分享），一边是别人的只读库。
          切换只换内容区，不换路由 —— 所以不存在"点 tab 像跳了页"。 */}
      <AnnounceSlot />
      <div className="library-bar">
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
        {tab === "mine" && kbs.length > 0 && <div className="library-actions">
          <button type="button" className="zs-all-libraries" aria-haspopup="dialog" onClick={() => setPickerOpen(true)}>
            <CornIcon name="search"/>全部资料库 · {kbs.length}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => setTplOpen(true)}><CornIcon name="plus"/>新建资料库</button>
        </div>}
      </div>


      {tab === "mine" ? (
        <>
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
          <NavIcon name="book" size={40} />
          <b>还没有资料库</b>
          <p>
            建一个库，把这一门课的课件、笔记、往年题放进去 ——
            之后问的时候，回答会先从这里找依据，再补自己的话。
          </p>
          {/* 空态下的新建直接打开课程模板弹层（68 个课程模板 + 自定义命名） */}
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setTplOpen(true)}>
            从课程模板建第一个资料库
          </button>
        </div>
      ) : (
        <div className={mobilePane === "detail" ? "kbp zs-library-layout kbp--detail" : "kbp zs-library-layout"}>
          {/* ---------- 左：库列表 ---------- */}
          <aside className="card kbp-side">
            <div className="kbp-side-label">我的资料
              <button type="button" aria-haspopup="dialog" onClick={() => setPickerOpen(true)}>全部资料库 · {kbs.length} ›</button>
            </div>
            <div className="kbp-list">
              {featured.map((k) => (
                <button
                  key={k.kb_id}
                  type="button"
                  className="kbp-item zs-course"
                  aria-current={k.kb_id === activeId ? "true" : undefined}
                  onClick={() => pickKb(k.kb_id)}
                >
                  <KbCover name={k.name} className="kbp-cover" />
                  <span className="nm">
                    <b title={k.name}>{k.name}</b>
                    <span>
                      {pins.includes(k.kb_id) && <strong className="kb-pin-tag">置顶</strong>}{k.files.length} 份资料
                      {k.public && <em className="kbp-pub">公开</em>}
                    </span>
                  </span>
                  <small className="library-updated">{libraryUpdate(k.files)}</small>
                  <svg className="kbp-chev" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>
                </button>
              ))}

            </div>

            {/* 手机资料库列表下方：最近添加（跨库最新 3 份） */}
            {recentFiles.length > 0 && (
              <div className="kbp-recent">
                <div className="kbp-recent-head">
                  <h3>最近添加</h3>
                  <span>{recentFiles.length} 份最新资料</span>
                </div>
                {recentFiles.map((f) => (
                  <button key={`${f.kb_id}:${f.name}`} type="button" className="kbp-recent-row" onClick={() => { pickKb(f.kb_id); setPreview({kbId:f.kb_id,name:f.name}); }}>
                    <i className="kbp-recent-ext" data-kind={kindOf(f.name)}>{extOf(f.name)}</i>
                    <span>
                      <b title={f.name}>{f.name}</b>
                      <small>{f.kb_name} · {f.added_at ? fmtWhen(f.added_at) : "时间未记录"}</small>
                    </span>
                  </button>
                ))}
              </div>
            )}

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
                  <div className="kbp-main-id">
                    <KbCover name={active.name} className="kbp-main-cover" />
                    <div style={{ minWidth: 0 }}>
                      <div className="kb-title-edit">
                        <h3 className="kbp-title">{active.name}</h3>
                        <button type="button" title="重命名资料库" aria-label="重命名资料库"
                          disabled={!!busy} onClick={() => startRename(active)}><CornIcon name="pencil"/></button>
                      </div>
                      <p className="kbp-sub">
                        {files.length} 份资料
                        {findCourseTemplate(active.name) ? ` · 套用「${active.name}」课程模板` : ""}
                      </p>
                    </div>
                  </div>
                  <div className="kbp-acts">
                    <button type="button" className="btn btn-sm lib-head-upload" disabled={busy !== null}
                      onClick={() => setUploadOpen(true)}><CornIcon name="upload"/>上传文件</button>
                    <button className="btn btn-primary btn-sm" type="button"
                      disabled={busy !== null || sending || !active.chunks}
                      title={sending ? "请等本轮回答结束" : !active.chunks ? "请先添加可检索的资料" : "新建关联此库的对话"}
                      onClick={() => void askWithActive()}>基于资料提问</button>
                    <InputToolsMenu label="资料库操作">
                    <button type="button" className="btn btn-ghost btn-sm" disabled={!!busy}
                      onClick={() => startRename(active)}><CornIcon name="pencil"/>重命名</button>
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
                    </InputToolsMenu>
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

                {urlOpen && (
                  <div className="kbp-newrow zs-url-import">
                    <input
                      autoFocus
                      aria-label="网页地址"
                      type="url"
                      value={url}
                      placeholder="网页地址"
                      onChange={(e) => setUrl(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") void importUrl();
                        if (e.key === "Escape") setUrlOpen(false);
                      }}
                    />
                    <button type="button" className="btn btn-primary btn-sm" disabled={!url.trim() || busy === "import"} onClick={() => void importUrl()}>
                      {busy === "import" ? "导入中…" : "导入"}
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setUrlOpen(false)}>取消</button>
                  </div>
                )}
                <UploadFilesDialog
                  open={uploadOpen}
                  libraries={kbs}
                  initialLibraryId={active?.kb_id ?? null}
                  accept={(defaults?.supported_extensions ?? [...UPLOAD_ACCEPT]).join(",")}
                  busy={busy !== null}
                  onClose={() => setUploadOpen(false)}
                  onUpload={(selectedFiles, targetId) => {
                    const invalid = validateUpload(selectedFiles);
                    if (invalid) {
                      showToast("error", invalid);
                      return;
                    }
                    setUploadOpen(false);
                    void upload(selectedFiles, targetId);
                  }}
                  onImportUrl={(targetId) => { setActiveId(targetId); setUploadOpen(false); setUrlOpen(true); }}
                  onImportConversation={(targetId) => { setActiveId(targetId); setUploadOpen(false); setSedimentOpen(true); }}
                  organize={(targetId) => {
                    const targetParams = chunkMap[targetId] || fallbackParams;
                    const targetMode = nearestProfileId(targetParams.size, targetParams.overlap);
                    const targetHasFiles = kbs.find((library) => library.kb_id === targetId)?.files.length ?? 0;
                    return (
                      <details className="zs-upload-organize" open>
                        <summary>整理方式 <span>每段约 {targetParams.size} 字</span></summary>
                        <div className="kbp-read-seg" role="group" aria-label="资料整理方式">
                          {CHUNK_PROFILES.map((profile) => (
                            <button key={profile.id} type="button" aria-pressed={targetMode === profile.id} onClick={() => pickMode(profile.id, targetId)}>
                              {profile.label}
                            </button>
                          ))}
                        </div>
                        {targetHasFiles > 0 && <small>更改后可在资料库操作中重新整理</small>}
                      </details>
                    );
                  }}
                />
                <div className="zs-file-toolbar">
                  <label><CornIcon name="search"/><input type="search" aria-label="搜索库内文件" placeholder="搜索库内文件" value={fileQuery} onChange={e => setFileQuery(e.target.value)}/></label>
                  <label className="zs-file-sort">排序<select aria-label="文件排序" value={fileOrder} onChange={e => setFileOrder(e.target.value)}><option value="recent">最近添加</option><option value="name">文件名称</option></select></label>
                </div>
                {files.length === 0 ? <p className="kbp-hint">这个资料库还没有文件，上传课件或笔记后即可开始学习。</p> :
                  <div className="zs-file-table-wrap"><table className="zs-file-table">
                    <thead><tr><th>文件名</th><th>文件类型</th><th>状态</th><th>添加时间</th><th><span className="sr-only">文件操作</span></th></tr></thead>
                    <tbody>{shownFiles.map(f => <tr key={f.name}>
                      <td><button className="zs-file-name" onClick={() => void openPreview(f.name)} title={f.name}>
                        <i className="zs-file-icon" data-kind={kindOf(f.name)}>{f.origin === "dialogue" ? "对话" : extOf(f.name)}</i>
                        <span>{f.name}<small className="zs-file-origin">{f.origin === "web" ? "来自网页" : f.origin === "dialogue" ? "来自对话" : "上传文件"}</small><small className="zs-file-mobile-meta">{f.origin === "web" ? "网页" : f.origin === "dialogue" ? "对话" : extOf(f.name)}{f.added_at ? ` · ${fmtWhen(f.added_at)}` : ""}</small></span>
                      </button></td>
                      <td className="zs-file-type">{f.origin === "web" ? "网页" : f.origin === "dialogue" ? "对话" : ({doc:"Word 文档",slides:"演示文稿",pdf:"PDF 文档",text:"文本",other:extOf(f.name)})[kindOf(f.name)]}</td>
                      <td className="zs-file-state" data-ready={f.chunks !== 0}>{f.chunks === 0 ? "未识别到正文" : "已收录"}</td>
                      <td className="zs-file-date">{f.added_at ? fmtWhen(f.added_at) : "时间未记录"}</td>
                      <td className="zs-file-actions">{confirmDelFile === f.name ? <div>
                        <button className="btn btn-danger btn-sm" disabled={busy === "delete"} onClick={() => void removeFile(f.name)}>确认删除</button>
                        <button className="btn btn-ghost btn-sm" onClick={() => setConfirmDelFile(null)}>取消</button>
                      </div> : <details><summary aria-label={`文件操作：${f.name}`}><svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/></svg></summary><button onClick={() => setConfirmDelFile(f.name)}>删除文件</button></details>}</td>
                    </tr>)}</tbody>
                  </table>{!shownFiles.length && <p className="zs-file-empty">没有找到“{fileQuery}”，换个文件名试试。</p>}
                  <p className="zs-file-count">{fileQuery ? `找到 ${shownFiles.length} / ${files.length} 份资料` : `共 ${files.length} 份资料`}{space && <span> · 全部资料已用 {(space.used / 1048576).toFixed(1)} MB{space.limit ? ` / ${space.limit / 1048576} MB` : ""}</span>}</p></div>}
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

      {/* 手机资料库底部主操作条（桌面隐藏）：上传文件 / 选资料提问 */}
      {kbs.length > 0 && (
        <div className={"kbp-mobile-actions" + (mobilePane === "detail" ? " is-hidden" : "")} aria-label="资料库快捷操作">
          <button type="button" className="kbp-m-act kbp-m-upload" disabled={!active || busy !== null} onClick={() => setUploadOpen(true)}>
            <CornIcon name="upload" />上传文件
          </button>
          <button type="button" className="kbp-m-act kbp-m-ask" disabled={!active || busy !== null || sending || !active.chunks} onClick={() => void askWithActive()}>
            {busy === "ask" ? "正在打开…" : "选资料提问"}
          </button>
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

      {preview && active?.kb_id === preview.kbId && <FilePreviewModal kbId={preview.kbId} name={preview.name} onAskPage={sending || busy ? undefined : askWithActive}
        onClose={() => setPreview(null)}/>}
        </>
      ) : (
        <PlazaPane embedded />
      )}

      <TemplatePickerDialog
        open={tplOpen}
        busy={busy === "create"}
        existingNames={kbs.map((k) => k.name)}
        onClose={() => setTplOpen(false)}
        onCreate={createNamed}
      />
      {pickerOpen && <LibraryPicker libraries={kbs} pins={pins} savePins={save} selected={activeId} onPick={pickKb} onClose={() => setPickerOpen(false)}/>}
      {renaming && <dialog ref={renameDialog} className="kb-rename" aria-labelledby="rename-heading"
        onCancel={e => { if (busy) e.preventDefault(); }} onClose={() => setRenaming(null)}>
        <form onSubmit={e => {e.preventDefault(); void renameLibrary();}}>
          <h2 id="rename-heading">重命名资料库</h2>
          <p>文件、关联对话和置顶位置都会保留。</p>
          <input aria-label="资料库新名称" value={draft} maxLength={40} disabled={!!busy}
            onChange={e => {setDraft(e.target.value); setRenameError("");}}/>
          <p aria-live="polite">{renameError || (!draft.trim() ? "请输入资料库名称" : duplicate ? "已有同名资料库，请换个名称" : "")}</p>
          <footer>
            <button type="button" className="btn btn-ghost" disabled={!!busy} onClick={() => renameDialog.current?.close()}>取消</button>
            <button type="submit" className="btn btn-primary" disabled={!!busy || duplicate || !draft.trim() || draft.trim() === renaming.name}>
              {busy === "rename" ? "保存中…" : "保存"}
            </button>
          </footer>
        </form>
      </dialog>}
      <ToastHost toasts={toasts} />
    </PageShell>
  );
}
