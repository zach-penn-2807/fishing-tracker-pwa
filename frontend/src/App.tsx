import { AppProvider, useApp } from "./context/AppContext";
import { AppShell } from "./components/AppShell";
import { OwnerLockScreen } from "./components/OwnerLockScreen";
import { PixelIcon } from "./components/icons/PixelIcons";

function AppRoot() {
  const { bootstrap, isLoading, bootstrapError, refreshBootstrap } = useApp();

  if (isLoading && !bootstrap) {
    return (
      <div className="min-h-dvh w-full bg-surface text-on-surface flex justify-center">
        <main
          aria-busy="true"
          className="w-full max-w-[430px] min-h-dvh bg-surface sm:border-x sm:border-outline-variant/60 px-page-margin py-gutter-xl flex flex-col items-center justify-center gap-gutter-md"
        >
          <div className="w-14 h-14 rounded-lg bg-surface-container-low border border-outline flex items-center justify-center animate-pulse">
            <PixelIcon name="app-radar-emblem" size={32} />
          </div>
          <h1 className="font-headline text-headline-md text-primary">Carp Radar</h1>
          <p className="font-body text-body-md text-on-surface-variant">
            Connecting to bankside logbook...
          </p>
        </main>
      </div>
    );
  }

  if (!bootstrap && bootstrapError) {
    return (
      <div className="min-h-dvh w-full bg-surface text-on-surface flex justify-center">
        <main className="w-full max-w-[430px] min-h-dvh bg-surface sm:border-x sm:border-outline-variant/60 px-page-margin py-gutter-xl flex flex-col items-center justify-center gap-gutter-md text-center">
          <div className="w-14 h-14 rounded-lg bg-surface-container-low border border-danger flex items-center justify-center">
            <PixelIcon name="status-offline" size={28} />
          </div>
          <h1 className="font-headline text-headline-md text-on-surface">
            Connection Unavailable
          </h1>
          <p role="alert" className="font-body text-body-md text-on-surface-variant">
            {bootstrapError}
          </p>
          <button
            type="button"
            onClick={() => void refreshBootstrap()}
            className="w-full min-h-touch-min px-gutter-lg rounded bg-primary text-on-primary font-headline text-title-md uppercase active:scale-[0.98] transition-transform duration-100"
          >
            Retry Connection
          </button>
        </main>
      </div>
    );
  }

  if (bootstrap?.is_locked) {
    return (
      <OwnerLockScreen
        ownerUnlockConfigured={bootstrap.owner_unlock_configured}
        onUnlocked={refreshBootstrap}
      />
    );
  }

  return <AppShell />;
}

export function App() {
  return (
    <AppProvider>
      <AppRoot />
    </AppProvider>
  );
}
