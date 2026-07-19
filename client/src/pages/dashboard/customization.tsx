import { useState, useEffect, useRef } from "react";
import { motion } from "framer-motion";
import {
  Save, Loader2, Bot, MessageCircle, Sparkles, Zap, Heart, Star,
  HelpCircle, MessageSquare, Upload, Check, ToggleLeft, ToggleRight,
  Smile, Headphones, Shield, Rocket, Phone, Lightbulb, Brain,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { CHAT_THEMES, MORE_THEMES, getChatTheme } from "@/lib/chat-themes";
import { parseApiError } from "@/lib/api-error";
import { FormPageSkeleton } from "@/components/skeletons";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";

// ── Types ──────────────────────────────────────────────────────────────────────
interface WidgetAppearance {
  bot_name: string;
  avatar_url: string;
  theme_color: string;
  welcome_message: string;
  icon_style: string;
  icon_glow: boolean;
  chat_theme: string;
  button_shape: string;
  button_size: string;
  user_msg_color: string;
  bot_msg_color: string;
  bg_color: string;
  text_color: string;
  // Bottom typing-panel background (textarea + send-button strip)
  input_bg_color: string;
  // Secondary UI elements (timestamps, copy button, footer, feedback icons)
  ui_accent_color: string;
  custom_css: string;
}

// Themes available on the Free plan. Anything else needs a paid plan.
const LIMITED_THEME_IDS = new Set(["default", "dark", "ocean"]);

// ── Defaults ───────────────────────────────────────────────────────────────────
const defaultAppearance: WidgetAppearance = {
  bot_name: "Assistant",
  avatar_url: "",
  theme_color: "#6366f1",
  welcome_message: "Hi! How can I help you today?",
  icon_style: "message",
  icon_glow: false,
  chat_theme: "default",
  button_shape: "circle",
  button_size: "md",
  user_msg_color: "",
  bot_msg_color: "",
  bg_color: "",
  text_color: "",
  input_bg_color: "",
  ui_accent_color: "",
  custom_css: "",
};

// ── Icon options ───────────────────────────────────────────────────────────────
const ICON_OPTIONS = [
  { id: "message",    label: "Message",    Icon: MessageCircle },
  { id: "bot",        label: "Robot",      Icon: Bot },
  { id: "sparkle",    label: "Sparkle",    Icon: Sparkles },
  { id: "zap",        label: "Zap",        Icon: Zap },
  { id: "heart",      label: "Heart",      Icon: Heart },
  { id: "star",       label: "Star",       Icon: Star },
  { id: "help",       label: "Help",       Icon: HelpCircle },
  { id: "square",     label: "Chat",       Icon: MessageSquare },
  { id: "smile",      label: "Smile",      Icon: Smile },
  { id: "headphones", label: "Support",    Icon: Headphones },
  { id: "shield",     label: "Shield",     Icon: Shield },
  { id: "rocket",     label: "Rocket",     Icon: Rocket },
  { id: "phone",      label: "Phone",      Icon: Phone },
  { id: "lightbulb",  label: "Idea",       Icon: Lightbulb },
  { id: "brain",      label: "Brain",      Icon: Brain },
  { id: "custom",     label: "Upload",     Icon: Upload },
];

// ── Button sizes ───────────────────────────────────────────────────────────────
const BUTTON_SIZES = [
  { id: "sm", label: "Small",   px: 44, iconPx: 20 },
  { id: "md", label: "Medium",  px: 56, iconPx: 26 },
  { id: "lg", label: "Large",   px: 64, iconPx: 30 },
  { id: "xl", label: "X-Large", px: 76, iconPx: 36 },
];

// ── Button shapes ──────────────────────────────────────────────────────────────
const BUTTON_SHAPES = [
  { id: "circle",   label: "Circle",    radius: "9999px" },
  { id: "rounded",  label: "Rounded",   radius: "16px" },
  { id: "square",   label: "Square",    radius: "6px" },
  { id: "triangle", label: "Triangle",  radius: "0" },
  { id: "blob",     label: "Blob",      radius: "40% 60% 60% 40% / 60% 40% 60% 40%" },
  { id: "drop",     label: "Teardrop",  radius: "50% 50% 50% 0" },
  { id: "notch",    label: "Notch",     radius: "50% 50% 0 50%" },
  { id: "icon",     label: "Icon only", radius: "9999px", iconOnly: true },
];

// Compute a rounded-triangle clip-path path() for a given square size in px.
// Uses quadratic bezier curves at each corner so edges are genuinely curved.
function roundedTriPath(s: number): string {
  const r = s * 0.14;
  const T: [number, number] = [s * 0.5,  s * 0.1 ];
  const L: [number, number] = [s * 0.07, s * 0.9 ];
  const R: [number, number] = [s * 0.93, s * 0.9 ];
  const unit = (a: [number, number], b: [number, number]): [number, number] => {
    const dx = b[0] - a[0], dy = b[1] - a[1], d = Math.sqrt(dx * dx + dy * dy);
    return [dx / d, dy / d];
  };
  const mv = (v: [number, number], u: [number, number], dist: number): [number, number] =>
    [v[0] + u[0] * dist, v[1] + u[1] * dist];
  const f = (n: number) => Math.round(n * 10) / 10;
  const c = (p: [number, number]) => `${f(p[0])} ${f(p[1])}`;
  const TI = mv(T, unit(T, R), r), TO = mv(T, unit(T, L), r);
  const LI = mv(L, unit(L, T), r), LO = mv(L, unit(L, R), r);
  const RI = mv(R, unit(R, L), r), RO = mv(R, unit(R, T), r);
  return `path('M ${c(TI)} Q ${c(T)} ${c(TO)} L ${c(LI)} Q ${c(L)} ${c(LO)} L ${c(RI)} Q ${c(R)} ${c(RO)} Z')`;
}

function getShapeClip(id: string, sizePx: number): string {
  if (id === "triangle") return roundedTriPath(sizePx);
  return "none";
}

// ── Chat themes ────────────────────────────────────────────────────────────────
// CHAT_THEMES now lives in @/lib/chat-themes (shared with the Embed preview so
// both render the exact same theme colors). Imported at the top of this file.

// ── Helpers ────────────────────────────────────────────────────────────────────
function hexToRgba(hex: string, alpha: number): string {
  const r = parseInt(hex.slice(1, 3), 16) || 99;
  const g = parseInt(hex.slice(3, 5), 16) || 102;
  const b = parseInt(hex.slice(5, 7), 16) || 241;
  return `rgba(${r},${g},${b},${alpha})`;
}

// ── Live preview ───────────────────────────────────────────────────────────────
function LivePreview({ appearance }: { appearance: WidgetAppearance }) {
  const theme = getChatTheme(appearance.chat_theme);
  const headerBg = appearance.theme_color || theme.header;
  const iconOpt = ICON_OPTIONS.find((i) => i.id === appearance.icon_style);
  const IconComp = iconOpt?.Icon ?? MessageCircle;
  const shapeObj = BUTTON_SHAPES.find((s) => s.id === appearance.button_shape) ?? BUTTON_SHAPES[0];
  const sizeObj = BUTTON_SIZES.find((s) => s.id === appearance.button_size) ?? BUTTON_SIZES[1];

  // Effective colors (custom overrides theme)
  const userMsgBg = appearance.user_msg_color || theme.userMsg;
  const botMsgBg  = appearance.bot_msg_color  || theme.botMsg;
  const panelBg   = appearance.bg_color       || theme.bg;
  const msgText   = appearance.text_color     || theme.text;
  // New: typing-panel background falls back to panelBg if not set
  const inputBg   = appearance.input_bg_color || panelBg;
  // New: UI accent (timestamps / copy / footer) defaults to the bot-text color
  const uiAccent  = appearance.ui_accent_color || theme.text;

  const isIconOnly = shapeObj.iconOnly;

  const glowStyle = appearance.icon_glow && !isIconOnly
    ? { boxShadow: `0 0 18px 6px ${hexToRgba(headerBg, 0.6)}, 0 4px 12px rgba(0,0,0,.2)` }
    : isIconOnly
      ? { boxShadow: "none" }
      : { boxShadow: "0 4px 12px rgba(0,0,0,.25)" };

  const btnStyle: React.CSSProperties = {
    borderRadius: shapeObj.radius,
    clipPath: getShapeClip(shapeObj.id, sizeObj.px),
    background: isIconOnly ? "transparent" : headerBg,
    color: isIconOnly ? headerBg : "#fff",
    ...glowStyle,
  };

  return (
    <div className="flex flex-col items-center gap-5">
      {/* Floating chat button + name label */}
      <div className="flex flex-col items-center gap-1.5">
        <div
          className="flex items-center justify-center transition-all duration-300"
          style={{ ...btnStyle, width: sizeObj.px, height: sizeObj.px }}
        >
          {appearance.icon_style === "custom" && appearance.avatar_url ? (
            <img src={appearance.avatar_url} alt="" style={{ width: sizeObj.iconPx, height: sizeObj.iconPx }} className="rounded-full object-cover" />
          ) : (
            <IconComp size={sizeObj.iconPx} />
          )}
        </div>
        <span className="text-xs font-semibold text-center" style={{ color: isIconOnly ? headerBg : "rgba(255,255,255,.85)", textShadow: isIconOnly ? "none" : "0 1px 3px rgba(0,0,0,.4)" }}>
          {appearance.bot_name || "Assistant"}
        </span>
      </div>

      {/* Mini chat panel */}
      <div
        className="w-52 rounded-2xl overflow-hidden shadow-2xl"
        style={{ background: panelBg, fontFamily: "system-ui" }}
      >
        {/* Header */}
        <div className="flex items-center gap-2 px-3 py-2.5" style={{ background: headerBg }}>
          <div className="w-6 h-6 rounded-full flex items-center justify-center text-white" style={{ background: "rgba(0,0,0,.2)" }}>
            <IconComp size={13} />
          </div>
          <span className="text-white text-xs font-semibold truncate">{appearance.bot_name || "Assistant"}</span>
        </div>
        {/* Messages */}
        <div className="p-2.5 space-y-2">
          <div>
            <div
              className="rounded-xl rounded-tl-sm px-3 py-2 text-xs max-w-[85%]"
              style={{ background: botMsgBg, color: msgText }}
            >
              {appearance.welcome_message.slice(0, 48) || "Hi! How can I help?"}
            </div>
            {/* Timestamp + copy stub, uses the new ui_accent_color */}
            <div className="flex items-center gap-2 mt-0.5 ml-1 text-[8px]" style={{ color: uiAccent }}>
              <span>9:41 AM</span>
              <span className="opacity-50">·</span>
              <span className="opacity-80">⧉ Copy</span>
            </div>
          </div>
          <div
            className="rounded-xl rounded-tr-sm px-3 py-2 text-xs max-w-[75%] ml-auto text-white"
            style={{ background: userMsgBg }}
          >
            Sure, thanks!
          </div>
        </div>
        {/* Input bar, the input_bg_color tints ONLY the inner input field,
            not the surrounding form padding/buttons. The wrapper keeps the
            chat-panel background so the typing color is scoped exactly to
            "where you actually type", matching the embedded widget. */}
        <div className="px-2.5 pb-2.5 pt-1" style={{ background: panelBg }}>
          <div
            className="rounded-full h-7 text-xs flex items-center px-3 border"
            style={{ background: inputBg, color: msgText, borderColor: "rgba(0,0,0,.1)" }}
          >
            <span className="opacity-50">Type a message…</span>
          </div>
        </div>
      </div>
    </div>
  );
}

// ── Colour picker row ──────────────────────────────────────────────────────────
function ColorRow({
  label, hint, value, placeholder, onChange,
}: {
  label: string; hint?: string; value: string; placeholder: string;
  onChange: (v: string) => void;
}) {
  const effective = value || placeholder;
  return (
    <div>
      <Label className="text-xs text-muted-foreground uppercase tracking-wide">{label}</Label>
      {hint && <p className="text-xs text-muted-foreground mt-0.5 mb-2">{hint}</p>}
      <div className="flex gap-2 mt-2 items-center">
        <input
          type="color"
          value={effective}
          onChange={(e) => onChange(e.target.value)}
          className="w-10 h-10 rounded-lg border border-border cursor-pointer bg-transparent flex-shrink-0"
        />
        <input
          type="text"
          value={value}
          onChange={(e) => {
            const v = e.target.value;
            if (v === "" || /^#?[0-9A-Fa-f]{0,6}$/.test(v.replace(/^#/, ""))) {
              onChange(v.startsWith("#") || v === "" ? v : `#${v}`);
            }
          }}
          placeholder={placeholder}
          className="flex-1 bg-background border border-input rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary/50"
        />
        {value && (
          <button
            type="button"
            onClick={() => onChange("")}
            className="text-xs text-muted-foreground hover:text-foreground border border-border rounded-lg px-2 py-2 flex-shrink-0"
            title="Reset to theme default"
          >
            Reset
          </button>
        )}
      </div>
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────
export default function Customization() {
  const [appearance, setAppearance] = useState<WidgetAppearance>(defaultAppearance);
  const [moreThemesOpen, setMoreThemesOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const { toast } = useToast();
  const { projectId, token } = useAuth();
  // Bug 1 + Bug 2: derive plan-based capability flags so the UI can mirror
  // the same enforcement the backend applies on save.
  const { features } = usePlan();
  const themesAvailable: string = (features as { themes?: string } | null)?.themes ?? "limited";
  const allowCustomCss: boolean = (features as { custom_css?: boolean } | null)?.custom_css === true;
  const isThemeLocked = (id: string): boolean =>
    themesAvailable === "limited" && !LIMITED_THEME_IDS.has(id);
  const pid = projectId ?? "";
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Merge an API payload over the defaults, dropping null/undefined values so a
  // stored null never clobbers a string default. Without this, a project with
  // welcome_message/custom_css stored as null makes appearance.* null and the
  // render crashes on .length / .slice ("Cannot read properties of null").
  const mergeAppearance = (incoming: Record<string, unknown> | null | undefined): WidgetAppearance => {
    const clean: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(incoming ?? {})) {
      if (v !== null && v !== undefined) clean[k] = v;
    }
    return { ...defaultAppearance, ...clean } as WidgetAppearance;
  };

  // Load widget config on mount
  useEffect(() => {
    if (!pid) return;
    let cancelled = false;
    const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    fetch(`/api/projects/${pid}/widget-config`, { headers })
      .then((r) => (r.ok ? r.json() : null))
      .then((wc) => {
        if (cancelled) return;
        if (wc) setAppearance(mergeAppearance(wc));
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [pid]);

  // Save widget config. Adopts the response body as the new state so concurrent
  // edits in another tab (e.g. the Embed page) get reconciled in this page on
  // the next save instead of silently overwritten by stale form state (Bug 10).
  const handleSave = async () => {
    if (!pid) return;
    // Bug 1 (client side): catch a locked theme before the server bounces it
    if (isThemeLocked(appearance.chat_theme)) {
      toast({
        title: "Theme requires a paid plan",
        description: `'${appearance.chat_theme}' is not available on the Free plan. Pick Default, Dark, or Ocean, or upgrade.`,
        variant: "destructive",
      });
      return;
    }
    setSaving(true);
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      };
      // Bug 2 (client side): only send custom_css when the user can actually use it
      const payload = allowCustomCss
        ? appearance
        : { ...appearance, custom_css: "" };
      const res = await fetch(`/api/projects/${pid}/widget-config`, { method: "PUT", headers, body: JSON.stringify(payload) });
      if (res.ok) {
        // Bug 10 (partial fix): the PUT response is the merged authoritative
        // config. Adopt it so subsequent saves don't echo a stale snapshot.
        const data = await res.json().catch(() => null);
        if (data) setAppearance(mergeAppearance(data));
        toast({ title: "Saved", description: "Customizations saved successfully." });
      } else {
        // Use the shared parser: a 422's `detail` is an array of objects, and
        // passing that straight to toast() rendered objects as React children
        // and white-screened the page (hit when saving a premium "More Themes"
        // theme the backend didn't recognise).
        const message = await parseApiError(res);
        toast({ title: "Error", description: message, variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  // Handle custom icon upload, resize to 64×64 data URL client-side
  const handleIconUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      toast({ title: "Image too large", description: "Please use an image under 5MB.", variant: "destructive" });
      return;
    }
    const img = new Image();
    const objectUrl = URL.createObjectURL(file);
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      toast({ title: "Invalid image", description: "Could not load that image file.", variant: "destructive" });
    };
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = 64;
      canvas.height = 64;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        URL.revokeObjectURL(objectUrl);
        toast({ title: "Error", description: "Failed to process the image.", variant: "destructive" });
        return;
      }
      ctx.drawImage(img, 0, 0, 64, 64);
      const dataUrl = canvas.toDataURL("image/jpeg", 0.85);
      setAppearance((a) => ({ ...a, avatar_url: dataUrl, icon_style: "custom" }));
      URL.revokeObjectURL(objectUrl);
    };
    img.src = objectUrl;
    e.target.value = "";
  };

  if (loading) {
    return <FormPageSkeleton sections={4} />;
  }

  const activeTheme = getChatTheme(appearance.chat_theme);

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="max-w-6xl space-y-6">
      {/* Header, stacks vertically on mobile so the Save button doesn't
          collide with (or get pushed off) the title on small viewports. */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Customization</h1>
          <p className="text-sm sm:text-base text-muted-foreground mt-1.5">Design your chatbot's look, feel, and personality.</p>
        </div>
        <Button onClick={handleSave} disabled={saving} className="rounded-full gap-2 px-5 w-full sm:w-auto">
          {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
          {saving ? "Saving…" : "Save Changes"}
        </Button>
      </div>

      <div className="grid lg:grid-cols-3 gap-6">
        {/* ── Left / settings ─────────────────────────────────────────────── */}
        <div className="lg:col-span-2 space-y-6">

          {/* Bot Icon + Shape */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-6 py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Chat Button</h3>
              <p className="text-xs text-muted-foreground mt-0.5">Choose an icon, shape, and whether it glows.</p>
            </div>
            <div className="p-6 space-y-6">

              {/* Icon grid */}
              <div>
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Icon</Label>
                <div className="grid grid-cols-5 sm:grid-cols-8 lg:grid-cols-5 xl:grid-cols-8 gap-2 mt-3">
                  {ICON_OPTIONS.map(({ id, label, Icon }) => {
                    const isSelected = appearance.icon_style === id;
                    if (id === "custom") {
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => fileInputRef.current?.click()}
                          className={`group relative flex flex-col items-center gap-1.5 p-3 rounded-xl border transition-all duration-150 ${
                            isSelected
                              ? "border-primary bg-primary/10 text-primary"
                              : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50"
                          }`}
                          title="Upload custom icon"
                        >
                          {appearance.icon_style === "custom" && appearance.avatar_url ? (
                            <img src={appearance.avatar_url} alt="" className="w-7 h-7 rounded-full object-cover" />
                          ) : (
                            <Icon size={22} />
                          )}
                          <span className="text-[10px] leading-none">{label}</span>
                          {isSelected && (
                            <span className="absolute -top-1 -right-1 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                              <Check size={10} className="text-white" />
                            </span>
                          )}
                        </button>
                      );
                    }
                    return (
                      <button
                        key={id}
                        type="button"
                        onClick={() => setAppearance((a) => ({ ...a, icon_style: id }))}
                        className={`relative flex flex-col items-center gap-1.5 p-3 rounded-xl border transition-all duration-150 ${
                          isSelected
                            ? "border-primary bg-primary/10 text-primary"
                            : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50"
                        }`}
                      >
                        <Icon size={22} />
                        <span className="text-[10px] leading-none">{label}</span>
                        {isSelected && (
                          <span className="absolute -top-1 -right-1 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                            <Check size={10} className="text-white" />
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
                <input ref={fileInputRef} type="file" accept="image/*" className="hidden" onChange={handleIconUpload} />
              </div>

              {/* Button shape */}
              <div>
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Button Shape</Label>
                <p className="text-xs text-muted-foreground mt-0.5">Controls the shape of the floating chat button on your website.</p>
                <div className="grid grid-cols-4 sm:grid-cols-8 gap-3 mt-3">
                  {BUTTON_SHAPES.map((shape) => {
                    const isSelected = appearance.button_shape === shape.id;
                    const headerBg = appearance.chat_theme === "default" ? appearance.theme_color : activeTheme.header;
                    return (
                      <button
                        key={shape.id}
                        type="button"
                        onClick={() => setAppearance((a) => ({ ...a, button_shape: shape.id }))}
                        className={`relative flex flex-col items-center gap-3 py-4 px-2 rounded-xl border transition-all duration-150 ${
                          isSelected
                            ? "border-primary bg-primary/10"
                            : "border-border bg-background hover:border-border hover:bg-muted/50"
                        }`}
                      >
                        {/* Shape preview */}
                        <div
                          className="w-10 h-10 flex items-center justify-center text-white flex-shrink-0"
                          style={{
                            borderRadius: shape.radius,
                            clipPath: getShapeClip(shape.id, 40),
                            background: shape.iconOnly ? "transparent" : headerBg,
                            color: shape.iconOnly ? headerBg : "#fff",
                            border: shape.iconOnly ? `2px dashed ${headerBg}` : "none",
                          }}
                        >
                          <MessageCircle size={18} />
                        </div>
                        <span className={`text-[11px] font-medium ${isSelected ? "text-primary" : "text-muted-foreground"}`}>
                          {shape.label}
                        </span>
                        {isSelected && (
                          <span className="absolute top-1.5 right-1.5 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                            <Check size={9} className="text-white" />
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Button size */}
              <div>
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Button Size</Label>
                <p className="text-xs text-muted-foreground mt-0.5">Controls how large the floating chat button appears.</p>
                <div className="grid grid-cols-4 gap-3 mt-3">
                  {BUTTON_SIZES.map((size) => {
                    const isSelected = appearance.button_size === size.id;
                    return (
                      <button
                        key={size.id}
                        type="button"
                        onClick={() => setAppearance((a) => ({ ...a, button_size: size.id }))}
                        className={`relative flex flex-col items-center gap-2 py-3 px-2 rounded-xl border transition-all duration-150 ${
                          isSelected
                            ? "border-primary bg-primary/10"
                            : "border-border bg-background hover:border-border hover:bg-muted/50"
                        }`}
                      >
                        <div
                          className="rounded-full bg-muted/50 flex-shrink-0"
                          style={{ width: Math.round(size.px * 0.5), height: Math.round(size.px * 0.5) }}
                        />
                        <span className={`text-[11px] font-medium ${isSelected ? "text-primary" : "text-muted-foreground"}`}>
                          {size.label}
                        </span>
                        {isSelected && (
                          <span className="absolute top-1.5 right-1.5 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                            <Check size={9} className="text-white" />
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Glow toggle */}
              <div className="flex items-center justify-between p-4 rounded-xl bg-muted/40 border border-border">
                <div>
                  <p className="text-sm font-medium">Glow effect</p>
                  <p className="text-xs text-muted-foreground mt-0.5">Animate a soft glow around the chat button to draw attention.</p>
                </div>
                <button
                  type="button"
                  onClick={() => setAppearance((a) => ({ ...a, icon_glow: !a.icon_glow }))}
                  className="flex items-center gap-2 text-sm"
                >
                  {appearance.icon_glow ? (
                    <ToggleRight className="w-8 h-8 text-primary" />
                  ) : (
                    <ToggleLeft className="w-8 h-8 text-muted-foreground" />
                  )}
                  <span className={appearance.icon_glow ? "text-primary font-medium" : "text-muted-foreground"}>
                    {appearance.icon_glow ? "On" : "Off"}
                  </span>
                </button>
              </div>
            </div>
          </div>

          {/* Chat Theme */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-6 py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Chatbot Theme</h3>
              <p className="text-xs text-muted-foreground mt-0.5">Sets the color scheme for the button, header, and chat panel.</p>
            </div>
            <div className="p-6">
              <div className="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-7 gap-3">
                {CHAT_THEMES.map((theme) => {
                  const isSelected = appearance.chat_theme === theme.id;
                  const locked = isThemeLocked(theme.id);
                  return (
                    <button
                      key={theme.id}
                      type="button"
                      onClick={() => {
                        if (locked) {
                          toast({
                            title: "Paid theme",
                            description: `'${theme.name}' requires a paid plan. Upgrade to unlock all themes.`,
                          });
                          return;
                        }
                        // Switching themes is a hard reset of the entire theme
                        // palette: header color + every Message Colors override
                        // is wiped so the new theme's defaults take effect.
                        // Without this, customizations from a prior theme bled
                        // into the new theme and produced an inconsistent look.
                        // Non-palette settings (bot name, welcome message,
                        // avatar, icon, button shape/size, custom CSS) stay
                        // intact, they're content, not theme.
                        setAppearance((a) => ({
                          ...a,
                          chat_theme: theme.id,
                          theme_color: theme.header,
                          user_msg_color: "",
                          bot_msg_color: "",
                          bg_color: "",
                          text_color: "",
                          input_bg_color: "",
                          ui_accent_color: "",
                        }));
                      }}
                      title={locked ? "Requires a paid plan" : undefined}
                      className={`relative flex flex-col rounded-xl overflow-hidden border transition-all duration-150 ${
                        isSelected ? "border-primary ring-2 ring-primary/30" : "border-border hover:border-primary/50"
                      } ${locked ? "opacity-50 hover:opacity-70 cursor-not-allowed" : ""}`}
                    >
                      {locked && (
                        <span className="absolute top-1 right-1 z-10 text-[8px] font-bold uppercase tracking-wider bg-amber-500/90 text-white rounded px-1 py-0.5 leading-none">
                          Pro
                        </span>
                      )}
                      <div className="h-8" style={{ background: theme.header }} />
                      <div className="h-5 flex gap-1 px-1.5 items-center" style={{ background: theme.bg }}>
                        <div className="flex-1 h-2 rounded-sm" style={{ background: theme.botMsg }} />
                        <div className="w-3 h-2 rounded-sm" style={{ background: theme.userMsg }} />
                      </div>
                      <div className="py-1.5 px-2 text-center" style={{ background: theme.bg }}>
                        <span className="text-[10px] font-medium" style={{ color: theme.text }}>{theme.name}</span>
                      </div>
                      {isSelected && (
                        <span className="absolute top-1 right-1 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                          <Check size={9} className="text-white" />
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
              <button
                type="button"
                onClick={() => setMoreThemesOpen(true)}
                className="mt-4 w-full flex items-center justify-center gap-2 rounded-xl border border-dashed border-primary/40 bg-primary/5 hover:bg-primary/10 text-primary text-sm font-medium py-2.5 transition-colors"
              >
                <Sparkles className="w-4 h-4" /> More Themes
                <span className="text-[10px] font-semibold bg-primary/15 rounded-full px-1.5 py-0.5">{MORE_THEMES.length}</span>
              </button>
              <p className="text-xs text-muted-foreground mt-4 px-1">
                <span className="font-medium text-foreground/80">Tip:</span> Selecting a theme resets every Message Color override below. Tweak the colors after picking your theme to fine-tune.
              </p>
            </div>
          </div>

          {/* More Themes — 50 premium palettes in a modal, each a live mini-preview. */}
          <Dialog open={moreThemesOpen} onOpenChange={setMoreThemesOpen}>
            <DialogContent className="sm:max-w-3xl max-h-[85vh] overflow-y-auto">
              <DialogHeader>
                <DialogTitle className="flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-primary" /> More Themes
                </DialogTitle>
              </DialogHeader>
              <p className="text-xs text-muted-foreground -mt-1">
                Tap a theme to apply it instantly. The live preview updates right away, and selecting a theme resets your Message Color overrides.
              </p>
              <div className="grid grid-cols-3 sm:grid-cols-4 lg:grid-cols-5 gap-3 mt-2">
                {MORE_THEMES.map((theme) => {
                  const isSelected = appearance.chat_theme === theme.id;
                  const locked = isThemeLocked(theme.id);
                  return (
                    <button
                      key={theme.id}
                      type="button"
                      onClick={() => {
                        if (locked) {
                          toast({ title: "Paid theme", description: `'${theme.name}' requires a paid plan. Upgrade to unlock all themes.` });
                          return;
                        }
                        setAppearance((a) => ({
                          ...a,
                          chat_theme: theme.id,
                          theme_color: theme.header,
                          user_msg_color: "",
                          bot_msg_color: "",
                          bg_color: "",
                          text_color: "",
                          input_bg_color: "",
                          ui_accent_color: "",
                        }));
                        setMoreThemesOpen(false);
                      }}
                      title={locked ? "Requires a paid plan" : theme.name}
                      className={`relative flex flex-col rounded-xl overflow-hidden border transition-all duration-150 ${
                        isSelected ? "border-primary ring-2 ring-primary/30" : "border-border hover:border-primary/50"
                      } ${locked ? "opacity-60 hover:opacity-80" : ""}`}
                    >
                      {locked && (
                        <span className="absolute top-1 right-1 z-10 text-[8px] font-bold uppercase tracking-wider bg-amber-500/90 text-white rounded px-1 py-0.5 leading-none">
                          Pro
                        </span>
                      )}
                      {/* Mini preview: header bar, a bot + user bubble, name in the theme text color. */}
                      <div className="h-8" style={{ background: theme.header }} />
                      <div className="h-5 flex gap-1 px-1.5 items-center" style={{ background: theme.bg }}>
                        <div className="flex-1 h-2 rounded-sm" style={{ background: theme.botMsg }} />
                        <div className="w-3 h-2 rounded-sm" style={{ background: theme.userMsg }} />
                      </div>
                      <div className="py-1.5 px-2 text-center" style={{ background: theme.bg }}>
                        <span className="text-[10px] font-medium truncate block" style={{ color: theme.text }}>{theme.name}</span>
                      </div>
                      {isSelected && (
                        <span className="absolute top-1 left-1 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                          <Check size={9} className="text-white" />
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </DialogContent>
          </Dialog>

          {/* Bot Identity */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-6 py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Bot Name & Icon Color</h3>
              <p className="text-xs text-muted-foreground mt-0.5">Used when "Default" theme is selected, or to override the theme's header color.</p>
            </div>
            <div className="p-6 grid sm:grid-cols-2 gap-5">
              <div>
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Bot name</Label>
                <input
                  value={appearance.bot_name}
                  onChange={(e) => setAppearance((a) => ({ ...a, bot_name: e.target.value }))}
                  className="w-full mt-2 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                  placeholder="Assistant"
                />
              </div>
              <div>
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Theme color</Label>
                <div className="flex gap-2 mt-2 items-center">
                  <input
                    type="color"
                    value={appearance.theme_color}
                    onChange={(e) => setAppearance((a) => ({ ...a, theme_color: e.target.value }))}
                    className="w-10 h-10 rounded-lg border border-border cursor-pointer bg-transparent"
                  />
                  <input
                    type="text"
                    value={appearance.theme_color}
                    onChange={(e) => setAppearance((a) => ({ ...a, theme_color: e.target.value }))}
                    className="flex-1 bg-background border border-input rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary/50"
                  />
                </div>
              </div>
              <div className="sm:col-span-2">
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Avatar URL</Label>
                <p className="text-xs text-muted-foreground mt-0.5 mb-2">
                  Paste an <code className="text-[10px]">https://</code> image URL, or use the Upload option above to embed a custom icon.
                </p>
                <input
                  type="url"
                  value={appearance.avatar_url}
                  onChange={(e) => setAppearance((a) => ({ ...a, avatar_url: e.target.value, icon_style: e.target.value ? "custom" : a.icon_style }))}
                  className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                  placeholder="https://example.com/avatar.png"
                />
              </div>
              {/* Bug 6 fix: welcome message editor, was rendered in the
                  preview but not editable on this page. */}
              <div className="sm:col-span-2">
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Welcome message</Label>
                <p className="text-xs text-muted-foreground mt-0.5 mb-2">
                  First message the bot greets visitors with when they open the chat.
                </p>
                <textarea
                  value={appearance.welcome_message}
                  onChange={(e) => setAppearance((a) => ({ ...a, welcome_message: e.target.value.slice(0, 500) }))}
                  maxLength={500}
                  rows={2}
                  className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-y"
                  placeholder="Hi! How can I help you today?"
                />
                <p className="text-[10px] text-muted-foreground mt-1">
                  {appearance.welcome_message.length}/500
                </p>
              </div>
            </div>
          </div>

          {/* Bug 2 fix: custom CSS textarea, backend always supported it,
              but the page never exposed an editor. Plan-gated to Enterprise. */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-6 py-4 border-b border-border bg-muted/40 flex items-center justify-between">
              <div>
                <h3 className="font-medium">Custom CSS</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Power-user override. Injected as <code className="text-[10px]">&lt;style&gt;</code> in the widget. <code className="text-[10px]">@import</code>, <code className="text-[10px]">url()</code>, <code className="text-[10px]">expression()</code>, <code className="text-[10px]">javascript:</code>, <code className="text-[10px]">behavior</code>, and <code className="text-[10px]">-moz-binding</code> are stripped.
                </p>
              </div>
              {!allowCustomCss && (
                <span className="text-[9px] font-bold uppercase tracking-wider bg-amber-500/90 text-white rounded px-1.5 py-0.5">
                  Pro
                </span>
              )}
            </div>
            <div className="p-6">
              <textarea
                value={appearance.custom_css}
                onChange={(e) => setAppearance((a) => ({ ...a, custom_css: e.target.value.slice(0, 50000) }))}
                disabled={!allowCustomCss}
                maxLength={50000}
                rows={6}
                className="w-full bg-background border border-input rounded-lg px-3 py-2 text-xs font-mono focus:outline-none focus:ring-1 focus:ring-primary/50 resize-y disabled:opacity-50 disabled:cursor-not-allowed"
                placeholder={
                  allowCustomCss
                    ? "/* Override widget styles */\n#botgpt-root .botgpt-msg.bot { font-family: 'Comic Sans MS', cursive; }"
                    : "Available on the Pro and Business plans."
                }
              />
              <p className="text-[10px] text-muted-foreground mt-1">
                {appearance.custom_css.length}/50,000
              </p>
            </div>
          </div>

          {/* Message Colors */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-6 py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Message Colors</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Override the theme's default bubble colors. Leave blank to use the theme's colors.
              </p>
            </div>
            <div className="p-6 grid sm:grid-cols-2 gap-5">
              <ColorRow
                label="User message color"
                hint="Background of the user's chat bubbles (right side)."
                value={appearance.user_msg_color}
                placeholder={activeTheme.userMsg}
                onChange={(v) => setAppearance((a) => ({ ...a, user_msg_color: v }))}
              />
              <ColorRow
                label="Bot message color"
                hint="Background of the bot's chat bubbles (left side)."
                value={appearance.bot_msg_color}
                placeholder={activeTheme.botMsg}
                onChange={(v) => setAppearance((a) => ({ ...a, bot_msg_color: v }))}
              />
              <ColorRow
                label="Chat background"
                hint="Background color of the entire chat panel."
                value={appearance.bg_color}
                placeholder={activeTheme.bg}
                onChange={(v) => setAppearance((a) => ({ ...a, bg_color: v }))}
              />
              <ColorRow
                label="Message text color"
                hint="Text color inside the bot's message bubbles."
                value={appearance.text_color}
                placeholder={activeTheme.text}
                onChange={(v) => setAppearance((a) => ({ ...a, text_color: v }))}
              />
              <ColorRow
                label="Typing panel color"
                hint="Background of the message input row at the bottom of the chatbot."
                value={appearance.input_bg_color}
                placeholder={activeTheme.bg}
                onChange={(v) => setAppearance((a) => ({ ...a, input_bg_color: v }))}
              />
              <ColorRow
                label="UI elements color"
                hint="Timestamps, copy button, footer, feedback icons. Independent from message text."
                value={appearance.ui_accent_color}
                placeholder={activeTheme.text}
                onChange={(v) => setAppearance((a) => ({ ...a, ui_accent_color: v }))}
              />
            </div>
          </div>

        </div>

        {/* ── Right / live preview ─────────────────────────────────────────── */}
        <div className="lg:sticky lg:top-6 lg:self-start">
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-6 py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium text-sm">Live Preview</h3>
              <p className="text-xs text-muted-foreground mt-0.5">Updates as you change settings.</p>
            </div>
            <div className="p-6 flex items-center justify-center min-h-[400px]">
              <LivePreview appearance={appearance} />
            </div>
          </div>
        </div>
      </div>

      {/* Bottom save button */}
      <div className="flex flex-col items-start gap-2 pt-2">
        <Button onClick={handleSave} disabled={saving} className="rounded-full gap-2 px-6">
          {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
          {saving ? "Saving…" : "Save Changes"}
        </Button>
        <p className="text-xs text-muted-foreground">
          Save changes and restart your webpage to see the changes in your chatbot.
        </p>
      </div>
    </motion.div>
  );
}
