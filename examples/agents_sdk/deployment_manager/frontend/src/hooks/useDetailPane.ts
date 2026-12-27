import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";

const detailPaneDefaultWidth = 460;
export const detailPaneMinWidth = 320;
export const detailPaneMaxWidth = 860;

export function useDetailPane(hasResizableDetailPane: boolean) {
  const [detailPaneWidth, setDetailPaneWidth] = useState(detailPaneDefaultWidth);

  const detailPaneResizeRef = useRef<{
    pointerId: number;
    startX: number;
    startWidth: number;
    maxWidth: number;
  } | null>(null);

  useEffect(() => () => document.body.classList.remove("resizing-detail-pane"), []);

  function clampDetailPaneWidth(width: number, maxWidth = detailPaneMaxWidth) {
    return Math.max(detailPaneMinWidth, Math.min(maxWidth, Math.round(width)));
  }

  function startDetailPaneResize(event: PointerEvent<HTMLDivElement>) {
    const workspace = event.currentTarget.closest(".workspace");
    const workspaceWidth = workspace?.getBoundingClientRect().width || 0;
    const maxWidth = workspaceWidth
      ? Math.max(detailPaneMinWidth, Math.min(detailPaneMaxWidth, workspaceWidth - 520))
      : detailPaneMaxWidth;
    detailPaneResizeRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startWidth: detailPaneWidth,
      maxWidth,
    };
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    document.body.classList.add("resizing-detail-pane");
  }

  function moveDetailPaneResize(event: PointerEvent<HTMLDivElement>) {
    const drag = detailPaneResizeRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    setDetailPaneWidth(clampDetailPaneWidth(drag.startWidth - (event.clientX - drag.startX), drag.maxWidth));
  }

  function endDetailPaneResize(event: PointerEvent<HTMLDivElement>) {
    const drag = detailPaneResizeRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    event.currentTarget.releasePointerCapture?.(event.pointerId);
    detailPaneResizeRef.current = null;
    document.body.classList.remove("resizing-detail-pane");
  }

  function handleDetailPaneResizeKey(event: KeyboardEvent<HTMLDivElement>) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const step = event.shiftKey ? 48 : 24;
    setDetailPaneWidth((width) => {
      if (event.key === "Home") return detailPaneDefaultWidth;
      if (event.key === "End") return detailPaneMaxWidth;
      return clampDetailPaneWidth(width + (event.key === "ArrowLeft" ? step : -step));
    });
  }

  const workspaceStyle = hasResizableDetailPane
    ? { "--detail-pane-width": `${detailPaneWidth}px` } as CSSProperties
    : undefined;
  const detailResizeHandleProps = hasResizableDetailPane
    ? {
        onPointerDown: startDetailPaneResize,
        onPointerMove: moveDetailPaneResize,
        onPointerUp: endDetailPaneResize,
        onPointerCancel: endDetailPaneResize,
        onKeyDown: handleDetailPaneResizeKey,
        onDoubleClick: () => setDetailPaneWidth(detailPaneDefaultWidth),
        "aria-valuenow": Math.round(detailPaneWidth),
      }
    : null;

  return { workspaceStyle, detailResizeHandleProps };
}
