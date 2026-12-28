"use client";

// 知识库域：库列表、名称映射、上传建库 / 联网建库进度 / 删库删文件 / 重建 / 搜索预览
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import type { KbInfo, PublicKbInfo, SearchResult, FavoriteKbInfo } from "@/lib/types";
import { describeParams, type ChunkParams } from "@/lib/chunkProfiles";
import { forgetKbChunk, loadKbChunks, saveKbChunks, type KbChunkMap } from "@/lib/kbChunkPrefs";
import type { ShowToast } from "./useToast";

export function useKnowledge(showToast: ShowToast, chunkSize: number, chunkOverlap: number) {
  const [kbs, setKbs] = useState<KbInfo[]>([]);
  // 全站公开库（别人的）：挂进对话当检索源用。不是核心功能，
  // 拉取失败静默降级成空列表——不能因为它挡住自己的库列表。
  const [publicKbs, setPublicKbs] = useState<PublicKbInfo[]>([]);
  /**
   * 我收藏的公开库。
   *
   * 为什么单开一份而不是从 publicKbs 里筛：广场是"全站有什么"，收藏是
   * "我选了哪些"。用户明确要求一开始不把全站公开库都铺在资料库里 ——
   * 面板上默认只看收藏，想看全部再去广场挑。所以收藏必须独立成组。
   */
  const [favKbs, setFavKbs] = useState<FavoriteKbInfo[]>([]);
  // 首屏库列表还没回来：右栏渲染骨架
  const [loading, setLoading] = useState(true);
  // 每个库各自的处理方式（浏览器本地）。用 effect 读，避免 SSR 期访问 localStorage
  const [kbChunks, setKbChunks] = useState<KbChunkMap>({});

  useEffect(() => {
    // 从 localStorage 恢复「每库处理方式」：渲染期读浏览器存储在 SSR 下必炸，
    // effect 里读完同步 setState 是恢复外部状态的认可姿势（hook 头部注释同）。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setKbChunks(loadKbChunks());
  }, []);

  /** 记住某个库这次用的参数，供列表标签和「重新处理」复用 */
  const rememberChunk = useCallback((kbId: string, params: ChunkParams) => {
    setKbChunks((prev) => {
      const old = prev[kbId];
      if (old && old.size === params.size && old.overlap === params.overlap) return prev;
      const next = { ...prev, [kbId]: params };
      saveKbChunks(next);
      return next;
    });
  }, []);

  /** 这个库该用哪套参数：记过就用记录的，没记过（老库/首次）用全局兜底值 */
  const chunkParamsOf = useCallback(
    (kbId: string | null | undefined): ChunkParams =>
      (kbId ? kbChunks[kbId] : undefined) ?? { size: chunkSize, overlap: chunkOverlap },
    [kbChunks, chunkSize, chunkOverlap]
  );

  const refreshKbs = useCallback(async () => {
    try {
      const { kbs: list } = await api.listKbs();
      setKbs(list);
    } catch (e) {
      console.error(e);
      // 同文件里 deleteKb / rebuildKb / deleteKbFile 失败都会 toast，只有这里静默：
      // 删完库再刷新失败的话，右栏还挂着已经删掉的库，用户会以为没删掉、再点一次。
      showToast("error", "资料库列表刷新失败，请稍后重试");
    }
    // 公开库顺带刷一份：自己的库变了，别人公开的库也可能增减。
    // 失败不 toast——它是辅助列表，空着只是少几个可挂载的库。
    api
      .listPublicKbs()
      .then((r) => setPublicKbs(r.kbs))
      .catch(() => {});
    // 收藏同理：库被收回 / 删掉后收藏也会消失，跟着一起刷新才是真相
    api
      .listFavoriteKbs()
      .then((r) => setFavKbs(r.kbs))
      .catch(() => {});
  }, [showToast]);

  // 初始化：拉知识库列表（与 sessions/defaults 的请求并发）
  useEffect(() => {
    let alive = true;
    (async () => {
      const [k, pub, fav] = await Promise.all([
        api.listKbs().catch(() => null),
        api.listPublicKbs().catch(() => null),
        api.listFavoriteKbs().catch(() => null),
      ]);
      if (!alive) return;
      if (k) setKbs(k.kbs);
      if (pub) setPublicKbs(pub.kbs);
      if (fav) setFavKbs(fav.kbs);
      setLoading(false);
    })();
    return () => {
      alive = false;
    };
  }, []);

  /**
   * 收藏 / 取消收藏。乐观更新列表，失败再回滚 ——
   * 星标是"点一下就该亮"的东西，等一个来回的网络会让人以为没点上、再点一次。
   */
  const toggleFavorite = useCallback(
    async (kbId: string, on: boolean) => {
      const before = favKbs;
      if (!on) {
        setFavKbs((list) => list.filter((x) => x.kb_id !== kbId));
      }
      try {
        if (on) {
          await api.addFavorite(kbId);
        } else {
          await api.removeFavorite(kbId);
        }
        // 加收藏要把来源、作者、日期一起拿到手，本地拼不出来 → 重拉
        const r = await api.listFavoriteKbs();
        setFavKbs(r.kbs);
      } catch (e) {
        setFavKbs(before);
        showToast("error", e instanceof Error ? e.message : "操作失败，请稍后重试");
      }
    },
    [favKbs, showToast]
  );

  // kb_id → 中文显示名映射（侧栏/顶栏展示用）
  const kbNameMap = useMemo(() => {
    const m: Record<string, string> = {};
    for (const k of kbs) m[k.kb_id] = k.name || k.kb_id;
    return m;
  }, [kbs]);

  // 上传文档建库：先把中文名解析为安全 kb_id，再上传。
  // size/overlap 由面板按「处理方式」档位传入；没传则用全局兜底值。
  // 成功时返回落到哪个库，交给编排层决定要不要顺手绑定（失败返回 null，错误已 toast）。
  const uploadFiles = async (
    kbName: string,
    files: File[],
    size?: number,
    overlap?: number, targetId?:string
  ): Promise<string | null> => {
    const params: ChunkParams = {
      size: size ?? chunkSize,
      overlap: overlap ?? chunkOverlap,
    };
    // 本次是否新建了库：上传失败要把它删掉，否则列表里会多一个名字相同、里面空空的库
    let createdId: string | null = null;
    try {
      // 名字对上已有库则复用，避免手打差一点就新建同名库
      const norm = kbName.trim().toLowerCase();
      const existing = kbs.find((k) => (k.name || "").trim().toLowerCase() === norm);
      let kb_id: string;
      if(targetId){kb_id=targetId} else if (existing) {
        kb_id = existing.kb_id;
      } else {
        kb_id = (await api.createKb(kbName)).kb_id;
        createdId = kb_id;
      }
      // P2：提交即返回 job_id，建库在 worker 后台做；这里轮询到终态。
      // 失败信息由 job.error 带回（worker 侧记录真实异常），不再是一句泛化文案。
      const submitted = await api.startUpload(kb_id, files, params.size, params.overlap);
      const result = await api.pollUploadJob(submitted.job_id);
      if (result.error) {
        throw new Error(result.error);
      }
      // 建库/追加成功才记档位：失败回滚的库不该留下记录
      rememberChunk(kb_id, params);
      const shownName = targetId
        ? (kbs.find((k) => k.kb_id === targetId)?.name || kbName)
        : kbName;
      showToast("success", `已导入 ${result.chunks} 个片段到「${shownName}」`);
      // 扫描版 PDF 这类「只转写了少量图、内容可能不全」的提示：留够阅读时间
      for (const w of result.warnings) showToast("info", w, 9000);
      return kb_id;
    } catch (e) {
      // 回滚空壳库（复用已有库时不删，那里面可能有别的文件）
      if (createdId) {
        await api.deleteKb(createdId).catch(() => {});
        createdId = null;
      }
      const msg = e instanceof Error ? e.message : "上传失败，请稍后重试";
      showToast("error", msg);
      // 必须 rethrow：调用方 KnowledgePanel.doUpload 靠异常判断成败，
      // 之前吞成 return null 会让它在失败后照样清空文件、弹「已就绪」——
      // 用户同时看到「上传失败」和「已就绪」两条矛盾提示（2026-11-18 用户反馈根因之一）。
      throw e;
    } finally {
      refreshKbs();
    }
  };

  // 删除库内单个文件：只清它的片段，不动其他文件
  const deleteKbFile = async (kbId: string, name: string) => {
    try {
      const r = await api.deleteKbFile(kbId, name);
      showToast("success", r.removed > 0 ? `已删除「${name}」的 ${r.removed} 个片段` : `已移除「${name}」`);
      refreshKbs();
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "删除文件失败，请稍后重试");
    }
  };

  // 按这个库自己的处理方式重新切整库（要重新 embedding，所以面板上点了要确认）
  const rebuildKb = async (kbId: string) => {
    const { size, overlap } = chunkParamsOf(kbId);
    try {
      const r = await api.rebuildKb(kbId, size, overlap);
      showToast("success", `已按「${describeParams(size, overlap)}」重新整理，共 ${r.chunks} 个片段`);
      refreshKbs();
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "重新整理失败，请稍后重试");
    }
  };

  const searchPreview = async (keyword: string): Promise<SearchResult[]> => {
    const r = await api.searchPreview(keyword);
    return r.results;
  };

  const deleteKb = async (kbId: string) => {
    try {
      await api.deleteKb(kbId);
      // 库没了，本地记的档位也一并清掉（否则重建同名库会继承旧设置）
      forgetKbChunk(kbId);
      setKbChunks((prev) => {
        if (!(kbId in prev)) return prev;
        const next = { ...prev };
        delete next[kbId];
        return next;
      });
      showToast("info", "资料库已删除");
      refreshKbs();
    } catch {
      showToast("error", "删除失败，请稍后重试");
    }
  };

  return {
    kbs,
    publicKbs,
    favKbs,
    toggleFavorite,
    kbNameMap,
    loading,
    refreshKbs,
    uploadFiles,
    deleteKbFile,
    rebuildKb,
    searchPreview,
    deleteKb,
    /** 供面板回填每个库的处理方式标签 */
    kbChunks,
    rememberChunk,
    chunkParamsOf,
  };
}
