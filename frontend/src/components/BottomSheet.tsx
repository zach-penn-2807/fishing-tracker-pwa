import { useEffect, useId, useRef, type ReactNode } from "react";
import { PixelIcon, type PixelIconName } from "./icons/PixelIcons";

export interface BottomSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly title: string;
  readonly subtitle?: string;
  readonly icon?: PixelIconName;
  readonly tone?: "default" | "warning" | "danger";
  readonly badge?: ReactNode;
  readonly children: ReactNode;
  readonly testId?: string;
}

/**
 * Accessible Emerald Sonar modal bottom sheet built on native <dialog>.
 *
 * Uses showModal() + closedby="any" with a Safari pointer-bounds backdrop fallback
 * and a graceful open-attribute fallback for jsdom test environments.
 */
export function BottomSheet({
  open,
  onClose,
  title,
  subtitle,
  icon,
  tone = "default",
  badge,
  children,
  testId,
}: BottomSheetProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const sheetCardRef = useRef<HTMLDivElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }

    if (open) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") {
          try {
            dialog.showModal();
          } catch {
            dialog.setAttribute("open", "");
          }
        } else {
          dialog.setAttribute("open", "");
        }
      }
    } else if (dialog.open) {
      if (typeof dialog.close === "function") {
        dialog.close();
      } else {
        dialog.removeAttribute("open");
      }
    }
  }, [open]);

  // Listen to native cancel/close and Safari backdrop-dismiss fallback.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || !open) {
      return;
    }

    const handleClose = () => {
      dialog.returnValue = "";
      onCloseRef.current();
    };

    const handleCancel = (event: Event) => {
      event.preventDefault();
      onCloseRef.current();
    };

    // Fallback Escape handler when running in jsdom (no native showModal Escape)
    const supportsShowModal = typeof dialog.showModal === "function";
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!supportsShowModal && event.key === "Escape" && !event.defaultPrevented) {
        event.preventDefault();
        onCloseRef.current();
      }
    };

    // Safari fallback for closedby="any": require pointerdown & pointerup outside the sheet card
    const supportsClosedBy =
      typeof HTMLDialogElement !== "undefined" &&
      "closedBy" in HTMLDialogElement.prototype;

    let pressedOutside = false;
    const isOutsideCard = (clientX: number, clientY: number): boolean => {
      const card = sheetCardRef.current;
      if (!card) {
        return false;
      }
      const rect = card.getBoundingClientRect();
      return (
        clientX < rect.left ||
        clientX > rect.right ||
        clientY < rect.top ||
        clientY > rect.bottom
      );
    };

    const handlePointerDown = (event: PointerEvent) => {
      pressedOutside = isOutsideCard(event.clientX, event.clientY);
    };
    const handlePointerUp = (event: PointerEvent) => {
      if (pressedOutside && isOutsideCard(event.clientX, event.clientY)) {
        onCloseRef.current();
      }
      pressedOutside = false;
    };

    dialog.addEventListener("close", handleClose);
    dialog.addEventListener("cancel", handleCancel);
    if (!supportsShowModal) {
      window.addEventListener("keydown", handleKeyDown);
    }
    if (!supportsClosedBy) {
      dialog.addEventListener("pointerdown", handlePointerDown);
      dialog.addEventListener("pointerup", handlePointerUp);
    }

    return () => {
      dialog.removeEventListener("close", handleClose);
      dialog.removeEventListener("cancel", handleCancel);
      if (!supportsShowModal) {
        window.removeEventListener("keydown", handleKeyDown);
      }
      if (!supportsClosedBy) {
        dialog.removeEventListener("pointerdown", handlePointerDown);
        dialog.removeEventListener("pointerup", handlePointerUp);
      }
    };
  }, [open]);

  if (!open) {
    return null;
  }

  const borderClass =
    tone === "warning"
      ? "border-warning"
      : tone === "danger"
        ? "border-danger"
        : "border-outline";
  const headingColorClass =
    tone === "warning"
      ? "text-warning"
      : tone === "danger"
        ? "text-danger"
        : "text-on-surface";

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      data-testid={testId}
      className="carp-sheet"
      {...({ closedby: "any" } as Record<string, string>)}
    >
      <div
        ref={sheetCardRef}
        className={`w-full bg-surface-container-low border-t border-x ${borderClass} rounded-t-lg px-page-margin pt-gutter-md pb-[calc(env(safe-area-inset-bottom,0px)+16px)] flex flex-col gap-gutter-md max-h-[90dvh] overflow-y-auto transition-transform duration-200 ease-out`}
      >
        {/* Drag Handle + Header */}
        <div className="flex flex-col items-center gap-gutter-sm">
          <div className="w-12 h-1 rounded-full bg-outline-variant" aria-hidden="true" />
          <div className="w-full flex items-center justify-between gap-gutter-sm">
            <div className="flex items-center gap-gutter-sm min-w-0">
              {icon && (
                <span className="shrink-0 flex items-center justify-center">
                  <PixelIcon name={icon} size={20} />
                </span>
              )}
              <div className="flex flex-col min-w-0">
                <div className="flex items-center gap-gutter-sm flex-wrap">
                  <h1
                    id={titleId}
                    className={`font-headline text-headline-md ${headingColorClass} truncate`}
                  >
                    {title}
                  </h1>
                  {badge}
                </div>
                {subtitle && (
                  <span className="font-mono text-mono-md text-secondary tabular-nums truncate">
                    {subtitle}
                  </span>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={onClose}
              aria-label={`Close ${title}`}
              className="min-w-touch-min min-h-touch-min rounded-sm bg-surface-container border border-outline-variant text-on-surface flex items-center justify-center shrink-0 active:scale-[0.98] transition-transform duration-100"
            >
              <PixelIcon name="ui-close" size={18} />
            </button>
          </div>
        </div>

        {children}
      </div>
    </dialog>
  );
}
