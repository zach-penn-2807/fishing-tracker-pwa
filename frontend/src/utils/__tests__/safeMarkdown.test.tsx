import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SafeMarkdown, parseSafeInlineMarkdown } from "../safeMarkdown";

describe("safeMarkdown", () => {
  it("parses bold, italic, and mixed NLQ answer sentences into React nodes", () => {
    const sample =
      "Found **3** matching catches. Heaviest: **32 lb 8 oz** Mirror from *Dovecote — Motorway Swim*.";
    const tokens = parseSafeInlineMarkdown(sample);

    expect(tokens).toEqual([
      { kind: "text", value: "Found " },
      { kind: "bold", value: "3" },
      { kind: "text", value: " matching catches. Heaviest: " },
      { kind: "bold", value: "32 lb 8 oz" },
      { kind: "text", value: " Mirror from " },
      { kind: "italic", value: "Dovecote — Motorway Swim" },
      { kind: "text", value: "." },
    ]);

    const { container } = render(<SafeMarkdown text={sample} />);
    expect(container.querySelectorAll("strong")).toHaveLength(2);
    expect(container.querySelectorAll("em")).toHaveLength(1);
    expect(screen.getByText("32 lb 8 oz").tagName).toBe("STRONG");
    expect(screen.getByText("Dovecote — Motorway Swim").tagName).toBe("EM");
  });

  it("keeps unclosed markers and empty strings safe without dropping text", () => {
    expect(parseSafeInlineMarkdown("")).toEqual([]);

    const unclosed = "PB **30 lb and *italic";
    const { container } = render(<SafeMarkdown text={unclosed} />);
    expect(container.querySelector("strong")).toBeNull();
    expect(container.querySelector("em")).toBeNull();
    expect(container.textContent).toBe(unclosed);
  });

  it("renders raw HTML and XSS payloads strictly as escaped plain text", () => {
    const payload =
      "Caught **2** fish <script>alert(1)</script> <img src=x onerror=alert(2)>";
    const { container } = render(<SafeMarkdown text={payload} />);

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("strong")?.textContent).toBe("2");
    expect(container.textContent).toContain("<script>alert(1)</script>");
    expect(container.textContent).toContain("<img src=x onerror=alert(2)>");
  });
});
