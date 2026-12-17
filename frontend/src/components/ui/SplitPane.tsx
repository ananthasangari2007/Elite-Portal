import { useRef, useState, type PointerEvent, type ReactNode } from "react";
import clsx from "clsx";

// Two panes with a draggable divider from `lg` up; below that they stack and the divider is hidden.
export default function SplitPane({
  left,
  right,
  initialLeftPct = 55,
  className,
}: {
  left: ReactNode;
  right: ReactNode;
  initialLeftPct?: number;
  className?: string;
}) {
  const [leftPct, setLeftPct] = useState(initialLeftPct);
  const rootRef = useRef<HTMLDivElement | null>(null);

  function startDrag(e: PointerEvent<HTMLDivElement>) {
    const root = rootRef.current;
    if (!root) return;
    e.preventDefault();
    const handle = e.currentTarget;
    handle.setPointerCapture(e.pointerId);
    const rect = root.getBoundingClientRect();
    const move = (ev: globalThis.PointerEvent) => {
      const pct = ((ev.clientX - rect.left) / rect.width) * 100;
      setLeftPct(Math.min(75, Math.max(25, pct)));
    };
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
      handle.removeEventListener("pointercancel", stop);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
  }

  return (
    <div ref={rootRef} className={clsx("flex min-w-0 flex-col lg:flex-row", className)}>
      <div className="min-w-0 lg:[width:var(--split-left)]" style={{ ["--split-left" as string]: `${leftPct}%` }}>
        {left}
      </div>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize panes"
        onPointerDown={startDrag}
        className="hidden w-1.5 shrink-0 cursor-col-resize touch-none bg-slate-200 transition-colors hover:bg-brand-300 lg:block"
      />
      <div className="min-w-0 flex-1">{right}</div>
    </div>
  );
}
