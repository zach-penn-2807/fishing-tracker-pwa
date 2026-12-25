import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  apiClient,
  extractErrorMessage,
  parseRetryAfter,
  type OwnerUnlockResponse,
} from "../api/client";
import { PixelIcon } from "./icons/PixelIcons";

export interface OwnerLockScreenProps {
  readonly ownerUnlockConfigured: boolean;
  readonly onUnlocked: () => Promise<void> | void;
}

function formatCountdown(seconds: number): string {
  const clamped = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  if (mins > 0) {
    return `${mins}m ${String(secs).padStart(2, "0")}s`;
  }
  return `${secs}s`;
}

export function OwnerLockScreen({
  ownerUnlockConfigured,
  onUnlocked,
}: OwnerLockScreenProps) {
  const [passphrase, setPassphrase] = useState("");
  const [showPassphrase, setShowPassphrase] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [lockoutRemaining, setLockoutRemaining] = useState<number>(0);

  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (lockoutRemaining <= 0) {
      return;
    }
    const timer = window.setInterval(() => {
      setLockoutRemaining((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [lockoutRemaining]);

  const isLockedOut = lockoutRemaining > 0;
  const formDisabled = !ownerUnlockConfigured || isSubmitting || isLockedOut;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ownerUnlockConfigured || isLockedOut || isSubmitting) {
      return;
    }

    if (!passphrase.trim()) {
      setErrorMessage("Enter your owner passphrase to unlock Live Mode.");
      inputRef.current?.focus();
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      const { data, error, response } = await apiClient.POST("/api/auth/unlock", {
        body: { passphrase },
      });

      if (response.ok && data?.success) {
        setPassphrase("");
        setLockoutRemaining(0);
        await onUnlocked();
        return;
      }

      const payload = (error ?? data) as OwnerUnlockResponse | undefined;
      const retrySeconds = Math.max(
        payload?.lockout?.remaining_seconds ?? 0,
        parseRetryAfter(response) ?? 0,
      );

      if (response.status === 429 && retrySeconds > 0) {
        setLockoutRemaining(retrySeconds);
      }

      setErrorMessage(
        extractErrorMessage(
          payload,
          response.status === 503
            ? "Owner Live Mode unlock is not configured on this server."
            : "Incorrect passphrase. Please try again.",
        ),
      );
      inputRef.current?.focus();
    } catch {
      setErrorMessage("Could not reach the server. Check your signal and try again.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="min-h-dvh w-full bg-surface text-on-surface flex justify-center">
      <main className="w-full max-w-[430px] min-h-dvh bg-surface sm:border-x sm:border-outline-variant/60 pt-safe-top pb-safe-bottom px-page-margin py-gutter-xl flex flex-col justify-center">
        <section
          aria-labelledby="lock-screen-heading"
          className="rounded-lg bg-surface-container-low border border-outline p-gutter-xl sonar-grid-bg flex flex-col gap-gutter-lg"
        >
          <div className="flex items-center justify-between gap-gutter-sm">
            <div className="flex items-center gap-gutter-md">
              <div className="w-12 h-12 rounded bg-surface-container-lowest border border-outline flex items-center justify-center shrink-0">
                <PixelIcon name="app-radar-emblem" size={28} />
              </div>
              <div className="flex flex-col">
                <h1
                  id="lock-screen-heading"
                  className="font-headline text-headline-lg text-primary"
                >
                  Carp Radar
                </h1>
                <p className="font-body text-label-sm text-on-surface-variant">
                  Private Bankside Logbook
                </p>
              </div>
            </div>

            <span
              role="status"
              className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-lowest border border-danger text-danger font-label text-label-sm uppercase shrink-0"
            >
              <PixelIcon name="ui-lock" size={14} />
              <span>LOCKED</span>
            </span>
          </div>

          <p className="font-body text-body-md text-on-surface-variant">
            Enter the owner passphrase to unlock your live logbook, photos, and cloud sync.
          </p>

          {!ownerUnlockConfigured && (
            <div
              role="alert"
              className="rounded bg-surface-container-lowest border border-warning p-gutter-md flex flex-col gap-gutter-xs"
            >
              <p className="font-label text-label-md text-warning uppercase">
                Server Passphrase Not Configured
              </p>
              <p className="font-body text-body-md text-on-surface-variant">
                Set <code className="font-mono text-secondary">LIVE_ACCESS_PIN_HASH</code> in
                the deployment environment before unlocking Live Mode.
              </p>
            </div>
          )}

          <form
            method="post"
            noValidate
            onSubmit={handleSubmit}
            aria-labelledby="lock-screen-heading"
            className="flex flex-col gap-gutter-md"
          >
            <div className="flex flex-col gap-gutter-xs">
              <label
                htmlFor="owner-passphrase"
                className="font-label text-label-md text-on-surface"
              >
                Owner Passphrase
              </label>

              <div className="flex items-stretch gap-gutter-sm">
                <input
                  ref={inputRef}
                  id="owner-passphrase"
                  name="passphrase"
                  type={showPassphrase ? "text" : "password"}
                  value={passphrase}
                  onChange={(e) => {
                    setPassphrase(e.target.value);
                    if (errorMessage) {
                      setErrorMessage(null);
                    }
                  }}
                  autoComplete="current-password"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  enterKeyHint="done"
                  required
                  disabled={!ownerUnlockConfigured || isSubmitting}
                  aria-invalid={errorMessage ? "true" : undefined}
                  aria-describedby={errorMessage ? "unlock-error-message" : undefined}
                  placeholder="Enter passphrase"
                  className="flex-1 min-h-[56px] rounded bg-surface-container border border-outline-variant px-gutter-md font-body text-body-md text-on-surface placeholder:text-on-surface-variant/60 disabled:opacity-50"
                />

                <button
                  type="button"
                  onClick={() => setShowPassphrase((prev) => !prev)}
                  aria-pressed={showPassphrase}
                  aria-label={showPassphrase ? "Hide passphrase" : "Show passphrase"}
                  disabled={!ownerUnlockConfigured}
                  className="min-w-touch-min min-h-[56px] px-gutter-md rounded bg-surface-container border border-outline-variant text-secondary font-label text-label-sm uppercase active:scale-[0.98] transition-transform duration-100 disabled:opacity-50"
                >
                  {showPassphrase ? "Hide" : "Show"}
                </button>
              </div>
            </div>

            {isLockedOut && (
              <div
                role="status"
                aria-live="polite"
                className="rounded bg-surface-container-lowest border border-danger p-gutter-md flex items-center justify-between gap-gutter-sm"
              >
                <span className="font-body text-body-md text-danger">
                  Unlock temporarily locked
                </span>
                <span
                  data-testid="lockout-countdown"
                  className="font-mono text-mono-lg text-danger tabular-nums shrink-0"
                >
                  {formatCountdown(lockoutRemaining)}
                </span>
              </div>
            )}

            {errorMessage && (
              <div
                id="unlock-error-message"
                role="alert"
                className="rounded bg-surface-container-lowest border border-danger p-gutter-md font-body text-body-md text-danger"
              >
                {errorMessage}
              </div>
            )}

            <button
              type="submit"
              disabled={formDisabled}
              className="w-full min-h-cta-height px-gutter-lg rounded-lg bg-primary text-on-primary font-headline text-title-md uppercase tracking-wide active:scale-[0.98] transition-transform duration-100 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isSubmitting
                ? "Unlocking..."
                : isLockedOut
                  ? `Locked (${formatCountdown(lockoutRemaining)})`
                  : "UNLOCK LIVE MODE"}
            </button>
          </form>

          <p className="font-body text-label-sm text-on-surface-variant text-center">
            Trusted devices stay signed in for 90 days via secure HttpOnly cookie.
          </p>
        </section>
      </main>
    </div>
  );
}
