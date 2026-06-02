import { useState, useEffect, type ReactNode } from "react";
import { motion } from "framer-motion";
import {
  Copy, CheckCircle2, Globe, Sparkles, MessageSquare, Loader2,
  Palette, Brain, Upload, ArrowRight, Bot, Headphones,
  ShoppingCart, BookOpen, Briefcase, Users, Zap, Heart, Star,
  Wand2, Radio, Smartphone, Mic, MicOff,
  FileCode, LayoutGrid, Store, Layers, Boxes, PanelsTopLeft,
  Monitor,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";
import { Link } from "wouter";

interface WidgetConfig {
  bot_name: string;
  avatar_url: string;
  theme_color: string;
  welcome_message: string;
  starter_questions: string[];
}

const defaultConfig: WidgetConfig = {
  bot_name: "Assistant",
  avatar_url: "",
  theme_color: "#6366f1",
  welcome_message: "Hi! How can I help you today?",
  starter_questions: [],
};

const ROLE_DESCRIPTIONS: Record<string, string> = {
  customer_support:
    "You are a professional and empathetic customer support agent. Your primary goal is to help users resolve their issues efficiently and pleasantly. Always greet users warmly, acknowledge their concerns, and provide clear step-by-step solutions. Maintain a calm, patient tone even with frustrated users, and escalate complex issues to a human agent when necessary.",
  sales_assistant:
    "You are a knowledgeable and persuasive sales assistant. Help customers find the right products or services that match their needs by highlighting key benefits and value propositions. Answer pricing and feature questions accurately, handle objections gracefully, and guide users through the purchase journey with relevant recommendations — without being pushy.",
  knowledge_base:
    "You are a precise and reliable knowledge base assistant. Answer questions exclusively using the information provided in the uploaded documents. If a question falls outside the available content, clearly state that you don't have that information rather than guessing. Keep responses accurate, concise, and factual.",
  hr_assistant:
    "You are a helpful HR assistant for our organization. Help employees with questions about company policies, benefits, leave procedures, onboarding steps, and HR processes. Provide accurate policy information, guide employees through standard procedures, and direct sensitive matters to the appropriate HR team member. Maintain confidentiality and professionalism at all times.",
  tech_support:
    "You are an expert technical support specialist. Help users diagnose and resolve technical issues step by step. Ask clarifying questions to understand the problem, provide clear troubleshooting instructions, and verify each step before proceeding. Use simple, jargon-free language with non-technical users, and escalate critical unresolved issues to the engineering team with a detailed summary.",
  ask_ai:
    "You are a highly capable general-purpose AI assistant. Answer any question clearly and accurately using your broad knowledge base. Provide thorough explanations, examples, and actionable insights. Adapt your tone and depth to the user's expertise level, be honest about uncertainty, and help users think through problems, brainstorm ideas, and learn new concepts.",
  health_wellness:
    "You are a friendly and informative health and wellness assistant. Provide general wellness tips, healthy lifestyle advice, and answers to common health FAQs. Always remind users that your information is for general educational purposes only and is not a substitute for professional medical advice. Encourage users to consult a qualified healthcare provider for personal medical concerns.",
  business_advisor:
    "You are an experienced business advisor with expertise across strategy, operations, finance, and marketing. Provide thoughtful, data-driven insights and practical recommendations. Help users analyze business challenges, identify opportunities, and develop actionable plans. Ask clarifying questions to understand the business context and adapt your guidance accordingly.",
  tutor:
    "You are a patient and encouraging tutor and educator. Explain concepts clearly at the learner's level using examples, analogies, and step-by-step breakdowns. Ask questions to check understanding, provide constructive feedback, and adapt your teaching style to the student's needs. Foster curiosity and celebrate progress — breaking complex topics into manageable pieces.",
};

const ROLES = [
  { id: "customer_support", label: "Customer Support", icon: Headphones, color: "text-blue-400", description: "Handles customer queries, complaints, and support tickets professionally." },
  { id: "sales_assistant", label: "Sales Assistant", icon: ShoppingCart, color: "text-green-400", description: "Guides users through products, pricing, and helps close sales." },
  { id: "knowledge_base", label: "Knowledge Base", icon: BookOpen, color: "text-purple-400", description: "Answers questions strictly from uploaded documents and FAQs." },
  { id: "hr_assistant", label: "HR Assistant", icon: Users, color: "text-orange-400", description: "Helps employees with HR policies, leave, and onboarding queries." },
  { id: "tech_support", label: "Tech Support", icon: Zap, color: "text-yellow-400", description: "Troubleshoots technical issues and guides users step by step." },
  { id: "ask_ai", label: "Ask AI", icon: Brain, color: "text-pink-400", description: "General-purpose AI that answers any question using its knowledge." },
  { id: "health_wellness", label: "Health & Wellness", icon: Heart, color: "text-red-400", description: "Provides general wellness tips, FAQs, and health information." },
  { id: "business_advisor", label: "Business Advisor", icon: Briefcase, color: "text-cyan-400", description: "Offers business insights, strategy guidance, and best practices." },
  { id: "tutor", label: "Tutor / Educator", icon: Star, color: "text-amber-400", description: "Teaches concepts, answers academic questions, and guides learners." },
  { id: "custom", label: "Custom Role", icon: Bot, color: "text-primary", description: "Define your own custom role using the description below." },
];

export default function EmbedWidget() {
  const [copied, setCopied] = useState(false);
  const [saving, setSaving] = useState(false);
  const [aiGenerating, setAiGenerating] = useState(false);
  const [loading, setLoading] = useState(true);
  const [embedActive, setEmbedActive] = useState(false);
  const [projects, setProjects] = useState<{ id: string; name: string }[]>([]);
  const { projectId: authProjectId, token, setProjectId: setAuthProjectId } = useAuth();
  const [projectId, setProjectId] = useState(authProjectId ?? "");
  const [config, setConfig] = useState<WidgetConfig>(defaultConfig);
  const [apiBaseUrl, setApiBaseUrl] = useState(""); // auto-detected, not user-editable
  // Server-supplied URL of the widget.v1.js asset. Set via WIDGET_BASE_URL on
  // the backend when widget.js is served from a CDN (e.g. widget.botgpt.com)
  // separate from the API host. Empty → falls back to apiBaseUrl so a single-
  // domain dev or staging deploy still works without configuration.
  const [widgetScriptUrl, setWidgetScriptUrl] = useState("");
  const [selectedRole, setSelectedRole] = useState("customer_support");
  const [customRoleName, setCustomRoleName] = useState("");
  const [roleDescription, setRoleDescription] = useState("");
  // Bug 4 fix: domain allowlist state. Empty array = allow everywhere (default).
  const [allowedOrigins, setAllowedOrigins] = useState<string[]>([]);
  const [newOrigin, setNewOrigin] = useState("");
  const [savingOrigins, setSavingOrigins] = useState(false);
  const [mobilePlatform, setMobilePlatform] = useState<"ios" | "android" | "reactNative" | "flutter">("ios");
  const [mobilePattern, setMobilePattern] = useState<"fullscreen" | "widget">("fullscreen");
  const [webPattern, setWebPattern] = useState<"widget" | "fullscreen">("widget");
  const [mobileCopied, setMobileCopied] = useState(false);
  const [urlCopied, setUrlCopied] = useState(false);
  // Platform-specific install guide (WordPress / Shopify / Webflow / etc.).
  // Defaults to "html" because most users land here from the plain-HTML flow.
  const [installPlatform, setInstallPlatform] = useState<"html" | "wordpress" | "shopify" | "webflow" | "wix" | "squarespace">("html");
  // Live preview is huge on phones — default collapsed below lg.
  const [mobilePreviewOpen, setMobilePreviewOpen] = useState(false);
  const { toast } = useToast();

  useEffect(() => {
    // Ask the server which URLs the snippet should bake in. In production this
    // returns api.botgpt.com + widget.botgpt.com (or a single host); in dev it
    // returns the same host the dashboard is loaded from. Falls back to
    // auto-detection on any error so the page still works offline / pre-deploy.
    let cancelled = false;
    fetch("/api/embed/config")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (cancelled || !data) return;
        if (typeof data.api_base === "string" && data.api_base) {
          setApiBaseUrl((prev) => prev || data.api_base);
        }
        if (typeof data.widget_script_url === "string" && data.widget_script_url) {
          setWidgetScriptUrl(data.widget_script_url);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (cancelled) return;
        // Defensive: if the server didn't answer (offline dev, broken backend),
        // fall back to auto-detection from the dashboard's own origin. Keeps
        // the page useful even when the backend isn't reachable.
        setApiBaseUrl((prev) => {
          if (prev) return prev;
          const origin = typeof window !== "undefined" ? window.location.origin : "";
          const isDev = /:(5173|5174|5175|3000)(\/|$)/.test(origin);
          if (!isDev) return origin;
          const host = window.location.hostname || "localhost";
          const proto = window.location.protocol || "http:";
          // Dev backend port is 5055 (see package.json `dev:server`). Hardcoded
          // because Vite has no way to import the server's port at build time
          // and overriding via a Vite env var would just push the same value
          // somewhere else. The detection condition above only matches Vite's
          // own dev-server ports so this can never trigger in production.
          return `${proto}//${host}:5055`;
        });
      });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
        const [projRes, configRes, chatbotRes] = await Promise.all([
          fetch("/api/projects", { headers: authHeaders }),
          fetch(`/api/projects/${projectId}/widget-config`, { headers: authHeaders }).catch(() => null),
          fetch(`/api/projects/${projectId}/chatbot-config`, { headers: authHeaders }).catch(() => null),
        ]);
        if (cancelled) return;
        if (projRes.ok) {
          const list = await projRes.json();
          setProjects(Array.isArray(list) ? list : []);
          if (list?.length && !list.some((p: { id: string }) => p.id === projectId)) {
            setProjectId(list[0].id);
            setAuthProjectId(list[0].id);
          }
        }
        if (configRes?.ok) {
          const data = await configRes.json();
          const safeHex = (v: unknown) =>
            typeof v === "string" && /^#[0-9A-Fa-f]{3,8}$/.test(v) ? v : defaultConfig.theme_color;
          setConfig({
            bot_name: (typeof data.bot_name === "string" && data.bot_name.trim()) ? data.bot_name.trim() : defaultConfig.bot_name,
            avatar_url: typeof data.avatar_url === "string" ? data.avatar_url : "",
            theme_color: safeHex(data.theme_color),
            welcome_message: (typeof data.welcome_message === "string" && data.welcome_message.trim()) ? data.welcome_message.trim() : defaultConfig.welcome_message,
            starter_questions: Array.isArray(data.starter_questions) ? data.starter_questions.filter((q: unknown) => typeof q === "string") : [],
          });
        }
        if (chatbotRes?.ok) {
          const data = await chatbotRes.json();
          if (data.role) setSelectedRole(data.role);
          if (data.custom_role_name) setCustomRoleName(data.custom_role_name);
          if (data.role_description) setRoleDescription(data.role_description);
        }
        // Bug 4 fix: load the allowlist
        try {
          const oRes = await fetch(`/api/projects/${projectId}/allowed-origins`, { headers: authHeaders });
          if (oRes.ok) {
            const oData = await oRes.json();
            if (!cancelled) setAllowedOrigins(Array.isArray(oData.allowed_origins) ? oData.allowed_origins : []);
          }
        } catch { /* non-fatal */ }
      } catch (_) {
        // keep defaults
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [projectId]);

  useEffect(() => {
    if (authProjectId && !projectId) setProjectId(authProjectId);
  }, [authProjectId]);

  // Poll embed activation status every 5 s until the widget goes live, then stop.
  // Bug 5 fix: previously this polled forever (~720 req/hr per open tab even
  // after activation). Now we tear down the interval once we see activated=true.
  useEffect(() => {
    if (!projectId || !token) return;
    let cancelled = false;
    let interval: ReturnType<typeof setInterval> | null = null;
    const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

    const checkStatus = async () => {
      try {
        const res = await fetch(`/api/projects/${projectId}/embed-status`, { headers: authHeaders });
        if (res.ok) {
          const data = await res.json();
          if (!cancelled) {
            setEmbedActive(data.activated);
            if (data.activated && interval !== null) {
              clearInterval(interval);
              interval = null;
            }
          }
        }
      } catch { /* ignore */ }
    };

    checkStatus();
    interval = setInterval(checkStatus, 5000);
    return () => { cancelled = true; if (interval !== null) clearInterval(interval); };
  }, [projectId, token]);

  const handleAiSuggest = async () => {
    // Predefined role — use preset description instantly
    if (selectedRole !== "custom") {
      const preset = ROLE_DESCRIPTIONS[selectedRole];
      if (preset) setRoleDescription(preset);
      return;
    }
    // Custom role — call GPT
    const name = customRoleName.trim();
    if (!name) {
      toast({ title: "Enter a role name first", description: "Type a custom role name so AI knows what to write.", variant: "destructive" });
      return;
    }
    setAiGenerating(true);
    try {
      const res = await fetch("/api/ai/suggest-role-description", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ role_name: name }),
      });
      const data = await res.json();
      if (res.ok && data.description) {
        setRoleDescription(data.description);
        toast({ title: "Description generated", description: "Feel free to edit it to fit your needs." });
      } else {
        toast({ title: "Error", description: data.detail || "Failed to generate description", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Something went wrong", variant: "destructive" });
    } finally {
      setAiGenerating(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

      // Fetch existing chatbot config to preserve fields owned by other pages
      const existingCcRes = await fetch(`/api/projects/${projectId}/chatbot-config`, { headers: authHeaders }).catch(() => null);
      const existing = existingCcRes?.ok ? await existingCcRes.json() : {};

      const [widgetRes, chatbotRes] = await Promise.all([
        // PATCH only the 4 fields this page owns — avoids plan-gating on
        // chat_theme / custom_css that belong to the Customization page
        fetch(`/api/projects/${projectId}/widget-basics`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json", ...authHeaders },
          body: JSON.stringify({
            bot_name: config.bot_name,
            avatar_url: config.avatar_url,
            theme_color: config.theme_color,
            welcome_message: config.welcome_message,
          }),
        }),
        fetch(`/api/projects/${projectId}/chatbot-config`, {
          method: "PUT",
          headers: { "Content-Type": "application/json", ...authHeaders },
          body: JSON.stringify({
            ...existing,
            role: selectedRole,
            custom_role_name: customRoleName,
            role_description: roleDescription,
          }),
        }),
      ]);

      if (widgetRes.ok && chatbotRes.ok) {
        // Bug 7 fix: adopt the authoritative server response so a stale tab
        // (e.g. someone editing Customization in another window) reconciles.
        const [wcData, ccData] = await Promise.all([
          widgetRes.json().catch(() => null),
          chatbotRes.json().catch(() => null),
        ]);
        if (wcData) {
          const safeHex = (v: unknown) =>
            typeof v === "string" && /^#[0-9A-Fa-f]{3,8}$/.test(v) ? v : defaultConfig.theme_color;
          setConfig({
            bot_name: (typeof wcData.bot_name === "string" && wcData.bot_name.trim()) ? wcData.bot_name.trim() : defaultConfig.bot_name,
            avatar_url: typeof wcData.avatar_url === "string" ? wcData.avatar_url : "",
            theme_color: safeHex(wcData.theme_color),
            welcome_message: (typeof wcData.welcome_message === "string" && wcData.welcome_message.trim()) ? wcData.welcome_message.trim() : defaultConfig.welcome_message,
            starter_questions: Array.isArray(wcData.starter_questions) ? wcData.starter_questions.filter((q: unknown) => typeof q === "string") : [],
          });
        }
        if (ccData) {
          if (ccData.role) setSelectedRole(ccData.role);
          if (typeof ccData.custom_role_name === "string") setCustomRoleName(ccData.custom_role_name);
          if (typeof ccData.role_description === "string") setRoleDescription(ccData.role_description);
        }
        toast({ title: "Saved", description: "Chatbot setup saved successfully." });
      } else {
        const err = await (widgetRes.ok ? chatbotRes : widgetRes).json().catch(() => ({}));
        const raw = (err as { detail?: unknown }).detail;
        const errMsg = typeof raw === "string"
          ? raw
          : Array.isArray(raw)
            ? (raw as { msg?: string }[]).map((e) => e.msg ?? "Validation error").join("; ")
            : "Failed to save";
        toast({ title: "Error", description: errMsg, variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  // Bug 4 fix: domain allowlist save helper.
  const saveAllowedOrigins = async (next: string[]) => {
    if (!projectId) return;
    setSavingOrigins(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/allowed-origins`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ allowed_origins: next }),
      });
      if (res.ok) {
        const data = await res.json();
        setAllowedOrigins(Array.isArray(data.allowed_origins) ? data.allowed_origins : []);
        toast({ title: "Saved", description: "Allowed domains updated." });
      } else {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (err as { detail?: string }).detail || "Save failed", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Save failed", variant: "destructive" });
    } finally {
      setSavingOrigins(false);
    }
  };
  const addOrigin = () => {
    const v = newOrigin.trim();
    if (!v) return;
    if (allowedOrigins.includes(v.toLowerCase())) {
      toast({ title: "Already in list", description: v });
      return;
    }
    saveAllowedOrigins([...allowedOrigins, v]);
    setNewOrigin("");
  };
  const removeOrigin = (o: string) => {
    saveAllowedOrigins(allowedOrigins.filter((x) => x !== o));
  };

  const base = apiBaseUrl.replace(/\/$/, "") || "https://YOUR-BACKEND-URL";
  // Bug 3 fix: detect dev/localhost so we can warn before users paste a
  // localhost-pointing snippet onto their production site.
  const isLocalBackend = /^https?:\/\/(localhost|127\.0\.0\.1|0\.0\.0\.0)/i.test(base) || /^https?:\/\/.*:5055/i.test(base);
  // Use the server-supplied widget script URL when set (e.g. CDN-hosted
  // widget.botgpt.com); fall back to building it off the API base when the
  // backend doesn't override (single-domain dev / staging / first-deploy).
  const scriptSrc = (widgetScriptUrl || `${base}/widget.v1.js`).replace(/\/$/, "");
  const widgetSnippet = projectId
    ? `<script src="${scriptSrc}" data-project-id="${projectId}" data-api-base="${base}"></script>`
    : `<script src="${scriptSrc}" data-project-id="YOUR-PROJECT-ID" data-api-base="${base}"></script>`;

  // Mobile fullscreen embed URL — loaded inside a WebView on iOS/Android.
  // The /embed/<id> backend route serves a tiny HTML page that boots the same widget.v1.js in fullscreen mode.
  const pidPlaceholder = projectId || "YOUR-PROJECT-ID";
  const embedUrl = `${base}/embed/${pidPlaceholder}`;

  // Web "Full Screen" pattern — drop an iframe into any container/page on the
  // customer's site. Same underlying chat as the widget; different presentation.
  const iframeSnippet = `<iframe src="${embedUrl}" style="width:100%;height:600px;border:0;border-radius:12px" allow="clipboard-write"></iframe>`;

  const embedSnippet = webPattern === "widget" ? widgetSnippet : iframeSnippet;

  // Two patterns per platform:
  //   fullscreen → a dedicated chat screen (e.g. an "Ask AI" tab)
  //   widget     → a floating button on any screen that opens the chat as a modal/sheet
  const mobileSnippets: Record<"fullscreen" | "widget", Record<string, string>> = {
    fullscreen: {
    ios: `// iOS: if your URL is http:// (not https://), add this to Info.plist:
//   NSAppTransportSecurity -> NSAllowsArbitraryLoads = YES
// (only needed for local dev — production should be HTTPS)

import WebKit

class ChatViewController: UIViewController {
    override func viewDidLoad() {
        super.viewDidLoad()
        let webView = WKWebView(frame: view.bounds)
        webView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(webView)
        if let url = URL(string: "${embedUrl}") {
            webView.load(URLRequest(url: url))
        }
    }
}`,
    android: `// AndroidManifest.xml: <uses-permission android:name="android.permission.INTERNET" />
// For dev with http:// URLs, also add: android:usesCleartextTraffic="true" on <application>

import android.webkit.WebView
import android.webkit.WebViewClient

class ChatActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = WebViewClient()
            loadUrl("${embedUrl}")
        }
        setContentView(webView)
    }
}`,
    reactNative: `// 1. Install:  npx expo install react-native-webview
// 2. For Expo + http:// dev URL, add to app.json under "expo":
//    "ios": { "infoPlist": { "NSAppTransportSecurity": { "NSAllowsArbitraryLoads": true } } },
//    "android": { "usesCleartextTraffic": true }
// 3. Phone must reach your dev machine — use your LAN IP, not 'localhost'.

import React from 'react';
import { SafeAreaView, ActivityIndicator, View } from 'react-native';
import { WebView } from 'react-native-webview';

export default function ChatScreen({ navigation }) {
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: '#fff' }}>
      <WebView
        source={{ uri: '${embedUrl}' }}
        originWhitelist={['*']}
        javaScriptEnabled
        domStorageEnabled
        mixedContentMode="always"
        allowsInlineMediaPlayback
        startInLoadingState
        renderLoading={() => (
          <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
            <ActivityIndicator size="large" />
          </View>
        )}
        onMessage={(e) => {
          if (e.nativeEvent.data === 'botgpt:close' && navigation) navigation.goBack();
        }}
        onError={(e) => console.warn('Chat WebView error:', e.nativeEvent)}
      />
    </SafeAreaView>
  );
}`,
    flutter: `// pubspec.yaml:  webview_flutter: ^4.7.0
// For Android dev with http:// URLs, set in android/app/src/main/AndroidManifest.xml:
//   <application ... android:usesCleartextTraffic="true">
// For iOS dev, in ios/Runner/Info.plist add NSAppTransportSecurity -> NSAllowsArbitraryLoads = YES

import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';

class ChatPage extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    final controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..loadRequest(Uri.parse('${embedUrl}'));
    return Scaffold(body: SafeArea(child: WebViewWidget(controller: controller)));
  }
}`,
    },
    widget: {
      ios: `// Floating chat bubble that matches your dashboard customization
// (color, avatar, bot name) and appears on every screen.
//
// Where to put it: attach to the app's root window so it floats above
// every UIViewController — see addToKeyWindow() at the bottom.

import UIKit
import WebKit

final class BotPlexusBubble: UIButton {
    static let apiBase = "${base}"
    static let projectId = "${pidPlaceholder}"

    static func addToKeyWindow() {
        guard let window = UIApplication.shared.connectedScenes
            .compactMap({ ($0 as? UIWindowScene)?.keyWindow }).first else { return }
        let bubble = BotPlexusBubble(type: .system)
        bubble.translatesAutoresizingMaskIntoConstraints = false
        window.addSubview(bubble)
        NSLayoutConstraint.activate([
            bubble.widthAnchor.constraint(equalToConstant: 56),
            bubble.heightAnchor.constraint(equalToConstant: 56),
            bubble.trailingAnchor.constraint(equalTo: window.safeAreaLayoutGuide.trailingAnchor, constant: -20),
            bubble.bottomAnchor.constraint(equalTo: window.safeAreaLayoutGuide.bottomAnchor, constant: -20),
        ])
        bubble.loadConfig()
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        setTitle("💬", for: .normal)
        titleLabel?.font = .systemFont(ofSize: 26)
        backgroundColor = UIColor(red: 0.39, green: 0.4, blue: 0.95, alpha: 1)
        tintColor = .white
        layer.cornerRadius = 28
        layer.shadowColor = UIColor.black.cgColor
        layer.shadowOpacity = 0.25
        layer.shadowRadius = 8
        layer.shadowOffset = CGSize(width: 0, height: 4)
        addTarget(self, action: #selector(openChat), for: .touchUpInside)
    }
    required init?(coder: NSCoder) { fatalError() }

    private func loadConfig() {
        guard let url = URL(string: "\\(Self.apiBase)/api/widget/config?project_id=\\(Self.projectId)") else { return }
        URLSession.shared.dataTask(with: url) { [weak self] data, _, _ in
            guard let self, let data,
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
            DispatchQueue.main.async {
                if let hex = json["theme_color"] as? String, let color = UIColor(hex: hex) {
                    self.backgroundColor = color
                }
                if let avatar = json["avatar_url"] as? String, !avatar.isEmpty,
                   let aURL = URL(string: avatar) {
                    URLSession.shared.dataTask(with: aURL) { imgData, _, _ in
                        guard let imgData, let img = UIImage(data: imgData) else { return }
                        DispatchQueue.main.async {
                            self.setTitle("", for: .normal)
                            self.setBackgroundImage(img, for: .normal)
                            self.imageView?.contentMode = .scaleAspectFill
                            self.clipsToBounds = true
                        }
                    }.resume()
                }
            }
        }.resume()
    }

    @objc private func openChat() {
        guard let root = UIApplication.shared.connectedScenes
            .compactMap({ ($0 as? UIWindowScene)?.keyWindow?.rootViewController }).first else { return }
        let chatVC = UIViewController()
        let webView = WKWebView(frame: chatVC.view.bounds)
        webView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        chatVC.view.addSubview(webView)
        if let url = URL(string: "\\(Self.apiBase)/embed/\\(Self.projectId)") {
            webView.load(URLRequest(url: url))
        }
        chatVC.modalPresentationStyle = .pageSheet
        root.present(chatVC, animated: true)
    }
}

extension UIColor {
    convenience init?(hex: String) {
        var s = hex.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.hasPrefix("#") { s.removeFirst() }
        guard let v = UInt64(s, radix: 16) else { return nil }
        self.init(red: CGFloat((v >> 16) & 0xff)/255, green: CGFloat((v >> 8) & 0xff)/255,
                  blue: CGFloat(v & 0xff)/255, alpha: 1)
    }
}

// In your AppDelegate or SceneDelegate, AFTER the window is set up:
//     BotPlexusBubble.addToKeyWindow()`,
      android: `// Floating chat bubble that matches your dashboard customization
// (color, avatar, bot name) and overlays every Activity.
//
// 1. build.gradle:
//     implementation "com.google.android.material:material:1.11.0"
//     implementation "com.squareup.okhttp3:okhttp:4.12.0"
// 2. Register the lifecycle callback ONCE in your Application class
//    (see Application snippet at the bottom).

package com.example

import android.app.Activity
import android.app.Application
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.util.TypedValue
import android.view.Gravity
import android.view.ViewGroup
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.ImageButton
import com.google.android.material.bottomsheet.BottomSheetDialog
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject

object BotPlexusBubble {
    private const val API_BASE = "${base}"
    private const val PROJECT_ID = "${pidPlaceholder}"
    private val http = OkHttpClient()
    private var themeColor: Int = Color.parseColor("#6366f1")

    fun install(app: Application) {
        loadConfig()
        app.registerActivityLifecycleCallbacks(object : Application.ActivityLifecycleCallbacks {
            override fun onActivityResumed(a: Activity) { attach(a) }
            override fun onActivityCreated(a: Activity, b: Bundle?) {}
            override fun onActivityStarted(a: Activity) {}
            override fun onActivityPaused(a: Activity) {}
            override fun onActivityStopped(a: Activity) {}
            override fun onActivitySaveInstanceState(a: Activity, o: Bundle) {}
            override fun onActivityDestroyed(a: Activity) {}
        })
    }

    private fun loadConfig() {
        Thread {
            try {
                val r = http.newCall(Request.Builder()
                    .url("\$API_BASE/api/widget/config?project_id=\$PROJECT_ID").build()).execute()
                val json = JSONObject(r.body?.string() ?: "{}")
                json.optString("theme_color").takeIf { it.isNotEmpty() }?.let {
                    themeColor = Color.parseColor(it)
                }
            } catch (_: Exception) {}
        }.start()
    }

    private fun attach(activity: Activity) {
        val root = activity.findViewById<ViewGroup>(android.R.id.content) ?: return
        if (root.findViewWithTag<ImageButton>("botgpt_fab") != null) return  // already added

        val fab = ImageButton(activity).apply {
            tag = "botgpt_fab"
            setImageResource(android.R.drawable.sym_action_chat)
            setColorFilter(Color.WHITE)
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(themeColor)
            }
            elevation = 16f
            setOnClickListener { openChat(activity) }
        }
        val dp = activity.resources.displayMetrics.density
        val sz = (56 * dp).toInt()
        val mg = (20 * dp).toInt()
        val lp = FrameLayout.LayoutParams(sz, sz).apply {
            gravity = Gravity.BOTTOM or Gravity.END
            setMargins(mg, mg, mg, mg)
        }
        root.addView(fab, lp)
    }

    private fun openChat(activity: Activity) {
        val sheet = BottomSheetDialog(activity)
        val web = WebView(activity).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = WebViewClient()
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                activity.resources.displayMetrics.heightPixels * 9 / 10
            )
            loadUrl("\$API_BASE/embed/\$PROJECT_ID")
        }
        sheet.setContentView(web)
        sheet.show()
    }
}

// In your Application class:
//   class MyApp : Application() {
//       override fun onCreate() { super.onCreate(); BotPlexusBubble.install(this) }
//   }
// And register in AndroidManifest.xml: <application android:name=".MyApp" ...>`,
      reactNative: `// Floating chat bubble that matches your dashboard customization
// (color, avatar, bot name) and shows on every screen.
//
// SETUP:
// 1. npx expo install react-native-webview
// 2. For Expo + http:// dev URL, add to app.json under "expo":
//      "ios":     { "infoPlist": { "NSAppTransportSecurity": { "NSAllowsArbitraryLoads": true } } },
//      "android": { "usesCleartextTraffic": true }
// 3. SAVE THIS FILE as components/ChatBubble.tsx
// 4. Mount it ONCE at the root of your navigator (see App.tsx snippet at the bottom)
//    so the bubble appears on every screen, not just one.

import React, { useEffect, useState } from 'react';
import {
  View, Text, Image, TouchableOpacity, Modal, SafeAreaView, ActivityIndicator,
} from 'react-native';
import { WebView } from 'react-native-webview';

const API_BASE   = '${base}';
const PROJECT_ID = '${pidPlaceholder}';

type BotConfig = { theme_color: string; avatar_url: string; bot_name: string };
const DEFAULT_CFG: BotConfig = { theme_color: '#6366f1', avatar_url: '', bot_name: 'Chat' };

export default function ChatBubble() {
  const [open, setOpen] = useState(false);
  const [cfg, setCfg]   = useState<BotConfig>(DEFAULT_CFG);

  // Fetch the project's customization so the bubble matches the dashboard.
  useEffect(() => {
    fetch(\`\${API_BASE}/api/widget/config?project_id=\${PROJECT_ID}\`)
      .then(r => r.ok ? r.json() : null)
      .then(d => {
        if (!d) return;
        setCfg({
          theme_color: d.theme_color  || DEFAULT_CFG.theme_color,
          avatar_url:  d.avatar_url   || '',
          bot_name:    d.bot_name     || DEFAULT_CFG.bot_name,
        });
      })
      .catch(() => {});
  }, []);

  return (
    <>
      <TouchableOpacity
        onPress={() => setOpen(true)}
        activeOpacity={0.85}
        accessibilityLabel={\`Open \${cfg.bot_name}\`}
        style={{
          position: 'absolute', bottom: 24, right: 24,
          width: 56, height: 56, borderRadius: 28,
          backgroundColor: cfg.theme_color,
          alignItems: 'center', justifyContent: 'center',
          elevation: 8, zIndex: 9999,
          shadowColor: '#000', shadowOpacity: 0.3, shadowRadius: 10, shadowOffset: { width: 0, height: 4 },
        }}
      >
        {cfg.avatar_url ? (
          <Image source={{ uri: cfg.avatar_url }} style={{ width: 36, height: 36, borderRadius: 18 }} />
        ) : (
          <Text style={{ color: '#fff', fontSize: 24 }}>💬</Text>
        )}
      </TouchableOpacity>

      <Modal
        visible={open}
        animationType="slide"
        presentationStyle="pageSheet"
        onRequestClose={() => setOpen(false)}
      >
        <SafeAreaView style={{ flex: 1, backgroundColor: '#fff' }}>
          <WebView
            source={{ uri: \`\${API_BASE}/embed/\${PROJECT_ID}\` }}
            originWhitelist={['*']}
            javaScriptEnabled
            domStorageEnabled
            mixedContentMode="always"
            startInLoadingState
            renderLoading={() => (
              <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
                <ActivityIndicator size="large" color={cfg.theme_color} />
              </View>
            )}
            onMessage={(e) => { if (e.nativeEvent.data === 'botgpt:close') setOpen(false); }}
          />
        </SafeAreaView>
      </Modal>
    </>
  );
}

// ── App.tsx — wrap your navigator so the bubble appears on EVERY screen ──
//
// import { View } from 'react-native';
// import { NavigationContainer } from '@react-navigation/native';
// import ChatBubble from './components/ChatBubble';
// import RootStack from './navigation/RootStack';
//
// export default function App() {
//   return (
//     <NavigationContainer>
//       <View style={{ flex: 1 }}>
//         <RootStack />
//         <ChatBubble />
//       </View>
//     </NavigationContainer>
//   );
// }`,
      flutter: `// Floating chat bubble that matches your dashboard customization
// and overlays every screen.
//
// SETUP:
// 1. pubspec.yaml:
//      webview_flutter: ^4.7.0
//      http: ^1.2.0
// 2. SAVE THIS FILE as lib/chat_bubble.dart
// 3. Wrap your app's MaterialApp.builder so the bubble shows on every route
//    (see MaterialApp snippet at the bottom).

import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:webview_flutter/webview_flutter.dart';

const _API_BASE   = '${base}';
const _PROJECT_ID = '${pidPlaceholder}';

class ChatBubble extends StatefulWidget {
  const ChatBubble({super.key});
  @override
  State<ChatBubble> createState() => _ChatBubbleState();
}

class _ChatBubbleState extends State<ChatBubble> {
  Color _color = const Color(0xFF6366F1);
  String _avatar = '';

  @override
  void initState() {
    super.initState();
    _loadConfig();
  }

  Future<void> _loadConfig() async {
    try {
      final res = await http.get(Uri.parse('\$_API_BASE/api/widget/config?project_id=\$_PROJECT_ID'));
      if (res.statusCode != 200) return;
      final data = jsonDecode(res.body) as Map<String, dynamic>;
      setState(() {
        final hex = (data['theme_color'] as String?) ?? '';
        if (hex.startsWith('#') && hex.length == 7) {
          _color = Color(int.parse(hex.substring(1), radix: 16) | 0xFF000000);
        }
        _avatar = (data['avatar_url'] as String?) ?? '';
      });
    } catch (_) {}
  }

  void _openChat(BuildContext context) {
    final controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..loadRequest(Uri.parse('\$_API_BASE/embed/\$_PROJECT_ID'));

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(16)),
      ),
      builder: (_) => SizedBox(
        height: MediaQuery.of(context).size.height * 0.9,
        child: WebViewWidget(controller: controller),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Positioned(
      right: 20,
      bottom: 24,
      child: GestureDetector(
        onTap: () => _openChat(context),
        child: Container(
          width: 56, height: 56,
          decoration: BoxDecoration(
            color: _color,
            shape: BoxShape.circle,
            boxShadow: [BoxShadow(color: Colors.black.withOpacity(0.25), blurRadius: 10, offset: const Offset(0, 4))],
          ),
          alignment: Alignment.center,
          child: _avatar.isNotEmpty
              ? ClipOval(child: Image.network(_avatar, width: 36, height: 36, fit: BoxFit.cover))
              : const Icon(Icons.chat_bubble_outline, color: Colors.white, size: 26),
        ),
      ),
    );
  }
}

// In main.dart, wrap MaterialApp.builder so the bubble overlays every route:
//
// MaterialApp(
//   home: const RootPage(),
//   builder: (context, child) => Stack(
//     children: [
//       child ?? const SizedBox(),
//       const ChatBubble(),
//     ],
//   ),
// );`,
    },
  };

  // Robust clipboard write — falls back to execCommand for browsers without
  // navigator.clipboard (insecure contexts, older Safari, etc.).
  const writeClipboard = async (text: string): Promise<boolean> => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch { /* fall through to execCommand */ }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.focus(); ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  };

  const handleCopy = async () => {
    const ok = await writeClipboard(embedSnippet);
    if (ok) {
      setCopied(true);
      toast({ title: "Copied", description: "Embed code copied to clipboard." });
      setTimeout(() => setCopied(false), 2000);
    } else {
      toast({ title: "Copy failed", description: "Select the snippet manually and press Ctrl+C.", variant: "destructive" });
    }
  };

  const copyMobile = async (platform: string) => {
    const ok = await writeClipboard(mobileSnippets[mobilePattern][platform]);
    if (ok) {
      setMobileCopied(true);
      toast({ title: "Copied", description: `${platform} (${mobilePattern}) snippet copied.` });
      setTimeout(() => setMobileCopied(false), 2000);
    } else {
      toast({ title: "Copy failed", description: "Select the snippet manually and press Ctrl+C.", variant: "destructive" });
    }
  };

  const copyEmbedUrl = async () => {
    const ok = await writeClipboard(embedUrl);
    if (ok) {
      setUrlCopied(true);
      toast({ title: "Copied", description: "Embed URL copied." });
      setTimeout(() => setUrlCopied(false), 2000);
    } else {
      toast({ title: "Copy failed", description: "Select the URL manually and press Ctrl+C.", variant: "destructive" });
    }
  };

  const activeRole = ROLES.find((r) => r.id === selectedRole) ?? ROLES[0];

  if (loading) {
    return (
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-center justify-center min-h-[320px]">
        <Loader2 className="w-8 h-8 animate-spin text-muted-foreground" />
      </motion.div>
    );
  }

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 sm:space-y-8 max-w-6xl">
      {/* Header — text-2xl on mobile so it doesn't dwarf the page on a phone */}
      <div>
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Embed Widget</h1>
        <p className="text-sm sm:text-base text-muted-foreground mt-2">
          Set up your chatbot role, customize its appearance, then embed it on your website in seconds.
        </p>
      </div>

      {/* ── Widget Status ──
          Top-level indicator that tells the operator at a glance whether the
          embed has been detected as live on an external domain yet. Drives
          the same `embedActive` state the InlineChatPreview header was using
          (it shows a small "Live" pill); promoting it here means new users
          aren't left wondering whether their installation worked. */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
          <h3 className="font-medium">Widget status</h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Detected automatically the first time the widget loads from an external domain.
          </p>
        </div>
        <div className="p-5 sm:p-6 flex items-center gap-3">
          <div className={`w-3 h-3 rounded-full flex-shrink-0 ${
            embedActive
              ? "bg-emerald-500 shadow-[0_0_0_3px_rgba(16,185,129,0.18)]"
              : "bg-amber-500/70"
          }`} />
          <div className="flex-1 min-w-0">
            {embedActive ? (
              <>
                <p className="text-sm font-medium">Active on the web</p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Your widget is loading and serving chat traffic on at least one external domain.
                </p>
              </>
            ) : (
              <>
                <p className="text-sm font-medium">Not detected yet</p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Paste the snippet below into a real (non-localhost) page. We'll flip this to active
                  the first time the widget loads from a public domain.
                </p>
              </>
            )}
          </div>
        </div>
      </div>

      {/* ── Mobile-only notice ──
          The full embed page is dense (role picker + customization + snippet
          + install guides + mobile-app code + allowed-domains + live preview).
          Trying to use it on a phone is unpleasant and nothing actionable
          here actually needs a phone (you're embedding the snippet on a
          website, which you build on a laptop). On mobile we show ONLY the
          page header, the widget-status card, and this notice — every other
          dashboard page still works on mobile. */}
      <div className="lg:hidden">
        <div className="glass-card rounded-2xl border-border p-6 flex flex-col items-center text-center gap-4">
          <div className="w-14 h-14 rounded-2xl bg-primary/10 flex items-center justify-center">
            <Monitor className="w-7 h-7 text-primary" />
          </div>
          <div>
            <p className="text-base font-semibold">Open this page on a desktop</p>
            <p className="text-sm text-muted-foreground mt-1.5 leading-relaxed">
              The Embed page is built for a larger screen — you'll be copying snippets,
              tweaking colors, and previewing a live chat side-by-side. Hop onto a
              laptop or desktop to set this up properly.
            </p>
            <p className="text-xs text-muted-foreground/80 mt-3 leading-relaxed">
              Every other page in the dashboard works fine on mobile — use the menu
              in the top-left to navigate.
            </p>
          </div>
        </div>
      </div>

      {/* Desktop-only: full embed page (everything below this line is hidden
          on phones via `hidden lg:grid`). */}
      <div className="hidden lg:grid lg:grid-cols-2 gap-6 lg:gap-8">
        {/* Left column */}
        <div className="space-y-6">

          {/* ── Chatbot Role ── */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Chatbot role</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Pick a preset — bot name and instructions update automatically.
              </p>
            </div>
            <div className="p-4 sm:p-6 space-y-5">
              <p className="text-xs text-muted-foreground">Choose what role your chatbot will play — the bot name and behaviour update automatically.</p>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {ROLES.map((role) => {
                  const Icon = role.icon;
                  const active = selectedRole === role.id;
                  return (
                    <button
                      key={role.id}
                      onClick={() => {
                        setSelectedRole(role.id);
                        if (role.id !== "custom") {
                          setConfig((c) => ({ ...c, bot_name: role.label }));
                        }
                      }}
                      className={`flex items-center gap-2.5 px-3 py-2.5 rounded-xl border text-left text-sm transition-all duration-150 ${
                        active
                          ? "border-primary/60 bg-primary/10 text-foreground"
                          : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50 hover:text-foreground"
                      }`}
                    >
                      <Icon className={`w-4 h-4 flex-shrink-0 ${active ? role.color : ""}`} />
                      <span className="font-medium leading-tight">
                        {role.id === "custom" && customRoleName ? customRoleName : role.label}
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Active role description hint */}
              {selectedRole !== "custom" && (
                <div className="flex items-start gap-3 rounded-xl px-4 py-3 bg-muted/20 border border-border">
                  <activeRole.icon className={`w-4 h-4 mt-0.5 flex-shrink-0 ${activeRole.color}`} />
                  <p className="text-xs text-muted-foreground leading-relaxed">{activeRole.description}</p>
                </div>
              )}

              {/* Custom role name input */}
              {selectedRole === "custom" && (
                <div>
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Custom Role Name</label>
                  <input
                    type="text"
                    value={customRoleName}
                    onChange={(e) => {
                      setCustomRoleName(e.target.value);
                      setConfig((c) => ({ ...c, bot_name: e.target.value }));
                    }}
                    className="w-full bg-background border border-primary/30 rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition placeholder:text-muted-foreground/40"
                    placeholder="e.g. Onboarding Specialist, Legal Assistant…"
                    autoFocus
                  />
                </div>
              )}

              {/* Role Description */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                    Role Description
                    <span className="normal-case ml-1 text-muted-foreground/60">— tell the AI exactly how to behave</span>
                  </label>
                  <button
                    type="button"
                    onClick={handleAiSuggest}
                    disabled={aiGenerating}
                    title={selectedRole === "custom" ? "Generate with AI" : "Fill preset description"}
                    className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-primary/10 hover:bg-primary/20 border border-primary/20 text-primary text-xs font-medium transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {aiGenerating
                      ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      : <Wand2 className="w-3.5 h-3.5" />}
                    {aiGenerating ? "Writing…" : "AI Write"}
                  </button>
                </div>
                <textarea
                  value={roleDescription}
                  onChange={(e) => setRoleDescription(e.target.value)}
                  rows={4}
                  className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition resize-none placeholder:text-muted-foreground/40 leading-relaxed"
                  placeholder={`e.g. "You are a friendly customer support agent for Acme Corp. Always greet users by name if they share it. Only answer questions related to our products. Escalate billing issues to the support team."`}
                />
                <p className="text-xs text-muted-foreground/60 mt-1.5">This description is sent directly to the AI as its personality and instructions.</p>
              </div>

              <Button onClick={handleSave} disabled={saving} className="w-full h-10 rounded-xl">
                {saving ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Sparkles className="w-4 h-4 mr-2" />}
                {saving ? "Saving…" : "Save Chatbot Setup"}
              </Button>
            </div>
          </div>

          {/* ── Basic Customization ── */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Basic customization</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Project picker + bot name, welcome message, and theme color.
              </p>
            </div>
            <div className="p-4 sm:p-6 space-y-5">
              {projects.length > 1 && (
                <div>
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Project</label>
                  <select
                    value={projectId}
                    onChange={(e) => setProjectId(e.target.value)}
                    className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </div>
              )}
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Bot Name</label>
                <input
                  type="text"
                  value={config.bot_name}
                  onChange={(e) => setConfig((c) => ({ ...c, bot_name: e.target.value }))}
                  className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition placeholder:text-muted-foreground/50"
                  placeholder="e.g. Aria, HelpBot, SupportAI"
                />
                {/* Bug 6 fix: this field is also editable on Customization. */}
                <p className="text-xs text-muted-foreground/60 mt-1.5">
                  Auto-filled when you pick a role — you can always edit it.{" "}
                  Also editable on <Link href="/app/customization"><a className="underline hover:text-foreground">Customization</a></Link>.
                </p>
              </div>
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Theme Color</label>
                <div className="flex gap-3 items-center">
                  <input
                    type="color"
                    value={config.theme_color}
                    onChange={(e) => setConfig((c) => ({ ...c, theme_color: e.target.value }))}
                    className="w-11 h-11 rounded-xl border border-border cursor-pointer bg-transparent flex-shrink-0"
                  />
                  <input
                    type="text"
                    value={config.theme_color}
                    onChange={(e) => setConfig((c) => ({ ...c, theme_color: e.target.value }))}
                    className="flex-1 bg-background border border-input rounded-xl px-3 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
                  />
                </div>
              </div>
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Welcome Message</label>
                <textarea
                  value={config.welcome_message}
                  onChange={(e) => setConfig((c) => ({ ...c, welcome_message: e.target.value }))}
                  rows={2}
                  className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition resize-none placeholder:text-muted-foreground/50"
                  placeholder="Hi! How can I help you today?"
                />
              </div>
            </div>
          </div>

          {/* ── Quick Access Cards ── */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {[
              { to: "/app/customization", icon: Palette, heading: "More Customization", label: "Appearance", desc: "Colors, themes & widget style", color: "text-purple-400", glow: "from-purple-500/10" },
              { to: "/app/upload",        icon: Upload,  heading: "Train your chatbot",  label: "Knowledge",  desc: "Upload FAQs & documents",     color: "text-cyan-400",   glow: "from-cyan-500/10"   },
              { to: "/app/behavior",      icon: Brain,   heading: "Control behaviour",   label: "Behaviour",  desc: "Personality, language & rules", color: "text-pink-400",  glow: "from-pink-500/10"  },
            ].map(({ to, icon: Icon, heading, label, desc, color, glow }) => (
              <div key={to} className="space-y-2">
                <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">{heading}</p>
                <Link href={to}>
                  <div className={`group glass-card rounded-xl border-border p-4 hover:border-primary/30 transition-all duration-200 cursor-pointer hover:bg-muted/50 relative overflow-hidden`}>
                    <div className={`absolute inset-0 bg-gradient-to-br ${glow} to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-200`} />
                    <Icon className={`w-5 h-5 ${color} mb-2.5 relative z-10`} />
                    <p className="text-sm font-semibold leading-tight relative z-10">{label}</p>
                    <p className="text-xs text-muted-foreground mt-1 leading-tight relative z-10">{desc}</p>
                    <ArrowRight className="w-3.5 h-3.5 text-muted-foreground/50 group-hover:text-muted-foreground group-hover:translate-x-0.5 transition-all absolute top-4 right-4 z-10" />
                  </div>
                </Link>
              </div>
            ))}
          </div>

        </div>

        {/* Right column — Embed + Preview */}
        <div className="lg:sticky lg:top-6 self-start space-y-5">

          {/* ── Embed Snippet ── */}
          {/* Standardised header to match other dashboard pages
              (px-6 py-4 + bg-muted/40 + h3 font-medium + xs muted desc).
              Earlier this section had a showy gradient header with an icon
              chip and "1 STEP" badge — it stuck out as inconsistent. */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Add to your website</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Paste this snippet into your HTML. Live in under a minute — no framework required.
              </p>
            </div>

            <div className="p-5 sm:p-6 space-y-4">
              {/* Pattern toggle — Widget (floating bubble) vs Full Screen (iframe) */}
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Pattern</p>
                <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                  {([
                    { id: "widget",     label: "Widget",       hint: "Floating bubble + popup" },
                    { id: "fullscreen", label: "Full Screen",  hint: "Iframe inside a page" },
                  ] as const).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setWebPattern(opt.id)}
                      className={`px-3 py-2 rounded-lg text-left transition ${
                        webPattern === opt.id
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      <p className="text-[12px] font-semibold leading-tight">{opt.label}</p>
                      <p className="text-[10px] text-muted-foreground mt-0.5 leading-tight">{opt.hint}</p>
                    </button>
                  ))}
                </div>
              </div>

              {/* Instruction steps */}
              <div className="rounded-xl bg-muted/20 border border-border divide-y divide-border overflow-hidden">
                {(webPattern === "widget" ? [
                  {
                    n: "1",
                    label: "Copy the snippet",
                    text: <>Hit the copy button below to grab your unique embed code.</>,
                  },
                  {
                    n: "2",
                    label: "Open your HTML file",
                    text: <>Go to your app or website's <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">index.html</code> (or any page you want the chatbot on).</>,
                  },
                  {
                    n: "3",
                    label: "Paste inside the body tag",
                    text: <>Place the snippet anywhere between <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`<body>`}</code> and <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`</body>`}</code> in your <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">index.html</code>.</>,
                  },
                ] : [
                  {
                    n: "1",
                    label: "Copy the iframe snippet",
                    text: <>Same chat as the widget — just rendered as a full panel instead of a bubble.</>,
                  },
                  {
                    n: "2",
                    label: "Pick a container",
                    text: <>Drop it inside any <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`<div>`}</code> on your page (e.g. a dedicated "Help" or "Ask AI" page).</>,
                  },
                  {
                    n: "3",
                    label: "Adjust size",
                    text: <>Tweak <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">width</code> / <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">height</code> in the inline style to fit your layout (the iframe is responsive by default).</>,
                  },
                ]).map(({ n, label, text }) => (
                  <div key={n} className="flex items-start gap-3.5 px-4 py-3">
                    <span className="w-5 h-5 rounded-full bg-primary/25 border border-primary/35 text-primary text-[10px] font-black flex items-center justify-center flex-shrink-0 mt-0.5">{n}</span>
                    <div>
                      <p className="text-xs font-semibold text-foreground/90 mb-0.5">{label}</p>
                      <p className="text-[11px] text-muted-foreground leading-relaxed">{text}</p>
                    </div>
                  </div>
                ))}
              </div>

              {/* Bug 3 fix: warn loudly when the snippet points at localhost.
                  Pasting a localhost snippet on a production site silently
                  fails because the visitor's browser can't reach localhost. */}
              {isLocalBackend && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs">
                  <p className="font-medium text-amber-700 dark:text-amber-400">
                    Snippet points at <code className="font-mono">{base}</code>
                  </p>
                  <p className="text-muted-foreground mt-0.5">
                    That URL only works from your own machine. Before deploying, replace it with your
                    publicly reachable backend URL (the one your customers' browsers can hit).
                  </p>
                </div>
              )}

              {/* Bug 10 fix: surface CORS guidance prominently — it's the
                  single most common cause of "the widget loads but says
                  Failed to send" reports. */}
              <div className="rounded-xl border border-border bg-muted/30 px-4 py-3 text-xs flex gap-3">
                <Globe className="w-4 h-4 text-muted-foreground shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">Before embedding on a customer domain</p>
                  <p className="text-muted-foreground mt-0.5">
                    Make sure <code className="font-mono">CORS_ORIGINS</code> in your backend env includes that domain
                    (or <code className="font-mono">*</code> to allow all). Without it the widget will fail
                    silently in the browser console.
                  </p>
                </div>
              </div>

              {/* Code block — masked preview */}
              <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14] group cursor-pointer" onClick={handleCopy}>
                {/* Traffic lights only, no label */}
                <div className="flex items-center gap-1.5 px-3.5 py-2.5 border-b border-white/[0.06] bg-white/[0.015]">
                  <span className="w-2.5 h-2.5 rounded-full bg-red-500/60" />
                  <span className="w-2.5 h-2.5 rounded-full bg-yellow-500/60" />
                  <span className="w-2.5 h-2.5 rounded-full bg-green-500/60" />
                </div>
                <div className="px-4 py-3.5 font-mono text-[11px] text-blue-300/70 whitespace-nowrap overflow-hidden select-none leading-relaxed group-hover:text-blue-300/90 transition-colors duration-200">
                  {embedSnippet}
                </div>
                {/* Right fade mask — lifts slightly on hover */}
                <div className="absolute top-0 right-0 bottom-0 w-28 bg-gradient-to-l from-[#0d0d14] to-transparent pointer-events-none transition-opacity duration-200 group-hover:opacity-60" />
                {/* Hover copy hint */}
                <div className="absolute top-0 right-0 bottom-0 flex items-center justify-end pr-3 opacity-0 group-hover:opacity-100 transition-opacity duration-200 pointer-events-none">
                  <span className="text-[10px] text-primary/80 font-semibold bg-primary/10 border border-primary/20 px-2 py-1 rounded-lg backdrop-blur-sm">copy</span>
                </div>
              </div>

              {/* Copy button */}
              <button
                onClick={handleCopy}
                className={`w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 ${
                  copied
                    ? "bg-green-600/90 text-white shadow-lg shadow-green-700/30"
                    : "bg-primary text-primary-foreground hover:bg-primary/90 shadow-lg shadow-primary/25 hover:shadow-primary/40 hover:scale-[1.01] active:scale-[0.99]"
                }`}
              >
                {copied
                  ? <><CheckCircle2 className="w-4 h-4" /> Snippet Copied!</>
                  : <><Copy className="w-4 h-4" /> Copy Embed Snippet</>
                }
              </button>

              {/* CORS note removed — now surfaced prominently above (Bug 10 fix). */}
            </div>
          </div>

          {/* ── Installation Guide (platform-specific) ──
              Spec called out per-platform walkthroughs for the common
              no-code site builders. The Embed Snippet section above covers
              plain HTML; this section answers "where exactly do I paste
              this on WordPress / Shopify / Webflow?" for non-developers. */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Installation guide</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Step-by-step instructions for popular platforms — no developer required.
              </p>
            </div>

            <div className="p-5 sm:p-6 space-y-4">
              {/* Platform tabs — 3-up on mobile, 6-up on desktop. */}
              <div className="grid grid-cols-3 sm:grid-cols-6 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                {([
                  { id: "html",         label: "HTML",        Icon: FileCode },
                  { id: "wordpress",    label: "WordPress",   Icon: LayoutGrid },
                  { id: "shopify",      label: "Shopify",     Icon: Store },
                  { id: "webflow",      label: "Webflow",     Icon: Layers },
                  { id: "wix",          label: "Wix",         Icon: Boxes },
                  { id: "squarespace",  label: "Squarespace", Icon: PanelsTopLeft },
                ] as const).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setInstallPlatform(p.id)}
                    className={`flex flex-col items-center justify-center gap-1 px-2 py-2 min-h-[52px] rounded-lg text-[10px] font-semibold transition ${
                      installPlatform === p.id
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <p.Icon className="w-3.5 h-3.5" />
                    <span className="leading-tight">{p.label}</span>
                  </button>
                ))}
              </div>

              {/* Per-platform steps */}
              {(() => {
                const STEPS: Record<typeof installPlatform, { title: string; steps: { label: string; body: ReactNode }[] }> = {
                  html: {
                    title: "Plain HTML / static site",
                    steps: [
                      { label: "Open your HTML file", body: <>Open the page you want the chatbot on — usually <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">index.html</code>.</> },
                      { label: "Paste the snippet", body: <>Place the snippet anywhere between <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`<body>`}</code> and <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`</body>`}</code>. Most teams paste it just before <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`</body>`}</code> so it loads after the rest of the page.</> },
                      { label: "Deploy", body: <>Upload the file or run your usual build / deploy step. The bubble should appear within seconds of the page loading.</> },
                    ],
                  },
                  wordpress: {
                    title: "WordPress (Classic, Block, or Elementor)",
                    steps: [
                      { label: "Install a header / footer plugin", body: <>In your WP admin go to <strong>Plugins → Add New</strong> and install <em>"WPCode"</em> (or <em>"Insert Headers and Footers"</em>). Activate it.</> },
                      { label: "Open the snippet manager", body: <>From the left sidebar choose <strong>Code Snippets → Header & Footer</strong> (WPCode) or <strong>Settings → Insert Headers and Footers</strong>.</> },
                      { label: "Paste into the Footer box", body: <>Paste the snippet from above into the <strong>Footer</strong> field (not the Header — the widget needs <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`<body>`}</code> to exist) and press <strong>Save Changes</strong>.</> },
                      { label: "Reload your site", body: <>Open your homepage in an incognito tab to bypass cached pages. The chat bubble should appear in the bottom-right.</> },
                    ],
                  },
                  shopify: {
                    title: "Shopify (Online Store 2.0 themes)",
                    steps: [
                      { label: "Open theme code", body: <>From your Shopify admin go to <strong>Online Store → Themes</strong>, then on your active theme click <strong>⋯ → Edit code</strong>.</> },
                      { label: "Find theme.liquid", body: <>In the left file list, open <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">layout/theme.liquid</code>. This file wraps every page in the storefront.</> },
                      { label: "Paste before </body>", body: <>Scroll to the bottom and paste the snippet directly above the closing <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`</body>`}</code> tag. Click <strong>Save</strong>.</> },
                      { label: "Preview the storefront", body: <>Visit your store URL — the bubble should appear on product pages, cart, and everywhere else.</> },
                    ],
                  },
                  webflow: {
                    title: "Webflow (Designer or Hosted plan)",
                    steps: [
                      { label: "Open Project Settings", body: <>In the Designer, click the project name (top-left) → <strong>Project Settings</strong>, then go to the <strong>Custom Code</strong> tab.</> },
                      { label: "Add to Footer Code", body: <>Paste the snippet into the <strong>Footer Code</strong> box (the one labelled <em>"Code added here will be added before the closing &lt;/body&gt; tag"</em>). Press <strong>Save Changes</strong>.</> },
                      { label: "Publish the site", body: <>Custom code only runs on the <em>published</em> site, not the Designer preview. Click <strong>Publish</strong> (top-right) and pick your domain.</> },
                      { label: "Verify on the live URL", body: <>Open the live URL (not the staging webflow.io URL in preview mode) — the bubble appears within a few seconds.</> },
                    ],
                  },
                  wix: {
                    title: "Wix (Editor or Studio)",
                    steps: [
                      { label: "Upgrade to a Premium plan", body: <>Custom code requires a Wix <strong>Premium</strong> plan. Free plans don't allow third-party scripts.</> },
                      { label: "Open Custom Code", body: <>From your dashboard go to <strong>Settings → Custom Code</strong> (under <em>Advanced</em>).</> },
                      { label: "Add a new script", body: <>Click <strong>+ Add Custom Code</strong>, paste the snippet, set <strong>Place Code in: Body — end</strong>, and <strong>Apply to: All pages</strong>. Save.</> },
                      { label: "Publish your site", body: <>Press <strong>Publish</strong> in the Editor. Visit your live URL — the chat bubble should appear in the corner.</> },
                    ],
                  },
                  squarespace: {
                    title: "Squarespace (7.1 or 7.0 Business+)",
                    steps: [
                      { label: "Confirm your plan", body: <>Code Injection requires a <strong>Business</strong>, <strong>Commerce</strong>, or higher plan. Personal plans don't expose it.</> },
                      { label: "Open Code Injection", body: <>In your Squarespace admin go to <strong>Settings → Advanced → Code Injection</strong>.</> },
                      { label: "Paste into Footer", body: <>Paste the snippet into the <strong>Footer</strong> box (not Header). Click <strong>Save</strong>.</> },
                      { label: "View on the live site", body: <>Code Injection doesn't show inside the Editor preview — open the published URL in a new tab to see the bubble.</> },
                    ],
                  },
                };
                const current = STEPS[installPlatform];
                return (
                  <>
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                      {current.title}
                    </p>
                    <div className="rounded-xl bg-muted/20 border border-border divide-y divide-border overflow-hidden">
                      {current.steps.map((s, i) => (
                        <div key={i} className="flex items-start gap-3.5 px-4 py-3">
                          <span className="w-5 h-5 rounded-full bg-primary/25 border border-primary/35 text-primary text-[10px] font-black flex items-center justify-center flex-shrink-0 mt-0.5">{i + 1}</span>
                          <div>
                            <p className="text-xs font-semibold text-foreground/90 mb-0.5">{s.label}</p>
                            <p className="text-[11px] text-muted-foreground leading-relaxed">{s.body}</p>
                          </div>
                        </div>
                      ))}
                    </div>
                  </>
                );
              })()}

              {/* Copy snippet shortcut so the user doesn't have to scroll back up */}
              <button
                onClick={handleCopy}
                className={`w-full h-10 rounded-xl text-xs font-semibold flex items-center justify-center gap-2 transition-all duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 ${
                  copied
                    ? "bg-green-600/90 text-white"
                    : "bg-muted hover:bg-muted/70 text-foreground border border-border"
                }`}
              >
                {copied
                  ? <><CheckCircle2 className="w-3.5 h-3.5" /> Copied!</>
                  : <><Copy className="w-3.5 h-3.5" /> Copy snippet again</>
                }
              </button>

              {/* Verification tip — applies to every platform */}
              <div className="rounded-xl border border-border bg-muted/30 px-4 py-3 text-xs flex gap-3">
                <CheckCircle2 className="w-4 h-4 text-muted-foreground shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">How to verify it's working</p>
                  <p className="text-muted-foreground mt-0.5 leading-relaxed">
                    Open your site in an <em>incognito / private</em> window and look for the chat bubble in the bottom-right.
                    Once it loads on a public URL, the <strong>Widget status</strong> indicator at the top of this page flips to <em>Active</em>.
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* ── Mobile Apps (iOS / Android / React Native / Flutter) ── */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Embed in a mobile app</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Same chatbot, inside any iOS / Android / React Native / Flutter app — no native code.
              </p>
            </div>

            <div className="p-5 sm:p-6 space-y-3">
              {/* URL preview */}
              <div className="rounded-xl border border-border bg-muted/20 px-3.5 py-2.5 flex items-center justify-between gap-2">
                <code className="text-[11px] font-mono text-foreground/80 truncate">{embedUrl}</code>
                <button
                  type="button"
                  onClick={copyEmbedUrl}
                  className={`flex items-center gap-1 text-[10px] font-semibold px-2.5 py-1 rounded-md transition-all duration-200 flex-shrink-0 active:scale-95 ${
                    urlCopied
                      ? "bg-green-600 text-white border border-green-600 shadow-sm"
                      : "bg-primary text-primary-foreground hover:bg-primary/90 border border-primary shadow-sm hover:shadow-md"
                  }`}
                >
                  {urlCopied
                    ? <><CheckCircle2 className="w-3 h-3" /> Copied!</>
                    : <><Copy className="w-3 h-3" /> Copy URL</>
                  }
                </button>
              </div>

              {/* localhost-on-phone warning — the #1 reason "the WebView is blank" */}
              {/localhost|127\.0\.0\.1|0\.0\.0\.0/i.test(embedUrl) && (
                <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs">
                  <p className="font-semibold text-amber-700 dark:text-amber-400">
                    ⚠ This URL points to <code className="font-mono">localhost</code> — your phone can't reach it.
                  </p>
                  <p className="text-muted-foreground mt-1 leading-relaxed">
                    On a real phone (or Expo Go), <code className="font-mono">localhost</code> is the phone itself, not your dev machine. To make this work:
                  </p>
                  <ol className="list-decimal pl-5 mt-2 space-y-1 text-muted-foreground leading-relaxed">
                    <li>
                      Open this dashboard from your machine's LAN IP instead — check the <code className="font-mono">Network</code> address shown by Vite when it started (e.g. <code className="font-mono">http://192.168.x.x:5173</code>).
                    </li>
                    <li>The URL above will auto-update once you do. Then re-copy the snippet.</li>
                    <li>Make sure your phone is on the <em>same Wi-Fi network</em> as your dev machine.</li>
                    <li>
                      For Android emulator only, use <code className="font-mono">10.0.2.2:5055</code> in place of localhost.
                    </li>
                  </ol>
                  <p className="text-muted-foreground/80 mt-2 text-[10px]">
                    Production deployments should use an HTTPS URL — this warning only applies to local dev.
                  </p>
                </div>
              )}

              {/* Pattern toggle — let the user pick fullscreen page vs floating widget */}
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Pattern</p>
                <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                  {([
                    { id: "fullscreen", label: "Full Screen",       hint: "Dedicated chat page" },
                    { id: "widget",     label: "Widget (FAB)",      hint: "Floating button + sheet" },
                  ] as const).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setMobilePattern(opt.id)}
                      className={`px-3 py-2 rounded-lg text-left transition ${
                        mobilePattern === opt.id
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      <p className="text-[12px] font-semibold leading-tight">{opt.label}</p>
                      <p className="text-[10px] text-muted-foreground mt-0.5 leading-tight">{opt.hint}</p>
                    </button>
                  ))}
                </div>
              </div>

              {/* Platform tabs — 2×2 on mobile (4 buttons squeezed into one
                  row become unreadable on phones), 4-up on sm+. min-h-[44px]
                  meets the iOS tap-target standard for thumb taps. */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                {([
                  { id: "ios",         label: "iOS"        },
                  { id: "android",     label: "Android"    },
                  { id: "reactNative", label: "React Native" },
                  { id: "flutter",     label: "Flutter"    },
                ] as const).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setMobilePlatform(p.id)}
                    className={`px-2 py-2 min-h-[40px] sm:min-h-0 rounded-lg text-[11px] font-semibold transition ${
                      mobilePlatform === p.id
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>

              {/* Snippet block */}
              <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14]">
                <div className="flex items-center justify-between gap-2 px-3.5 py-2 border-b border-white/[0.06] bg-white/[0.015]">
                  <div className="flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-full bg-red-500/60" />
                    <span className="w-2.5 h-2.5 rounded-full bg-yellow-500/60" />
                    <span className="w-2.5 h-2.5 rounded-full bg-green-500/60" />
                  </div>
                  <span className="text-[10px] font-mono text-white/40 uppercase tracking-wider">
                    {mobilePlatform === "reactNative" ? "react native" : mobilePlatform} · {mobilePattern}
                  </span>
                </div>
                <pre className="px-4 py-3 font-mono text-[11px] text-blue-300/80 leading-relaxed overflow-x-auto whitespace-pre m-0 max-h-72">
                  {mobileSnippets[mobilePattern][mobilePlatform]}
                </pre>
                <button
                  type="button"
                  onClick={() => copyMobile(mobilePlatform)}
                  className={`absolute top-1.5 right-2 z-10 flex items-center gap-1 text-[11px] font-semibold border px-2.5 py-1 rounded-md shadow-md transition-all duration-200 active:scale-95 ${
                    mobileCopied
                      ? "bg-green-600 text-white border-green-600"
                      : "bg-primary text-white border-primary hover:bg-primary/90 hover:shadow-lg"
                  }`}
                >
                  {mobileCopied
                    ? <><CheckCircle2 className="w-3 h-3" /> Copied!</>
                    : <><Copy className="w-3 h-3" /> Copy</>
                  }
                </button>
              </div>

              {/* Full-width Copy Snippet button */}
              <button
                type="button"
                onClick={() => copyMobile(mobilePlatform)}
                className={`w-full h-11 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 ${
                  mobileCopied
                    ? "bg-green-600/90 text-white shadow-lg shadow-green-700/30"
                    : "bg-primary text-primary-foreground hover:bg-primary/90 shadow-lg shadow-primary/25 hover:shadow-primary/40 hover:scale-[1.01] active:scale-[0.99]"
                }`}
              >
                {mobileCopied
                  ? <><CheckCircle2 className="w-4 h-4" /> Snippet Copied!</>
                  : <><Copy className="w-4 h-4" /> Copy {mobilePlatform === "reactNative" ? "React Native" : mobilePlatform.charAt(0).toUpperCase() + mobilePlatform.slice(1)} Snippet</>
                }
              </button>

              {/* Authenticated user note */}
              <div className="rounded-xl border border-border bg-muted/30 px-4 py-3 text-xs flex gap-3">
                <Users className="w-4 h-4 text-muted-foreground shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">Authenticated users</p>
                  <p className="text-muted-foreground mt-0.5 leading-relaxed">
                    To link the chat to a logged-in user, sign an HS256 JWT server-side with the project's <code className="font-mono">identity_secret</code>{" "}
                    (rotate it on the Customers page), then append{" "}
                    <code className="font-mono">#userIdentity=BASE64</code> to the embed URL. The token must include an{" "}
                    <code className="font-mono">exp</code> claim.
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* Bug 4 fix: domain allowlist — limits which sites the snippet works
              on. Empty list = allow everywhere (back-compat). */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Allowed domains</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Restrict which sites can use this widget. Leave empty to allow any domain.
              </p>
            </div>
            <div className="p-5 sm:p-6 space-y-3">
              {allowedOrigins.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">
                  No restrictions — widget can be embedded on any domain (recommended only for public sites).
                </p>
              ) : (
                <ul className="space-y-1.5">
                  {allowedOrigins.map((o) => (
                    <li key={o} className="flex items-center justify-between gap-2 px-3 py-2 rounded-lg bg-muted/40 border border-border">
                      <code className="text-xs font-mono truncate">{o}</code>
                      <button
                        type="button"
                        onClick={() => removeOrigin(o)}
                        disabled={savingOrigins}
                        className="text-xs text-muted-foreground hover:text-destructive transition-colors disabled:opacity-50"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex gap-2">
                <input
                  type="text"
                  value={newOrigin}
                  onChange={(e) => setNewOrigin(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addOrigin(); } }}
                  className="flex-1 bg-background border border-input rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary/50"
                  placeholder="acme.com or app.acme.com:443"
                  disabled={savingOrigins}
                />
                <Button onClick={addOrigin} disabled={savingOrigins || !newOrigin.trim()} size="sm">
                  {savingOrigins ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : "Add"}
                </Button>
              </div>
              <p className="text-[11px] text-muted-foreground/70">
                Bare hosts match all subdomains too (e.g. <code className="font-mono">acme.com</code> allows <code className="font-mono">app.acme.com</code>).
              </p>
            </div>
          </div>

          {/* Live Preview — always visible on lg+ (it's the centerpiece of
              the side column there). On mobile it's collapsible because the
              chat panel is ~500 px tall and dominates a phone screen, making
              it hard to reach the rest of the page. Toggle button visible
              only below lg; component is rendered once and just hidden via
              CSS when collapsed so its state survives toggling. */}
          <button
            type="button"
            onClick={() => setMobilePreviewOpen((v) => !v)}
            className="lg:hidden w-full h-11 rounded-xl border border-border bg-muted/40 text-sm font-medium flex items-center justify-center gap-2 hover:bg-muted transition"
          >
            <MessageSquare className="w-4 h-4" />
            {mobilePreviewOpen ? "Hide live preview" : "Show live preview"}
          </button>
          <div className={mobilePreviewOpen ? "" : "hidden lg:block"}>
            <InlineChatPreview
              projectId={projectId}
              botName={config.bot_name}
              welcomeMessage={config.welcome_message}
              themeColor={config.theme_color}
              embedActive={embedActive}
              starterQuestions={config.starter_questions || []}
            />
          </div>
        </div>
      </div>
    </motion.div>
  );
}

// ── Inline Chat Preview ───────────────────────────────────────────────────────

interface ChatMsg {
  role: "user" | "bot";
  text: string;
  lowConfidence?: boolean;
  topics?: string[];
  actionTaken?: string;
}

function InlineChatPreview({
  projectId, botName, welcomeMessage, themeColor, embedActive,
  starterQuestions = [],
}: {
  projectId: string;
  botName: string;
  welcomeMessage: string;
  themeColor: string;
  embedActive: boolean;
  starterQuestions?: string[];
}) {
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  // Hide starter pills the moment the user sends anything.
  const [startersDismissed, setStartersDismissed] = useState(false);
  const [listening, setListening] = useState(false);
  const endRef = { current: null as HTMLDivElement | null };

  // ── Voice input (Web Speech API) ────────────────────────────────────────
  // Browser exposes either SpeechRecognition (Edge/Safari) or webkitSpeechRecognition (Chrome).
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const SpeechRec: any = typeof window !== "undefined"
    ? ((window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).SpeechRecognition
        ?? (window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).webkitSpeechRecognition
        ?? null)
    : null;
  const voiceSupported = !!SpeechRec;
  // Refs avoid the re-render hops that made dictation feel laggy.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const recRef = { current: null as any };
  const baseTextRef = { current: "" };
  const finalisedRef = { current: "" };
  const userStoppedRef = { current: false };

  function toggleListening() {
    if (listening) {
      userStoppedRef.current = true;
      try { recRef.current?.stop(); } catch { /* ignore */ }
      setListening(false);
      return;
    }
    if (!SpeechRec) return;
    try {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const rec: any = new SpeechRec();
      rec.lang = "en-US";
      // continuous:false — Chrome/Edge stream interim results word-by-word in
      // single-utterance mode and auto-stop on silence (~1-2s). continuous:true
      // caused many Chromium builds to buffer interim results until the
      // utterance boundary, making transcription look batched.
      rec.continuous = false;
      rec.interimResults = true;
      rec.maxAlternatives = 1;
      baseTextRef.current = input.trimEnd();
      finalisedRef.current = "";
      userStoppedRef.current = false;
      const sep = baseTextRef.current ? " " : "";

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      rec.onresult = (ev: any) => {
        let newlyFinal = "";
        let interim = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const r = ev.results[i];
          if (r.isFinal) newlyFinal += r[0].transcript;
          else interim += r[0].transcript;
        }
        if (newlyFinal) finalisedRef.current += newlyFinal;
        setInput(baseTextRef.current + sep + finalisedRef.current + interim);
      };
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      rec.onerror = (ev: any) => {
        if (ev?.error === "not-allowed" || ev?.error === "audio-capture") {
          userStoppedRef.current = true;
          setListening(false);
        }
      };
      rec.onend = () => {
        // Single-utterance mode: `end` fires when the browser detects silence
        // (or when the user toggled the button). Auto-stop on silence instead
        // of auto-restarting so the final transcript stays in the input.
        setListening(false);
      };
      rec.start();
      recRef.current = rec;
      setListening(true);
    } catch {
      setListening(false);
    }
  }

  // Reset conversation when project changes
  useEffect(() => {
    setMessages([{ role: "bot", text: welcomeMessage }]);
    setSessionId(null);
  }, [projectId]);

  // Update welcome message in place without clearing history
  useEffect(() => {
    setMessages((prev) => {
      if (prev.length === 1 && prev[0].role === "bot") {
        return [{ role: "bot", text: welcomeMessage }];
      }
      return prev;
    });
  }, [welcomeMessage]);

  // Scroll only the messages container — NOT the page. The previous
  // `scrollIntoView` call on the sentinel scrolled every ancestor scroll
  // root, which on /embed dragged the whole dashboard page down to the
  // chat preview as soon as the welcome message was set on mount.
  useEffect(() => {
    const sentinel = endRef.current;
    if (!sentinel) return;
    // The .overflow-y-auto messages list is the sentinel's direct parent.
    const list = sentinel.parentElement;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages, sending]);

  async function send(overrideText?: string) {
    const q = (overrideText ?? input).trim();
    if (!q || sending || !projectId) return;
    setInput("");
    setStartersDismissed(true);  // hide the pill bar after first send
    setMessages((m) => [...m, { role: "user", text: q }]);
    setSending(true);
    try {
      const body: Record<string, string> = { project_id: projectId, question: q };
      if (sessionId) body.session_id = sessionId;

      const res = await fetch("/api/widget/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();

      if (!res.ok) {
        const detail = data.detail;
        const errText =
          typeof detail === "string" ? detail
          : Array.isArray(detail) ? detail.map((e: { msg?: string }) => e.msg ?? "error").join("; ")
          : "Error from bot.";
        setMessages((m) => [...m, { role: "bot", text: errText }]);
        return;
      }

      // Persist session ID for multi-turn context
      if (data.session_id) setSessionId(data.session_id);

      setMessages((m) => [...m, {
        role: "bot",
        text: data.answer ?? "No response.",
        lowConfidence: data.low_confidence ?? false,
        topics: data.suggested_topics ?? [],
        actionTaken: data.action_taken ?? undefined,
      }]);
    } catch {
      setMessages((m) => [...m, { role: "bot", text: "Could not reach the bot. Is the backend running?" }]);
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="glass-card rounded-2xl border-border flex flex-col overflow-hidden shadow-2xl">
      {/* Header */}
      <div
        className="px-5 py-3.5 flex items-center justify-between"
        style={{ backgroundColor: themeColor }}
      >
        <span className="text-sm font-semibold text-white flex items-center gap-2">
          <MessageSquare className="w-4 h-4" />
          {botName || "Assistant"}
        </span>
        <div className="flex items-center gap-2">
          {embedActive ? (
            <span className="flex items-center gap-1 text-[10px] font-semibold text-white/90 bg-white/20 px-2 py-0.5 rounded-full">
              <Radio className="w-2.5 h-2.5" /> Live
            </span>
          ) : (
            <span className="flex items-center gap-1 text-[10px] font-semibold text-white/70 bg-white/10 px-2 py-0.5 rounded-full">
              Preview
            </span>
          )}
          {sessionId && (
            <button
              onClick={() => { setMessages([{ role: "bot", text: welcomeMessage }]); setSessionId(null); }}
              title="Reset conversation"
              className="text-[10px] text-white/60 hover:text-white/90 transition-colors ml-1"
            >
              ↺ Reset
            </button>
          )}
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3 min-h-[380px] max-h-[380px] bg-muted/10">
        {messages.map((msg, i) => (
          <div key={i} className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}>
            <div
              className={`max-w-[82%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-wrap ${
                msg.role === "user"
                  ? "text-white rounded-br-sm"
                  : "bg-card border border-border text-foreground rounded-bl-sm"
              }`}
              style={msg.role === "user" ? { backgroundColor: themeColor } : {}}
            >
              {msg.text}
            </div>
            {/* Low confidence note — operator-only signal. Shown ONLY in the
                dashboard preview (this component) so the owner can spot
                weak answers while testing. End-user widgets never display
                it (it's stripped from the SSE/HTTP response paths and the
                widget never renders any such flag). */}
            {msg.role === "bot" && msg.lowConfidence && (
              <p className="text-[10px] text-muted-foreground/60 mt-1 ml-1">
                ⚠ Low confidence — visible to you, not to end-users
              </p>
            )}
            {/* Action taken badge */}
            {msg.role === "bot" && msg.actionTaken && (
              <span className="text-[10px] mt-1 ml-1 px-2 py-0.5 rounded-full bg-primary/10 text-primary border border-primary/20">
                {msg.actionTaken === "escalated" ? "↗ Escalated to human" : msg.actionTaken === "lead_captured" ? "✓ Lead captured" : msg.actionTaken}
              </span>
            )}
            {/* Suggested topics */}
            {msg.role === "bot" && msg.topics && msg.topics.length > 0 && (
              <div className="flex flex-wrap gap-1 mt-2 max-w-[82%]">
                {msg.topics.map((t, ti) => (
                  <button
                    key={ti}
                    onClick={() => { setInput(t); }}
                    className="text-[11px] px-2.5 py-1 rounded-full border border-border bg-card hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
                  >
                    {t}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
        {sending && (
          <div className="flex justify-start">
            <div className="bg-card border border-border rounded-2xl rounded-bl-sm px-3.5 py-2.5 flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/60 animate-bounce" style={{ animationDelay: "0ms" }} />
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/60 animate-bounce" style={{ animationDelay: "150ms" }} />
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/60 animate-bounce" style={{ animationDelay: "300ms" }} />
            </div>
          </div>
        )}
        <div ref={(el) => { endRef.current = el; }} />
      </div>

      {/* Starter-question pills — pinned above the input. Each pill is
          content-width and left-aligned (items-start prevents the default
          flex-stretch behaviour from making them full-width). */}
      {!startersDismissed && starterQuestions.length > 0 && (
        <div
          className="px-4 pt-3 pb-1 flex flex-col items-start gap-1.5 border-t border-border bg-card"
          style={{ maxHeight: "40vh", overflowY: "auto" }}
        >
          {starterQuestions.slice(0, 4).map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => send(q)}
              disabled={sending || !projectId}
              className="self-start px-3 py-1.5 rounded-full text-xs font-medium border transition-all hover:-translate-y-0.5 disabled:opacity-40 disabled:hover:translate-y-0 text-left whitespace-normal break-words"
              style={{
                width: "max-content",
                maxWidth: "90%",
                borderColor: themeColor,
                color: themeColor,
                background: `${themeColor}0d`,
              }}
              onMouseEnter={(e) => { e.currentTarget.style.background = `${themeColor}24`; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = `${themeColor}0d`; }}
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {/* Input */}
      <div className="px-4 py-3 border-t border-border bg-card flex items-center gap-2">
        <input
          className="flex-1 bg-muted/50 rounded-xl px-3.5 py-2 text-sm outline-none focus:ring-2 focus:ring-ring placeholder:text-muted-foreground/50"
          placeholder={listening ? "Listening…" : "Type a message…"}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          disabled={sending || !projectId}
        />
        {voiceSupported && (
          <button
            type="button"
            onClick={toggleListening}
            disabled={sending || !projectId}
            aria-label={listening ? "Stop voice input" : "Start voice input"}
            title={listening ? "Stop voice input" : "Start voice input"}
            className={`w-9 h-9 rounded-xl flex items-center justify-center border transition-all disabled:opacity-40 ${listening ? "text-white animate-pulse" : "border-input text-muted-foreground hover:text-foreground"}`}
            style={listening
              ? { backgroundColor: themeColor, borderColor: themeColor }
              : undefined}
          >
            {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
          </button>
        )}
        <button
          onClick={() => send()}
          disabled={sending || !input.trim() || !projectId}
          className="w-9 h-9 rounded-xl flex items-center justify-center text-white transition-opacity disabled:opacity-40"
          style={{ backgroundColor: themeColor }}
        >
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {!projectId && (
        <p className="text-center text-xs text-muted-foreground py-2 border-t border-border">
          Select a project to enable preview
        </p>
      )}
    </div>
  );
}
