export default function LibrarySkeleton({ variant }: { variant: "official" | "shared" | "practice" }) {
  if (variant === "official") {
    return <section className="lib-sec lib-official" aria-label="正在加载课程" aria-busy="true">
      <ul className="lib-courses">
        {Array.from({ length: 12 }, (_, i) => <li className="lib-course-wrap" key={i} aria-hidden="true">
          <div className="lib-course-card lib-placeholder">
            <span className="lib-placeholder-book" />
            <span className="lib-placeholder-copy"><i /><i /><i /></span>
          </div>
        </li>)}
      </ul>
    </section>;
  }
  return <section className="lib-pane" aria-label="正在加载资料库" aria-busy="true">
    <ul className="lib-shares">
      {Array.from({ length: variant === "practice" ? 3 : 6 }, (_, i) =>
        <li key={i} className="lib-share-card practicum-library-card lib-placeholder" aria-hidden="true">
          <div className="lib-sc-head"><span className="lib-placeholder-book" /><span className="lib-placeholder-copy"><i /><i /></span></div>
          <p className="lib-sc-desc"><span className="lib-placeholder-copy"><i /><i /></span></p>
          <p className="practicum-card-count"><span className="lib-placeholder-line" /></p>
          <div className="practicum-card-actions"><span className="lib-placeholder-button" /><span className="lib-placeholder-button" /></div>
        </li>)}
    </ul>
  </section>;
}
