export default function FeedbackPhotos({ fid, count = 0 }: { fid: number; count?: number }) {
  if (!count) return null;
  return (
    <div className="fb-photos">
      {Array.from({ length: count }, (_, index) => {
        const number = index + 1;
        const url = `/api/user-feedback/${fid}/photos/${number}`;
        return (
          <a key={number} href={url} target="_blank" rel="noopener" aria-label={`查看照片 ${number}`}>
            {/* Private photos use the current browser session. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={url} alt={`反馈照片 ${number}`} loading="lazy" width={72} height={72} />
          </a>
        );
      })}
    </div>
  );
}
