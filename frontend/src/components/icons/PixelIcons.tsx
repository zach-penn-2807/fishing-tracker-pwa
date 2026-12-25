/** Custom 8-bit pixel-art inline SVG sprite pack (53 sprites, Emerald Sonar HUD). */

export type PixelRectTuple = readonly [x: number, y: number, w: number, h: number, fill: string];

export interface PixelIconDefinition {
  readonly viewBox: string;
  readonly width: number;
  readonly height: number;
  readonly rects: readonly PixelRectTuple[];
}

export const PIXEL_ICONS = {
  "nav-log": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[2, 12, 2, 2, "#438A67"], [3, 10, 2, 2, "#10F58A"], [5, 8, 2, 2, "#10F58A"], [7, 6, 2, 2, "#10F58A"], [9, 4, 2, 2, "#10F58A"], [11, 2, 2, 2, "#E6FFF2"], [5, 11, 2, 2, "#4DE8E0"], [12, 4, 1, 5, "#4DE8E0"], [11, 9, 2, 1, "#E6FFF2"], [10, 10, 1, 3, "#E6FFF2"], [11, 13, 3, 1, "#E6FFF2"], [14, 11, 1, 2, "#E6FFF2"], [13, 10, 1, 1, "#10F58A"]] },
  "nav-sessions": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[3, 2, 10, 1, "#10F58A"], [2, 3, 1, 10, "#10F58A"], [13, 3, 1, 10, "#10F58A"], [3, 13, 10, 1, "#10F58A"], [3, 3, 10, 10, "#11291E"], [4, 4, 2, 2, "#4DE8E0"], [7, 4, 5, 1, "#E6FFF2"], [4, 7, 2, 2, "#4DE8E0"], [7, 7, 5, 1, "#98C9AF"], [4, 10, 2, 2, "#4DE8E0"], [7, 10, 4, 1, "#98C9AF"]] },
  "nav-explore": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[4, 2, 5, 1, "#10F58A"], [2, 4, 1, 5, "#10F58A"], [3, 3, 1, 1, "#10F58A"], [9, 3, 1, 1, "#10F58A"], [10, 4, 1, 5, "#10F58A"], [3, 9, 1, 1, "#10F58A"], [4, 10, 5, 1, "#10F58A"], [9, 9, 1, 1, "#10F58A"], [10, 10, 2, 2, "#4DE8E0"], [12, 12, 2, 2, "#4DE8E0"], [4, 7, 1, 2, "#4DE8E0"], [6, 5, 1, 4, "#E6FFF2"], [8, 6, 1, 3, "#4DE8E0"]] },
  "nav-conditions": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[10, 1, 1, 1, "#FACC15"], [13, 2, 1, 1, "#FACC15"], [14, 4, 1, 1, "#FACC15"], [9, 3, 3, 3, "#FACC15"], [10, 2, 1, 1, "#FACC15"], [12, 4, 1, 1, "#FACC15"], [4, 5, 4, 2, "#E6FFF2"], [2, 7, 8, 2, "#E6FFF2"], [2, 11, 3, 1, "#4DE8E0"], [5, 10, 3, 1, "#4DE8E0"], [8, 11, 3, 1, "#4DE8E0"], [11, 10, 3, 1, "#4DE8E0"], [3, 13, 10, 1, "#10F58A"]] },
  "nav-more": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[2, 4, 12, 1, "#98C9AF"], [5, 3, 2, 3, "#10F58A"], [2, 8, 12, 1, "#98C9AF"], [10, 7, 2, 3, "#4DE8E0"], [2, 12, 12, 1, "#98C9AF"], [4, 11, 2, 3, "#10F58A"]] },
  "app-radar-emblem": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 1, 6, 1, "#10F58A"], [3, 2, 2, 1, "#10F58A"], [11, 2, 2, 1, "#10F58A"], [2, 3, 1, 2, "#10F58A"], [13, 3, 1, 2, "#10F58A"], [1, 5, 1, 6, "#10F58A"], [14, 5, 1, 6, "#10F58A"], [2, 11, 1, 2, "#10F58A"], [13, 11, 1, 2, "#10F58A"], [3, 13, 2, 1, "#10F58A"], [11, 13, 2, 1, "#10F58A"], [5, 14, 6, 1, "#10F58A"], [6, 4, 4, 1, "#2D6348"], [6, 11, 4, 1, "#2D6348"], [4, 6, 1, 4, "#2D6348"], [11, 6, 1, 4, "#2D6348"], [7, 7, 2, 2, "#4DE8E0"], [9, 5, 1, 2, "#10F58A"], [10, 4, 1, 1, "#10F58A"], [4, 9, 2, 2, "#FACC15"]] },
  "carp-mirror": { viewBox: "0 0 24 16", width: 24, height: 16, rects: [[8, 2, 6, 1, "#438A67"], [7, 3, 8, 1, "#2D6348"], [1, 4, 2, 2, "#4DE8E0"], [2, 6, 2, 4, "#10F58A"], [1, 10, 2, 2, "#4DE8E0"], [4, 6, 2, 4, "#10F58A"], [6, 4, 11, 8, "#10F58A"], [17, 5, 3, 6, "#10F58A"], [20, 6, 2, 4, "#10F58A"], [7, 11, 10, 1, "#98C9AF"], [9, 12, 4, 1, "#438A67"], [8, 5, 2, 2, "#E6FFF2"], [11, 6, 2, 2, "#4DE8E0"], [13, 5, 2, 1, "#E6FFF2"], [9, 9, 2, 2, "#4DE8E0"], [19, 6, 1, 1, "#030A07"], [18, 6, 1, 1, "#E6FFF2"], [22, 9, 1, 2, "#4DE8E0"]] },
  "carp-common": { viewBox: "0 0 24 16", width: 24, height: 16, rects: [[8, 2, 6, 1, "#438A67"], [7, 3, 8, 1, "#2D6348"], [1, 4, 2, 2, "#98C9AF"], [2, 6, 2, 4, "#10F58A"], [1, 10, 2, 2, "#98C9AF"], [4, 6, 2, 4, "#10F58A"], [6, 4, 11, 8, "#10F58A"], [17, 5, 3, 6, "#10F58A"], [20, 6, 2, 4, "#10F58A"], [7, 5, 1, 1, "#E6FFF2"], [9, 5, 1, 1, "#E6FFF2"], [11, 5, 1, 1, "#E6FFF2"], [13, 5, 1, 1, "#E6FFF2"], [8, 7, 1, 1, "#E6FFF2"], [10, 7, 1, 1, "#E6FFF2"], [12, 7, 1, 1, "#E6FFF2"], [14, 7, 1, 1, "#E6FFF2"], [7, 9, 1, 1, "#98C9AF"], [9, 9, 1, 1, "#98C9AF"], [11, 9, 1, 1, "#98C9AF"], [13, 9, 1, 1, "#98C9AF"], [9, 12, 4, 1, "#438A67"], [19, 6, 1, 1, "#030A07"], [18, 6, 1, 1, "#E6FFF2"], [22, 9, 1, 2, "#98C9AF"]] },
  "rod-left": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[6, 13, 6, 1, "#438A67"], [8, 14, 2, 1, "#2D6348"], [9, 10, 2, 2, "#4DE8E0"], [9, 9, 1, 1, "#10F58A"], [11, 11, 2, 2, "#4DE8E0"], [9, 9, 2, 2, "#4DE8E0"], [7, 7, 2, 2, "#4DE8E0"], [5, 5, 2, 2, "#4DE8E0"], [3, 3, 2, 2, "#4DE8E0"], [2, 2, 1, 1, "#E6FFF2"], [2, 3, 1, 6, "#10F58A"]] },
  "rod-middle": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 13, 6, 1, "#438A67"], [7, 14, 2, 1, "#2D6348"], [7, 2, 2, 1, "#E6FFF2"], [7, 3, 2, 10, "#4DE8E0"], [6, 9, 1, 2, "#10F58A"], [9, 10, 2, 2, "#98C9AF"], [7, 1, 1, 1, "#10F58A"]] },
  "rod-right": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[4, 13, 6, 1, "#438A67"], [6, 14, 2, 1, "#2D6348"], [5, 10, 2, 2, "#4DE8E0"], [6, 9, 1, 1, "#10F58A"], [3, 11, 2, 2, "#4DE8E0"], [5, 9, 2, 2, "#4DE8E0"], [7, 7, 2, 2, "#4DE8E0"], [9, 5, 2, 2, "#4DE8E0"], [11, 3, 2, 2, "#4DE8E0"], [13, 2, 1, 1, "#E6FFF2"], [13, 3, 1, 6, "#10F58A"]] },
  "status-ready": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[2, 11, 2, 3, "#22C55E"], [5, 8, 2, 6, "#22C55E"], [8, 5, 2, 9, "#22C55E"], [11, 2, 2, 12, "#22C55E"]] },
  "status-offline": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 2, 2, 2, "#FF9F1C"], [6, 4, 4, 2, "#FF9F1C"], [5, 6, 6, 2, "#FF9F1C"], [4, 8, 8, 2, "#FF9F1C"], [3, 10, 10, 2, "#FF9F1C"], [2, 12, 12, 2, "#FF9F1C"], [7, 5, 2, 4, "#1F0F00"], [7, 10, 2, 2, "#1F0F00"]] },
  "status-sync": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[4, 3, 6, 2, "#4DE8E0"], [10, 2, 1, 4, "#4DE8E0"], [11, 3, 1, 2, "#4DE8E0"], [3, 5, 2, 3, "#4DE8E0"], [6, 11, 6, 2, "#22C55E"], [5, 10, 1, 4, "#22C55E"], [4, 11, 1, 2, "#22C55E"], [11, 8, 2, 3, "#22C55E"]] },
  "env-live": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 5, 2, 2, "#22C55E"], [7, 7, 2, 6, "#98C9AF"], [5, 13, 6, 1, "#438A67"], [4, 4, 1, 4, "#22C55E"], [2, 3, 1, 6, "#438A67"], [11, 4, 1, 4, "#22C55E"], [13, 3, 1, 6, "#438A67"]] },
  "env-test": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[6, 2, 4, 1, "#E6FFF2"], [7, 3, 2, 3, "#98C9AF"], [5, 6, 6, 2, "#98C9AF"], [4, 8, 8, 5, "#FACC15"], [5, 13, 6, 1, "#FACC15"], [6, 9, 2, 1, "#E6FFF2"]] },
  "env-demo": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 4, 6, 1, "#4DE8E0"], [3, 5, 2, 1, "#4DE8E0"], [11, 5, 2, 1, "#4DE8E0"], [2, 6, 1, 4, "#4DE8E0"], [13, 6, 1, 4, "#4DE8E0"], [3, 10, 2, 1, "#4DE8E0"], [11, 10, 2, 1, "#4DE8E0"], [5, 11, 6, 1, "#4DE8E0"], [6, 6, 4, 4, "#FACC15"], [7, 7, 2, 2, "#030A07"]] },
  "weather-pressure": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 1, 6, 1, "#4DE8E0"], [3, 2, 2, 1, "#4DE8E0"], [11, 2, 2, 1, "#4DE8E0"], [2, 3, 1, 9, "#4DE8E0"], [13, 3, 1, 9, "#4DE8E0"], [3, 12, 2, 1, "#4DE8E0"], [11, 12, 2, 1, "#4DE8E0"], [5, 13, 6, 1, "#4DE8E0"], [7, 3, 2, 1, "#98C9AF"], [4, 5, 1, 1, "#98C9AF"], [11, 5, 1, 1, "#98C9AF"], [4, 9, 1, 1, "#98C9AF"], [11, 9, 1, 1, "#98C9AF"], [7, 8, 2, 2, "#E6FFF2"], [9, 6, 1, 2, "#FF6B6B"], [10, 5, 1, 1, "#FF6B6B"]] },
  "trend-rising": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 3, 6, 2, "#22C55E"], [11, 5, 2, 4, "#22C55E"], [9, 5, 2, 2, "#22C55E"], [7, 7, 2, 2, "#22C55E"], [5, 9, 2, 2, "#22C55E"], [3, 11, 2, 2, "#22C55E"]] },
  "trend-falling": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[3, 3, 2, 2, "#FF9F1C"], [5, 5, 2, 2, "#FF9F1C"], [7, 7, 2, 2, "#FF9F1C"], [9, 9, 2, 2, "#FF9F1C"], [11, 7, 2, 4, "#FF9F1C"], [7, 11, 6, 2, "#FF9F1C"]] },
  "trend-steady": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[2, 7, 10, 2, "#98C9AF"], [10, 5, 2, 2, "#98C9AF"], [12, 7, 2, 2, "#98C9AF"], [10, 9, 2, 2, "#98C9AF"]] },
  "weather-wind": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[2, 4, 8, 2, "#4DE8E0"], [10, 3, 2, 1, "#4DE8E0"], [2, 8, 11, 2, "#E6FFF2"], [12, 7, 2, 1, "#E6FFF2"], [3, 12, 7, 2, "#4DE8E0"], [9, 14, 2, 1, "#4DE8E0"]] },
  "weather-temp": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 2, 2, 1, "#98C9AF"], [6, 3, 1, 7, "#98C9AF"], [9, 3, 1, 7, "#98C9AF"], [7, 4, 2, 6, "#10F58A"], [5, 10, 6, 4, "#10F58A"], [6, 14, 4, 1, "#10F58A"], [7, 11, 1, 1, "#E6FFF2"]] },
  "spawning-radar": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 1, 6, 1, "#438A67"], [5, 14, 6, 1, "#438A67"], [1, 5, 1, 6, "#438A67"], [14, 5, 1, 6, "#438A67"], [7, 2, 2, 2, "#2D6348"], [7, 12, 2, 2, "#2D6348"], [2, 7, 2, 2, "#2D6348"], [12, 7, 2, 2, "#2D6348"], [7, 7, 2, 2, "#10F58A"], [9, 5, 1, 2, "#10F58A"], [10, 4, 2, 2, "#10F58A"], [4, 4, 2, 2, "#FACC15"], [10, 10, 2, 2, "#FF6B6B"]] },
  "moon-gibbous": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 2, 6, 1, "#2D6348"], [3, 4, 2, 8, "#2D6348"], [5, 13, 6, 1, "#2D6348"], [6, 2, 5, 1, "#FACC15"], [5, 3, 7, 1, "#FACC15"], [5, 4, 8, 8, "#FACC15"], [5, 12, 7, 1, "#FACC15"], [6, 13, 5, 1, "#FACC15"], [9, 6, 2, 2, "#EAB308"]] },
  "moon-full": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 2, 6, 1, "#FACC15"], [4, 3, 8, 1, "#FACC15"], [3, 4, 10, 8, "#FACC15"], [4, 12, 8, 1, "#FACC15"], [5, 13, 6, 1, "#FACC15"], [5, 5, 2, 2, "#EAB308"], [9, 9, 2, 2, "#EAB308"]] },
  "moon-crescent": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[6, 2, 4, 1, "#FACC15"], [4, 3, 4, 2, "#FACC15"], [3, 5, 3, 6, "#FACC15"], [4, 11, 4, 2, "#FACC15"], [6, 13, 4, 1, "#FACC15"]] },
  "moon-rise": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 1, 2, 5, "#22C55E"], [6, 2, 4, 1, "#22C55E"], [5, 3, 6, 1, "#22C55E"], [5, 7, 6, 1, "#FACC15"], [4, 8, 8, 3, "#FACC15"], [2, 11, 12, 1, "#4DE8E0"], [4, 13, 8, 1, "#2D6348"]] },
  "moon-set": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 1, 2, 5, "#FF9F1C"], [5, 3, 6, 1, "#FF9F1C"], [6, 4, 4, 1, "#FF9F1C"], [5, 7, 6, 1, "#FACC15"], [4, 8, 8, 3, "#FACC15"], [2, 11, 12, 1, "#4DE8E0"], [4, 13, 8, 1, "#2D6348"]] },
  "lake-pin": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[6, 2, 4, 1, "#10F58A"], [5, 3, 6, 5, "#10F58A"], [7, 4, 2, 2, "#030A07"], [6, 8, 4, 2, "#10F58A"], [7, 10, 2, 2, "#10F58A"], [4, 13, 8, 1, "#4DE8E0"]] },
  "swim-peg": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 2, 2, 2, "#10F58A"], [5, 4, 6, 2, "#10F58A"], [4, 6, 8, 2, "#438A67"], [3, 8, 10, 4, "#2D6348"], [6, 7, 4, 5, "#030A07"], [7, 6, 2, 1, "#030A07"], [1, 12, 14, 1, "#4DE8E0"], [2, 11, 1, 2, "#98C9AF"], [13, 11, 1, 2, "#98C9AF"]] },
  "tackle-bait": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[4, 3, 4, 1, "#FF6B6B"], [3, 4, 6, 3, "#FF6B6B"], [4, 7, 4, 1, "#FF6B6B"], [4, 4, 1, 1, "#E6FFF2"], [8, 7, 4, 1, "#FACC15"], [7, 8, 6, 3, "#FACC15"], [8, 11, 4, 1, "#FACC15"], [8, 8, 1, 1, "#E6FFF2"], [9, 12, 2, 1, "#98C9AF"], [8, 13, 4, 1, "#4DE8E0"]] },
  "tackle-rig": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[6, 1, 4, 1, "#98C9AF"], [6, 2, 1, 2, "#98C9AF"], [9, 2, 1, 2, "#98C9AF"], [7, 4, 2, 2, "#4DE8E0"], [7, 6, 2, 5, "#E6FFF2"], [5, 11, 2, 2, "#E6FFF2"], [7, 13, 4, 1, "#E6FFF2"], [11, 10, 2, 3, "#E6FFF2"], [10, 9, 2, 1, "#10F58A"]] },
  "media-camera": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[6, 3, 4, 2, "#4DE8E0"], [2, 5, 12, 8, "#4DE8E0"], [6, 7, 4, 4, "#030A07"], [7, 8, 2, 2, "#E6FFF2"], [11, 6, 2, 1, "#E6FFF2"]] },
  "badge-pb": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[4, 2, 8, 5, "#FACC15"], [2, 3, 2, 3, "#FACC15"], [12, 3, 2, 3, "#FACC15"], [5, 7, 6, 2, "#FACC15"], [7, 9, 2, 3, "#FACC15"], [5, 12, 6, 2, "#FACC15"], [6, 3, 2, 2, "#E6FFF2"]] },
  "ui-plus": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 3, 2, 10, "#10F58A"], [3, 7, 10, 2, "#10F58A"]] },
  "ui-minus": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[3, 7, 10, 2, "#98C9AF"]] },
  "ui-edit": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[10, 2, 3, 3, "#4DE8E0"], [8, 4, 3, 3, "#4DE8E0"], [6, 6, 3, 3, "#4DE8E0"], [4, 8, 3, 3, "#4DE8E0"], [2, 10, 3, 3, "#E6FFF2"], [2, 12, 2, 2, "#10F58A"]] },
  "ui-trash": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[6, 2, 4, 1, "#FF6B6B"], [3, 3, 10, 2, "#FF6B6B"], [4, 5, 8, 9, "#FF6B6B"], [6, 7, 1, 5, "#1A0002"], [9, 7, 1, 5, "#1A0002"]] },
  "ui-close": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[3, 3, 2, 2, "#E6FFF2"], [5, 5, 2, 2, "#E6FFF2"], [7, 7, 2, 2, "#E6FFF2"], [9, 9, 2, 2, "#E6FFF2"], [11, 11, 2, 2, "#E6FFF2"], [11, 3, 2, 2, "#E6FFF2"], [9, 5, 2, 2, "#E6FFF2"], [5, 9, 2, 2, "#E6FFF2"], [3, 11, 2, 2, "#E6FFF2"]] },
  "ui-chevron-down": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[3, 5, 2, 2, "#98C9AF"], [5, 7, 2, 2, "#98C9AF"], [7, 9, 2, 2, "#98C9AF"], [9, 7, 2, 2, "#98C9AF"], [11, 5, 2, 2, "#98C9AF"]] },
  "ui-chevron-right": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 3, 2, 2, "#98C9AF"], [7, 5, 2, 2, "#98C9AF"], [9, 7, 2, 2, "#98C9AF"], [7, 9, 2, 2, "#98C9AF"], [5, 11, 2, 2, "#98C9AF"]] },
  "ui-filter": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[2, 3, 12, 2, "#4DE8E0"], [4, 5, 8, 2, "#4DE8E0"], [6, 7, 4, 3, "#4DE8E0"], [7, 10, 2, 4, "#4DE8E0"]] },
  "ui-compare": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[3, 4, 10, 2, "#4DE8E0"], [11, 2, 2, 2, "#4DE8E0"], [11, 6, 2, 2, "#4DE8E0"], [3, 10, 10, 2, "#10F58A"], [3, 8, 2, 2, "#10F58A"], [3, 12, 2, 2, "#10F58A"]] },
  "ui-ai-sparkle": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 2, 2, 12, "#10F58A"], [2, 7, 12, 2, "#10F58A"], [6, 5, 4, 6, "#4DE8E0"], [5, 6, 6, 4, "#4DE8E0"], [7, 7, 2, 2, "#E6FFF2"]] },
  "ui-clock": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 2, 6, 1, "#98C9AF"], [3, 3, 2, 1, "#98C9AF"], [11, 3, 2, 1, "#98C9AF"], [2, 4, 1, 8, "#98C9AF"], [13, 4, 1, 8, "#98C9AF"], [3, 12, 2, 1, "#98C9AF"], [11, 12, 2, 1, "#98C9AF"], [5, 13, 6, 1, "#98C9AF"], [7, 5, 2, 4, "#4DE8E0"], [9, 8, 2, 2, "#4DE8E0"]] },
  "ui-upload": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 2, 2, 7, "#4DE8E0"], [5, 4, 2, 2, "#4DE8E0"], [9, 4, 2, 2, "#4DE8E0"], [2, 10, 2, 3, "#98C9AF"], [12, 10, 2, 3, "#98C9AF"], [2, 12, 12, 2, "#98C9AF"]] },
  "ui-download": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 2, 2, 7, "#10F58A"], [5, 6, 2, 2, "#10F58A"], [9, 6, 2, 2, "#10F58A"], [2, 10, 2, 3, "#98C9AF"], [12, 10, 2, 3, "#98C9AF"], [2, 12, 12, 2, "#98C9AF"]] },
  "ui-lock": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[5, 2, 6, 2, "#98C9AF"], [4, 4, 2, 3, "#98C9AF"], [10, 4, 2, 3, "#98C9AF"], [3, 7, 10, 7, "#FACC15"], [7, 9, 2, 3, "#1A1400"]] },
  "ui-move-swim": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[2, 10, 3, 3, "#98C9AF"], [5, 11, 3, 1, "#4DE8E0"], [7, 5, 1, 6, "#4DE8E0"], [8, 4, 4, 2, "#4DE8E0"], [11, 2, 1, 2, "#10F58A"], [12, 4, 2, 2, "#10F58A"], [11, 6, 1, 2, "#10F58A"]] },
  "ui-stop": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[7, 1, 2, 6, "#FF6B6B"], [4, 3, 2, 1, "#FF6B6B"], [10, 3, 2, 1, "#FF6B6B"], [3, 4, 2, 2, "#FF6B6B"], [11, 4, 2, 2, "#FF6B6B"], [2, 6, 2, 4, "#FF6B6B"], [12, 6, 2, 4, "#FF6B6B"], [3, 10, 2, 2, "#FF6B6B"], [11, 10, 2, 2, "#FF6B6B"], [4, 12, 8, 1, "#FF6B6B"], [5, 13, 6, 1, "#FF6B6B"]] },
  "badge-blank": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[4, 2, 8, 2, "#98C9AF"], [3, 4, 1, 4, "#98C9AF"], [12, 4, 1, 4, "#98C9AF"], [4, 8, 8, 1, "#98C9AF"], [5, 9, 6, 1, "#438A67"], [6, 10, 4, 1, "#438A67"], [7, 11, 2, 4, "#2D6348"], [6, 5, 4, 2, "#438A67"]] },
  "ui-check": { viewBox: "0 0 16 16", width: 16, height: 16, rects: [[3, 8, 2, 2, "#22C55E"], [5, 10, 2, 2, "#22C55E"], [7, 8, 2, 2, "#22C55E"], [9, 6, 2, 2, "#22C55E"], [11, 4, 2, 2, "#22C55E"]] },
} as const satisfies Record<string, PixelIconDefinition>;

