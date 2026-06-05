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
  return CHAT_THEMES.find((t) => t.id === id) ?? CHAT_THEMES[0];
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
