// Shared chatbot theme palette — single source of truth used by the
// Customization live preview, the Embed page preview, and (resolved the same
// way) the embedded widget. Keeping it here means every preview renders the
// EXACT colors of the selected theme and they never drift apart.

export interface ChatTheme {
  id: string;
  name: string;
  header: string;
  bg: string;
  botMsg: string;
  userMsg: string;
  text: string;
  /** dark background → the widget flips a few UI affordances (scrollbar, etc.) */
  dark?: boolean;
}

export const CHAT_THEMES: ChatTheme[] = [
  { id: "default",  name: "Default",  header: "#6366f1", bg: "#ffffff", botMsg: "#f3f4f6", userMsg: "#6366f1", text: "#1f2937" },
  { id: "dark",     name: "Dark",     header: "#1e1e2e", bg: "#11111b", botMsg: "#2a2a3e", userMsg: "#6366f1", text: "#e2e8f0", dark: true },
  { id: "ocean",    name: "Ocean",    header: "#0ea5e9", bg: "#f0f9ff", botMsg: "#e0f2fe", userMsg: "#0ea5e9", text: "#0c4a6e" },
  { id: "sunset",   name: "Sunset",   header: "#f97316", bg: "#fff7ed", botMsg: "#ffedd5", userMsg: "#f97316", text: "#9a3412" },
  { id: "forest",   name: "Forest",   header: "#22c55e", bg: "#f0fdf4", botMsg: "#dcfce7", userMsg: "#22c55e", text: "#14532d" },
  { id: "rose",     name: "Rose",     header: "#f43f5e", bg: "#fff1f2", botMsg: "#ffe4e6", userMsg: "#f43f5e", text: "#881337" },
  { id: "midnight", name: "Midnight", header: "#4f46e5", bg: "#1e1b4b", botMsg: "#312e81", userMsg: "#6366f1", text: "#e0e7ff", dark: true },
  { id: "purple",   name: "Purple",   header: "#9333ea", bg: "#faf5ff", botMsg: "#f3e8ff", userMsg: "#9333ea", text: "#581c87" },
  { id: "teal",     name: "Teal",     header: "#0d9488", bg: "#f0fdfa", botMsg: "#ccfbf1", userMsg: "#0d9488", text: "#134e4a" },
  { id: "amber",    name: "Amber",    header: "#d97706", bg: "#fffbeb", botMsg: "#fef3c7", userMsg: "#d97706", text: "#78350f" },
  { id: "slate",    name: "Slate",    header: "#475569", bg: "#f8fafc", botMsg: "#e2e8f0", userMsg: "#475569", text: "#1e293b" },
  { id: "neon",     name: "Neon",     header: "#06b6d4", bg: "#0a0a1a", botMsg: "#1a1a3e", userMsg: "#06b6d4", text: "#e0f9ff", dark: true },
  { id: "sakura",   name: "Sakura",   header: "#ec4899", bg: "#fdf2f8", botMsg: "#fce7f3", userMsg: "#ec4899", text: "#831843" },
  { id: "coffee",   name: "Coffee",   header: "#7c3f00", bg: "#fdf6ee", botMsg: "#f5e0c0", userMsg: "#7c3f00", text: "#3b1f0a" },
];

