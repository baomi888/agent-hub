// Only the illustration pseudo-element uses this filter. The UI stays still.
const ns = "http://www.w3.org/2000/svg";
let serial = 0;

function displacement(width: number, height: number, forest: boolean, mobile: boolean) {
  // Mirror scenes.css: cover at top left, right-aligned page, or full-width mobile.
  const aspect = forest ? 2400 / 1498 : 4 / 3;
  const w = mobile ? width : forest ? Math.max(width, height * aspect) : height * .6 * aspect;
  const h = w / aspect;
  const left = mobile || forest ? 0 : width + 10 - w;
  const top = mobile || forest ? 0 : 12;
  const map = document.createElement("canvas");
  map.width = 256;
  map.height = 144;
  const ctx = map.getContext("2d")!;
  const pixels = ctx.createImageData(map.width, map.height);
  const smooth = (n: number) => {
    const v = Math.min(1, Math.max(0, n));
    return v * v * (3 - 2 * v);
  };
  // This small vector field contains no source image pixels. Hold the whole
  // face rigid, taper at the hair and shoulders, pin the viewport boundaries.
  for (let i = 0; i < pixels.data.length; i += 4) {
    const u = ((i / 4) % map.width + .5) / map.width;
    const v = (Math.floor(i / 4 / map.width) + .5) / map.height;
    const x = (u * width - left) / w;
    const y = (v * height - top) / h;
    const dx = (x - .5) / (forest ? .085 : .22);
    const dy = (y - (forest ? .28 : .38)) / (forest ? .155 : .32);
    const d = Math.hypot(dx, dy);
    const edge = smooth(Math.min(u, v, 1 - u, 1 - v) * 24);
    const head = 1 - smooth((d - .74) / .86);
    const hair = smooth((Math.abs(dx) - .62) * 3) * head * smooth(dy + .6);
    const breeze = (1 - head) * Math.sin(6 * x + 4 * y);
    const ripple = forest ? smooth((y - .72) * 12) * Math.sin(y * 70) : 0;
    pixels.data[i] = 128 + edge * (84 * hair + 36 * breeze + 28 * ripple);
    pixels.data[i + 1] = 128 + edge * (106 * head - 24 * breeze);
    pixels.data[i + 3] = 255;
  }
  ctx.putImageData(pixels, 0, 0);
  return map.toDataURL();
}

export function watchSkinMotion(scene: HTMLElement) {
  const home = scene.closest<HTMLElement>(".zs-home");
  if (!home) return;
  const root = document.documentElement;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const small = matchMedia("(max-width:740px)");
  const id = "skin-motion-" + ++serial;
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("aria-hidden", "true");
  svg.style.cssText = "position:absolute;width:0;height:0;pointer-events:none";
  const filter = document.createElementNS(ns, "filter");
  filter.id = id;
  filter.setAttribute("color-interpolation-filters", "sRGB");
  const field = document.createElementNS(ns, "feImage");
  field.setAttribute("preserveAspectRatio", "none");
  field.setAttribute("result", "motion");
  const move = document.createElementNS(ns, "feDisplacementMap");
  move.setAttribute("in", "SourceGraphic");
  move.setAttribute("in2", "motion");
  move.setAttribute("xChannelSelector", "R");
  move.setAttribute("yChannelSelector", "G");
  filter.append(field, move);
  svg.append(filter);

  let frame = 0;
  let last = 0;
  let elapsed = 0;
  let amplitude = 0;
  let period = 0;
  const resize = new ResizeObserver(([entry]) => {
    const { clientWidth: width, clientHeight: height } = entry.target;
    if (!width || !height) return;
    const forest = root.dataset.skin === "nahida";
    period = forest ? 5.8 : 6.4;
    amplitude = Math.min(5, height * (small.matches ? .012 : .006));
    field.setAttribute("href", displacement(width, height, forest, small.matches));
  });
  function animate(ms: number) {
    if (ms - last >= 32 && period) {
      elapsed += Math.min(64, ms - last) / 1000;
      last = ms;
      const breath = .86 * Math.sin(2 * Math.PI * elapsed / period);
      move.scale.baseVal = amplitude * (breath + .14 * Math.sin(elapsed * 1.9));
    }
    frame = requestAnimationFrame(animate);
  }
  const stop = () => {
    cancelAnimationFrame(frame);
    resize.disconnect();
    home.removeAttribute("data-anime-motion");
    home.style.removeProperty("--anime-filter");
    svg.remove();
  };
  const sync = () => {
    stop();
    const { skin, motion } = root.dataset;
    if ((skin !== "nahida" && skin !== "elaina") || motion === "off" ||
        reduced.matches || document.hidden) return;
    elapsed = period = move.scale.baseVal = 0;
    document.body.append(svg);
    home.style.setProperty("--anime-filter", "url(#" + id + ")");
    home.setAttribute("data-anime-motion", "");
    resize.observe(small.matches ? scene : home, { box: "border-box" });
    frame = requestAnimationFrame(animate);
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
