/** A1 的底色、阴影与 88% 前景都封装在 SVG 内，页面只控制外框尺寸。 */
const icons = [
  "chat", "book", "forum", "task", "more", "clock", "summary", "star", "store",
  "camera", "outline", "quiz", "map", "calendar",
  "globe", "tools", "settings", "profile", "flow", "dashboard", "feedback", "cards", "path",
] as const;

export type NavIconName = typeof icons[number];

type Props = {
  name: string;
  className?: string;
  size?: number;
};

export default function NavIcon({ name, className = "", size }: Props) {
  if (!icons.includes(name as NavIconName)) return null;
  return (
    <i
      className={`navtile ${className}`.trim()}
      data-nav-icon={name}
      aria-hidden="true"
      style={{ width: size, height: size }}
    >
      <img src={`/nav/a1/${name}.svg`} alt="" draggable={false} />
    </i>
  );
}
