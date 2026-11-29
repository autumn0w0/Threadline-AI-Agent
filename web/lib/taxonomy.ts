// Mirrors data/taxonomy.py. The backend normalises again, so these only drive the pickers.
export const CATEGORIES = ["top", "bottom", "outerwear", "footwear", "dress", "accessory"] as const;
export type Category = (typeof CATEGORIES)[number];

export const COLORS = [
  "black", "white", "grey", "beige", "cream", "brown", "tan", "khaki", "navy",
  "blue", "light blue", "teal", "green", "olive", "red", "burgundy", "pink",
  "purple", "yellow", "orange", "gold", "silver", "multicolor",
];
export const PATTERNS = [
  "solid", "striped", "checked", "plaid", "floral", "polka dot", "graphic",
  "animal print", "camouflage", "geometric", "abstract", "other",
];
export const FORMALITY = ["athletic", "lounge", "casual", "smart casual", "business", "formal"];
export const SEASONS = ["spring", "summer", "autumn", "winter"];

// Rough swatches for the colour chips
export const SWATCH: Record<string, string> = {
  black: "#111", white: "#fff", grey: "#9ca3af", beige: "#e8dcc4", cream: "#f8f1e0", brown: "#7c4a26",
  tan: "#c9a27a", khaki: "#b5a66b", navy: "#1e2a4a", blue: "#2f6fd6", "light blue": "#9cc8f2", teal: "#118a8a",
  green: "#2f8f46", olive: "#6b7a34", red: "#d23a32", burgundy: "#6e1a2b", pink: "#f2a3c0", purple: "#7d4fb5",
  yellow: "#f2cf3a", orange: "#ec8a2f", gold: "#c9a227", silver: "#c0c4cc",
  multicolor: "conic-gradient(red, orange, yellow, green, blue, purple, red)",
};
