"use client";
import { useEffect, useState } from "react";
import QRCode from "qrcode";

export default function DownloadQR({
  href,
  name,
  privateLink,
}: {
  href: string;
  name: string;
  privateLink?: boolean;
}) {
  const [png, setPng] = useState("");
  useEffect(() => {
    let live = true;
    QRCode.toDataURL(href, { width: 640, margin: 4, errorCorrectionLevel: "M" })
      .then((url) => {
        if (live) setPng(url);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [href]);
  return (
    <>
      {!privateLink && <a href={href}>{href}</a>}
      {png && (
        <a href={png} download={name + ".png"}>
          {/* eslint-disable-next-line @next/next/no-img-element -- 本地生成的二维码 PNG */}
          <img
            src={png}
            width={privateLink ? 220 : 160}
            height={privateLink ? 220 : 160}
            alt={name + (privateLink ? "邀请二维码" : "渠道二维码")}
          />
          下载二维码
        </a>
      )}
    </>
  );
}
