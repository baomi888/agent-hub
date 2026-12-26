// Move the existing artwork on compositor layers. JS only handles lifecycle
// and image placement; there is no per-frame work on the main thread.
export function watchSkinMotion(scene: HTMLElement) {
  const home = scene.closest<HTMLElement>(".zs-home");
  if (!home) return;
  const root = document.documentElement;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const small = matchMedia("(max-width:740px)");
  const art = document.createElement("div");
  art.className = "zs-anime-motion";
  art.setAttribute("aria-hidden", "true");

  function position() {
    const { clientWidth: width, clientHeight: height } = art;
    if (!width || !height) return;
    // Mirror scenes.css: cover at top left, right-aligned page, or full-width mobile.
    const forest = root.dataset.skin === "nahida";
    const aspect = forest ? 2400 / 1498 : 4 / 3;
    const w = small.matches ? width : forest ? Math.max(width, height * aspect) : height * .6 * aspect;
    const h = w / aspect;
    const x = small.matches || forest ? w / 2 : width + 10 - w / 2;
    const y = h * (forest ? .33 : .43) + (small.matches || forest ? 0 : 12);
    const rx = w * (forest ? .155 : .335);
    const ry = h * (forest ? .34 : .55);
    art.style.setProperty("--portrait-origin", `${x}px ${y + ry * .55}px`);
    art.style.setProperty("--portrait", `${rx}px ${ry}px at ${x}px ${y}px`);
  }

  const resize = new ResizeObserver(position);
  const stop = () => {
    resize.disconnect();
    art.remove();
  };
  const sync = () => {
    stop();
    const { skin, motion } = root.dataset;
    if ((skin !== "nahida" && skin !== "elaina") || motion === "off" ||
        reduced.matches || document.hidden) return;
    (small.matches ? scene : home).append(art);
    position();
    resize.observe(art);
  };
  const observer = new MutationObserver(sync);
  observer.observe(root, { attributes: true, attributeFilter: ["data-skin", "data-motion"] });
  reduced.addEventListener("change", sync);
  small.addEventListener("change", sync);
  document.addEventListener("visibilitychange", sync);
  sync();
  return () => {
    observer.disconnect();
    reduced.removeEventListener("change", sync);
    small.removeEventListener("change", sync);
    document.removeEventListener("visibilitychange", sync);
    stop();
  };
}
