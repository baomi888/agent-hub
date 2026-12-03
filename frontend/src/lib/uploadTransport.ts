/** Real multipart transfer progress. 100% means sent, acceptance still needs HTTP 202. */
export function uploadRequest<T>(
  url: string,
  files: FileList | File[],
  onProgress?: (percent: number | null) => void,
  parseError?: (response: Response) => Promise<Error>,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.withCredentials = true;
    xhr.timeout = 180_000;
    xhr.upload.onprogress = (event) => onProgress?.(
      event.lengthComputable && event.total > 0
        ? Math.min(100, Math.round(event.loaded / event.total * 100)) : null,
    );
    xhr.upload.onload = () => onProgress?.(100);
    xhr.onload = async () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try { resolve(JSON.parse(xhr.responseText) as T); }
        catch { reject(new Error("服务器响应异常，请稍后查看资料库确认结果")); }
      } else {
        const response = new Response(xhr.responseText || null, { status: xhr.status || 502 });
        reject(parseError ? await parseError(response) : Object.assign(new Error("上传失败"), { status: xhr.status }));
      }
    };
    xhr.onerror = () => reject(new Error("网络连接中断，请稍后查看资料库确认结果"));
    xhr.ontimeout = () => reject(new Error("上传等待超时，请稍后查看资料库确认结果"));
    xhr.onabort = () => reject(new Error("上传已中断，请稍后查看资料库确认结果"));
    const body = new FormData();
    Array.from(files).forEach((file) => body.append("files", file));
    xhr.send(body);
  });
}
