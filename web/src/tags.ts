// Play tag colours, the same as the bot's match cards (graphics/assets.py PLAY_TAG_STYLES).
// Each entry: fill and text colour; "solid" tags are drawn as a filled badge, the rest as a tinted outline.

export interface TagStyle {
  fill: string;
  ink: string;
  solid: boolean;
}

export const TAG_STYLES: Record<string, TagStyle> = {
  "MVP": { fill: "#685727", ink: "#eed68b", solid: false },
  "ACE": { fill: "#ffc43c", ink: "#281a00", solid: true },
  "KNIFE": { fill: "#ffe48c", ink: "#2d2000", solid: true },
  "4K": { fill: "#686227", ink: "#eee68b", solid: false },
  "3K": { fill: "#5c5436", ink: "#e0d4a0", solid: false },
  "CLUTCH": { fill: "#684d27", ink: "#eec58b", solid: false },
  "ENTRY": { fill: "#276847", ink: "#8beebd", solid: false },
  "SURVIVOR": { fill: "#276832", ink: "#8bee9c", solid: false },
  "ASSIST KING": { fill: "#27685d", ink: "#8beede", solid: false },
  "DAMAGE DEALER": { fill: "#426827", ink: "#b4ee8b", solid: false },
  "DINK MACHINE": { fill: "#326827", ink: "#9cee8b", solid: false },
  "OPERATOR": { fill: "#276268", ink: "#8be6ee", solid: false },
  "PLANTER": { fill: "#325d4f", ink: "#9cdec8", solid: false },
  "MARTYR": { fill: "#545042", ink: "#ece4c4", solid: false },
  "ECO FRAUD": { fill: "#4d2768", ink: "#c58bee", solid: false },
  "EXIT FARMER": { fill: "#372768", ink: "#a48bee", solid: false },
  "BODY SHOOTER": { fill: "#622768", ink: "#e68bee", solid: false },
  "PASSENGER": { fill: "#383856", ink: "#a5a5d4", solid: false },
  "KILL STEALER": { fill: "#6e1e50", ink: "#ff82c8", solid: false },
  "BAITED": { fill: "#682737", ink: "#ee8ba4", solid: false },
  "LVP": { fill: "#682727", ink: "#ee8b8b", solid: false },
  "VICTIM": { fill: "#7d1024", ink: "#ffc4cc", solid: true },
  "GIGA VICTIM": { fill: "#3c0610", ink: "#ff465a", solid: true },
  "PI": { fill: "#966228", ink: "#ffecc8", solid: true },
  "TEAM KILLER": { fill: "#c81e1e", ink: "#ffffff", solid: true },
  "CHOKER": { fill: "#683a20", ink: "#f0aa78", solid: false },
  "TOURIST": { fill: "#584834", ink: "#e0c4a0", solid: false },
  "KNIFED": { fill: "#2c2c34", ink: "#ff8c8c", solid: false },
  "AFK": { fill: "#464850", ink: "#cdd0da", solid: false },
};

const FALLBACK: TagStyle = { fill: "#44444e", ink: "#ebebf0", solid: false };

/** "CLUTCH x2" and "4K x1" share their base tag's colours. */
export function tagStyle(tag: string): TagStyle {
  return TAG_STYLES[tag.split(" x", 1)[0] ?? tag] ?? FALLBACK;
}
