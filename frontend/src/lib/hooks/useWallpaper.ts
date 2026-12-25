"use client";

import { useEffect, useState } from "react";
import { readWallpaper, wallpaperStyle, writeWallpaper, type Wallpaper } from "@/lib/wallpaper";

type SavedWallpaper = {
  owner: string;
  wallpaper: Wallpaper | null;
  unavailable?: boolean;
};

export function useWallpaper(owner: string | null) {
  const [saved, setSaved] = useState<SavedWallpaper>();

  useEffect(() => {
    if (!owner) return;
    let active = true;
    void readWallpaper(owner).then(
      (wallpaper) => {
        if (active) setSaved({ owner, wallpaper });
      },
      () => {
        if (active) setSaved({ owner, wallpaper: null, unavailable: true });
      },
    );
    return () => { active = false; };
  }, [owner]);

  const current = saved?.owner === owner ? saved : undefined;
  return {
    wallpaper: current?.wallpaper ?? null,
    loading: !!owner && !current,
    unavailable: !!current?.unavailable,
    async save(wallpaper: Wallpaper | null) {
      if (!owner) return;
      await writeWallpaper(owner, wallpaper);
      setSaved({ owner, wallpaper });
    },
  };
}

export function useWallpaperStyle(wallpaper: Wallpaper | null) {
  const image = wallpaper?.image;
  const [source, setSource] = useState<{ image: Blob; url: string }>();

  useEffect(() => {
    if (!image) return;
    const url = URL.createObjectURL(image);
    const frame = window.requestAnimationFrame(() => setSource({ image, url }));
    return () => {
      window.cancelAnimationFrame(frame);
      URL.revokeObjectURL(url);
    };
  }, [image]);

  return wallpaper && source && source.image === image
    ? wallpaperStyle(source.url, wallpaper)
    : undefined;
}