export type PixelIconName = keyof typeof PIXEL_ICONS;

export const PIXEL_ICON_NAMES = Object.keys(PIXEL_ICONS) as readonly PixelIconName[];

export interface PixelIconProps {
  readonly name: PixelIconName;
  /** Pixel height (width scales proportionally for 24x16 wide carp sprites). Defaults to 24. */
  readonly size?: number;
  readonly className?: string;
  /** Accessible label for standalone non-decorative icons. Omit when paired with visible text. */
  readonly label?: string;
}

export function PixelIcon({ name, size = 24, className, label }: PixelIconProps) {
  const def = PIXEL_ICONS[name];
  const scaledWidth = Math.round((size * def.width) / def.height);

  return (
    <svg
      width={scaledWidth}
      height={size}
      viewBox={def.viewBox}
      shapeRendering="crispEdges"
      xmlns="http://www.w3.org/2000/svg"
      className={className ? `inline-block shrink-0 ${className}` : "inline-block shrink-0"}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
      data-pixel-icon={name}
    >
      {def.rects.map(([x, y, w, h, fill], idx) => (
        <rect key={idx} x={x} y={y} width={w} height={h} fill={fill} />
      ))}
    </svg>
  );
}

/** Map canonical UK lunar phase names to the matching 8-bit moon sprite. */
export function getMoonPhaseIconName(phaseName: string): PixelIconName {
  const normalized = phaseName.trim().toLowerCase();
  if (normalized.includes("full")) {
    return "moon-full";
  }
  if (normalized.includes("gibbous")) {
    return "moon-gibbous";
  }
  return "moon-crescent";
}
