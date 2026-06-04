import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import {
  ArrowLeft, Copy, CheckCircle2, Globe, Apple, Smartphone, Atom, Code2,
  Sparkles, Bot,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { Link } from "wouter";
import {
  resolveEmbed, webSnippet, buildMobileSnippets,
  EMBED_PREF_KEYS, readEmbedPref, writeEmbedPref,
  type WebPattern, type MobilePattern, type MobilePlatform,
} from "@/lib/embed-snippets";

// The 5 targets the main Embed page actually supports: a website (web) plus
// the four native/cross-platform app targets. Kept in lock-step with embed.tsx.
type Platform = "website" | MobilePlatform;

const PLATFORMS: { id: Platform; label: string; Icon: React.ElementType }[] = [
  { id: "website", label: "Website", Icon: Globe },
  { id: "ios", label: "iOS", Icon: Apple },
  { id: "android", label: "Android", Icon: Smartphone },
  { id: "reactNative", label: "React Native", Icon: Atom },
  { id: "flutter", label: "Flutter", Icon: Code2 },
];

const PLATFORM_LABEL: Record<Platform, string> = {
  website: "Website",
  ios: "iOS",
  android: "Android",
  reactNative: "React Native",
  flutter: "Flutter",
};

// Language label used in copy/AI-prompt text per platform.
const LANGUAGE: Record<MobilePlatform, string> = {
  ios: "Swift",
  android: "Kotlin",
  reactNative: "React Native (TypeScript)",
  flutter: "Dart",
};

// ── Step-by-step guides ──────────────────────────────────────────────────
// Each set is specific to the platform AND the selected mode (widget vs full
// screen), because the install steps genuinely differ.

function webSteps(pattern: WebPattern): string[] {
  if (pattern === "widget") {
    return [
      "Copy your embed snippet from the box below using the copy button.",
      "Open your website's main HTML file (usually index.html), or your shared layout / template.",
      "Paste the snippet just before the closing </body> tag so it loads on every page.",
      "Save the file and publish your website.",
      "Open your site and look for the floating chat bubble in the bottom right corner.",
    ];
  }
  return [
    "Copy your iframe snippet from the box below.",
    "Open the page where you want a full chat panel (for example a Help or Ask AI page).",
    "Paste the iframe inside any container (a <div>) on that page.",
    "Adjust the width / height in the inline style so it fits your layout.",
    "Save and publish — the chatbot renders as a full panel inside that page.",
  ];
}

function mobileSteps(platform: MobilePlatform, pattern: MobilePattern): string[] {
  const lang = LANGUAGE[platform];
  if (pattern === "fullscreen") {
    switch (platform) {
      case "ios":
        return [
          "Copy the Swift code from the box below.",
          "In Xcode, add a new view controller (for example ChatViewController) and paste the code.",
          "It hosts a WKWebView that loads your chat in full screen.",
          "Make sure your app has internet access over HTTPS (see the comment at the top for local http dev).",
          "Present this screen from a button or tab to open the chatbot.",
        ];
      case "android":
        return [
          "Copy the Kotlin code from the box below.",
          "In Android Studio, create an Activity (for example ChatActivity) and paste the code.",
          "Add the INTERNET permission in AndroidManifest.xml (shown in the top comment).",
          "It hosts a WebView that loads your chat in full screen.",
          "Launch the activity from a button to open the chatbot.",
        ];
      case "reactNative":
        return [
          "Install the WebView package: npx expo install react-native-webview.",
          "Copy the code below into a screen component (for example ChatScreen).",
          "It renders a WebView that loads your chat in full screen.",
          "Register the screen in your navigator and open it from a button or tab.",
          "For http dev URLs, follow the app.json notes in the comment at the top.",
        ];
      case "flutter":
        return [
          "Add webview_flutter: ^4.7.0 to your pubspec.yaml.",
          "Copy the Dart code below into a page widget (for example ChatPage).",
          "It hosts a WebViewWidget that loads your chat in full screen.",
          "Push this page from a button to open the chatbot.",
          "For http dev URLs, follow the manifest / Info.plist notes at the top.",
        ];
    }
  }
  // widget (floating button) mode
  switch (platform) {
    case "ios":
      return [
        "Copy the Swift code from the box below.",
        "Add it as a new file, for example BotPlexusBubble.swift.",
        "Call BotPlexusBubble.addToKeyWindow() after your window is set up (AppDelegate / SceneDelegate).",
        "A floating chat button appears on every screen; tapping it opens the chat as a sheet.",
        "The bubble auto-matches your dashboard color and avatar.",
      ];
    case "android":
      return [
        "Copy the Kotlin code from the box below.",
        "Add it as BotPlexusBubble.kt and add the Material + OkHttp dependencies (see top comment).",
        "Call BotPlexusBubble.install(this) once in your Application class, then register it in AndroidManifest.xml.",
        "A floating chat button overlays every Activity; tapping opens a bottom sheet with the chat.",
        "The bubble auto-matches your dashboard theme color.",
      ];
    case "reactNative":
      return [
        "Install the WebView package: npx expo install react-native-webview.",
        "Save the code below as components/ChatBubble.tsx.",
        "Mount <ChatBubble /> once at the root of your navigator (see the App.tsx note at the bottom of the code).",
        "A floating button shows on every screen and opens the chat in a modal sheet.",
        "The bubble fetches your customization so it matches the dashboard.",
      ];
    case "flutter":
      return [
        "Add webview_flutter and http to your pubspec.yaml (see top comment).",
        "Save the code below as lib/chat_bubble.dart.",
        "Wrap MaterialApp.builder with a Stack that includes const ChatBubble() (see the bottom note in the code).",
        "A floating button overlays every route and opens the chat in a bottom sheet.",
        "The bubble fetches your customization so it matches the dashboard.",
      ];
  }
  return [`Copy the ${lang} code below and add it to your app.`];
}

export default function HelpEmbed() {
  const { projectId, token } = useAuth();
  const { toast } = useToast();

  const [platform, setPlatform] = useState<Platform>(() => {
    const tab = readEmbedPref<"website" | "app">(EMBED_PREF_KEYS.tab, ["website", "app"], "website");
    if (tab === "app") {
      return readEmbedPref<MobilePlatform>(EMBED_PREF_KEYS.mobilePlatform, ["ios", "android", "reactNative", "flutter"], "ios");
    }
    return "website";
  });
  // Mode selections, seeded from the same shared prefs the Embed page writes,
  // so whatever the user picked there is reflected here (and vice-versa).
  const [webPattern, setWebPattern] = useState<WebPattern>(
    () => readEmbedPref<WebPattern>(EMBED_PREF_KEYS.webPattern, ["widget", "fullscreen"], "widget"),
  );
  const [mobilePattern, setMobilePattern] = useState<MobilePattern>(
    () => readEmbedPref<MobilePattern>(EMBED_PREF_KEYS.mobilePattern, ["fullscreen", "widget"], "fullscreen"),
  );

  const [apiBase, setApiBase] = useState("");
  const [widgetScriptUrl, setWidgetScriptUrl] = useState("");
  const [copied, setCopied] = useState(false);
  const [snippetCopied, setSnippetCopied] = useState(false);

  // Resolve the public base URL the same way the Embed page does — read BOTH
  // api_base AND widget_script_url so a CDN-hosted widget.v1.js is honored.
  useEffect(() => {
    let cancelled = false;
    fetch("/api/embed/config", { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled) return;
        const b = (d && typeof d.api_base === "string" && d.api_base) ? d.api_base : (typeof window !== "undefined" ? window.location.origin : "");
        setApiBase(b);
        if (d && typeof d.widget_script_url === "string" && d.widget_script_url) {
          setWidgetScriptUrl(d.widget_script_url);
        }
      })
      .catch(() => { if (!cancelled) setApiBase(window.location.origin); });
    return () => { cancelled = true; };
  }, [token]);

  // Persist the user's selections so they carry back to the Embed page too.
  useEffect(() => {
    writeEmbedPref(EMBED_PREF_KEYS.tab, platform === "website" ? "website" : "app");
    if (platform !== "website") writeEmbedPref(EMBED_PREF_KEYS.mobilePlatform, platform);
  }, [platform]);
  useEffect(() => { writeEmbedPref(EMBED_PREF_KEYS.webPattern, webPattern); }, [webPattern]);
  useEffect(() => { writeEmbedPref(EMBED_PREF_KEYS.mobilePattern, mobilePattern); }, [mobilePattern]);

  const isWeb = platform === "website";

  // Everything below is derived from the exact same generator the Embed page
  // uses, so the bot id, widget.v1.js URL, iframe and native code all match.
  const resolved = resolveEmbed({ apiBase, widgetScriptUrl, projectId });
  const mobileSnips = buildMobileSnippets(resolved);

  const codeForPlatform = isWeb
    ? webSnippet(resolved, webPattern)
    : mobileSnips[mobilePattern][platform as MobilePlatform];

  const steps = isWeb ? webSteps(webPattern) : mobileSteps(platform as MobilePlatform, mobilePattern);

  const codeLabel = isWeb
    ? (webPattern === "widget" ? "Your embed snippet" : "Your iframe snippet")
    : `Your ${LANGUAGE[platform as MobilePlatform]} code`;

  // ── AI IDE prompt, fully populated with the user's real embed details ──
  function aiPrompt(): string {
    if (isWeb) {
      if (webPattern === "widget") {
        return `Add the BotPlexus chat widget to this website.

Use this exact embed snippet — it already contains my real bot id and URLs, so do not change them:

${codeForPlatform}

Where to add it: paste the snippet just before the closing </body> tag of the main HTML file (for example index.html), or in the shared layout / template so it loads on every page.

Expected result: a floating chat bubble appears in the bottom-right corner of every page, and clicking it opens the chat.

Notes: this is a plain <script> tag, so no npm package or build step is needed. Keep the data-project-id and data-api-base attributes exactly as given. Tell me which file you changed and how to test it.`;
      }
      return `Add the BotPlexus chatbot as a full-screen panel to this website.

Use this exact iframe snippet — it already contains my real bot id and URL, so do not change it:

${codeForPlatform}

Where to add it: paste the iframe inside the page or container where the chat should live (for example a dedicated Help or Ask AI page).

Expected result: the chatbot renders as an embedded panel that fills its container (not a floating bubble). Adjust the width / height in the inline style if needed.

Notes: this is plain HTML with no dependencies. Tell me which file you changed and how to test it.`;
    }

    const p = platform as MobilePlatform;
    const lang = LANGUAGE[p];
    const modeWord = mobilePattern === "fullscreen" ? "a full-screen web view" : "a floating chat button (widget)";

    const placement: Record<MobilePlatform, Record<MobilePattern, string>> = {
      ios: {
        fullscreen: "add a new UIViewController (for example ChatViewController) with this code and present it from a button or tab.",
        widget: "save this as a new Swift file (for example BotPlexusBubble.swift) and call BotPlexusBubble.addToKeyWindow() after the window is created in your AppDelegate or SceneDelegate.",
      },
      android: {
        fullscreen: "add a new Activity (for example ChatActivity) with this code and launch it from a button.",
        widget: "save this as BotPlexusBubble.kt and call BotPlexusBubble.install(this) once in your Application class.",
      },
      reactNative: {
        fullscreen: "add this as a screen component (for example ChatScreen) and register it in your navigator.",
        widget: "save this as components/ChatBubble.tsx and mount <ChatBubble /> once at the root of your navigator (see the App.tsx note at the bottom of the code).",
      },
      flutter: {
        fullscreen: "add this as a page widget (for example ChatPage) and push it from a button.",
        widget: "save this as lib/chat_bubble.dart and wrap MaterialApp.builder with a Stack that contains const ChatBubble() (see the bottom note in the code).",
      },
    };
    const result: Record<MobilePlatform, Record<MobilePattern, string>> = {
      ios: {
        fullscreen: "a full-screen chat screen backed by WKWebView.",
        widget: "a floating chat button on every screen that opens the chat as a sheet, auto-matching my dashboard theme.",
      },
      android: {
        fullscreen: "a full-screen chat screen backed by WebView.",
        widget: "a floating chat button overlaying every Activity that opens a bottom-sheet chat, auto-matching my theme color.",
      },
      reactNative: {
        fullscreen: "a full-screen chat screen backed by react-native-webview.",
        widget: "a floating chat button on every screen that opens the chat in a modal sheet, auto-matching my dashboard.",
      },
      flutter: {
        fullscreen: "a full-screen chat page backed by webview_flutter.",
        widget: "a floating chat button overlaying every route that opens a bottom-sheet chat, auto-matching my dashboard.",
      },
    };
    const notes: Record<MobilePlatform, string> = {
      ios: "WKWebView is part of WebKit, so there is no third-party dependency. For local http:// dev URLs, add the NSAppTransportSecurity exception shown in the code comments.",
      android: mobilePattern === "widget"
        ? "Add the Material + OkHttp dependencies shown in the comments and declare the INTERNET permission in AndroidManifest.xml."
        : "Declare the INTERNET permission in AndroidManifest.xml (shown in the comments).",
      reactNative: "Install the react-native-webview package (npx expo install react-native-webview). For http:// dev URLs, follow the app.json notes in the comments.",
      flutter: mobilePattern === "widget"
        ? "Add webview_flutter and http to pubspec.yaml, as shown in the comments."
        : "Add webview_flutter to pubspec.yaml, as shown in the comments.",
    };

    return `Add the BotPlexus chatbot to my ${PLATFORM_LABEL[p]} app using ${modeWord}.

Use this exact ${lang} code — my real bot id and URL are already baked in, so do not change them:

${codeForPlatform}

Where to add it: ${placement[p][mobilePattern]}

Expected result: ${result[p][mobilePattern]}

Notes: ${notes[p]} Tell me which file(s) you changed and how to run it.`;
  }

  const copyText = async (text: string, which: "prompt" | "snippet") => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.left = "-9999px";
      document.body.appendChild(ta); ta.focus(); ta.select();
      try { document.execCommand("copy"); } catch { /* ignore */ }
      document.body.removeChild(ta);
    }
    if (which === "prompt") { setCopied(true); setTimeout(() => setCopied(false), 2000); }
    else { setSnippetCopied(true); setTimeout(() => setSnippetCopied(false), 2000); }
    toast({ title: "Copied", description: which === "prompt" ? "Prompt copied to clipboard." : "Code copied to clipboard." });
  };

  // Mode toggle options differ between web and app, exactly like the Embed page.
  const modeOptions = isWeb
    ? ([
        { id: "widget", label: "Widget", hint: "Floating bubble + popup" },
        { id: "fullscreen", label: "Full Screen", hint: "Iframe inside a page" },
      ] as const)
    : ([
        { id: "fullscreen", label: "Full Screen", hint: "Dedicated chat screen" },
        { id: "widget", label: "Widget (FAB)", hint: "Floating button + sheet" },
      ] as const);
  const activeMode = isWeb ? webPattern : mobilePattern;
  const setMode = (id: WebPattern | MobilePattern) => {
    if (isWeb) setWebPattern(id as WebPattern);
    else setMobilePattern(id as MobilePattern);
  };

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 max-w-3xl">
      {/* Breadcrumb / back */}
      <Link href="/app/widget" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors">
        <ArrowLeft className="w-4 h-4" /> Back to Embed
      </Link>

      <div>
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Help Me Embed</h1>
        <p className="text-sm sm:text-base text-muted-foreground mt-2">
          A simple, step by step guide to add your chatbot anywhere. Pick your platform below.
        </p>
      </div>

      {/* Not-signed-in / not-loaded guard: warn if we don't have a real bot id yet. */}
      {!resolved.hasProject && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs">
          <p className="font-medium text-amber-700 dark:text-amber-400">No project selected yet</p>
          <p className="text-muted-foreground mt-0.5">
            The snippets below use a placeholder project id. Open the Embed page and pick a project so your real bot id is filled in.
          </p>
        </div>
      )}

      {/* Localhost warning for web snippets, mirrors the Embed page. */}
      {isWeb && resolved.isLocalBackend && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs">
          <p className="font-medium text-amber-700 dark:text-amber-400">
            Snippet points at <code className="font-mono">{resolved.base}</code>
          </p>
          <p className="text-muted-foreground mt-0.5">
            That URL only works on your own machine. Before deploying, replace it with your publicly reachable backend URL.
          </p>
        </div>
      )}

      {/* Platform selector */}
      <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 p-1 rounded-2xl bg-muted/40 border border-border">
        {PLATFORMS.map(({ id, label, Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setPlatform(id)}
            className={`flex items-center justify-center gap-2 px-2 py-2.5 rounded-xl text-xs sm:text-sm font-semibold transition ${
              platform === id ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <Icon className="w-4 h-4 shrink-0" /> <span className="truncate">{label}</span>
          </button>
        ))}
      </div>

      {/* Mode toggle (widget vs full screen) — carried through from the Embed page. */}
      <div>
        <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Embed style</p>
        <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
          {modeOptions.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setMode(opt.id)}
              className={`px-3 py-2 rounded-lg text-left transition ${
                activeMode === opt.id ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <p className="text-[12px] font-semibold leading-tight">{opt.label}</p>
              <p className="text-[10px] text-muted-foreground mt-0.5 leading-tight">{opt.hint}</p>
            </button>
          ))}
        </div>
      </div>

      {/* Section 1: step-by-step guide */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="px-5 sm:px-6 py-4 border-b border-border bg-muted/40">
          <h3 className="font-medium">Step by step guide</h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Follow these steps to add your chatbot to your {PLATFORM_LABEL[platform]} {isWeb ? (webPattern === "widget" ? "as a floating widget" : "as a full-screen panel") : (mobilePattern === "widget" ? "as a floating widget" : "as a full-screen screen")}.
          </p>
        </div>
        <div className="p-5 sm:p-6 space-y-5">
          <ol className="space-y-3">
            {steps.map((s, i) => (
              <li key={i} className="flex items-start gap-3">
                <span className="w-6 h-6 rounded-full bg-primary/15 border border-primary/30 text-primary text-xs font-bold flex items-center justify-center flex-shrink-0">{i + 1}</span>
                <p className="text-sm text-foreground/90 leading-relaxed pt-0.5">{s}</p>
              </li>
            ))}
          </ol>

          {/* The actual code to copy */}
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground mb-2">{codeLabel}</p>
            <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14]">
              <pre className="px-4 py-3.5 font-mono text-[11px] sm:text-xs text-blue-300/80 leading-relaxed overflow-x-auto whitespace-pre-wrap break-words m-0 max-h-96">{codeForPlatform}</pre>
              <button
                type="button"
                onClick={() => copyText(codeForPlatform, "snippet")}
                className={`absolute top-2 right-2 flex items-center gap-1 text-[11px] font-semibold border px-2.5 py-1 rounded-md shadow-md transition-all active:scale-95 ${
                  snippetCopied ? "bg-green-600 text-white border-green-600" : "bg-primary text-primary-foreground border-primary hover:bg-primary/90"
                }`}
              >
                {snippetCopied ? <><CheckCircle2 className="w-3 h-3" /> Copied!</> : <><Copy className="w-3 h-3" /> Copy</>}
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* OR divider, two independent ways to get embedded */}
      <div className="flex items-center gap-4 py-1" role="separator" aria-label="or">
        <span className="h-px flex-1 bg-border" />
        <span className="text-xs font-bold uppercase tracking-[0.2em] text-muted-foreground px-2 py-1 rounded-full border border-border bg-muted/40">OR</span>
        <span className="h-px flex-1 bg-border" />
      </div>

      {/* Section 2: AI IDE prompt */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="px-5 sm:px-6 py-4 border-b border-border bg-muted/40">
          <h3 className="font-medium flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-primary" /> Embed with your AI coding assistant
          </h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            The fastest way if you use an AI IDE. Copy the prompt and paste it in.
          </p>
        </div>
        <div className="p-5 sm:p-6 space-y-4">
          <p className="text-sm text-muted-foreground leading-relaxed">
            If you use an AI coding assistant like Claude Code, Cursor, or any other AI IDE, just copy the prompt below
            and paste it directly into your assistant. It already includes your unique bot details and the exact code for
            your selected platform and style, so your assistant can add the chatbot for you automatically.
          </p>

          <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14]">
            <div className="flex items-center gap-2 px-3.5 py-2.5 border-b border-white/[0.06] bg-white/[0.015]">
              <Bot className="w-3.5 h-3.5 text-primary/70" />
              <span className="text-[10px] font-mono text-white/50 uppercase tracking-wider">
                Prompt for {PLATFORM_LABEL[platform]} · {activeMode === "widget" ? "widget" : "full screen"}
              </span>
            </div>
            <pre className="px-4 py-3.5 font-mono text-[11px] sm:text-xs text-blue-300/80 leading-relaxed overflow-x-auto whitespace-pre-wrap break-words m-0 max-h-96">{aiPrompt()}</pre>
          </div>

          <Button
            onClick={() => copyText(aiPrompt(), "prompt")}
            className={`w-full h-12 rounded-xl text-sm font-semibold gap-2 ${copied ? "bg-green-600 hover:bg-green-600 text-white" : ""}`}
          >
            {copied ? <><CheckCircle2 className="w-4 h-4" /> Copied!</> : <><Copy className="w-4 h-4" /> Copy Prompt</>}
          </Button>
        </div>
      </div>
    </motion.div>
  );
}
