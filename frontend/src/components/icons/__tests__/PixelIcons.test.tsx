import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  PIXEL_ICON_NAMES,
  PixelIcon,
  getMoonPhaseIconName,
} from "../PixelIcons";

describe("PixelIcons", () => {
  it("exports all 53 custom 8-bit pixel SVG sprites with crispEdges and rect geometry", () => {
    expect(PIXEL_ICON_NAMES).toHaveLength(53);

    for (const name of PIXEL_ICON_NAMES) {
      const { container, unmount } = render(<PixelIcon name={name} size={24} />);
      const svg = container.querySelector("svg");
      expect(svg).not.toBeNull();
      expect(svg?.getAttribute("shape-rendering")).toBe("crispEdges");
      expect(svg?.getAttribute("aria-hidden")).toBe("true");
      expect(svg?.getAttribute("data-pixel-icon")).toBe(name);
      expect(svg?.querySelectorAll("rect").length).toBeGreaterThan(0);
      unmount();
    }
  });

  it("preserves wide 24x16 aspect ratio on carp sprites", () => {
    const { container } = render(<PixelIcon name="carp-mirror" size={24} />);
    const svg = container.querySelector("svg");
    expect(svg?.getAttribute("viewBox")).toBe("0 0 24 16");
    expect(svg?.getAttribute("width")).toBe("36");
    expect(svg?.getAttribute("height")).toBe("24");
  });

  it("exposes accessible role=img and aria-label when label is provided", () => {
    const { container } = render(
      <PixelIcon name="app-radar-emblem" size={32} label="Carp Radar" />,
    );
    const svg = container.querySelector("svg");
    expect(svg?.getAttribute("role")).toBe("img");
    expect(svg?.getAttribute("aria-label")).toBe("Carp Radar");
    expect(svg?.getAttribute("aria-hidden")).toBeNull();
  });

  it("maps lunar phase names to the matching moon sprite", () => {
    expect(getMoonPhaseIconName("Full Moon")).toBe("moon-full");
    expect(getMoonPhaseIconName("Waxing Gibbous")).toBe("moon-gibbous");
    expect(getMoonPhaseIconName("Waning Gibbous")).toBe("moon-gibbous");
    expect(getMoonPhaseIconName("Waxing Crescent")).toBe("moon-crescent");
    expect(getMoonPhaseIconName("New Moon")).toBe("moon-crescent");
  });
});
