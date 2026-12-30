"use client";

import { useEffect, useState } from "react";
import { useConsoleUser } from "@/components/console/ConsoleLayout";
import { teachApi } from "@/lib/api";
import TeachRoom from "./TeachRoom";

export default function TeachPage() {
  const me = useConsoleUser();
  const uid = me?.user.id;
  const [availableFor, setAvailableFor] = useState<string>();

  useEffect(() => {
    if (!uid) return;
    let live = true;
    teachApi
      .capabilities()
      .then(({ available }) => {
        if (live && available) setAvailableFor(uid);
      })
      .catch(() => {
        /* 网络或模型不可用时仍可在设备上完成整堂课。 */
      });
    return () => {
      live = false;
    };
  }, [uid]);

  if (!uid) return null;
  return <TeachRoom key={uid} account={uid} ask={availableFor === uid ? teachApi.question : undefined} />;
}