// 50 additional premium themes revealed via the "More Themes" button on the
// Customization page. Grouped loosely by mood for variety; every entry is a
// distinct palette (header / panel bg / bot bubble / user bubble / text).
export const MORE_THEMES: ChatTheme[] = [
  // ── Professional / corporate ──
  { id: "corporate-navy", name: "Corporate Navy", header: "#1e3a8a", bg: "#f8fafc", botMsg: "#e2e8f0", userMsg: "#1e3a8a", text: "#1e293b" },
  { id: "graphite",       name: "Graphite",       header: "#374151", bg: "#f9fafb", botMsg: "#f3f4f6", userMsg: "#374151", text: "#111827" },
  { id: "royal-blue",     name: "Royal Blue",     header: "#1d4ed8", bg: "#eff6ff", botMsg: "#dbeafe", userMsg: "#1d4ed8", text: "#1e3a8a" },
  { id: "emerald-pro",    name: "Emerald Pro",    header: "#047857", bg: "#f0fdf4", botMsg: "#d1fae5", userMsg: "#047857", text: "#064e3b" },
  { id: "burgundy",       name: "Burgundy",       header: "#9f1239", bg: "#fff1f2", botMsg: "#ffe4e6", userMsg: "#9f1239", text: "#4c0519" },
  { id: "steel-blue",     name: "Steel Blue",     header: "#1e5a82", bg: "#f1f5f9", botMsg: "#dbeafe", userMsg: "#1e5a82", text: "#0f172a" },
  { id: "charcoal-gold",  name: "Charcoal Gold",  header: "#1f2937", bg: "#fefce8", botMsg: "#fef3c7", userMsg: "#ca8a04", text: "#1f2937" },
  { id: "oxford",         name: "Oxford",         header: "#0f172a", bg: "#f8fafc", botMsg: "#e2e8f0", userMsg: "#334155", text: "#0f172a" },
  // ── Dark / moody ──
  { id: "obsidian",       name: "Obsidian",       header: "#18181b", bg: "#09090b", botMsg: "#27272a", userMsg: "#6366f1", text: "#fafafa", dark: true },
  { id: "carbon",         name: "Carbon",         header: "#1f2937", bg: "#111827", botMsg: "#374151", userMsg: "#3b82f6", text: "#f9fafb", dark: true },
  { id: "dracula",        name: "Dracula",        header: "#6272a4", bg: "#282a36", botMsg: "#44475a", userMsg: "#bd93f9", text: "#f8f8f2", dark: true },
  { id: "nord",           name: "Nord",           header: "#5e81ac", bg: "#2e3440", botMsg: "#3b4252", userMsg: "#88c0d0", text: "#eceff4", dark: true },
  { id: "deep-sea",       name: "Deep Sea",       header: "#0e7490", bg: "#082f49", botMsg: "#0e3a5c", userMsg: "#22d3ee", text: "#e0f2fe", dark: true },
  { id: "wine-noir",      name: "Wine Noir",      header: "#b91c1c", bg: "#1c1917", botMsg: "#292524", userMsg: "#ef4444", text: "#fafaf9", dark: true },
  { id: "emerald-night",  name: "Emerald Night",  header: "#059669", bg: "#052e22", botMsg: "#064e3b", userMsg: "#34d399", text: "#d1fae5", dark: true },
  { id: "plum-noir",      name: "Plum Noir",      header: "#9333ea", bg: "#1a0b2e", botMsg: "#2e1a47", userMsg: "#c084fc", text: "#f5f3ff", dark: true },
  { id: "midnight-blue",  name: "Midnight Blue",  header: "#2563eb", bg: "#0f172a", botMsg: "#1e293b", userMsg: "#60a5fa", text: "#e2e8f0", dark: true },
  { id: "onyx-rose",      name: "Onyx Rose",      header: "#e11d48", bg: "#1c1917", botMsg: "#2a1215", userMsg: "#fb7185", text: "#ffe4e6", dark: true },
  // ── Cyan / teal ──
  { id: "cyan-pop",       name: "Cyan Pop",       header: "#0891b2", bg: "#ecfeff", botMsg: "#cffafe", userMsg: "#0891b2", text: "#164e63" },
  { id: "lagoon",         name: "Lagoon",         header: "#0e7490", bg: "#ecfeff", botMsg: "#cffafe", userMsg: "#06b6d4", text: "#164e63" },
  { id: "seafoam",        name: "Seafoam",        header: "#14b8a6", bg: "#f0fdfa", botMsg: "#ccfbf1", userMsg: "#14b8a6", text: "#115e59" },
  { id: "sky-blue",       name: "Sky Blue",       header: "#0284c7", bg: "#f0f9ff", botMsg: "#e0f2fe", userMsg: "#0284c7", text: "#075985" },
  { id: "aqua-mint",      name: "Aqua Mint",      header: "#2dd4bf", bg: "#f0fdfa", botMsg: "#ccfbf1", userMsg: "#5eead4", text: "#134e4a" },
  // ── Green / nature ──
  { id: "sage",           name: "Sage",           header: "#4d7c0f", bg: "#f7fee7", botMsg: "#ecfccb", userMsg: "#65a30d", text: "#1a2e05" },
  { id: "moss",           name: "Moss",           header: "#3f6212", bg: "#f1f8e9", botMsg: "#dcedc8", userMsg: "#558b2f", text: "#1b3409" },
  { id: "mint-fresh",     name: "Mint Fresh",     header: "#10b981", bg: "#ecfdf5", botMsg: "#d1fae5", userMsg: "#34d399", text: "#065f46" },
  { id: "olive",          name: "Olive",          header: "#6b7d2a", bg: "#fafde7", botMsg: "#f0f5cb", userMsg: "#84960f", text: "#364110" },
  { id: "fern",           name: "Fern",           header: "#16a34a", bg: "#f0fdf4", botMsg: "#dcfce7", userMsg: "#16a34a", text: "#14532d" },
  { id: "jungle",         name: "Jungle",         header: "#15803d", bg: "#f0fdf4", botMsg: "#bbf7d0", userMsg: "#15803d", text: "#14532d" },
  // ── Warm / amber ──
  { id: "honey",          name: "Honey",          header: "#d97706", bg: "#fffbeb", botMsg: "#fef3c7", userMsg: "#f59e0b", text: "#78350f" },
  { id: "citrus",         name: "Citrus",         header: "#f59e0b", bg: "#fffbeb", botMsg: "#fef9c3", userMsg: "#f59e0b", text: "#713f12" },
  { id: "butter",         name: "Butter",         header: "#eab308", bg: "#fefce8", botMsg: "#fef9c3", userMsg: "#facc15", text: "#713f12" },
  { id: "caramel",        name: "Caramel",        header: "#b45309", bg: "#fffaf0", botMsg: "#fde68a", userMsg: "#d97706", text: "#7c2d12" },
  { id: "clay",           name: "Clay",           header: "#c2410c", bg: "#fff7ed", botMsg: "#ffedd5", userMsg: "#ea580c", text: "#7c2d12" },
  { id: "cocoa",          name: "Cocoa",          header: "#78350f", bg: "#fef3c7", botMsg: "#fde68a", userMsg: "#92400e", text: "#451a03" },
  // ── Orange / red ──
  { id: "tangerine",      name: "Tangerine",      header: "#ea580c", bg: "#fff7ed", botMsg: "#ffedd5", userMsg: "#ea580c", text: "#7c2d12" },
  { id: "cherry",         name: "Cherry",         header: "#e11d48", bg: "#fff1f2", botMsg: "#ffe4e6", userMsg: "#e11d48", text: "#881337" },
  { id: "crimson",        name: "Crimson",        header: "#dc2626", bg: "#fef2f2", botMsg: "#fee2e2", userMsg: "#dc2626", text: "#7f1d1d" },
  { id: "coral",          name: "Coral",          header: "#fb7185", bg: "#fff1f2", botMsg: "#ffe4e6", userMsg: "#f43f5e", text: "#9f1239" },
  // ── Pink / magenta ──
  { id: "bubblegum",      name: "Bubblegum",      header: "#ec4899", bg: "#fdf4ff", botMsg: "#fae8ff", userMsg: "#d946ef", text: "#701a75" },
  { id: "blush",          name: "Blush",          header: "#f472b6", bg: "#fdf2f8", botMsg: "#fce7f3", userMsg: "#ec4899", text: "#831843" },
  { id: "magenta",        name: "Magenta",        header: "#c026d3", bg: "#fdf4ff", botMsg: "#f5d0fe", userMsg: "#c026d3", text: "#701a75" },
  { id: "flamingo",       name: "Flamingo",       header: "#fb7185", bg: "#fff1f2", botMsg: "#ffe4e6", userMsg: "#f472b6", text: "#9f1239" },
  { id: "fuchsia",        name: "Fuchsia",        header: "#d946ef", bg: "#fdf4ff", botMsg: "#fae8ff", userMsg: "#a21caf", text: "#701a75" },
  // ── Purple / violet ──
  { id: "lavender",       name: "Lavender",       header: "#a78bfa", bg: "#f5f3ff", botMsg: "#ede9fe", userMsg: "#a78bfa", text: "#5b21b6" },
  { id: "violet-pop",     name: "Violet Pop",     header: "#7c3aed", bg: "#f5f3ff", botMsg: "#ede9fe", userMsg: "#7c3aed", text: "#4c1d95" },
  { id: "indigo",         name: "Indigo",         header: "#4f46e5", bg: "#eef2ff", botMsg: "#e0e7ff", userMsg: "#4f46e5", text: "#312e81" },
  { id: "grape",          name: "Grape",          header: "#9333ea", bg: "#faf5ff", botMsg: "#f3e8ff", userMsg: "#9333ea", text: "#581c87" },
  // ── Pastel / soft ──
  { id: "peach-soft",     name: "Peach",          header: "#fda4af", bg: "#fff1f2", botMsg: "#ffe4e6", userMsg: "#fb7185", text: "#9f1239" },
  { id: "periwinkle",     name: "Periwinkle",     header: "#818cf8", bg: "#eef2ff", botMsg: "#e0e7ff", userMsg: "#818cf8", text: "#3730a3" },
];

