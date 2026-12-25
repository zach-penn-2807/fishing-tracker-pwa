import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/index.css";

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <div className="min-h-dvh bg-surface text-on-surface font-body flex items-center justify-center">
        <p className="font-headline text-headline-md text-primary">Carp Radar</p>
      </div>
    </StrictMode>,
  );
}
