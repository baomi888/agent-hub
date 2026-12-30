/** Pure viewport calculations in CSS pixels. No browser or React dependencies. */
export interface ViewportInput {
  innerHeight: number;
  visibleHeight?: number;
  offsetTop?: number;
  scale?: number;
  restingHeight: number;
  editing: boolean;
  wasKeyboardOpen: boolean;
  allowToolbar: boolean;
}

export function calculateViewport(input: ViewportInput) {
  const height = Math.max(0, Math.round(Math.min(input.innerHeight, input.visibleHeight ?? input.innerHeight)));
  const top = Math.max(0, Math.round(input.offsetTop ?? 0));
  const unzoomed = Math.abs((input.scale ?? 1) - 1) < 0.01;
  // A smaller landscape viewport needs a proportionally smaller threshold.
  const baseline = Math.max(input.restingHeight, input.innerHeight);
  const threshold = Math.min(140, Math.max(80, baseline * 0.25));
  const keyboard = unzoomed && (input.editing || input.wasKeyboardOpen) && baseline - height > threshold;
  const overlap = Math.max(0, Math.round(input.innerHeight - height - top));
  const toolbar = input.allowToolbar && unzoomed && !keyboard && overlap >= 24 && overlap <= 140 ? overlap : 0;
  return { height, top, unzoomed, keyboard, toolbar, overlap };
}

/** Read all four CSS env() values from a temporary element, never from a guessed device model. */
export function readSafeInsets() {
  const probe = document.createElement("div");
  probe.style.cssText = "position:fixed;inset:0 auto auto 0;width:0;height:0;visibility:hidden;pointer-events:none;" +
    "padding:env(safe-area-inset-top,0px) env(safe-area-inset-right,0px) env(safe-area-inset-bottom,0px) env(safe-area-inset-left,0px);";
  document.body.appendChild(probe);
  try {
    const css = getComputedStyle(probe);
    const px = (value: string) => Math.round(parseFloat(value) || 0);
    return { top: px(css.paddingTop), right: px(css.paddingRight), bottom: px(css.paddingBottom), left: px(css.paddingLeft) };
  } finally {
    probe.remove();
  }
}
