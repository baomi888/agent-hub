import type { CSSProperties } from "react";

const DB = "baomi.wallpaper";
const STORE = "wallpapers";

export const WALLPAPER_FITS = [
  { value: "cover", label: "填充", size: "cover" },
  { value: "contain", label: "适应", size: "contain" },
  { value: "stretch", label: "拉伸", size: "100% 100%" },
] as const;

type WallpaperFit = (typeof WALLPAPER_FITS)[number]["value"];

export interface Wallpaper {
  image: Blob;
  name: string;
  fit: WallpaperFit;
  tint: number;
}

export const WALLPAPER_DEFAULTS = { fit: "cover", tint: 55 } as const;
export const WALLPAPER_MIN_TINT = 20;
export const WALLPAPER_MAX_TINT = 85;

function openWallpaperDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function readWallpaper(owner: string): Promise<Wallpaper | null> {
  const db = await openWallpaperDb();
  try {
    return await new Promise((resolve, reject) => {
      const request = db.transaction(STORE).objectStore(STORE).get(owner);
      request.onsuccess = () => resolve(request.result ?? null);
      request.onerror = () => reject(request.error);
    });
  } finally {
    db.close();
  }
}

export async function writeWallpaper(owner: string, wallpaper: Wallpaper | null): Promise<void> {
  const db = await openWallpaperDb();
  try {
    await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction(STORE, "readwrite");
      transaction.oncomplete = () => resolve();
      transaction.onabort = () => reject(transaction.error);
      const store = transaction.objectStore(STORE);
      if (wallpaper) store.put(wallpaper, owner);
      else store.delete(owner);
    });
  } finally {
    db.close();
  }
}

export function wallpaperStyle(url: string, wallpaper: Wallpaper): CSSProperties {
  const fit = WALLPAPER_FITS.find((option) => option.value === wallpaper.fit);
  return {
    "--wallpaper-image": `url("${url}")`,
    "--wallpaper-size": fit?.size ?? "cover",
    "--wallpaper-tint": `${wallpaper.tint}%`,
  } as CSSProperties;
}
