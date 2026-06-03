/**
 * Single source of truth for every embed snippet shown anywhere in the
 * dashboard.
 *
 * Both the main Embed page (pages/dashboard/embed.tsx) and the Help Me Embed
 * walkthrough (pages/dashboard/help-embed.tsx) import from here, so the two
 * pages can never drift: a user copying a snippet from either place gets the
 * exact same code with the exact same bot id and URLs baked in.
 *
 * There is no "public token" in this product — the widget authenticates by
 * project id (the bot id) + api base + a server-side domain allowlist. So the
 * only user-specific value baked into a snippet is the project id.
 *
 * The URLs come from GET /api/embed/config:
 *   - api_base          → where the widget's runtime requests go.
 *   - widget_script_url → where widget.v1.js is hosted (may be a separate CDN
 *                         host, e.g. widget.botplexus.com). Falls back to
 *                         `${api_base}/widget.v1.js` for single-domain deploys.
 */

export type WebPattern = "widget" | "fullscreen";
export type MobilePattern = "fullscreen" | "widget";
export type MobilePlatform = "ios" | "android" | "reactNative" | "flutter";

export const PROJECT_ID_PLACEHOLDER = "YOUR-PROJECT-ID";

/**
 * localStorage keys the Embed page and the Help Me Embed page share so the
 * platform / mode a user picks on one page carries through to the other.
 * Plain string values; safe to read with a try/catch fallback to defaults.
 */
export const EMBED_PREF_KEYS = {
  tab: "botgpt_embed_tab", // "website" | "app"
  webPattern: "botgpt_embed_web_pattern", // WebPattern
  mobilePattern: "botgpt_embed_mobile_pattern", // MobilePattern
  mobilePlatform: "botgpt_embed_mobile_platform", // MobilePlatform
} as const;

/** Read a persisted embed preference, falling back to `fallback` on any error. */
export function readEmbedPref<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const v = localStorage.getItem(key);
    if (v && (allowed as readonly string[]).includes(v)) return v as T;
  } catch {
    /* localStorage unavailable (private mode, SSR) — use fallback */
  }
  return fallback;
}

/** Persist an embed preference; silently no-ops if localStorage is unavailable. */
export function writeEmbedPref(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* ignore */
  }
}

export interface EmbedInputs {
  /** Raw api_base from /api/embed/config (may be empty before it loads). */
  apiBase: string;
  /** Server-supplied widget.v1.js URL (may point at a CDN host). May be empty. */
  widgetScriptUrl?: string;
  /** The user's project (bot) id, or null/empty when not yet loaded. */
  projectId: string | null | undefined;
}

export interface ResolvedEmbed {
  /** API base, trailing slash stripped, or a clear placeholder. */
  base: string;
  /** Fully-resolved widget.v1.js URL (CDN host when configured). */
  scriptSrc: string;
  /** Real project id, or the placeholder when not signed in / not loaded. */
  projectId: string;
  /** True when we have the user's real project id (not the placeholder). */
  hasProject: boolean;
  /** Fullscreen chat URL loaded inside an iframe / WebView. */
  embedUrl: string;
  /** True when the resolved base points at localhost / a dev port. */
  isLocalBackend: boolean;
}

/**
 * Resolve the raw config values into the concrete strings every snippet needs.
 * This mirrors exactly what embed.tsx historically computed inline, so both
 * pages produce byte-identical snippets.
 */
export function resolveEmbed({ apiBase, widgetScriptUrl, projectId }: EmbedInputs): ResolvedEmbed {
  const base = (apiBase || "").replace(/\/$/, "") || "https://YOUR-BACKEND-URL";
  // Detect dev/localhost so callers can warn before a user pastes a
  // localhost-pointing snippet onto their production site.
  const isLocalBackend =
    /^https?:\/\/(localhost|127\.0\.0\.1|0\.0\.0\.0)/i.test(base) || /^https?:\/\/.*:5055/i.test(base);
  // Prefer the server-supplied widget script URL (e.g. CDN-hosted
  // widget.botplexus.com); fall back to building it off the API base.
  const scriptSrc = ((widgetScriptUrl || "") || `${base}/widget.v1.js`).replace(/\/$/, "");
  const hasProject = !!(projectId && projectId.trim());
  const pid = hasProject ? (projectId as string) : PROJECT_ID_PLACEHOLDER;
  const embedUrl = `${base}/embed/${pid}`;
  return { base, scriptSrc, projectId: pid, hasProject, embedUrl, isLocalBackend };
}

/** The floating-bubble `<script>` snippet for a website / web app. */
export function widgetScriptSnippet(e: ResolvedEmbed): string {
  return `<script src="${e.scriptSrc}" data-project-id="${e.projectId}" data-api-base="${e.base}"></script>`;
}

/** The full-screen `<iframe>` snippet — same chat, rendered as a panel. */
export function iframeSnippet(e: ResolvedEmbed): string {
  return `<iframe src="${e.embedUrl}" style="width:100%;height:600px;border:0;border-radius:12px" allow="clipboard-write"></iframe>`;
}

/** Web snippet for the chosen pattern (widget bubble vs full-screen iframe). */
export function webSnippet(e: ResolvedEmbed, pattern: WebPattern): string {
  return pattern === "widget" ? widgetScriptSnippet(e) : iframeSnippet(e);
}

/**
 * Build the full 4×2 matrix of native mobile snippets (iOS / Android / React
 * Native / Flutter, each in fullscreen and floating-widget form). These are
 * the exact strings the Embed page renders; copied here verbatim so the Help
 * page shows identical code.
 */
export function buildMobileSnippets(
  e: ResolvedEmbed,
): Record<MobilePattern, Record<MobilePlatform, string>> {
  const { base, embedUrl } = e;
  const pidPlaceholder = e.projectId;
  return {
    fullscreen: {
      ios: `// iOS: if your URL is http:// (not https://), add this to Info.plist:
//   NSAppTransportSecurity -> NSAllowsArbitraryLoads = YES
// (only needed for local dev, production should be HTTPS)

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
// 3. Phone must reach your dev machine, use your LAN IP, not 'localhost'.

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
// every UIViewController, see addToKeyWindow() at the bottom.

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

// ── App.tsx, wrap your navigator so the bubble appears on EVERY screen ──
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
}