/** Every theme (base + premium) — used for resolution + the More Themes modal. */
export const ALL_THEMES: ChatTheme[] = [...CHAT_THEMES, ...MORE_THEMES];

export interface ResolvedPalette {
  header: string;
  panelBg: string;
  botMsgBg: string;
  userMsgBg: string;
  textColor: string;
  inputBg: string;
  dark: boolean;
}

export interface ThemeOverrides {
  theme_color?: string;
  bg_color?: string;
  bot_msg_color?: string;
  user_msg_color?: string;
  text_color?: string;
  input_bg_color?: string;
}

export function getChatTheme(id?: string): ChatTheme {
  return ALL_THEMES.find((t) => t.id === id) ?? CHAT_THEMES[0];
}

/** Resolve a theme id + optional per-field overrides into concrete colors —
 *  the exact same precedence the widget and customization preview use. */
export function resolveChatTheme(chatThemeId?: string, o: ThemeOverrides = {}): ResolvedPalette {
  const t = getChatTheme(chatThemeId);
  const panelBg = o.bg_color || t.bg;
  return {
    header: o.theme_color || t.header,
    panelBg,
    botMsgBg: o.bot_msg_color || t.botMsg,
    userMsgBg: o.user_msg_color || t.userMsg,
    textColor: o.text_color || t.text,
    inputBg: o.input_bg_color || panelBg,
    dark: !!t.dark,
  };
}
