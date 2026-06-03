import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { ArrowLeft, Copy, CheckCircle2, Globe, LayoutGrid, Apple, Smartphone, Sparkles, Bot } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { Link } from "wouter";

type Platform = "website" | "webapp" | "ios" | "android";

const PLATFORMS: { id: Platform; label: string; Icon: React.ElementType }[] = [
  { id: "website", label: "Website", Icon: Globe },
  { id: "webapp", label: "Web App", Icon: LayoutGrid },
  { id: "ios", label: "iOS App", Icon: Apple },
  { id: "android", label: "Android App", Icon: Smartphone },
];

// Step-by-step guide per platform. Plain English, numbered, no dashes.
function steps(platform: Platform): string[] {
  switch (platform) {
    case "website":
      return [
        "Copy your embed code from the box below using the copy button.",
        "Open your website's main HTML file. It is usually named index.html.",
        "Paste the code just before the closing body tag.",
        "Save the file and publish your website.",
        "Open your site and look for the chat bubble in the bottom right corner.",
      ];
    case "webapp":
      return [
        "Copy your embed code from the box below.",
        "Open your app's main layout or entry file, for example index.html, app layout, or the root component.",
        "Add the code so it loads once when the app starts, so the bubble shows on every page.",
        "Save your changes and redeploy your app.",
        "Visit any page and the chat bubble should appear in the bottom right corner.",
      ];
    case "ios":
      return [
        "Copy your chat link from the box below.",
        "In Xcode, add a new screen that contains a web view (WKWebView).",
        "Load your chat link inside that web view.",
        "Make sure JavaScript is enabled and your app is allowed to use the internet.",
        "Run the app and open the screen to see your chatbot in full screen.",
      ];
    case "android":
      return [
        "Copy your chat link from the box below.",
        "In Android Studio, add an activity or a bottom sheet that contains a web view.",
        "Load your chat link inside that web view.",
        "Enable JavaScript and add the internet permission in your manifest.",
        "Run the app and open the screen to see your chatbot in full screen.",
      ];
  }
}

export default function HelpEmbed() {
  const { projectId, token } = useAuth();
  const { toast } = useToast();
  const [platform, setPlatform] = useState<Platform>("website");
  const [base, setBase] = useState("");
  const [copied, setCopied] = useState(false);
  const [snippetCopied, setSnippetCopied] = useState(false);

  // Resolve the public base URL the same way the Embed page does.
  useEffect(() => {
    let cancelled = false;
    fetch("/api/embed/config", { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled) return;
        const b = (d && typeof d.api_base === "string" && d.api_base) ? d.api_base : (typeof window !== "undefined" ? window.location.origin : "");
        setBase(b.replace(/\/$/, ""));
      })
      .catch(() => { if (!cancelled) setBase(window.location.origin.replace(/\/$/, "")); });
    return () => { cancelled = true; };
  }, [token]);

  const pid = projectId || "YOUR-PROJECT-ID";
  const scriptSnippet = `<script src="${base}/widget.v1.js" data-project-id="${pid}" data-api-base="${base}"></script>`;
  const chatUrl = `${base}/embed/${pid}`;
  // What the user copies in Section 1 (snippet for web, URL for apps).
  const codeForPlatform = platform === "website" || platform === "webapp" ? scriptSnippet : chatUrl;

  // AI IDE prompt per platform, with the user's real embed details baked in.
  function aiPrompt(): string {
    if (platform === "website") {
      return `I want to add a chat widget to my website. Here is my embed snippet:

${scriptSnippet}

Please add this exact script tag just before the closing </body> tag of my main HTML file (for example index.html), or in the shared layout so it loads on every page. Do not change the project id or any of the data attributes. After you add it, the chat bubble should appear in the bottom right corner of every page. Tell me which file you changed and how to test it.`;
    }
    if (platform === "webapp") {
      return `I want to add a chat widget to my web app (React, Next.js, Vue, or similar). Here is my embed snippet:

${scriptSnippet}

Please load this script once when the app starts so the widget shows on every route. For React or Next.js, add it to the root layout or index.html, or append the script tag to document.body inside a useEffect that runs once on mount. Keep the project id and data attributes exactly as given. The floating chat bubble should appear on every page. Tell me which file you changed and how to verify it works.`;
    }
    if (platform === "ios") {
      return `I want to add a chatbot to my iOS app using a web view. Use this URL:

${chatUrl}

Please add a screen, or a button that opens a sheet, containing a WKWebView that loads the URL above. Enable JavaScript and DOM storage on the web view, and make sure the app has internet access over HTTPS. The page is a full screen chat UI, so let it fill the screen. Show me the Swift code, tell me which file to add it to, and explain how to open the chat from a button.`;
    }
    return `I want to add a chatbot to my Android app using a web view. Use this URL:

${chatUrl}

Please add an activity, or a bottom sheet, containing a WebView that loads the URL above. Enable JavaScript and DOM storage, and declare the INTERNET permission in AndroidManifest.xml. The page is a full screen chat UI, so let it fill the screen. Show me the Kotlin code, tell me which file to add it to, and explain how to open the chat from a button.`;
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

      {/* Platform selector */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 p-1 rounded-2xl bg-muted/40 border border-border">
        {PLATFORMS.map(({ id, label, Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setPlatform(id)}
            className={`flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl text-sm font-semibold transition ${
              platform === id ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <Icon className="w-4 h-4" /> {label}
          </button>
        ))}
      </div>

      {/* Section 1: step-by-step guide */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="px-5 sm:px-6 py-4 border-b border-border bg-muted/40">
          <h3 className="font-medium">Step by step guide</h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Follow these steps to add your chatbot to your {PLATFORMS.find((p) => p.id === platform)?.label.toLowerCase()}.
          </p>
        </div>
        <div className="p-5 sm:p-6 space-y-5">
          <ol className="space-y-3">
            {steps(platform).map((s, i) => (
              <li key={i} className="flex items-start gap-3">
                <span className="w-6 h-6 rounded-full bg-primary/15 border border-primary/30 text-primary text-xs font-bold flex items-center justify-center flex-shrink-0">{i + 1}</span>
                <p className="text-sm text-foreground/90 leading-relaxed pt-0.5">{s}</p>
              </li>
            ))}
          </ol>

          {/* The actual code / link to copy */}
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground mb-2">
              {platform === "website" || platform === "webapp" ? "Your embed code" : "Your chat link"}
            </p>
            <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14]">
              <pre className="px-4 py-3.5 font-mono text-[11px] sm:text-xs text-blue-300/80 leading-relaxed overflow-x-auto whitespace-pre-wrap break-all m-0">{codeForPlatform}</pre>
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
            and paste it directly into your assistant. It already includes your unique bot details, so your assistant can
            add the chatbot for you automatically.
          </p>

          <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14]">
            <div className="flex items-center gap-2 px-3.5 py-2.5 border-b border-white/[0.06] bg-white/[0.015]">
              <Bot className="w-3.5 h-3.5 text-primary/70" />
              <span className="text-[10px] font-mono text-white/50 uppercase tracking-wider">
                Prompt for {PLATFORMS.find((p) => p.id === platform)?.label}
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
