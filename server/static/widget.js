/**
 * BotPlexus Embeddable Chat Widget (vanilla JS). v3.1
 * Features: SSE streaming, textarea input, timestamps, copy button,
 *   mobile full-screen, starter-question PILL BAR (above input), i18n (9 langs + RTL), handoff UI.
 * Load via: <script src="https://your-api.com/widget.js" data-project-id="UUID" data-api-base="https://your-api.com"></script>
 */
(function () {
  "use strict";

  // 1.0.0 → 1.1.0 starter-pill-bar UI
  // 1.1.0 → 1.1.1 starter pills size to content, left-aligned
  // 1.1.1 → 1.2.0 voice input (Web Speech API mic button)
  // 1.2.0 → 1.2.1 voice perf: continuous, throttled resize, auto-restart
  // 1.2.1 → 1.2.2 voice perf v2: pre-built rec instance, mic prewarm,
  //                no dispatchEvent during stream, timing logs
  // 1.2.2 → 1.2.3 live transcription fix: continuous=false (Chromium was
  //                buffering interim results), auto-stop on silence via
  //                onend, rAF-throttled input dispatch so the textarea
  //                grows in lockstep with the streaming transcript.
  // 1.2.3 → 1.3.0 maximize / restore button beside the close button —
  //                toggles a full-window panel for an immersive view.
  // 1.3.0 → 1.3.1 maximize hides the floating launcher (no duplicate UI);
  //                closing the panel auto-restores it.
  const BOTGPT_WIDGET_VERSION = "1.3.3";
  try { window.BOTGPT_WIDGET_VERSION = BOTGPT_WIDGET_VERSION; } catch (_) {}
  try { console.log("BotPlexus widget v" + BOTGPT_WIDGET_VERSION + " — voice input prewarmed; set window.BOTGPT_DEBUG_VOICE=true to log timing"); } catch (_) {}

  var script = document.currentScript;
  var projectId = script && script.getAttribute("data-project-id");
  var apiBase = (script && script.getAttribute("data-api-base")) || (window.location.origin || "").replace(/\/$/, "");
  // Fullscreen mode: used by /embed/<id> page so mobile WebViews get a full-window chat
  // with no launcher button. Hosts can also dismiss via postMessage 'botgpt:close'.
  var fullscreen = !!(script && script.getAttribute("data-fullscreen") === "1");

  if (!projectId) {
    console.error("BotPlexus: data-project-id attribute is required.");
    document.addEventListener("DOMContentLoaded", function () {
      var root = document.createElement("div");
      root.id = "botgpt-root";
      root.style.cssText = "position:fixed;bottom:20px;right:20px;width:300px;padding:16px;background:#fee2e2;color:#991b1b;border-radius:12px;font-family:system-ui;border:1px solid #fecaca;z-index:2147483646;";
      var errStrong = document.createElement("strong");
      errStrong.textContent = "⚠️ BotPlexus Error";
      root.appendChild(errStrong);
      root.appendChild(document.createElement("br"));
      root.appendChild(document.createTextNode("Missing data-project-id. Copy the embed code from your dashboard."));
      document.body.appendChild(root);
    });
    return;
  }

  // ── i18n ─────────────────────────────────────────────────────────────────────
  var I18N = {
    en: { placeholder: "Type a message…", send: "Send", powered: "Powered by BotPlexus", typing: "Typing…", copy: "Copy", copied: "Copied!", helpful: "Helpful", not_helpful: "Not helpful", handoff_prompt: "Would you like to speak with a human agent?", handoff_yes: "Yes, connect me", handoff_no: "No thanks", handoff_email_label: "Your email address", handoff_email_placeholder: "you@example.com", handoff_submit: "Submit", handoff_confirm: "A human agent will reach out to you shortly.", handoff_skip: "Skip", mic_start: "Start voice input", mic_stop: "Stop voice input", maximize: "Maximize", minimize: "Restore size" },
    es: { placeholder: "Escribe un mensaje…", send: "Enviar", powered: "Desarrollado por BotPlexus", typing: "Escribiendo…", copy: "Copiar", copied: "¡Copiado!", helpful: "Útil", not_helpful: "No útil", handoff_prompt: "¿Deseas hablar con un agente humano?", handoff_yes: "Sí, conéctame", handoff_no: "No, gracias", handoff_email_label: "Tu correo electrónico", handoff_email_placeholder: "tu@ejemplo.com", handoff_submit: "Enviar", handoff_confirm: "Un agente humano se pondrá en contacto contigo pronto.", handoff_skip: "Omitir" },
    fr: { placeholder: "Tapez un message…", send: "Envoyer", powered: "Propulsé par BotPlexus", typing: "En train d'écrire…", copy: "Copier", copied: "Copié !", helpful: "Utile", not_helpful: "Pas utile", handoff_prompt: "Souhaitez-vous parler à un agent humain ?", handoff_yes: "Oui, connectez-moi", handoff_no: "Non merci", handoff_email_label: "Votre adresse e-mail", handoff_email_placeholder: "vous@exemple.fr", handoff_submit: "Envoyer", handoff_confirm: "Un agent humain vous contactera sous peu.", handoff_skip: "Ignorer" },
    de: { placeholder: "Nachricht eingeben…", send: "Senden", powered: "Bereitgestellt von BotPlexus", typing: "Tippt…", copy: "Kopieren", copied: "Kopiert!", helpful: "Hilfreich", not_helpful: "Nicht hilfreich", handoff_prompt: "Möchten Sie mit einem menschlichen Agenten sprechen?", handoff_yes: "Ja, verbinden", handoff_no: "Nein danke", handoff_email_label: "Ihre E-Mail-Adresse", handoff_email_placeholder: "sie@beispiel.de", handoff_submit: "Senden", handoff_confirm: "Ein menschlicher Agent wird sich in Kürze bei Ihnen melden.", handoff_skip: "Überspringen" },
    pt: { placeholder: "Digite uma mensagem…", send: "Enviar", powered: "Desenvolvido por BotPlexus", typing: "Digitando…", copy: "Copiar", copied: "Copiado!", helpful: "Útil", not_helpful: "Não útil", handoff_prompt: "Gostaria de falar com um agente humano?", handoff_yes: "Sim, conecte-me", handoff_no: "Não, obrigado", handoff_email_label: "Seu endereço de e-mail", handoff_email_placeholder: "voce@exemplo.com", handoff_submit: "Enviar", handoff_confirm: "Um agente humano entrará em contato em breve.", handoff_skip: "Pular" },
    hi: { placeholder: "संदेश टाइप करें…", send: "भेजें", powered: "BotPlexus द्वारा संचालित", typing: "टाइप हो रहा है…", copy: "कॉपी करें", copied: "कॉपी हो गया!", helpful: "सहायक", not_helpful: "असहायक", handoff_prompt: "क्या आप किसी मानव एजेंट से बात करना चाहते हैं?", handoff_yes: "हाँ, जोड़ें", handoff_no: "नहीं धन्यवाद", handoff_email_label: "आपका ईमेल पता", handoff_email_placeholder: "aap@udaharan.com", handoff_submit: "सबमिट करें", handoff_confirm: "एक मानव एजेंट जल्द ही आपसे संपर्क करेगा।", handoff_skip: "छोड़ें" },
    ja: { placeholder: "メッセージを入力…", send: "送信", powered: "BotPlexus powered", typing: "入力中…", copy: "コピー", copied: "コピーしました!", helpful: "役に立った", not_helpful: "役に立たなかった", handoff_prompt: "人間のエージェントと話しますか？", handoff_yes: "はい、接続して", handoff_no: "いいえ、結構です", handoff_email_label: "メールアドレス", handoff_email_placeholder: "you@example.com", handoff_submit: "送信", handoff_confirm: "担当者が間もなくご連絡いたします。", handoff_skip: "スキップ" },
    zh: { placeholder: "输入消息…", send: "发送", powered: "由 BotPlexus 提供支持", typing: "正在输入…", copy: "复制", copied: "已复制！", helpful: "有帮助", not_helpful: "没有帮助", handoff_prompt: "您想与人工客服交流吗？", handoff_yes: "是的，请连接", handoff_no: "不，谢谢", handoff_email_label: "您的电子邮件地址", handoff_email_placeholder: "您@示例.com", handoff_submit: "提交", handoff_confirm: "人工客服将很快与您联系。", handoff_skip: "跳过" },
    ar: { placeholder: "اكتب رسالة…", send: "إرسال", powered: "مدعوم من BotPlexus", typing: "يكتب…", copy: "نسخ", copied: "تم النسخ!", helpful: "مفيد", not_helpful: "غير مفيد", handoff_prompt: "هل تريد التحدث مع وكيل بشري؟", handoff_yes: "نعم، وصّلني", handoff_no: "لا شكراً", handoff_email_label: "عنوان بريدك الإلكتروني", handoff_email_placeholder: "you@example.com", handoff_submit: "إرسال", handoff_confirm: "سيتواصل معك وكيل بشري قريباً.", handoff_skip: "تخطى" },
  };

  var lang = "en";
  function t(key) { return (I18N[lang] || I18N.en)[key] || I18N.en[key] || key; }

  // ── Icon SVGs ────────────────────────────────────────────────────────────────
  var _s = 'xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="26" height="26"';
  var ICONS = {
    message:    '<svg ' + _s + '><path d="M2.992 16.342a2 2 0 0 1 .094 1.167l-1.065 3.29a1 1 0 0 0 1.236 1.168l3.413-.998a2 2 0 0 1 1.099.092 10 10 0 1 0-4.777-4.719"/></svg>',
    bot:        '<svg ' + _s + '><path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/></svg>',
    sparkle:    '<svg ' + _s + '><path d="M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z"/><path d="M20 2v4"/><path d="M22 4h-4"/><circle cx="4" cy="20" r="2"/></svg>',
    zap:        '<svg ' + _s + '><path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/></svg>',
    heart:      '<svg ' + _s + '><path d="M2 9.5a5.5 5.5 0 0 1 9.591-3.676.56.56 0 0 0 .818 0A5.49 5.49 0 0 1 22 9.5c0 2.29-1.5 4-3 5.5l-5.492 5.313a2 2 0 0 1-3 .019L5 15c-1.5-1.5-3-3.2-3-5.5"/></svg>',
    star:       '<svg ' + _s + '><path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z"/></svg>',
    help:       '<svg ' + _s + '><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/></svg>',
    square:     '<svg ' + _s + '><path d="M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z"/></svg>',
    smile:      '<svg ' + _s + '><circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><line x1="9" x2="9.01" y1="9" y2="9"/><line x1="15" x2="15.01" y1="9" y2="9"/></svg>',
    headphones: '<svg ' + _s + '><path d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3"/></svg>',
    shield:     '<svg ' + _s + '><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/></svg>',
    rocket:     '<svg ' + _s + '><path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/><path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0"/><path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/></svg>',
    phone:      '<svg ' + _s + '><path d="M13.832 16.568a1 1 0 0 0 1.213-.303l.355-.465A2 2 0 0 1 17 15h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2A18 18 0 0 1 2 4a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v3a2 2 0 0 1-.8 1.6l-.468.351a1 1 0 0 0-.292 1.233 14 14 0 0 0 6.392 6.384"/></svg>',
    lightbulb:  '<svg ' + _s + '><path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/></svg>',
    brain:      '<svg ' + _s + '><path d="M12 18V5"/><path d="M15 13a4.17 4.17 0 0 1-3-4 4.17 4.17 0 0 1-3 4"/><path d="M17.598 6.5A3 3 0 1 0 12 5a3 3 0 1 0-5.598 1.5"/><path d="M17.997 5.125a4 4 0 0 1 2.526 5.77"/><path d="M18 18a4 4 0 0 0 2-7.464"/><path d="M19.967 17.483A4 4 0 1 1 12 18a4 4 0 1 1-7.967-.517"/><path d="M6 18a4 4 0 0 1-2-7.464"/><path d="M6.003 5.125a4 4 0 0 0-2.526 5.77"/></svg>',
  };

  // ── Chat themes ──────────────────────────────────────────────────────────────
  var THEMES = {
    default:  null,
    dark:     { headerBg: "#1e1e2e", panelBg: "#13131f", botMsgBg: "#2a2a42", userMsgBg: "#6366f1", panelText: "#e2e8f0", inputBg: "#1e1e30", inputText: "#e2e8f0", inputBorder: "rgba(255,255,255,.12)", dark: true },
    ocean:    { headerBg: "#0ea5e9", panelBg: "#f0f9ff", botMsgBg: "#e0f2fe", userMsgBg: "#0ea5e9", panelText: "#0c4a6e", inputBg: "#ffffff", inputText: "#0c4a6e", inputBorder: "rgba(14,165,233,.25)"  },
    sunset:   { headerBg: "#f97316", panelBg: "#fff7ed", botMsgBg: "#ffedd5", userMsgBg: "#f97316", panelText: "#9a3412", inputBg: "#ffffff", inputText: "#9a3412", inputBorder: "rgba(249,115,22,.25)"  },
    forest:   { headerBg: "#22c55e", panelBg: "#f0fdf4", botMsgBg: "#dcfce7", userMsgBg: "#22c55e", panelText: "#14532d", inputBg: "#ffffff", inputText: "#14532d", inputBorder: "rgba(34,197,94,.25)"   },
    rose:     { headerBg: "#f43f5e", panelBg: "#fff1f2", botMsgBg: "#ffe4e6", userMsgBg: "#f43f5e", panelText: "#881337", inputBg: "#ffffff", inputText: "#881337", inputBorder: "rgba(244,63,94,.25)"   },
    midnight: { headerBg: "#4f46e5", panelBg: "#16133a", botMsgBg: "#2a2670", userMsgBg: "#6366f1", panelText: "#e0e7ff", inputBg: "#1e1b52", inputText: "#e0e7ff", inputBorder: "rgba(99,102,241,.3)",  dark: true },
    purple:   { headerBg: "#9333ea", panelBg: "#faf5ff", botMsgBg: "#f3e8ff", userMsgBg: "#9333ea", panelText: "#581c87", inputBg: "#ffffff", inputText: "#581c87", inputBorder: "rgba(147,51,234,.25)"  },
    teal:     { headerBg: "#0d9488", panelBg: "#f0fdfa", botMsgBg: "#ccfbf1", userMsgBg: "#0d9488", panelText: "#134e4a", inputBg: "#ffffff", inputText: "#134e4a", inputBorder: "rgba(13,148,136,.25)"  },
    amber:    { headerBg: "#d97706", panelBg: "#fffbeb", botMsgBg: "#fef3c7", userMsgBg: "#d97706", panelText: "#78350f", inputBg: "#ffffff", inputText: "#78350f", inputBorder: "rgba(217,119,6,.25)"   },
    slate:    { headerBg: "#475569", panelBg: "#f8fafc", botMsgBg: "#e2e8f0", userMsgBg: "#475569", panelText: "#1e293b", inputBg: "#ffffff", inputText: "#1e293b", inputBorder: "rgba(71,85,105,.25)"   },
    neon:     { headerBg: "#06b6d4", panelBg: "#08081a", botMsgBg: "#161630", userMsgBg: "#06b6d4", panelText: "#e0f9ff", inputBg: "#131328", inputText: "#e0f9ff", inputBorder: "rgba(6,182,212,.3)",   dark: true },
    sakura:   { headerBg: "#ec4899", panelBg: "#fdf2f8", botMsgBg: "#fce7f3", userMsgBg: "#ec4899", panelText: "#831843", inputBg: "#ffffff", inputText: "#831843", inputBorder: "rgba(236,72,153,.25)"  },
    coffee:   { headerBg: "#7c3f00", panelBg: "#fdf6ee", botMsgBg: "#f5e0c0", userMsgBg: "#7c3f00", panelText: "#3b1f0a", inputBg: "#ffffff", inputText: "#3b1f0a", inputBorder: "rgba(124,63,0,.25)"   },
    // ── 50 premium themes (kept in lock-step with client/src/lib/chat-themes.ts) ──
    "corporate-navy": { headerBg: "#1e3a8a", panelBg: "#f8fafc", botMsgBg: "#e2e8f0", userMsgBg: "#1e3a8a", panelText: "#1e293b", inputBg: "#ffffff", inputText: "#1e293b", inputBorder: "rgba(0,0,0,.12)" },
    "graphite": { headerBg: "#374151", panelBg: "#f9fafb", botMsgBg: "#f3f4f6", userMsgBg: "#374151", panelText: "#111827", inputBg: "#ffffff", inputText: "#111827", inputBorder: "rgba(0,0,0,.12)" },
    "royal-blue": { headerBg: "#1d4ed8", panelBg: "#eff6ff", botMsgBg: "#dbeafe", userMsgBg: "#1d4ed8", panelText: "#1e3a8a", inputBg: "#ffffff", inputText: "#1e3a8a", inputBorder: "rgba(0,0,0,.12)" },
    "emerald-pro": { headerBg: "#047857", panelBg: "#f0fdf4", botMsgBg: "#d1fae5", userMsgBg: "#047857", panelText: "#064e3b", inputBg: "#ffffff", inputText: "#064e3b", inputBorder: "rgba(0,0,0,.12)" },
    "burgundy": { headerBg: "#9f1239", panelBg: "#fff1f2", botMsgBg: "#ffe4e6", userMsgBg: "#9f1239", panelText: "#4c0519", inputBg: "#ffffff", inputText: "#4c0519", inputBorder: "rgba(0,0,0,.12)" },
    "steel-blue": { headerBg: "#1e5a82", panelBg: "#f1f5f9", botMsgBg: "#dbeafe", userMsgBg: "#1e5a82", panelText: "#0f172a", inputBg: "#ffffff", inputText: "#0f172a", inputBorder: "rgba(0,0,0,.12)" },
    "charcoal-gold": { headerBg: "#1f2937", panelBg: "#fefce8", botMsgBg: "#fef3c7", userMsgBg: "#ca8a04", panelText: "#1f2937", inputBg: "#ffffff", inputText: "#1f2937", inputBorder: "rgba(0,0,0,.12)" },
    "oxford": { headerBg: "#0f172a", panelBg: "#f8fafc", botMsgBg: "#e2e8f0", userMsgBg: "#334155", panelText: "#0f172a", inputBg: "#ffffff", inputText: "#0f172a", inputBorder: "rgba(0,0,0,.12)" },
    "obsidian": { headerBg: "#18181b", panelBg: "#09090b", botMsgBg: "#27272a", userMsgBg: "#6366f1", panelText: "#fafafa", inputBg: "#27272a", inputText: "#fafafa", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "carbon": { headerBg: "#1f2937", panelBg: "#111827", botMsgBg: "#374151", userMsgBg: "#3b82f6", panelText: "#f9fafb", inputBg: "#374151", inputText: "#f9fafb", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "dracula": { headerBg: "#6272a4", panelBg: "#282a36", botMsgBg: "#44475a", userMsgBg: "#bd93f9", panelText: "#f8f8f2", inputBg: "#44475a", inputText: "#f8f8f2", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "nord": { headerBg: "#5e81ac", panelBg: "#2e3440", botMsgBg: "#3b4252", userMsgBg: "#88c0d0", panelText: "#eceff4", inputBg: "#3b4252", inputText: "#eceff4", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "deep-sea": { headerBg: "#0e7490", panelBg: "#082f49", botMsgBg: "#0e3a5c", userMsgBg: "#22d3ee", panelText: "#e0f2fe", inputBg: "#0e3a5c", inputText: "#e0f2fe", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "wine-noir": { headerBg: "#b91c1c", panelBg: "#1c1917", botMsgBg: "#292524", userMsgBg: "#ef4444", panelText: "#fafaf9", inputBg: "#292524", inputText: "#fafaf9", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "emerald-night": { headerBg: "#059669", panelBg: "#052e22", botMsgBg: "#064e3b", userMsgBg: "#34d399", panelText: "#d1fae5", inputBg: "#064e3b", inputText: "#d1fae5", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "plum-noir": { headerBg: "#9333ea", panelBg: "#1a0b2e", botMsgBg: "#2e1a47", userMsgBg: "#c084fc", panelText: "#f5f3ff", inputBg: "#2e1a47", inputText: "#f5f3ff", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "midnight-blue": { headerBg: "#2563eb", panelBg: "#0f172a", botMsgBg: "#1e293b", userMsgBg: "#60a5fa", panelText: "#e2e8f0", inputBg: "#1e293b", inputText: "#e2e8f0", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "onyx-rose": { headerBg: "#e11d48", panelBg: "#1c1917", botMsgBg: "#2a1215", userMsgBg: "#fb7185", panelText: "#ffe4e6", inputBg: "#2a1215", inputText: "#ffe4e6", inputBorder: "rgba(255,255,255,.14)", dark: true },
    "cyan-pop": { headerBg: "#0891b2", panelBg: "#ecfeff", botMsgBg: "#cffafe", userMsgBg: "#0891b2", panelText: "#164e63", inputBg: "#ffffff", inputText: "#164e63", inputBorder: "rgba(0,0,0,.12)" },
    "lagoon": { headerBg: "#0e7490", panelBg: "#ecfeff", botMsgBg: "#cffafe", userMsgBg: "#06b6d4", panelText: "#164e63", inputBg: "#ffffff", inputText: "#164e63", inputBorder: "rgba(0,0,0,.12)" },
    "seafoam": { headerBg: "#14b8a6", panelBg: "#f0fdfa", botMsgBg: "#ccfbf1", userMsgBg: "#14b8a6", panelText: "#115e59", inputBg: "#ffffff", inputText: "#115e59", inputBorder: "rgba(0,0,0,.12)" },
    "sky-blue": { headerBg: "#0284c7", panelBg: "#f0f9ff", botMsgBg: "#e0f2fe", userMsgBg: "#0284c7", panelText: "#075985", inputBg: "#ffffff", inputText: "#075985", inputBorder: "rgba(0,0,0,.12)" },
    "aqua-mint": { headerBg: "#2dd4bf", panelBg: "#f0fdfa", botMsgBg: "#ccfbf1", userMsgBg: "#5eead4", panelText: "#134e4a", inputBg: "#ffffff", inputText: "#134e4a", inputBorder: "rgba(0,0,0,.12)" },
    "sage": { headerBg: "#4d7c0f", panelBg: "#f7fee7", botMsgBg: "#ecfccb", userMsgBg: "#65a30d", panelText: "#1a2e05", inputBg: "#ffffff", inputText: "#1a2e05", inputBorder: "rgba(0,0,0,.12)" },
    "moss": { headerBg: "#3f6212", panelBg: "#f1f8e9", botMsgBg: "#dcedc8", userMsgBg: "#558b2f", panelText: "#1b3409", inputBg: "#ffffff", inputText: "#1b3409", inputBorder: "rgba(0,0,0,.12)" },
    "mint-fresh": { headerBg: "#10b981", panelBg: "#ecfdf5", botMsgBg: "#d1fae5", userMsgBg: "#34d399", panelText: "#065f46", inputBg: "#ffffff", inputText: "#065f46", inputBorder: "rgba(0,0,0,.12)" },
    "olive": { headerBg: "#6b7d2a", panelBg: "#fafde7", botMsgBg: "#f0f5cb", userMsgBg: "#84960f", panelText: "#364110", inputBg: "#ffffff", inputText: "#364110", inputBorder: "rgba(0,0,0,.12)" },
    "fern": { headerBg: "#16a34a", panelBg: "#f0fdf4", botMsgBg: "#dcfce7", userMsgBg: "#16a34a", panelText: "#14532d", inputBg: "#ffffff", inputText: "#14532d", inputBorder: "rgba(0,0,0,.12)" },
    "jungle": { headerBg: "#15803d", panelBg: "#f0fdf4", botMsgBg: "#bbf7d0", userMsgBg: "#15803d", panelText: "#14532d", inputBg: "#ffffff", inputText: "#14532d", inputBorder: "rgba(0,0,0,.12)" },
    "honey": { headerBg: "#d97706", panelBg: "#fffbeb", botMsgBg: "#fef3c7", userMsgBg: "#f59e0b", panelText: "#78350f", inputBg: "#ffffff", inputText: "#78350f", inputBorder: "rgba(0,0,0,.12)" },
    "citrus": { headerBg: "#f59e0b", panelBg: "#fffbeb", botMsgBg: "#fef9c3", userMsgBg: "#f59e0b", panelText: "#713f12", inputBg: "#ffffff", inputText: "#713f12", inputBorder: "rgba(0,0,0,.12)" },
    "butter": { headerBg: "#eab308", panelBg: "#fefce8", botMsgBg: "#fef9c3", userMsgBg: "#facc15", panelText: "#713f12", inputBg: "#ffffff", inputText: "#713f12", inputBorder: "rgba(0,0,0,.12)" },
    "caramel": { headerBg: "#b45309", panelBg: "#fffaf0", botMsgBg: "#fde68a", userMsgBg: "#d97706", panelText: "#7c2d12", inputBg: "#ffffff", inputText: "#7c2d12", inputBorder: "rgba(0,0,0,.12)" },
    "clay": { headerBg: "#c2410c", panelBg: "#fff7ed", botMsgBg: "#ffedd5", userMsgBg: "#ea580c", panelText: "#7c2d12", inputBg: "#ffffff", inputText: "#7c2d12", inputBorder: "rgba(0,0,0,.12)" },
    "cocoa": { headerBg: "#78350f", panelBg: "#fef3c7", botMsgBg: "#fde68a", userMsgBg: "#92400e", panelText: "#451a03", inputBg: "#ffffff", inputText: "#451a03", inputBorder: "rgba(0,0,0,.12)" },
    "tangerine": { headerBg: "#ea580c", panelBg: "#fff7ed", botMsgBg: "#ffedd5", userMsgBg: "#ea580c", panelText: "#7c2d12", inputBg: "#ffffff", inputText: "#7c2d12", inputBorder: "rgba(0,0,0,.12)" },
    "cherry": { headerBg: "#e11d48", panelBg: "#fff1f2", botMsgBg: "#ffe4e6", userMsgBg: "#e11d48", panelText: "#881337", inputBg: "#ffffff", inputText: "#881337", inputBorder: "rgba(0,0,0,.12)" },
    "crimson": { headerBg: "#dc2626", panelBg: "#fef2f2", botMsgBg: "#fee2e2", userMsgBg: "#dc2626", panelText: "#7f1d1d", inputBg: "#ffffff", inputText: "#7f1d1d", inputBorder: "rgba(0,0,0,.12)" },
    "coral": { headerBg: "#fb7185", panelBg: "#fff1f2", botMsgBg: "#ffe4e6", userMsgBg: "#f43f5e", panelText: "#9f1239", inputBg: "#ffffff", inputText: "#9f1239", inputBorder: "rgba(0,0,0,.12)" },
    "bubblegum": { headerBg: "#ec4899", panelBg: "#fdf4ff", botMsgBg: "#fae8ff", userMsgBg: "#d946ef", panelText: "#701a75", inputBg: "#ffffff", inputText: "#701a75", inputBorder: "rgba(0,0,0,.12)" },
    "blush": { headerBg: "#f472b6", panelBg: "#fdf2f8", botMsgBg: "#fce7f3", userMsgBg: "#ec4899", panelText: "#831843", inputBg: "#ffffff", inputText: "#831843", inputBorder: "rgba(0,0,0,.12)" },
    "magenta": { headerBg: "#c026d3", panelBg: "#fdf4ff", botMsgBg: "#f5d0fe", userMsgBg: "#c026d3", panelText: "#701a75", inputBg: "#ffffff", inputText: "#701a75", inputBorder: "rgba(0,0,0,.12)" },
    "flamingo": { headerBg: "#fb7185", panelBg: "#fff1f2", botMsgBg: "#ffe4e6", userMsgBg: "#f472b6", panelText: "#9f1239", inputBg: "#ffffff", inputText: "#9f1239", inputBorder: "rgba(0,0,0,.12)" },
    "fuchsia": { headerBg: "#d946ef", panelBg: "#fdf4ff", botMsgBg: "#fae8ff", userMsgBg: "#a21caf", panelText: "#701a75", inputBg: "#ffffff", inputText: "#701a75", inputBorder: "rgba(0,0,0,.12)" },
    "lavender": { headerBg: "#a78bfa", panelBg: "#f5f3ff", botMsgBg: "#ede9fe", userMsgBg: "#a78bfa", panelText: "#5b21b6", inputBg: "#ffffff", inputText: "#5b21b6", inputBorder: "rgba(0,0,0,.12)" },
    "violet-pop": { headerBg: "#7c3aed", panelBg: "#f5f3ff", botMsgBg: "#ede9fe", userMsgBg: "#7c3aed", panelText: "#4c1d95", inputBg: "#ffffff", inputText: "#4c1d95", inputBorder: "rgba(0,0,0,.12)" },
    "indigo": { headerBg: "#4f46e5", panelBg: "#eef2ff", botMsgBg: "#e0e7ff", userMsgBg: "#4f46e5", panelText: "#312e81", inputBg: "#ffffff", inputText: "#312e81", inputBorder: "rgba(0,0,0,.12)" },
    "grape": { headerBg: "#9333ea", panelBg: "#faf5ff", botMsgBg: "#f3e8ff", userMsgBg: "#9333ea", panelText: "#581c87", inputBg: "#ffffff", inputText: "#581c87", inputBorder: "rgba(0,0,0,.12)" },
    "peach-soft": { headerBg: "#fda4af", panelBg: "#fff1f2", botMsgBg: "#ffe4e6", userMsgBg: "#fb7185", panelText: "#9f1239", inputBg: "#ffffff", inputText: "#9f1239", inputBorder: "rgba(0,0,0,.12)" },
    "periwinkle": { headerBg: "#818cf8", panelBg: "#eef2ff", botMsgBg: "#e0e7ff", userMsgBg: "#818cf8", panelText: "#3730a3", inputBg: "#ffffff", inputText: "#3730a3", inputBorder: "rgba(0,0,0,.12)" },
  };

  // ── State ────────────────────────────────────────────────────────────────────
  var sessionId = (function () {
    try { return localStorage.getItem("botgpt_session_" + projectId) || null; } catch (_) { return null; }
  }());
  var userIdentity = null; // set via BotPlexus.identify()
  var messages = [];
  var open = false;
  // Set by setupCallMode; lets the close/toggle logic tear down an in-progress
  // voice call (stop audio + recognition) so it doesn't keep running hidden.
  var _endActiveCall = null;
  // True while the voice call screen is open — suppresses the auto-focus of the
  // (hidden) text input on turn completion so the mobile keyboard doesn't pop
  // up behind the call screen.
  var _voiceCallActive = false;
  var btn = null;
  var panel = null;
  var messagesEl = null;
  var startersEl = null;
  var inputEl = null;
  var root = null;
  var btnWrap = null;

  // Maximize / restore icons — module-scoped so both createPanel() and
  // toggle() (which resets the icon on close) can reach them.
  var MAX_ICON_EXPAND = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>';
  var MAX_ICON_COLLAPSE = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/></svg>';
  var starterQuestionsShown = false;

  var config = {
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
    // plan-gated flags (populated from API)
    allow_streaming: true,
    show_powered_by: true,
    themes_available: "limited",
    bg_color: "",
    text_color: "",
    // New customization knobs — typing-panel + secondary-UI accents
    input_bg_color: "",
    ui_accent_color: "",
    language: "en",
    starter_questions: [],
    // "online" (default) | "offline" — set from /api/widget/config and
    // re-evaluated when a chat response reports the quota just hit zero.
    bot_status: "online",
    // Default OFF. Server flips this true ONLY when ALL of: plan allows
    // handoff, operator toggle is on, AND triggers list is non-empty.
    // showHandoffPrompt() refuses to render unless this is true — that's
    // what stops the "Talk to a human?" prompt from appearing on free-trial
    // projects when a turn happens to be low-confidence.
    handoff_available: false,
    // Voice agent (read-aloud). Off until the server config says otherwise.
    voice_enabled: false,
    voice: "alloy",
  };

  // Flag mirroring config.bot_status. Single source of truth used by the
  // input-disable logic and the SSE / non-streaming response handlers so a
  // mid-session quota-hit immediately locks the input.
  var isOffline = false;

  // Apply (or revert) the offline visual + interaction state across the
  // widget. Safe to call before the panel is mounted (no-ops on missing
  // elements). Idempotent — calling it twice with the same arg is fine.
  function setBotStatus(status) {
    isOffline = (status === "offline");
    config.bot_status = isOffline ? "offline" : "online";
    var root = document.getElementById("botgpt-root");
    if (root) {
      if (isOffline) root.classList.add("botgpt-offline");
      else root.classList.remove("botgpt-offline");
      var lbl = root.querySelector(".botgpt-status-text");
      if (lbl) lbl.textContent = isOffline ? "Offline" : "Online";
      var inp = root.querySelector(".botgpt-input");
      if (inp) {
        inp.disabled = isOffline;
        if (isOffline) {
          inp.dataset.botgptOriginalPlaceholder = inp.placeholder || "";
          inp.placeholder = "Support unavailable — try again later";
        } else if (inp.dataset.botgptOriginalPlaceholder !== undefined) {
          inp.placeholder = inp.dataset.botgptOriginalPlaceholder;
        }
      }
      var sendBtn = root.querySelector(".botgpt-send");
      if (sendBtn) sendBtn.disabled = isOffline;
    }
  }

  // ── Helpers ──────────────────────────────────────────────────────────────────
  function hexToRgba(hex, alpha) {
    var r = parseInt((hex || "#6366f1").slice(1, 3), 16) || 99;
    var g = parseInt((hex || "#6366f1").slice(3, 5), 16) || 102;
    var b = parseInt((hex || "#6366f1").slice(5, 7), 16) || 241;
    return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
  }

  function formatTime(ts) {
    var d = new Date(ts);
    var h = d.getHours(), m = d.getMinutes();
    return (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m;
  }

  // Safe markdown renderer: **bold**, `code`, line breaks
  function renderText(container, text) {
    var paragraphs = text.split(/\n{2,}/);
    container.innerHTML = "";
    paragraphs.forEach(function (para, pi) {
      if (!para.trim()) return;
      var p = document.createElement("p");
      p.style.cssText = "margin:" + (pi > 0 ? "6px" : "0") + " 0 0;line-height:1.6";
      var re = /\*\*([^*]+)\*\*|`([^`]+)`|\n/g;
      var last = 0, m;
      while ((m = re.exec(para)) !== null) {
        if (m.index > last) p.appendChild(document.createTextNode(para.slice(last, m.index)));
        if (m[0] === "\n") {
          p.appendChild(document.createElement("br"));
        } else if (m[1] !== undefined) {
          var strong = document.createElement("strong");
          strong.textContent = m[1];
          p.appendChild(strong);
        } else {
          var code = document.createElement("code");
          code.textContent = m[2];
          code.style.cssText = "background:rgba(0,0,0,.08);padding:1px 5px;border-radius:4px;font-size:.85em;font-family:monospace";
          p.appendChild(code);
        }
        last = m.index + m[0].length;
      }
      if (last < para.length) p.appendChild(document.createTextNode(para.slice(last)));
      container.appendChild(p);
    });
  }

  // ── Styles ───────────────────────────────────────────────────────────────────
  function injectBaseStyles() {
    var style = document.createElement("style");
    style.id = "botgpt-base-styles";
    style.textContent =
      "#botgpt-root{color-scheme:light;font-family:-apple-system,BlinkMacSystemFont,'Inter','Segoe UI',system-ui,sans-serif;-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}" +
      "#botgpt-root *,#botgpt-root *::before,#botgpt-root *::after{box-sizing:border-box}" +

      /* ── LAUNCHER BUTTON ── */
      "#botgpt-root .botgpt-btn-wrap{position:fixed;bottom:24px;right:24px;display:flex;flex-direction:column;align-items:center;gap:6px;z-index:2147483646;margin:0;padding:0}" +
      "#botgpt-root .botgpt-btn{width:56px;height:56px;border:none;cursor:pointer;display:flex;align-items:center;justify-content:center;transition:transform .2s cubic-bezier(.34,1.56,.64,1),box-shadow .2s;padding:0;margin:0}" +
      "#botgpt-root .botgpt-btn:hover{transform:scale(1.1)}" +
      "#botgpt-root .botgpt-btn:active{transform:scale(.93)}" +
      "#botgpt-root .botgpt-btn img{width:30px;height:30px;border-radius:50%;object-fit:cover}" +
      "#botgpt-root .botgpt-name-label{font-size:11.5px;font-weight:600;letter-spacing:.2px;white-space:nowrap;text-align:center;text-shadow:0 1px 3px rgba(0,0,0,.4);margin:0;padding:0}" +

      /* ── PANEL ── */
      "@keyframes botgpt-in{from{opacity:0;transform:translateY(20px) scale(.94)}to{opacity:1;transform:none}}" +
      "@keyframes botgpt-out{from{opacity:1;transform:none}to{opacity:0;transform:translateY(12px) scale(.96)}}" +
      "#botgpt-root .botgpt-panel{position:fixed;bottom:96px;right:24px;width:380px;max-width:calc(100vw - 24px);height:580px;max-height:calc(100vh - 112px);border-radius:20px;box-shadow:0 24px 60px rgba(0,0,0,.2),0 0 0 1px rgba(0,0,0,.06);display:flex;flex-direction:column;z-index:2147483645;overflow:hidden;margin:0;padding:0}" +
      "#botgpt-root .botgpt-panel.hidden{display:none}" +
      "#botgpt-root .botgpt-panel.animating-in{animation:botgpt-in .28s cubic-bezier(.22,1,.36,1) both}" +
      "#botgpt-root .botgpt-panel.animating-out{animation:botgpt-out .2s ease-in both}" +

      /* ── MOBILE + TABLET FULL SCREEN ──
         The panel opens edge-to-edge on phones AND tablets, never as the small
         floating card. Two conditions, OR'd via the media-query comma:
           1. max-width:768px            → all phones (and ≤768 in general),
                                            so small desktop windows that were
                                            already fullscreen keep that behavior.
           2. max-width:1024px AND
              pointer:coarse             → tablets (touch devices up to 1024px,
                                            e.g. iPad portrait at 768–1024). The
                                            coarse-pointer check keeps narrow
                                            *desktop* windows (mouse) windowed —
                                            fullscreen is for mobile/tablet only.
         100dvh (dynamic viewport height) is critical on iOS Safari — using
         100vh leaves the input area trapped behind the URL bar / keyboard.
         Safe-area insets respect the notch and home indicator. */
      "@media(max-width:768px),(max-width:1024px) and (pointer:coarse){" +
        "#botgpt-root .botgpt-btn-wrap{bottom:16px;right:16px}" +
        "#botgpt-root .botgpt-panel{top:0;bottom:0;right:0;left:0;width:100vw;max-width:100vw;height:100dvh;max-height:100dvh;border-radius:0;padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom);padding-left:env(safe-area-inset-left);padding-right:env(safe-area-inset-right);box-sizing:border-box}" +
        // Spec fix: hide the floating launcher button when the chat panel is
        // open. Without this, on mobile/tablet the launcher floats over the chat
        // UI because the panel is positioned full-screen. The botgpt-panel-open
        // class is added to root when the panel opens (see open/close toggle).
        "#botgpt-root.botgpt-panel-open .botgpt-btn-wrap{display:none}" +
      "}" +

      /* ── EXPLICIT FULLSCREEN (for /embed/<id> mobile WebView page) ── */
      "#botgpt-root.botgpt-fullscreen .botgpt-panel{position:fixed;top:0;right:0;bottom:0;left:0;width:100%;max-width:100%;height:100%;max-height:100%;border-radius:0;box-shadow:none;animation:none}" +
      "#botgpt-root.botgpt-fullscreen .botgpt-panel.hidden{display:flex}" +
      "#botgpt-root.botgpt-fullscreen .botgpt-btn-wrap{display:none}" +
      "#botgpt-root.botgpt-fullscreen .botgpt-close{display:flex}" +

      /* ── HEADER ── */
      "#botgpt-root .botgpt-header{padding:12px 16px;display:flex;align-items:center;gap:10px;flex-shrink:0;margin:0}" +
      "#botgpt-root .botgpt-avatar{width:38px;height:38px;border-radius:50%;background:rgba(0,0,0,.18);display:flex;align-items:center;justify-content:center;flex-shrink:0;overflow:hidden;color:#fff;padding:0;margin:0}" +
      "#botgpt-root .botgpt-avatar img{width:100%;height:100%;object-fit:cover}" +
      "#botgpt-root .botgpt-avatar svg{width:22px;height:22px}" +
      "#botgpt-root .botgpt-title{flex:1;min-width:0;padding:0;margin:0}" +
      "#botgpt-root .botgpt-title strong{display:block;font-size:14.5px;font-weight:700;color:#fff;letter-spacing:-.1px;line-height:1.25;margin:0;padding:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      "#botgpt-root .botgpt-title span{font-size:11.5px;color:rgba(255,255,255,.75);display:flex;align-items:center;gap:5px;margin-top:2px;padding:0;font-weight:400}" +
      "#botgpt-root .botgpt-online-dot{width:6px;height:6px;border-radius:50%;background:#4ade80;flex-shrink:0;margin:0;padding:0}" +
      "@keyframes botgpt-pulse{0%,100%{box-shadow:0 0 0 0 rgba(74,222,128,.5)}70%{box-shadow:0 0 0 4px rgba(74,222,128,0)}}" +
      "#botgpt-root .botgpt-online-dot{animation:botgpt-pulse 2s ease-out infinite}" +
      // Offline state — red dot, no pulse, "Offline" label styling. Toggled
      // by setBotStatus() when /api/widget/config reports the project owner
      // has burned through their query balance, or when a chat response
      // tells us the quota just hit zero.
      "#botgpt-root.botgpt-offline .botgpt-online-dot{background:#ef4444;animation:none;box-shadow:none}" +
      "#botgpt-root.botgpt-offline .botgpt-status-text{color:rgba(255,255,255,.85)}" +
      "#botgpt-root.botgpt-offline .botgpt-input{cursor:not-allowed;opacity:.65}" +
      "#botgpt-root .botgpt-close{width:30px;height:30px;border:none;border-radius:50%;background:rgba(0,0,0,.18);cursor:pointer;display:flex;align-items:center;justify-content:center;color:#fff;transition:background .15s,transform .12s;flex-shrink:0;padding:0;margin:0}" +
      "#botgpt-root .botgpt-close:hover{background:rgba(0,0,0,.32);transform:scale(1.08)}" +
      "#botgpt-root .botgpt-close:active{transform:scale(.9)}" +
      // Maximize / restore toggle — sits left of the close button, same chip
      // styling as close, swaps icon based on #botgpt-root.botgpt-maximized.
      "#botgpt-root .botgpt-maximize{width:30px;height:30px;border:none;border-radius:50%;background:rgba(0,0,0,.18);cursor:pointer;display:flex;align-items:center;justify-content:center;color:#fff;transition:background .15s,transform .12s;flex-shrink:0;padding:0;margin:0}" +
      "#botgpt-root .botgpt-maximize:hover{background:rgba(0,0,0,.32);transform:scale(1.08)}" +
      "#botgpt-root .botgpt-maximize:active{transform:scale(.9)}" +
      // Hide the maximize button when the panel is already fullscreen — on
      // mobile + tablet (same breakpoints as the fullscreen panel above) and on
      // the explicit /embed/<id> fullscreen mode, there's nothing larger to
      // maximize to.
      "@media(max-width:768px),(max-width:1024px) and (pointer:coarse){#botgpt-root .botgpt-maximize{display:none}}" +
      "#botgpt-root.botgpt-fullscreen .botgpt-maximize{display:none}" +
      // Maximized state — same visual treatment as explicit fullscreen, but
      // toggleable. The class lives on `#botgpt-root` so we can use it to
      // hide the launcher button (which is a sibling of the panel) without
      // resorting to :has() — keeps Safari ≤15.3 / older Chromium working.
      // Disable the open/close scale animation so the transition between
      // embedded and maximized doesn't bounce.
      "#botgpt-root.botgpt-maximized .botgpt-panel{position:fixed;top:0;right:0;bottom:0;left:0;width:100%;max-width:100%;height:100%;max-height:100%;border-radius:0;animation:none!important}" +
      "#botgpt-root.botgpt-maximized .botgpt-btn-wrap{display:none}" +

      /* ── MESSAGES AREA ── */
      "#botgpt-root .botgpt-messages{flex:1;overflow-y:auto;padding:14px 12px 8px;display:flex;flex-direction:column;gap:10px;scroll-behavior:smooth;margin:0}" +
      "#botgpt-root .botgpt-messages::-webkit-scrollbar{width:8px}" +
      "#botgpt-root .botgpt-messages::-webkit-scrollbar-track{background:rgba(0,0,0,.1);border-radius:99px}" +
      "#botgpt-root .botgpt-messages::-webkit-scrollbar-thumb{background:rgba(0,0,0,.45);border-radius:99px;min-height:40px;border:1px solid rgba(255,255,255,.15)}" +
      "#botgpt-root .botgpt-messages::-webkit-scrollbar-thumb:hover{background:rgba(0,0,0,.65)}" +

      /* ── STARTER QUESTIONS ── */
      // Starter questions bar — pinned just above the input.
      // align-items:flex-start prevents flex children from stretching to row
      // width (default would be 'stretch', producing full-width pills).
      "#botgpt-root .botgpt-starters{display:flex;flex-direction:column;align-items:flex-start;gap:6px;padding:8px 14px 4px;margin:0;flex-shrink:0;max-height:40vh;overflow-y:auto}" +
      "#botgpt-root .botgpt-starters:empty{display:none}" +
      // Buttons size to content. width:max-content + align-self:flex-start +
      // text-align:left guarantee left-aligned, content-width chips even if
      // the host page later imposes its own button styling. max-width caps
      // the pill so a long question wraps inside instead of overflowing.
      "#botgpt-root .botgpt-starter-btn{display:inline-block;align-self:flex-start;width:max-content;max-width:90%;background:transparent;border:1.5px solid rgba(99,102,241,.4);color:#6366f1;border-radius:9999px;padding:6px 14px;font-size:13px;cursor:pointer;text-align:left;font-family:inherit;transition:background .18s,border-color .18s,color .18s,transform .12s;line-height:1.4;margin:0;font-weight:500;white-space:normal;word-break:break-word}" +
      "#botgpt-root .botgpt-starter-btn:hover{background:rgba(99,102,241,.10);transform:translateY(-1px)}" +
      "#botgpt-root .botgpt-starter-btn:active{transform:translateY(0)}" +

      /* ── MESSAGE BUBBLES ── */
      "@keyframes botgpt-msg-in{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}" +
      "#botgpt-root .botgpt-msg-wrap{display:flex;flex-direction:column;animation:botgpt-msg-in .2s ease-out;margin:0}" +
      "#botgpt-root .botgpt-msg-wrap.user{align-items:flex-end}" +
      "#botgpt-root .botgpt-msg-wrap.bot{align-items:flex-start}" +
      "#botgpt-root .botgpt-msg{max-width:82%;word-wrap:break-word;word-break:break-word;font-size:14px;line-height:1.6;padding:10px 14px;margin:0}" +
      "#botgpt-root .botgpt-msg.bot{border-radius:4px 18px 18px 18px}" +
      "#botgpt-root .botgpt-msg.user{max-width:72%;border-radius:18px 4px 18px 18px;color:#fff}" +

      /* ── TIMESTAMP ── */
      "#botgpt-root .botgpt-ts{font-size:10px;opacity:.45;margin-top:3px;padding:0 2px;user-select:none}" +

      /* ── TYPING INDICATOR ── */
      "@keyframes botgpt-dot{0%,60%,100%{transform:translateY(0) scale(1);opacity:.4}30%{transform:translateY(-4px) scale(1.15);opacity:1}}" +
      "#botgpt-root .botgpt-typing{display:inline-flex;align-items:center;gap:5px;padding:2px 0;margin:0}" +
      "#botgpt-root .botgpt-typing span{width:7px;height:7px;border-radius:50%;background:currentColor;opacity:.4;animation:botgpt-dot 1.4s ease-in-out infinite;margin:0;padding:0}" +
      "#botgpt-root .botgpt-typing span:nth-child(2){animation-delay:.18s}" +
      "#botgpt-root .botgpt-typing span:nth-child(3){animation-delay:.36s}" +

      /* streaming cursor */
      "@keyframes botgpt-cursor{0%,100%{opacity:1}50%{opacity:0}}" +
      "#botgpt-root .botgpt-msg.bot.streaming::after{content:'▋';display:inline-block;animation:botgpt-cursor .65s ease-in-out infinite;margin-left:2px;font-size:.75em;vertical-align:middle;opacity:.5}" +

      /* ── COPY BUTTON ── */
      "#botgpt-root .botgpt-copy{display:inline-flex;align-items:center;gap:3px;background:transparent;border:1px solid rgba(0,0,0,.12);border-radius:99px;cursor:pointer;padding:3px 8px;font-size:11px;font-family:inherit;color:inherit;opacity:.45;transition:all .14s;margin:0}" +
      "#botgpt-root .botgpt-copy:hover{opacity:.85;background:rgba(0,0,0,.04)}" +
      "#botgpt-root .botgpt-copy.copied{opacity:1;border-color:rgba(74,222,128,.5);background:rgba(74,222,128,.1);color:#16a34a}" +

      /* ── INPUT BAR ── */
      "#botgpt-root .botgpt-form{padding:10px 12px 14px;flex-shrink:0;display:flex;align-items:flex-end;gap:8px;border-top:1px solid rgba(0,0,0,.08);margin:0}" +
      "#botgpt-root .botgpt-input{flex:1;min-height:44px;max-height:120px;padding:11px 18px;border:1.5px solid rgba(0,0,0,.1);border-radius:22px;font-size:14px;outline:none;transition:border-color .18s,box-shadow .18s;font-family:inherit;min-width:0;margin:0;resize:none;overflow-y:auto;line-height:1.45}" +
      "#botgpt-root .botgpt-input::placeholder{opacity:.62}" +
      "#botgpt-root .botgpt-input:focus{border-color:rgba(99,102,241,.5);box-shadow:0 0 0 3px rgba(99,102,241,.1)}" +
      "#botgpt-root .botgpt-input:disabled{opacity:.5;cursor:not-allowed}" +
      "#botgpt-root .botgpt-send{width:40px;height:40px;border:none;border-radius:50%;cursor:pointer;display:flex;align-items:center;justify-content:center;flex-shrink:0;color:#fff;transition:transform .15s,box-shadow .15s,opacity .15s;padding:0;margin:0}" +
      "#botgpt-root .botgpt-send:hover{transform:scale(1.08);box-shadow:0 4px 14px rgba(0,0,0,.22)}" +
      "#botgpt-root .botgpt-send:active{transform:scale(.91)}" +
      // Voice-input (microphone) button — outlined idle, filled while listening.
      // Visible only when window.SpeechRecognition is available; hidden otherwise.
      "#botgpt-root .botgpt-mic{width:40px;height:40px;border:1.5px solid rgba(0,0,0,.12);border-radius:50%;cursor:pointer;display:flex;align-items:center;justify-content:center;flex-shrink:0;background:transparent;color:inherit;transition:transform .15s,background .15s,border-color .15s,box-shadow .15s,color .15s;padding:0;margin:0;opacity:.7}" +
      "#botgpt-root .botgpt-mic:hover{opacity:1;transform:scale(1.06)}" +
      "#botgpt-root .botgpt-mic:disabled{opacity:.35;cursor:not-allowed;transform:none}" +
      "@keyframes botgpt-mic-pulse{0%{box-shadow:0 0 0 0 currentColor}70%{box-shadow:0 0 0 8px transparent}100%{box-shadow:0 0 0 0 transparent}}" +
      "#botgpt-root .botgpt-mic.listening{color:#fff!important;opacity:1;animation:botgpt-mic-pulse 1.4s ease-out infinite;border-color:transparent}" +
      "#botgpt-root .botgpt-send:disabled{opacity:.35;cursor:not-allowed;transform:none;box-shadow:none}" +

      /* ── VOICE CALL ── */
      /* Header call button — matches the maximize/close buttons. */
      "#botgpt-root .botgpt-callbtn{width:30px;height:30px;border:none;border-radius:50%;background:rgba(0,0,0,.18);cursor:pointer;display:flex;align-items:center;justify-content:center;color:#fff;transition:background .15s,transform .12s;flex-shrink:0;padding:0;margin:0}" +
      "#botgpt-root .botgpt-callbtn:hover{background:rgba(0,0,0,.32);transform:scale(1.08)}" +
      "#botgpt-root .botgpt-callbtn:active{transform:scale(.9)}" +
      /* Full-panel call screen. */
      "#botgpt-root .botgpt-call{position:absolute;inset:0;z-index:6;display:none;flex-direction:column;background:inherit;color:inherit}" +
      "#botgpt-root .botgpt-call.active{display:flex}" +
      "#botgpt-root .botgpt-call-top{display:flex;align-items:center;gap:10px;padding:12px 16px;flex-shrink:0}" +
      "#botgpt-root .botgpt-call-top .botgpt-avatar{width:30px;height:30px}" +
      "#botgpt-root .botgpt-call-top strong{font-size:14px;font-weight:600}" +
      "#botgpt-root .botgpt-call-top small{display:block;font-size:11px;opacity:.6;margin-top:1px}" +
      "#botgpt-root .botgpt-call-back{margin-left:auto;width:30px;height:30px;border:none;border-radius:50%;background:rgba(0,0,0,.08);cursor:pointer;display:flex;align-items:center;justify-content:center;color:inherit;flex-shrink:0;padding:0}" +
      "#botgpt-root .botgpt-call-back:hover{background:rgba(0,0,0,.16)}" +
      "#botgpt-root .botgpt-call-body{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;padding:16px 24px;text-align:center;min-height:0}" +
      "#botgpt-root .botgpt-call-orb{width:110px;height:110px;border-radius:50%;flex-shrink:0;display:flex;align-items:center;justify-content:center;color:#fff;box-shadow:0 8px 30px rgba(0,0,0,.18);transition:transform .2s}" +
      "#botgpt-root .botgpt-call-orb svg{width:44px;height:44px;opacity:.95}" +
      "@keyframes botgpt-orb-listen{0%{box-shadow:0 0 0 0 rgba(99,102,241,.45)}70%{box-shadow:0 0 0 22px rgba(99,102,241,0)}100%{box-shadow:0 0 0 0 rgba(99,102,241,0)}}" +
      "@keyframes botgpt-orb-speak{0%,100%{transform:scale(1)}50%{transform:scale(1.06)}}" +
      "#botgpt-root .botgpt-call-orb.listening{animation:botgpt-orb-listen 1.5s ease-out infinite}" +
      "#botgpt-root .botgpt-call-orb.speaking{animation:botgpt-orb-speak 1s ease-in-out infinite}" +
      "#botgpt-root .botgpt-call-orb.thinking{opacity:.7}" +
      "#botgpt-root .botgpt-call-status{font-size:16px;font-weight:600}" +
      "#botgpt-root .botgpt-call-caption{font-size:13px;line-height:1.5;opacity:.7;max-width:280px;max-height:96px;overflow:hidden}" +
      "#botgpt-root .botgpt-call-controls{display:flex;align-items:center;justify-content:center;gap:22px;padding:12px 16px 22px;flex-shrink:0}" +
      "#botgpt-root .botgpt-call-talk{width:66px;height:66px;border-radius:50%;border:none;cursor:pointer;color:#fff;display:flex;align-items:center;justify-content:center;box-shadow:0 6px 18px rgba(0,0,0,.2);transition:transform .12s,filter .15s}" +
      "#botgpt-root .botgpt-call-talk:hover{filter:brightness(1.06)}" +
      "#botgpt-root .botgpt-call-talk:active{transform:scale(.94)}" +
      "#botgpt-root .botgpt-call-talk svg{width:26px;height:26px}" +
      "#botgpt-root .botgpt-call-talk:disabled{opacity:.45;cursor:not-allowed;filter:none}" +
      "#botgpt-root .botgpt-call-hangup{width:54px;height:54px;border-radius:50%;border:none;cursor:pointer;background:#ef4444;color:#fff;display:flex;align-items:center;justify-content:center;box-shadow:0 6px 18px rgba(239,68,68,.3);transition:transform .12s,filter .15s}" +
      "#botgpt-root .botgpt-call-hangup:hover{filter:brightness(1.06)}" +
      "#botgpt-root .botgpt-call-hangup:active{transform:scale(.94)}" +
      "#botgpt-root .botgpt-call-hangup svg{width:22px;height:22px}" +

      /* ── FOOTER ── */
      "#botgpt-root .botgpt-footer{text-align:center;font-size:11px;padding:6px 0 12px;flex-shrink:0;letter-spacing:.3px;user-select:none;margin:0}" +
      "#botgpt-root .botgpt-footer a,#botgpt-root .botgpt-footer span{text-decoration:none;color:inherit;opacity:.72;cursor:default}" +

      /* ── FEEDBACK ── */
      "#botgpt-root .botgpt-feedback{display:flex;gap:5px;margin-top:4px;padding:0}" +
      "#botgpt-root .botgpt-thumb{display:inline-flex;align-items:center;gap:3px;background:transparent;border:1px solid rgba(0,0,0,.12);border-radius:99px;cursor:pointer;padding:4px 10px 4px 8px;font-size:11.5px;font-family:inherit;color:inherit;opacity:.5;transition:all .14s;margin:0}" +
      "#botgpt-root .botgpt-thumb:hover{opacity:.9;background:rgba(0,0,0,.04)}" +
      "#botgpt-root .botgpt-thumb.active{opacity:1;border-color:rgba(99,102,241,.45);background:rgba(99,102,241,.08);color:#6366f1}" +

      /* ── HANDOFF ── */
      "#botgpt-root .botgpt-handoff{border-radius:14px;padding:14px 16px;margin-top:4px;border:1px solid rgba(99,102,241,.25);background:rgba(99,102,241,.06);display:flex;flex-direction:column;gap:10px;font-size:13px;line-height:1.5}" +
      "#botgpt-root .botgpt-handoff-btns{display:flex;gap:8px;flex-wrap:wrap}" +
      "#botgpt-root .botgpt-handoff-btn{border:1.5px solid;border-radius:9999px;padding:6px 14px;font-size:12.5px;font-family:inherit;cursor:pointer;font-weight:600;transition:all .15s}" +
      "#botgpt-root .botgpt-handoff-btn.yes{border-color:#6366f1;color:#6366f1;background:transparent}" +
      "#botgpt-root .botgpt-handoff-btn.yes:hover{background:#6366f1;color:#fff}" +
      "#botgpt-root .botgpt-handoff-btn.no{border-color:rgba(0,0,0,.15);color:inherit;background:transparent;opacity:.6}" +
      "#botgpt-root .botgpt-handoff-btn.no:hover{opacity:1;background:rgba(0,0,0,.04)}" +
      "#botgpt-root .botgpt-handoff-email{display:flex;flex-direction:column;gap:6px}" +
      "#botgpt-root .botgpt-handoff-input{border:1.5px solid rgba(0,0,0,.15);border-radius:10px;padding:8px 12px;font-size:13px;font-family:inherit;outline:none;width:100%;transition:border-color .15s}" +
      "#botgpt-root .botgpt-handoff-input:focus{border-color:rgba(99,102,241,.5)}" +
      "#botgpt-root .botgpt-handoff-submit{border:none;border-radius:9999px;padding:7px 16px;background:#6366f1;color:#fff;font-size:12.5px;font-weight:600;font-family:inherit;cursor:pointer;transition:opacity .15s;align-self:flex-start}" +
      "#botgpt-root .botgpt-handoff-submit:hover{opacity:.85}" +
      "#botgpt-root .botgpt-handoff-confirm{color:#16a34a;font-weight:600;font-size:13px}" +

      /* ── ERROR ── */
      "#botgpt-root .botgpt-msg.error-msg{background:#fee2e2!important;color:#991b1b!important;border-color:transparent!important}";

    document.head.appendChild(style);
  }

  function _triPath(s) {
    var r = s * 0.14;
    var T=[s*0.5,s*0.1], L=[s*0.07,s*0.9], R=[s*0.93,s*0.9];
    function un(a,b){var dx=b[0]-a[0],dy=b[1]-a[1],d=Math.sqrt(dx*dx+dy*dy);return[dx/d,dy/d];}
    function mv(v,u,dist){return[v[0]+u[0]*dist,v[1]+u[1]*dist];}
    function f(n){return Math.round(n*10)/10;}
    function c(p){return f(p[0])+' '+f(p[1]);}
    var TI=mv(T,un(T,R),r),TO=mv(T,un(T,L),r);
    var LI=mv(L,un(L,T),r),LO=mv(L,un(L,R),r);
    var RI=mv(R,un(R,L),r),RO=mv(R,un(R,T),r);
    return "path('M "+c(TI)+" Q "+c(T)+" "+c(TO)+" L "+c(LI)+" Q "+c(L)+" "+c(LO)+" L "+c(RI)+" Q "+c(R)+" "+c(RO)+" Z')";
  }

  // ── Resolve allowed theme ────────────────────────────────────────────────────
  var _LIMITED_THEMES = ["default", "dark", "ocean"];
  function resolveTheme() {
    var name = config.chat_theme || "default";
    if (config.themes_available === "limited" && _LIMITED_THEMES.indexOf(name) === -1) name = "default";
    return (name && name !== "default") ? (THEMES[name] || null) : null;
  }

  // ── Dynamic theme styles ─────────────────────────────────────────────────────
  function injectDynamicStyles() {
    var th  = resolveTheme();
    var hdr = config.theme_color || (th ? th.headerBg : "#6366f1");
    var isDark = !!(th && th.dark);

    var userBg  = config.user_msg_color || (th ? th.userMsgBg : hdr);
    var botBg   = config.bot_msg_color  || (th ? th.botMsgBg  : "#f3f4f6");
    var botTxt  = config.text_color     || (th ? th.panelText : "#1f2937");
    var panelBg = config.bg_color       || (th ? th.panelBg   : "#ffffff");
    // Customization-page override: typing-panel background. When unset,
    // falls back to ``panelBg`` (the themed message-area color) so the entire
    // chat panel is visually unified — matching the Customization preview.
    // Power-users can still pin it to white or any other color via the field.
    var inputBg  = config.input_bg_color || panelBg;
    var inputTxt = th ? th.inputText  : "#1f2937";
    var inputBdr = th ? th.inputBorder: "rgba(0,0,0,.1)";
    // Customization-page override: secondary-UI accent (timestamps, copy
    // button, footer, feedback icons). Defaults to the bot-message text color.
    var uiAccent = config.ui_accent_color || botTxt;

    var formBdr    = isDark ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.07)";
    var botBubBdr  = isDark ? "1px solid rgba(255,255,255,.08)"  : "1px solid rgba(0,0,0,.05)";
    var scrollClr  = isDark ? "rgba(255,255,255,.45)" : "rgba(0,0,0,.45)";
    var panelBdr   = isDark ? "1px solid rgba(255,255,255,.07)" : "1px solid rgba(0,0,0,.05)";
    var footerClr  = isDark ? "rgba(255,255,255,.2)"  : "rgba(0,0,0,.27)";
    var starterClr = isDark ? "rgba(255,255,255,.18)" : "rgba(99,102,241,.3)";
    var starterHov = isDark ? "rgba(255,255,255,.06)" : "rgba(99,102,241,.08)";
    var handoffBg  = isDark ? "rgba(99,102,241,.1)"   : "rgba(99,102,241,.06)";
    var copyBdr    = isDark ? "rgba(255,255,255,.15)"  : "rgba(0,0,0,.12)";

    var shapeR = ({
      circle:"50%", rounded:"16px", square:"6px", icon:"50%",
      triangle:"0", blob:"40% 60% 60% 40% / 60% 40% 60% 40%",
      drop:"50% 50% 50% 0", notch:"50% 50% 0 50%"
    })[config.button_shape] || "50%";
    var sizeMap = {sm:{btn:44,icon:20},md:{btn:56,icon:26},lg:{btn:64,icon:30},xl:{btn:76,icon:36}};
    var sz = sizeMap[config.button_size] || sizeMap.md;
    var shapeClip = config.button_shape === "triangle" ? _triPath(sz.btn) : "none";

    var css =
      "#botgpt-root .botgpt-header{background:" + hdr + "!important}" +
      "#botgpt-root .botgpt-msg.user{background:" + userBg + "!important}" +
      "#botgpt-root .botgpt-msg.bot{background:" + botBg + "!important;color:" + botTxt + "!important;border:" + botBubBdr + "!important}" +
      "#botgpt-root #botgpt-panel{background:" + panelBg + "!important;color:" + botTxt + "!important;border:" + panelBdr + "!important}" +
      "#botgpt-root .botgpt-messages{background:" + panelBg + "!important}" +
      "#botgpt-root .botgpt-messages::-webkit-scrollbar-track{background:" + (isDark ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.08)") + "!important}" +
      "#botgpt-root .botgpt-messages::-webkit-scrollbar-thumb{background:" + scrollClr + "!important;border:1px solid " + (isDark ? "rgba(0,0,0,.3)" : "rgba(255,255,255,.3)") + "!important}" +
      "#botgpt-root .botgpt-messages::-webkit-scrollbar-thumb:hover{background:" + (isDark ? "rgba(255,255,255,.65)" : "rgba(0,0,0,.65)") + "!important}" +
      // ``inputBg`` drives ONLY the .botgpt-input field itself (the text box
      // where the user types). The .botgpt-form wrapper (padding, mic/send
      // buttons) and .botgpt-footer (Powered by …) both keep the panel
      // background so the typing color stays scoped to the actual input.
      "#botgpt-root .botgpt-form{background:" + panelBg + "!important;border-top-color:" + formBdr + "!important}" +
      "#botgpt-root .botgpt-footer{background:" + panelBg + "!important;color:" + footerClr + "!important}" +
      "#botgpt-root .botgpt-input{background:" + inputBg + "!important;color:" + inputTxt + "!important;border-color:" + inputBdr + "!important}" +
      "#botgpt-root .botgpt-input:focus{border-color:" + hexToRgba(hdr,.5) + "!important;box-shadow:0 0 0 3px " + hexToRgba(hdr,.1) + "!important}" +
      "#botgpt-root .botgpt-send{background:" + userBg + "!important}" +
      // Mic button picks up the theme: outlined idle, theme-filled while listening.
      "#botgpt-root .botgpt-mic{border-color:" + inputBdr + "!important;color:" + botTxt + "!important}" +
      "#botgpt-root .botgpt-mic:hover{background:" + hexToRgba(hdr,.08) + "!important}" +
      "#botgpt-root .botgpt-mic.listening{background:" + hdr + "!important;color:#fff!important}" +
      "#botgpt-root .botgpt-btn{border-radius:" + shapeR + "!important;clip-path:" + shapeClip + "!important;width:" + sz.btn + "px!important;height:" + sz.btn + "px!important}" +
      "#botgpt-root .botgpt-btn svg{width:" + sz.icon + "px!important;height:" + sz.icon + "px!important}" +
      "#botgpt-root .botgpt-btn img{width:" + sz.icon + "px!important;height:" + sz.icon + "px!important}" +
      "#botgpt-root .botgpt-name-label{color:" + hdr + "!important}" +
      // Starter bar inherits the panel background so it sits flush with the form.
      "#botgpt-root .botgpt-starters{background:" + panelBg + "!important;border-top:1px solid " + formBdr + "!important}" +
      // Pill buttons in the theme color — outlined by default, filled on hover.
      "#botgpt-root .botgpt-starter-btn{border-color:" + hexToRgba(hdr,.55) + "!important;color:" + hdr + "!important;background:" + hexToRgba(hdr,.04) + "!important}" +
      "#botgpt-root .botgpt-starter-btn:hover{background:" + hexToRgba(hdr,.14) + "!important;border-color:" + hdr + "!important;color:" + hdr + "!important}" +
      "#botgpt-root .botgpt-handoff{background:" + handoffBg + "!important;color:" + botTxt + "!important}" +
      // Secondary-UI elements all share ``uiAccent``: copy button, timestamps,
      // feedback thumbs, tool-status row, mic icon stroke. Users can recolor
      // these independently of message-bubble text from the Customization page.
      "#botgpt-root .botgpt-copy{border-color:" + copyBdr + "!important;color:" + uiAccent + "!important}" +
      "#botgpt-root .botgpt-ts{color:" + uiAccent + "!important}" +
      "#botgpt-root .botgpt-feedback .botgpt-thumb{color:" + uiAccent + "!important}" +
      "#botgpt-root .botgpt-tool-status{color:" + uiAccent + "!important}";

    if (config.button_shape === "icon") {
      css += "#botgpt-root .botgpt-btn{background:transparent!important;box-shadow:none!important;color:" + hdr + "!important}";
    } else {
      css += "#botgpt-root .botgpt-btn{background:" + hdr + "!important;color:#fff!important;box-shadow:0 4px 16px " + hexToRgba(hdr,.4) + "!important}";
    }

    if (config.icon_glow && config.button_shape !== "icon") {
      css +=
        "#botgpt-root .botgpt-btn{animation:botgpt-glow 2.2s ease-in-out infinite!important}" +
        "@keyframes botgpt-glow{0%,100%{box-shadow:0 4px 16px " + hexToRgba(hdr,.4) + ",0 0 14px 4px " + hexToRgba(hdr,.45) + "}50%{box-shadow:0 4px 16px " + hexToRgba(hdr,.4) + ",0 0 26px 10px " + hexToRgba(hdr,.7) + "}}";
    } else {
      css += "#botgpt-root .botgpt-btn{animation:none!important}";
    }

    var el = document.getElementById("botgpt-dynamic-styles");
    if (!el) {
      el = document.createElement("style");
      el.id = "botgpt-dynamic-styles";
      document.head.appendChild(el);
    }
    el.textContent = css;
  }

  // ── Build launcher button ────────────────────────────────────────────────────
  function createButton() {
    var b = document.createElement("button");
    b.className = "botgpt-btn";
    b.type = "button";
    b.setAttribute("aria-label", "Open chat");
    var th = resolveTheme();
    var btnColor = config.theme_color || (th ? th.headerBg : "#6366f1");
    b.style.borderRadius = "50%";
    b.style.background = btnColor;
    b.style.color = "#fff";
    if (config.icon_style === "custom" && config.avatar_url) {
      var img = document.createElement("img"); img.src = config.avatar_url; img.alt = ""; b.appendChild(img);
    } else {
      b.innerHTML = ICONS[config.icon_style] || ICONS.message;
    }
    return b;
  }

  // ── Messaging helpers ────────────────────────────────────────────────────────
  function createMsgWrap(role, ts) {
    var wrap = document.createElement("div");
    wrap.className = "botgpt-msg-wrap " + (role === "user" ? "user" : "bot");
    if (lang === "ar") wrap.setAttribute("dir", "rtl");
    var bubble = document.createElement("div");
    bubble.className = "botgpt-msg " + (role === "user" ? "user" : "bot");
    bubble.setAttribute("role", role === "user" ? "status" : "article");
    var tsEl = document.createElement("div");
    tsEl.className = "botgpt-ts";
    tsEl.textContent = formatTime(ts || Date.now());
    wrap.appendChild(bubble);
    wrap.appendChild(tsEl);
    return { wrap: wrap, bubble: bubble, tsEl: tsEl };
  }

  function appendMessage(role, text, isTyping) {
    if (!messagesEl) return null;
    var ts = Date.now();
    var parts = createMsgWrap(role, ts);
    if (isTyping) {
      var dots = document.createElement("div");
      dots.className = "botgpt-typing";
      dots.innerHTML = "<span></span><span></span><span></span>";
      parts.bubble.appendChild(dots);
      parts.tsEl.textContent = t("typing");
    } else if (text) {
      renderText(parts.bubble, text);
    }
    messagesEl.appendChild(parts.wrap);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return parts;
  }

  function smartScroll() {
    if (!messagesEl) return;
    if (messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight < 80)
      messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  // ── Copy button ──────────────────────────────────────────────────────────────
  function addCopyButton(msgParts) {
    var btn = document.createElement("button");
    btn.className = "botgpt-copy";
    btn.setAttribute("aria-label", "Copy");
    btn.innerHTML = '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg> ';
    btn.appendChild(document.createTextNode(t("copy")));
    btn.addEventListener("click", function () {
      var text = msgParts.bubble.textContent || "";
      navigator.clipboard && navigator.clipboard.writeText(text).then(function () {
        btn.classList.add("copied");
        btn.lastChild.textContent = t("copied");
        setTimeout(function () { btn.classList.remove("copied"); btn.lastChild.textContent = t("copy"); }, 2000);
      }).catch(function () {});
    });
    // Insert copy before tsEl
    msgParts.wrap.insertBefore(btn, msgParts.tsEl);
  }

  // ── Speak (read aloud) button ────────────────────────────────────────────────
  // Only one clip plays at a time across the whole widget.
  var _ttsAudio = null;
  var _SPEAK_ICON = '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>';
  var _STOP_ICON  = '<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1" stroke-linejoin="round"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';
  // SMIL spinner — no CSS dependency, works standalone in the injected DOM.
  var _SPIN_ICON  = '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M12 3a9 9 0 1 1-9 9"><animateTransform attributeName="transform" type="rotate" from="0 12 12" to="360 12 12" dur="0.7s" repeatCount="indefinite"/></path></svg>';

  function stopTts() {
    if (_ttsAudio) { try { _ttsAudio.pause(); } catch (e) {} }
    _ttsAudio = null;
  }

  function addSpeakButton(msgParts) {
    // Gated on the server flag (enabled AND embedded in widget).
    if (!config.voice_enabled) return;
    var btn = document.createElement("button");
    btn.className = "botgpt-copy botgpt-speak";
    btn.setAttribute("aria-label", "Read aloud");
    btn.title = "Read aloud";
    btn.innerHTML = _SPEAK_ICON;
    var state = "idle"; // idle | loading | playing
    var myAudio = null;

    function reset() {
      state = "idle";
      btn.innerHTML = _SPEAK_ICON;
      btn.classList.remove("playing");
      if (myAudio) { try { myAudio.pause(); } catch (e) {} myAudio = null; }
    }

    btn.addEventListener("click", function () {
      // Second click on the active button (or while loading) = stop.
      if (state === "playing" || state === "loading") { stopTts(); reset(); return; }
      // Stop whatever else might be playing on another message.
      stopTts();
      var text = (msgParts.bubble.textContent || "").trim();
      if (!text) return;
      state = "loading";
      btn.innerHTML = _SPIN_ICON;
      fetch(apiBase + "/api/widget/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_id: projectId,
          text: text.slice(0, 4000),
          voice: config.voice,
        }),
      }).then(function (r) {
        if (!r.ok) throw new Error("tts " + r.status);
        return r.blob();
      }).then(function (blob) {
        // A newer click may have reset us while the request was in flight.
        if (state !== "loading") { return; }
        var url = URL.createObjectURL(blob);
        myAudio = new Audio(url);
        _ttsAudio = myAudio;
        state = "playing";
        btn.innerHTML = _STOP_ICON;
        btn.classList.add("playing");
        myAudio.onended = function () { URL.revokeObjectURL(url); if (_ttsAudio === myAudio) _ttsAudio = null; reset(); };
        myAudio.onerror = function () { URL.revokeObjectURL(url); reset(); };
        myAudio.play().catch(function () { reset(); });
      }).catch(function () { reset(); });
    });

    msgParts.wrap.insertBefore(btn, msgParts.tsEl);
  }

  // ── Feedback buttons ─────────────────────────────────────────────────────────
  var _thumbUp   = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/></svg>';
  var _thumbDown = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/></svg>';

  function addFeedbackButtons(msgParts, messageId) {
    if (!msgParts || !messageId || !sessionId) return;
    var wrap = document.createElement("div");
    wrap.className = "botgpt-feedback";
    var upBtn   = document.createElement("button"); upBtn.className   = "botgpt-thumb"; upBtn.title   = t("helpful");
    var upSvg   = document.createElement("span");   upSvg.innerHTML   = _thumbUp;   upBtn.appendChild(upSvg);   upBtn.appendChild(document.createTextNode(" " + t("helpful")));
    var downBtn = document.createElement("button"); downBtn.className = "botgpt-thumb"; downBtn.title = t("not_helpful");
    var downSvg = document.createElement("span");   downSvg.innerHTML = _thumbDown; downBtn.appendChild(downSvg); downBtn.appendChild(document.createTextNode(" " + t("not_helpful")));
    function sendRating(val, active, other) {
      active.classList.add("active"); other.disabled = true; other.style.opacity = "0.2";
      fetch(apiBase + "/api/sessions/" + sessionId + "/messages/" + messageId + "/satisfaction", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ satisfaction: val }),
      }).catch(function () {});
    }
    upBtn.addEventListener("click",   function () { sendRating(1,  upBtn, downBtn); });
    downBtn.addEventListener("click", function () { sendRating(-1, downBtn, upBtn); });
    wrap.appendChild(upBtn); wrap.appendChild(downBtn);
    // Insert after tsEl
    msgParts.wrap.appendChild(wrap);
  }

  // ── Handoff UI ───────────────────────────────────────────────────────────────
  function showHandoffPrompt() {
    if (!messagesEl) return;
    // Hard gate: never render the "Talk to a human?" prompt unless the server
    // explicitly says handoff is available for this project. The server already
    // ANDs three independent conditions (plan allows handoff, operator toggle
    // is on, at least one trigger configured) into the single boolean below.
    // Doing the check here means low_confidence on a free-trial project just
    // shows the bot's answer — no false "talk to human" UI, no 402 surprise.
    if (!config.handoff_available) return;
    var container = document.createElement("div");
    container.className = "botgpt-handoff";

    var promptText = document.createElement("p");
    promptText.style.cssText = "margin:0;font-weight:500";
    promptText.textContent = t("handoff_prompt");

    var btnsDiv = document.createElement("div");
    btnsDiv.className = "botgpt-handoff-btns";

    var yesBtn = document.createElement("button");
    yesBtn.className = "botgpt-handoff-btn yes";
    yesBtn.textContent = t("handoff_yes");

    var noBtn = document.createElement("button");
    noBtn.className = "botgpt-handoff-btn no";
    noBtn.textContent = t("handoff_no");

    btnsDiv.appendChild(yesBtn);
    btnsDiv.appendChild(noBtn);
    container.appendChild(promptText);
    container.appendChild(btnsDiv);

    noBtn.addEventListener("click", function () {
      container.remove();
    });

    yesBtn.addEventListener("click", function () {
      btnsDiv.remove();
      // Show email form
      var emailDiv = document.createElement("div");
      emailDiv.className = "botgpt-handoff-email";

      var label = document.createElement("label");
      label.textContent = t("handoff_email_label");
      label.style.cssText = "font-size:12.5px;font-weight:600;opacity:.75";

      var emailInput = document.createElement("input");
      emailInput.type = "email";
      emailInput.className = "botgpt-handoff-input";
      emailInput.placeholder = t("handoff_email_placeholder");

      var submitBtn = document.createElement("button");
      submitBtn.className = "botgpt-handoff-submit";
      submitBtn.textContent = t("handoff_submit");

      var skipBtn = document.createElement("button");
      skipBtn.className = "botgpt-handoff-btn no";
      skipBtn.textContent = t("handoff_skip");
      skipBtn.style.cssText = "font-size:11.5px;border:none;background:transparent;cursor:pointer;opacity:.5;font-family:inherit;padding:2px 0";

      emailDiv.appendChild(label);
      emailDiv.appendChild(emailInput);
      var rowDiv = document.createElement("div");
      rowDiv.style.cssText = "display:flex;align-items:center;gap:10px";
      rowDiv.appendChild(submitBtn);
      rowDiv.appendChild(skipBtn);
      emailDiv.appendChild(rowDiv);
      container.appendChild(emailDiv);
      emailInput.focus();

      function submit() {
        var email = emailInput.value.trim();
        // POST handoff request (fire and forget)
        var body = { project_id: projectId };
        if (sessionId) body.session_id = sessionId;
        if (email) body.email = email;
        var lastMsg = messages.length > 0 ? messages[messages.length - 1] : null;
        if (lastMsg && lastMsg.role === "user") body.message = lastMsg.content;
        fetch(apiBase + "/api/widget/handoff", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-BotPlexus-Project-Id": String(projectId || ""),
          },
          body: JSON.stringify(body),
        }).catch(function () {});

        emailDiv.remove();
        var confirm = document.createElement("p");
        confirm.className = "botgpt-handoff-confirm";
        confirm.textContent = t("handoff_confirm");
        container.appendChild(confirm);
      }

      submitBtn.addEventListener("click", submit);
      skipBtn.addEventListener("click", function () { submit(); });
      emailInput.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); submit(); } });
    });

    messagesEl.appendChild(container);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function removeTypingIndicator() {
    if (!messagesEl) return;
    // Find wrap that contains a .botgpt-typing
    var typing = messagesEl.querySelector(".botgpt-typing");
    if (typing) {
      var wrap = typing.closest(".botgpt-msg-wrap");
      if (wrap) wrap.remove();
    }
  }

  // ── Streaming send ───────────────────────────────────────────────────────────
  // onAnswer (optional): invoked with the final answer text once a turn
  // completes (streaming or not). Voice call mode uses it to speak the reply.
  function sendMessage(question, onAnswer, onChunk) {
    // Bug 1: hard guard against sending when the project owner is over
    // quota. The input + send button are already disabled, but starter
    // pills and programmatic callers (sendBtn click handler) can still
    // reach this path — refuse here and let the existing Offline UI
    // explain why.
    // onAnswer is only a callback in voice-call mode. Other callers pass a
    // second arg that isn't a function (tool-approval opts) — ignore those.
    var _ans = (typeof onAnswer === "function") ? onAnswer : null;
    // _chunk fires with the answer-so-far as it streams (voice call uses it to
    // speak sentence-by-sentence). Only ever set in call mode.
    var _chunk = (typeof onChunk === "function") ? onChunk : null;
    if (isOffline) { if (_ans) try { _ans(null); } catch (_) {} return; }

    messages.push({ role: "user", content: question });

    // Clear the starter-question pills once the user has sent anything.
    hideStarterQuestions();

    var userParts = appendMessage("user", question, false);
    if (userParts) userParts.tsEl.textContent = formatTime(Date.now());

    var typingParts = appendMessage("bot", null, true);
    var toolStatusEl = null;
    var pendingTurnId = null;
    if (inputEl) inputEl.disabled = true;

    var body = { question: question, project_id: projectId };
    if (sessionId) body.session_id = sessionId;
    if (userIdentity) body.user_identity = userIdentity;
    // In a voice call, ask the brain for a short, spoken-style answer.
    if (_voiceCallActive) body.voice = true;

    var useStream = config.allow_streaming &&
      typeof window.ReadableStream !== "undefined" && typeof window.TextDecoder !== "undefined";

    if (useStream) {
      fetch(apiBase + "/api/widget/query/stream", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-BotPlexus-Project-Id": String(projectId || ""),
        },
        body: JSON.stringify(body),
      })
        .then(function (res) {
          if (res.status === 429) {
            return res.json().then(function (d) {
              var secs = (d && d.retry_after_seconds) ? d.retry_after_seconds : 60;
              return Promise.reject({ rateLimited: true, seconds: secs });
            }, function () {
              return Promise.reject({ rateLimited: true, seconds: 60 });
            });
          }
          if (res.status === 402) {
            return res.json().then(function (d) {
              var detail = (d && d.detail) ? d.detail : null;
              var msg = (typeof detail === "string") ? detail : "Monthly message quota reached. Please upgrade your plan or wait for the quota to reset.";
              return Promise.reject({ quotaExceeded: true, message: msg });
            }, function () {
              return Promise.reject({ quotaExceeded: true, message: "Monthly message quota reached." });
            });
          }
          if (res.status === 409) {
            return Promise.reject({ message: "A previous message is still being processed. Please wait a moment." });
          }
          if (!res.ok || !res.body) throw new Error("unavailable");
          return res;
        })
        .then(function (res) {
          var reader = res.body.getReader();
          var decoder = new TextDecoder();
          var buffer = "", fullAnswer = "", pendingTokens = "", lastMessageId = null;
          var rafPending = false, botParts = null, lowConfidence = false;

          function flushTokens() {
            rafPending = false;
            if (!pendingTokens) return;
            fullAnswer += pendingTokens; pendingTokens = "";
            if (!botParts) {
              if (typingParts && typingParts.wrap && typingParts.wrap.parentNode) {
                typingParts.bubble.innerHTML = "";
                typingParts.bubble.classList.add("streaming");
                typingParts.tsEl.textContent = formatTime(Date.now());
                botParts = typingParts;
              } else {
                removeTypingIndicator();
                botParts = appendMessage("bot", "", false);
                if (botParts) botParts.bubble.classList.add("streaming");
              }
            }
            if (botParts) renderText(botParts.bubble, fullAnswer);
            if (_chunk) { try { _chunk(fullAnswer); } catch (_) {} }
            smartScroll();
          }

          function pump() {
            return reader.read().then(function (r) {
              if (r.done) {
                if (pendingTokens) { fullAnswer += pendingTokens; pendingTokens = ""; }
                if (!botParts) {
                  if (typingParts && typingParts.wrap && typingParts.wrap.parentNode) {
                    typingParts.bubble.innerHTML = "";
                    botParts = typingParts;
                  } else {
                    removeTypingIndicator();
                    botParts = appendMessage("bot", "", false);
                  }
                }
                if (botParts) {
                  botParts.bubble.classList.remove("streaming");
                  if (fullAnswer) renderText(botParts.bubble, fullAnswer);
                  botParts.tsEl.textContent = formatTime(Date.now());
                  addCopyButton(botParts);
                  addSpeakButton(botParts);
                  if (lastMessageId) addFeedbackButtons(botParts, lastMessageId);
                }
                if (_ans) { try { _ans(fullAnswer || ""); } catch (_) {} }
                if (inputEl) { inputEl.disabled = false; if (!_voiceCallActive) inputEl.focus(); }
                if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
                if (lowConfidence) showHandoffPrompt();
                return;
              }
              buffer += decoder.decode(r.value, { stream: true });
              var lines = buffer.split("\n"); buffer = lines.pop();
              lines.forEach(function (line) {
                if (!line.startsWith("data: ")) return;
                try {
                  var evt = JSON.parse(line.slice(6));
                  if (evt.type === "token") {
                    // First real token — clear any tool-status line that was showing
                    if (toolStatusEl) { toolStatusEl.remove(); toolStatusEl = null; }
                    pendingTokens += evt.content;
                    if (!rafPending) { rafPending = true; requestAnimationFrame(flushTokens); }
                  } else if (evt.type === "tool_call") {
                    // Show a small status line inside the bot bubble while the tool runs
                    if (!botParts) { botParts = typingParts || appendMessage("bot", "", false); }
                    if (botParts) {
                      if (!toolStatusEl) {
                        toolStatusEl = document.createElement("div");
                        toolStatusEl.className = "botgpt-tool-status";
                        botParts.bubble.appendChild(toolStatusEl);
                      }
                      var toolLabel = (evt.name || "tool").replace(/_/g, " ");
                      toolStatusEl.textContent = "⚙ Calling " + toolLabel + "…";
                      if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
                    }
                  } else if (evt.type === "tool_result") {
                    if (toolStatusEl) {
                      var ok = evt.status === "ok";
                      toolStatusEl.textContent = (ok ? "✓ " : "✗ ") + (evt.name || "tool").replace(/_/g, " ") + " (" + evt.latency_ms + "ms)";
                      toolStatusEl.style.color = ok ? "var(--botgpt-success, #16a34a)" : "var(--botgpt-error, #dc2626)";
                    }
                  } else if (evt.type === "confirm_required") {
                    // Render a confirmation card — user must approve/deny before the agent continues
                    if (!botParts) { botParts = typingParts || appendMessage("bot", "", false); }
                    if (botParts) {
                      if (toolStatusEl) { toolStatusEl.remove(); toolStatusEl = null; }
                      var actionLabel = String(evt.name || "action").replace(/_/g, " ");
                      var card = document.createElement("div");
                      card.className = "botgpt-confirm-card";
                      // Build the card with createElement + textContent — never
                      // splice tool-call name/args into HTML. Both fields come
                      // from a server SSE stream that ultimately reflects model
                      // output, which is untrusted.
                      var titleEl = document.createElement("p");
                      titleEl.className = "botgpt-confirm-title";
                      titleEl.textContent = "Confirm: " + actionLabel;
                      var argsEl = document.createElement("p");
                      argsEl.className = "botgpt-confirm-args";
                      try { argsEl.textContent = JSON.stringify(evt.arguments || {}); }
                      catch (_) { argsEl.textContent = "{}"; }
                      var btnRow = document.createElement("div");
                      btnRow.className = "botgpt-confirm-buttons";
                      var approveBtn = document.createElement("button");
                      approveBtn.className = "botgpt-confirm-approve";
                      approveBtn.type = "button";
                      approveBtn.textContent = "Approve";
                      var denyBtn = document.createElement("button");
                      denyBtn.className = "botgpt-confirm-deny";
                      denyBtn.type = "button";
                      denyBtn.textContent = "Deny";
                      btnRow.appendChild(approveBtn);
                      btnRow.appendChild(denyBtn);
                      card.appendChild(titleEl);
                      card.appendChild(argsEl);
                      card.appendChild(btnRow);
                      botParts.bubble.appendChild(card);
                      var ptid = evt.pending_turn_id;
                      approveBtn.addEventListener("click", function () {
                        card.remove();
                        sendMessage(null, { pending_turn_id: ptid, approved: true });
                      });
                      denyBtn.addEventListener("click", function () {
                        card.remove();
                        sendMessage(null, { pending_turn_id: ptid, approved: false });
                      });
                      if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
                    }
                  } else if (evt.type === "pending") {
                    pendingTurnId = evt.pending_turn_id || null;
                  } else if (evt.type === "session_id") {
                    sessionId = evt.content;
                    try { localStorage.setItem("botgpt_session_" + projectId, sessionId); } catch (_) {}
                  } else if (evt.type === "message_id") {
                    lastMessageId = evt.content;
                  } else if (evt.type === "done") {
                    if (evt.session_id) { sessionId = evt.session_id; try { localStorage.setItem("botgpt_session_" + projectId, sessionId); } catch (_) {} }
                    if (evt.low_confidence) lowConfidence = true;
                    // Operator-configured trigger matched on the backend.
                    // Reuse the same flag that the low-confidence path uses
                    // so showHandoffPrompt() fires after the bubble renders.
                    if (evt.handoff) lowConfidence = true;
                    // Bug 1: quota just hit zero (or was already exhausted
                    // and this was the static-reply turn). Flip the widget
                    // to Offline so the visitor can see the bot is down.
                    if (evt.quota_exhausted) setBotStatus("offline");
                    if (toolStatusEl) { toolStatusEl.remove(); toolStatusEl = null; }
                  } else if (evt.type === "error") {
                    if (!botParts) { botParts = typingParts || appendMessage("bot", "", false); }
                    if (botParts) { botParts.bubble.classList.remove("streaming"); botParts.bubble.classList.add("error-msg"); botParts.bubble.innerHTML = ""; botParts.bubble.textContent = evt.content || "Something went wrong."; }
                    if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
                  }
                } catch (_) {}
              });
              return pump();
            });
          }

          pump().catch(function () {
            if (inputEl) inputEl.disabled = false;
            if (botParts) {
              botParts.bubble.classList.remove("streaming");
              if (!fullAnswer) { botParts.bubble.classList.add("error-msg"); botParts.bubble.textContent = "Something went wrong. Please try again."; }
            } else {
              removeTypingIndicator();
              appendMessage("bot", "Something went wrong. Please try again.", false);
            }
          });
        })
        .catch(function (err) {
          if (err && err.rateLimited) {
            removeTypingIndicator();
            if (inputEl) inputEl.disabled = false;
            appendMessage("bot", "You’ve sent a lot of messages — please wait " + err.seconds + " seconds.", false);
            if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
            return;
          }
          if (err && err.quotaExceeded) {
            removeTypingIndicator();
            if (inputEl) inputEl.disabled = false;
            appendMessage("bot", err.message || "Monthly message quota reached.", false);
            if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
            return;
          }
          if (err && err.message && !err.unavailable) {
            removeTypingIndicator();
            if (inputEl) inputEl.disabled = false;
            appendMessage("bot", err.message, false);
            if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
            return;
          }
          _sendNonStreaming(body, typingParts, _ans);
        });
    } else {
      _sendNonStreaming(body, typingParts, _ans);
    }
  }

  function _sendNonStreaming(body, existingTypingParts, onAnswer) {
    if (!existingTypingParts) appendMessage("bot", null, true);
    fetch(apiBase + "/api/widget/query", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-BotPlexus-Project-Id": String(projectId || ""),
      },
      body: JSON.stringify(body),
    })
      .then(function (res) {
        return res.text().then(function (text) {
          var data = null; try { data = text ? JSON.parse(text) : null; } catch (_) {}
          if (!res.ok) throw new Error((data && data.detail) ? String(data.detail) : (res.statusText || "Request failed"));
          return data || {};
        });
      })
      .then(function (data) {
        removeTypingIndicator();
        var answer = (data && data.answer) ? data.answer : "Sorry, I couldn't get an answer.";
        if (data && data.session_id) { sessionId = data.session_id; try { localStorage.setItem("botgpt_session_" + projectId, sessionId); } catch (_) {} }
        messages.push({ role: "bot", content: answer });
        var botParts = appendMessage("bot", answer, false);
        if (botParts) {
          addCopyButton(botParts);
          addSpeakButton(botParts);
          if (data && data.message_id) addFeedbackButtons(botParts, data.message_id);
        }
        if (onAnswer) { try { onAnswer(answer); } catch (_) {} }
        if (data && data.low_confidence) showHandoffPrompt();
        // Bug 1: non-streaming quota signal — mirror the SSE done.quota_exhausted path.
        if (data && data.quota_exhausted) setBotStatus("offline");
      })
      .catch(function (err) {
        if (onAnswer) { try { onAnswer(null); } catch (_) {} }
        removeTypingIndicator();
        var errParts = appendMessage("bot", (err && err.message) ? err.message : "Something went wrong.", false);
        if (errParts) errParts.bubble.classList.add("error-msg");
      })
      .finally(function () { if (inputEl) { inputEl.disabled = false; if (!_voiceCallActive) inputEl.focus(); } });
  }

  // ── Starter questions ────────────────────────────────────────────────────────
  // Rendered into the pinned bar just above the input (NOT in the messages
  // scroll area). One pill button per question, stacked one-per-row,
  // styled in the project's theme color.
  function renderStarterQuestions() {
    if (!startersEl || starterQuestionsShown) return;
    var qs = config.starter_questions;
    if (!qs || !qs.length) return;
    starterQuestionsShown = true;
    // Clear any leftover content (e.g. from a previous open/close cycle).
    while (startersEl.firstChild) startersEl.removeChild(startersEl.firstChild);
    // Render every configured starter — the bar has max-height:40vh +
    // overflow-y:auto (see .botgpt-starters CSS), so long lists scroll
    // rather than push the input off-screen. Previously hard-capped at 4.
    qs.forEach(function (q) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "botgpt-starter-btn";
      b.textContent = q;
      b.addEventListener("click", function () {
        sendMessage(q);
      });
      startersEl.appendChild(b);
    });
  }

  // Hide the starter bar once the user has interacted (avoid clutter once
  // a real conversation is underway). The bar can be re-shown on a fresh
  // session via renderStarterQuestions if we ever reset.
  function hideStarterQuestions() {
    if (!startersEl) return;
    while (startersEl.firstChild) startersEl.removeChild(startersEl.firstChild);
  }

  // ── Voice input (Web Speech API) ──────────────────────────────────────────
  // Map widget UI language → BCP-47 locale tag for SpeechRecognition.
  // Falls back to en-US for languages without a sensible default mapping.
  var _SPEECH_LOCALE = {
    en: "en-US", es: "es-ES", fr: "fr-FR", de: "de-DE", pt: "pt-PT",
    it: "it-IT", nl: "nl-NL", hi: "hi-IN", ja: "ja-JP", zh: "zh-CN",
    ar: "ar-SA", ru: "ru-RU",
  };

  // Set ``window.BOTGPT_DEBUG_VOICE = true`` in DevTools to log timing.
  function _vlog() {
    if (!window.BOTGPT_DEBUG_VOICE) return;
    try {
      var args = Array.prototype.slice.call(arguments);
      args.unshift("[voice " + (performance.now() | 0) + "ms]");
      console.log.apply(console, args);
    } catch (_) {}
  }

  function setupSpeechRecognition(button, textarea, SpeechRec) {
    // ── Single, pre-built recognition instance ──────────────────────────
    // Creating a new SpeechRecognition on every click adds ~50-150ms of
    // object-graph setup on Chrome. We build it once and reuse it.
    var rec = null;
    try {
      rec = new SpeechRec();
      rec.lang = _SPEECH_LOCALE[lang] || _SPEECH_LOCALE.en;
      // continuous=false: Chrome/Edge stream interim results word-by-word in
      // single-utterance mode and natively auto-stop on silence (~1-2s). With
      // continuous=true many Chromium builds buffer interim results until the
      // utterance boundary, which made the textarea look like it only filled
      // in after the user stopped speaking.
      rec.continuous = false;
      rec.interimResults = true;
      rec.maxAlternatives = 1;
    } catch (_) {
      return;
    }

    var listening = false;
    var baseText = "";
    var finalised = "";
    var userStopped = false;
    var permissionPrewarmed = false;

    // ── Pre-warm the audio pipeline on first click ──────────────────────
    // Calling getUserMedia BEFORE SpeechRecognition.start() lets the
    // browser open the audio device + permission earlier. We immediately
    // release the stream — SpeechRecognition opens its own — but the OS
    // mic device is now warm, shaving ~100-300ms off the first utterance.
    function prewarm() {
      if (permissionPrewarmed) return;
      permissionPrewarmed = true;
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
      navigator.mediaDevices.getUserMedia({ audio: true })
        .then(function (stream) {
          _vlog("prewarm: got stream");
          // Release immediately; SpeechRecognition will reopen.
          stream.getTracks().forEach(function (t) { try { t.stop(); } catch (_) {} });
        })
        .catch(function () { /* permission denied is fine — speech.start will re-prompt */ });
    }

    rec.addEventListener("audiostart", function () { _vlog("audiostart"); });
    rec.addEventListener("speechstart", function () { _vlog("speechstart — first audio captured"); });

    // Throttle the auto-resize input event to ~1 per animation frame. Browsers
    // can fire `result` 10–20× per second during live transcription and we
    // don't want layout thrash to starve the recognition loop.
    var resizeQueued = false;
    function queueResize() {
      if (resizeQueued) return;
      resizeQueued = true;
      var raf = window.requestAnimationFrame || function (cb) { return setTimeout(cb, 16); };
      raf(function () {
        resizeQueued = false;
        try { textarea.dispatchEvent(new Event("input")); } catch (_) {}
      });
    }

    rec.addEventListener("result", function (ev) {
      var newlyFinal = "";
      var interim = "";
      for (var i = ev.resultIndex; i < ev.results.length; i++) {
        var r = ev.results[i];
        if (r.isFinal) newlyFinal += r[0].transcript;
        else interim += r[0].transcript;
      }
      if (newlyFinal) finalised += newlyFinal;
      textarea.value = baseText + (baseText ? " " : "") + finalised + interim;
      // rAF-throttled input event so the textarea grows in lockstep with the
      // live transcript instead of waiting until stop().
      queueResize();
      _vlog("result: +final=" + JSON.stringify(newlyFinal) + " interim=" + JSON.stringify(interim));
    });

    rec.addEventListener("error", function (ev) {
      if (ev.error !== "no-speech" && ev.error !== "aborted") {
        _vlog("error:", ev.error);
      }
      if (ev.error === "not-allowed" || ev.error === "audio-capture" || ev.error === "service-not-allowed") {
        stop();
      }
    });

    rec.addEventListener("end", function () {
      _vlog("end (userStopped=" + userStopped + ")");
      // If the user tapped the mic to stop, finalize. Otherwise the browser
      // ended the session because of a brief pause — relaunch it so the mic
      // keeps listening continuously until the user actually stops. Fixes the
      // mic cutting off mid-sentence every time the speaker pauses.
      if (userStopped) { stop(); return; }
      try {
        rec.start();
        _vlog("auto-restarted after silence");
      } catch (_) {
        stop();
      }
    });

    function start() {
      baseText = (textarea.value || "").trimEnd();
      finalised = "";
      userStopped = false;
      prewarm();
      try {
        var t0 = performance.now();
        rec.start();
        _vlog("rec.start() invoked (" + ((performance.now() - t0) | 0) + "ms inline)");
        listening = true;
        button.classList.add("listening");
        button.setAttribute("aria-label", t("mic_stop") || "Stop voice input");
        button.setAttribute("title", t("mic_stop") || "Stop voice input");
      } catch (e) {
        // Already listening, or permission denied synchronously.
        _vlog("start threw:", e && e.message);
        stop();
      }
    }

    function stop() {
      userStopped = true;
      try { rec.stop(); } catch (_) {}
      listening = false;
      button.classList.remove("listening");
      button.setAttribute("aria-label", t("mic_start") || "Start voice input");
      button.setAttribute("title", t("mic_start") || "Start voice input");
      // Now that streaming is done, run the auto-resize hook ONCE so the
      // textarea grows to fit the captured speech.
      try { textarea.dispatchEvent(new Event("input")); textarea.focus(); } catch (_) {}
    }

    button.addEventListener("click", function (e) {
      e.preventDefault();
      if (listening) stop(); else start();
    });

    // Stop dictation if the widget closes mid-listen.
    window.addEventListener("botgpt:closed", function () { if (listening) stop(); });
  }

  function renderWelcome() {
    if (!messagesEl) return;
    if (config.welcome_message && messagesEl.children.length === 0)
      appendMessage("bot", config.welcome_message, false);
    renderStarterQuestions();
  }

  // ── Voice call controller ─────────────────────────────────────────────────
  // Press-to-talk voice conversation, built on the shared brain: the browser
  // transcribes speech (Web Speech API) -> sendMessage() runs it through the
  // normal query pipeline -> the answer is spoken back via /api/widget/tts.
  // Turn-based on purpose (the "real-time, interruptible" experience is the
  // ElevenLabs tier). Refs are the DOM nodes built in createPanel.
  function setupCallMode(refs) {
    var SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    var hasSpeechRec = !!SpeechRec;
    var canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
    if (!hasSpeechRec && !canRecord) return;

    // TEMP diagnostics — visible in the browser console AND on the call screen
    // (so it can be read on a phone where there's no console).
    var _vcLog = [];
    function _vc() {
      var args = [].slice.call(arguments);
      try { console.warn.apply(console, ["[bp-voice]"].concat(args)); } catch (_) {}
      try {
        _vcLog.push(args.join(" "));
        if (_vcLog.length > 7) _vcLog.shift();
        if (refs && refs.debugEl) refs.debugEl.textContent = _vcLog.join("\n");
      } catch (_) {}
    }

    var active = false;     // call screen open
    var state = "idle";     // idle | ready | listening | thinking | speaking
    var rec = null;
    var mediaStream = null, mediaRec = null, chunks = [];
    // ONE reused <audio> element. The spoken reply plays several async hops
    // after the user's tap, so browsers (Safari/iOS especially) would block it
    // as autoplay. We "unlock" this element inside the tap gesture by playing a
    // silent clip once; every later play() on the same element is then allowed.
    var callAudio = new Audio();
    callAudio.setAttribute("playsinline", "");   // iOS: don't force fullscreen
    var curUrl = null;
    // Streaming speech queue — synthesize + play the answer sentence-by-sentence
    // as it streams, so the caller hears the first sentence within ~1s instead
    // of after the whole answer + one big synthesis.
    var spokenLen = 0;      // chars of the answer already turned into sentences
    var streamDone = false; // final answer received this turn
    var ttsQ = [];          // queue of promises -> object URL (or null on fail)
    var playing = false;    // an audio clip is currently playing
    // 50ms real silent WAV (not 0-length — iOS needs the primer to actually
    // start to unlock the element for later programmatic play()).
    var SILENT_WAV = "data:audio/wav;base64,UklGRkQDAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YSADAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==";

    // Re-primed on every tap (a user gesture). Kept idempotent-ish and cheap so
    // the reply-audio element stays playable even on strict autoplay policies.
    function unlockAudio() {
      try {
        callAudio.src = SILENT_WAV;
        var p = callAudio.play();
        if (p && p.catch) p.catch(function () {});
      } catch (_) {}
    }

    function setState(s) {
      state = s;
      refs.orb.classList.remove("listening", "speaking", "thinking");
      if (s === "listening") {
        refs.orb.classList.add("listening");
        refs.statusEl.textContent = "Listening…";
        refs.talkBtn.disabled = false;
      } else if (s === "thinking") {
        refs.orb.classList.add("thinking");
        refs.statusEl.textContent = "Thinking…";
        refs.talkBtn.disabled = true;
      } else if (s === "speaking") {
        refs.orb.classList.add("speaking");
        refs.statusEl.textContent = "Speaking…";
        refs.talkBtn.disabled = false;
      } else { // ready
        refs.statusEl.textContent = "Tap to speak";
        refs.talkBtn.disabled = false;
      }
    }


    function buildRec() {
      var r = new SpeechRec();
      try { r.lang = _SPEECH_LOCALE[lang] || _SPEECH_LOCALE.en; } catch (_) {}
      r.continuous = false;      // native auto-stop on ~1-2s silence
      r.interimResults = true;
      r.maxAlternatives = 1;
      var finalText = "";
      r.addEventListener("result", function (ev) {
        var interim = "";
        for (var i = ev.resultIndex; i < ev.results.length; i++) {
          var res = ev.results[i];
          if (res.isFinal) finalText += res[0].transcript;
          else interim += res[0].transcript;
        }
        refs.captionEl.textContent = (finalText + interim) || "";
      });
      r.addEventListener("end", function () {
        if (!active || state !== "listening") return;
        var text = (finalText || "").trim();
        if (text) handleUtterance(text);
        else setState("ready");
      });
      r.addEventListener("error", function (ev) {
        if (!active) return;
        _vc("speech error:", ev.error);
        if (ev.error === "not-allowed" || ev.error === "service-not-allowed") {
          refs.captionEl.textContent = "Microphone access is blocked. Allow it in your browser, then try again.";
          setState("ready");
        } else if (state === "listening" && ev.error !== "aborted" && ev.error !== "no-speech") {
          setState("ready");
        }
      });
      return r;
    }

    function startListening() {
      resetSpeech();   // stop any playback + clear the pending TTS queue (barge-in)
      refs.captionEl.textContent = "";
      _vc(hasSpeechRec ? "listening (speech api)" : "listening (recorder)");
      if (hasSpeechRec) {
        rec = buildRec();
        try { rec.start(); setState("listening"); } catch (_) { setState("ready"); }
      } else {
        startRecording();
      }
    }

    function stopListening() {
      if (hasSpeechRec) { if (rec) { try { rec.stop(); } catch (_) {} } }
      else { stopRecording(); }
    }

    // ── MediaRecorder path (browsers without the speech API, e.g. Firefox) ──
    // Record until the user taps again, then transcribe server-side (Whisper).
    function startRecording() {
      navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
        if (!active) { stream.getTracks().forEach(function (t) { try { t.stop(); } catch (_) {} }); return; }
        mediaStream = stream;
        chunks = [];
        try { mediaRec = new MediaRecorder(stream); } catch (_) { mediaRec = new MediaRecorder(stream); }
        mediaRec.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
        mediaRec.onstop = function () {
          if (mediaStream) { mediaStream.getTracks().forEach(function (t) { try { t.stop(); } catch (_) {} }); mediaStream = null; }
          var type = (mediaRec && mediaRec.mimeType) || "audio/webm";
          var blob = new Blob(chunks, { type: type });
          chunks = [];
          if (!active || !blob.size) { setState("ready"); return; }
          transcribeBlob(blob, type);
        };
        mediaRec.start();
        setState("listening");
        // No native silence auto-stop here, so tell the user how to send.
        refs.statusEl.textContent = "Listening… tap to send";
      }).catch(function () {
        refs.captionEl.textContent = "Microphone access is blocked. Allow it in your browser, then try again.";
        setState("ready");
      });
    }

    function stopRecording() {
      if (mediaRec && mediaRec.state !== "inactive") { try { mediaRec.stop(); } catch (_) {} }
    }

    function transcribeBlob(blob, type) {
      setState("thinking");
      var ext = type.indexOf("ogg") >= 0 ? "ogg"
              : type.indexOf("mp4") >= 0 ? "mp4"
              : type.indexOf("wav") >= 0 ? "wav"
              : type.indexOf("mpeg") >= 0 ? "mp3" : "webm";
      var fd = new FormData();
      fd.append("project_id", String(projectId || ""));
      fd.append("audio", blob, "speech." + ext);
      fetch(apiBase + "/api/widget/stt", { method: "POST", body: fd })
        .then(function (r) { if (!r.ok) throw new Error("stt " + r.status); return r.json(); })
        .then(function (d) {
          if (!active) return;
          var text = (d && d.text ? d.text : "").trim();
          if (text) handleUtterance(text);
          else { refs.captionEl.textContent = "Didn't catch that — try again."; setState("ready"); }
        })
        .catch(function () { if (active) setState("ready"); });
    }

    function handleUtterance(text) {
      _vc("heard:", text);
      refs.captionEl.textContent = "“" + text + "”";
      setState("thinking");
      resetSpeech();
      // Safety net: if nothing ever gets synthesized (turn errors on a path
      // that skips the callbacks), don't sit on "Thinking…" forever.
      var guard = setTimeout(function () {
        if (active && state === "thinking") setState("ready");
      }, 25000);
      sendMessage(text,
        function (answer) {           // final answer
          _vc("final answer:", (answer || "").slice(0, 60));
          clearTimeout(guard);
          if (!active) return;
          if (answer) {
            refs.captionEl.textContent = answer.length > 240 ? answer.slice(0, 240) + "…" : answer;
            feedAnswer(answer, true);
          } else {
            streamDone = true;
            drainSpeech();            // returns to "ready" if nothing queued
          }
        },
        function (soFar) {            // streaming chunk
          clearTimeout(guard);
          if (!active) return;
          refs.captionEl.textContent = soFar.length > 240 ? soFar.slice(0, 240) + "…" : soFar;
          feedAnswer(soFar, false);
        }
      );
    }

    // Reset the per-turn speech queue (also used to interrupt / barge-in).
    function resetSpeech() {
      spokenLen = 0; streamDone = false; playing = false;
      // Revoke any URLs the (possibly still in-flight) queued fetches produce.
      ttsQ.forEach(function (pr) {
        if (pr && pr.then) pr.then(function (u) { if (u) { try { URL.revokeObjectURL(u); } catch (_) {} } }, function () {});
      });
      ttsQ = [];
      try { callAudio.pause(); } catch (_) {}
      if (curUrl) { try { URL.revokeObjectURL(curUrl); } catch (_) {} curUrl = null; }
    }

    function synthSentence(sentence) {
      _vc("tts fetch:", String(sentence).slice(0, 40));
      return fetch(apiBase + "/api/widget/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: projectId, text: String(sentence).slice(0, 4000), voice: config.voice }),
      }).then(function (r) {
        if (!r.ok) throw new Error("tts " + r.status);
        return r.blob();
      }).then(function (blob) { _vc("tts ok, bytes:", blob.size); return URL.createObjectURL(blob); })
        .catch(function (e) { _vc("tts FAILED:", e && e.message); return null; });   // failed sentence is skipped
    }

    function enqueueSentence(sentence) {
      if (!sentence) return;
      ttsQ.push(synthSentence(sentence));   // start synthesis immediately (overlap)
      drainSpeech();
    }

    // Pull complete sentences out of the growing answer and queue each for TTS.
    function feedAnswer(soFar, isFinal) {
      if (!active) return;
      var pending = soFar.slice(spokenLen);
      var re = /[\s\S]*?[.!?\n]+/g;   // minimal run ending at sentence punctuation
      var m, consumed = 0;
      while ((m = re.exec(pending)) !== null) {
        var s = m[0].trim();
        if (s) enqueueSentence(s);
        consumed = re.lastIndex;
      }
      spokenLen += consumed;
      if (isFinal) {
        var rest = soFar.slice(spokenLen).trim();   // trailing text w/o punctuation
        if (rest) { enqueueSentence(rest); }
        spokenLen = soFar.length;
        streamDone = true;
        drainSpeech();
      }
    }

    function drainSpeech() {
      if (playing) return;
      if (ttsQ.length === 0) {
        if (streamDone && active && state !== "listening") setState("ready");
        return;
      }
      playing = true;
      ttsQ.shift().then(function (url) {
        if (!active) { if (url) { try { URL.revokeObjectURL(url); } catch (_) {} } playing = false; return; }
        if (!url) { _vc("skip (no audio url)"); playing = false; drainSpeech(); return; }   // skipped
        if (state !== "speaking") setState("speaking");
        if (curUrl) { try { URL.revokeObjectURL(curUrl); } catch (_) {} }
        curUrl = url;
        callAudio.onended = function () { _vc("clip ended"); playing = false; drainSpeech(); };
        callAudio.onerror = function (e) { _vc("audio element error", e && e.message); playing = false; drainSpeech(); };
        callAudio.src = url;
        _vc("play() ...");
        var p = callAudio.play();
        if (p && p.then) {
          p.then(function () { _vc("play() OK — audio should be audible"); })
           .catch(function (e) { _vc("play() BLOCKED:", e && e.name, e && e.message); playing = false; drainSpeech(); });
        }
      }, function () { _vc("tts promise rejected"); playing = false; drainSpeech(); });
    }

    function startCall() {
      active = true;
      _voiceCallActive = true;
      refs.screen.classList.add("active");
      refs.captionEl.textContent = isOffline
        ? "The assistant is offline right now."
        : "Tap the mic and ask your question.";
      setState("ready");
      // Pre-warm mic permission so the first utterance isn't clipped.
      if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
        navigator.mediaDevices.getUserMedia({ audio: true })
          .then(function (s) { s.getTracks().forEach(function (t) { try { t.stop(); } catch (_) {} }); })
          .catch(function () {});
      }
    }

    function endCall() {
      active = false;
      _voiceCallActive = false;
      stopListening();
      resetSpeech();
      if (mediaStream) { mediaStream.getTracks().forEach(function (t) { try { t.stop(); } catch (_) {} }); mediaStream = null; }
      refs.orb.classList.remove("listening", "speaking", "thinking");
      refs.screen.classList.remove("active");
      state = "idle";
    }
    // Expose teardown so closing the whole widget ends the call too.
    _endActiveCall = endCall;

    // Unlock audio on the button that opens the call too (it's a user gesture).
    refs.callBtn.addEventListener("click", function () { unlockAudio(); startCall(); });
    refs.backBtn.addEventListener("click", endCall);
    refs.hangupBtn.addEventListener("click", endCall);
    refs.talkBtn.addEventListener("click", function () {
      if (isOffline) return;
      // "ready" starts a turn; "speaking" barges in (interrupt + listen).
      if (state === "ready" || state === "speaking") startListening();
      else if (state === "listening") stopListening();
      // thinking: button is disabled, ignore
      // Unlock LAST: startListening()'s resetSpeech() pauses callAudio, which
      // would otherwise abort a primer started before it (leaving iOS locked).
      unlockAudio();
    });
  }

  // ── Build panel ──────────────────────────────────────────────────────────────
  function createPanel() {
    var th = (config.chat_theme && config.chat_theme !== "default") ? THEMES[config.chat_theme] : null;
    var hdrColor = config.theme_color || (th ? th.headerBg : "#6366f1");
    var panelBg  = th ? th.panelBg : "#ffffff";
    var panelTxt = th ? th.panelText : "#1f2937";

    // Voice call is offered when the operator enabled voice AND the browser can
    // capture speech — either via the built-in speech API (Chrome/Edge/Safari,
    // preferred) OR MediaRecorder+getUserMedia (Firefox etc.), which records and
    // transcribes server-side via /api/widget/stt. Only truly unsupported
    // browsers omit the call button (text mic + read-aloud still work).
    var _callSupported = !!config.voice_enabled && (
      !!(window.SpeechRecognition || window.webkitSpeechRecognition) ||
      !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder)
    );

    var wrap = document.createElement("div");
    wrap.className = "botgpt-panel hidden";
    wrap.id = "botgpt-panel";
    if (lang === "ar") wrap.setAttribute("dir", "rtl");
    wrap.style.background = panelBg;
    wrap.style.color = panelTxt;

    // Header
    var header = document.createElement("div");
    header.className = "botgpt-header";
    header.style.background = hdrColor;

    var avatar = document.createElement("div");
    avatar.className = "botgpt-avatar";
    if (config.icon_style === "custom" && config.avatar_url) {
      var avImg = document.createElement("img"); avImg.src = config.avatar_url; avImg.alt = ""; avatar.appendChild(avImg);
    } else {
      // Match the launcher button exactly: render the configured icon, not a
      // hardcoded robot. Falls back to the message icon if none is set.
      avatar.innerHTML = ICONS[config.icon_style] || ICONS.message;
    }

    var titleDiv = document.createElement("div");
    titleDiv.className = "botgpt-title";
    var titleStrong = document.createElement("strong");
    titleStrong.textContent = config.bot_name || "Assistant";
    var titleSpan = document.createElement("span");
    var onlineDot = document.createElement("span");
    onlineDot.className = "botgpt-online-dot";
    titleSpan.appendChild(onlineDot);
    var statusText = document.createElement("span");
    statusText.className = "botgpt-status-text";
    statusText.textContent = (config.bot_status === "offline") ? "Offline" : "Online";
    titleSpan.appendChild(statusText);
    titleDiv.appendChild(titleStrong);
    titleDiv.appendChild(titleSpan);

    // Maximize / restore — toggles `botgpt-maximized` on #botgpt-root so the
    // panel expands AND the launcher button hides via CSS sibling rules.
    var maxBtn = document.createElement("button");
    maxBtn.type = "button";
    maxBtn.className = "botgpt-maximize";
    maxBtn.setAttribute("aria-label", t("maximize") || "Maximize");
    maxBtn.setAttribute("title", t("maximize") || "Maximize");
    maxBtn.innerHTML = MAX_ICON_EXPAND;

    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "botgpt-close";
    closeBtn.setAttribute("aria-label", "Close");
    closeBtn.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';

    // Voice call button (top-right, before maximize/close).
    var callBtn = null;
    if (_callSupported) {
      callBtn = document.createElement("button");
      callBtn.type = "button";
      callBtn.className = "botgpt-callbtn";
      callBtn.setAttribute("aria-label", "Voice call");
      callBtn.setAttribute("title", "Voice call");
      callBtn.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/></svg>';
    }

    header.appendChild(avatar);
    header.appendChild(titleDiv);
    if (callBtn) header.appendChild(callBtn);
    header.appendChild(maxBtn);
    header.appendChild(closeBtn);

    // Messages
    var messagesDiv = document.createElement("div");
    messagesDiv.className = "botgpt-messages";
    messagesDiv.setAttribute("role", "log");

    // Starter-question bar — pinned just above the input. Filled in by
    // renderStarterQuestions() once the panel is open and config has loaded.
    var startersBar = document.createElement("div");
    startersBar.className = "botgpt-starters";

    // Form with textarea
    var form = document.createElement("form");
    form.className = "botgpt-form";
    form.style.background = panelBg;

    var textarea = document.createElement("textarea");
    textarea.className = "botgpt-input";
    textarea.placeholder = t("placeholder");
    textarea.setAttribute("autocomplete", "off");
    textarea.setAttribute("rows", "1");
    if (th) { textarea.style.background = th.inputBg; textarea.style.color = th.inputText; textarea.style.borderColor = th.inputBorder; }

    // Auto-resize textarea
    textarea.addEventListener("input", function () {
      this.style.height = "auto";
      this.style.height = Math.min(this.scrollHeight, 120) + "px";
    });

    // Enter to send, Shift+Enter for newline
    textarea.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        var q = this.value.trim();
        if (!q || this.disabled) return;
        this.value = "";
        this.style.height = "auto";
        sendMessage(q);
      }
    });

    var sendBtnEl = document.createElement("button");
    sendBtnEl.type = "submit";
    sendBtnEl.className = "botgpt-send";
    sendBtnEl.setAttribute("aria-label", t("send"));
    sendBtnEl.style.background = config.theme_color || (th ? th.userMsgBg : "#6366f1");
    sendBtnEl.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 2L11 13"/><path d="M22 2L15 22 11 13 2 9z"/></svg>';

    // ── Voice input (Web Speech API) ──────────────────────────────────────
    // Mic button only injected if SpeechRecognition is available. Currently
    // supported in Chrome, Edge, Opera, Safari (iOS 14.5+); not Firefox.
    var micBtnEl = null;
    var SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition || null;
    if (SpeechRec) {
      micBtnEl = document.createElement("button");
      micBtnEl.type = "button";
      micBtnEl.className = "botgpt-mic";
      micBtnEl.setAttribute("aria-label", t("mic_start") || "Start voice input");
      micBtnEl.setAttribute("title", t("mic_start") || "Start voice input");
      // Lucide-style microphone icon
      micBtnEl.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="11" rx="3"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/><line x1="8" y1="22" x2="16" y2="22"/></svg>';
      setupSpeechRecognition(micBtnEl, textarea, SpeechRec);
    }

    form.appendChild(textarea);
    if (micBtnEl) form.appendChild(micBtnEl);
    form.appendChild(sendBtnEl);
    wrap.appendChild(header);
    wrap.appendChild(messagesDiv);
    wrap.appendChild(startersBar);   // pinned above the form
    wrap.appendChild(form);
    if (config.show_powered_by) {
      var footer = document.createElement("div");
      footer.className = "botgpt-footer";
      // Branding is plain text — NOT a link. It must never be clickable or
      // redirect anywhere (no href / target / anchor).
      var footerLink = document.createElement("span");
      footerLink.textContent = t("powered");
      footer.appendChild(footerLink);
      wrap.appendChild(footer);
    }

    panel = wrap;
    messagesEl = messagesDiv;
    startersEl = startersBar;
    inputEl = textarea;

    closeBtn.addEventListener("click", toggle);
    maxBtn.addEventListener("click", function () {
      // Class lives on the root so a single state both maximizes the panel
      // and hides the floating launcher (which is a sibling, not a child,
      // of the panel).
      var isMax = root && root.classList.toggle("botgpt-maximized");
      maxBtn.innerHTML = isMax ? MAX_ICON_COLLAPSE : MAX_ICON_EXPAND;
      var label = isMax ? (t("minimize") || "Restore") : (t("maximize") || "Maximize");
      maxBtn.setAttribute("aria-label", label);
      maxBtn.setAttribute("title", label);
      // Refocus the input so keyboard users don't lose context after the
      // viewport reflows.
      try { if (inputEl) inputEl.focus(); } catch (_) {}
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var q = (textarea.value || "").trim();
      if (!q) return;
      textarea.value = "";
      textarea.style.height = "auto";
      sendMessage(q);
    });

    // ── Voice call screen (overlay over the whole panel) ──────────────────
    if (_callSupported && callBtn) {
      var _MIC_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="11" rx="3"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/><line x1="8" y1="22" x2="16" y2="22"/></svg>';

      var callScreen = document.createElement("div");
      callScreen.className = "botgpt-call";
      callScreen.style.background = panelBg;
      callScreen.style.color = panelTxt;

      var callTop = document.createElement("div");
      callTop.className = "botgpt-call-top";
      var callAvatar = document.createElement("div");
      callAvatar.className = "botgpt-avatar";
      if (config.icon_style === "custom" && config.avatar_url) {
        var cav = document.createElement("img"); cav.src = config.avatar_url; cav.alt = ""; callAvatar.appendChild(cav);
      } else {
        callAvatar.innerHTML = ICONS[config.icon_style] || ICONS.message;
      }
      var callTitle = document.createElement("div");
      var cName = document.createElement("strong"); cName.textContent = config.bot_name || "Assistant";
      var cSub = document.createElement("small"); cSub.textContent = "Voice call";
      callTitle.appendChild(cName); callTitle.appendChild(cSub);
      var callBack = document.createElement("button");
      callBack.type = "button"; callBack.className = "botgpt-call-back";
      callBack.setAttribute("aria-label", "Back to chat"); callBack.setAttribute("title", "Back to chat");
      callBack.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M15 18l-6-6 6-6"/></svg>';
      callTop.appendChild(callAvatar); callTop.appendChild(callTitle); callTop.appendChild(callBack);

      var callBody = document.createElement("div");
      callBody.className = "botgpt-call-body";
      var orb = document.createElement("div");
      orb.className = "botgpt-call-orb";
      orb.style.background = hdrColor;
      orb.innerHTML = _MIC_SVG;
      var statusEl = document.createElement("div");
      statusEl.className = "botgpt-call-status";
      statusEl.textContent = "Tap to speak";
      var captionEl = document.createElement("div");
      captionEl.className = "botgpt-call-caption";
      // TEMP on-screen diagnostics (readable on a phone).
      var debugEl = document.createElement("div");
      debugEl.className = "botgpt-call-debug";
      debugEl.style.cssText = "white-space:pre-wrap;font-size:10px;line-height:1.4;opacity:.65;margin-top:10px;max-height:110px;overflow:auto;font-family:monospace;text-align:left;width:100%;";
      callBody.appendChild(orb); callBody.appendChild(statusEl); callBody.appendChild(captionEl); callBody.appendChild(debugEl);

      var callControls = document.createElement("div");
      callControls.className = "botgpt-call-controls";
      var talkBtn = document.createElement("button");
      talkBtn.type = "button"; talkBtn.className = "botgpt-call-talk";
      talkBtn.style.background = hdrColor;
      talkBtn.setAttribute("aria-label", "Talk"); talkBtn.setAttribute("title", "Talk");
      talkBtn.innerHTML = _MIC_SVG;
      var hangupBtn = document.createElement("button");
      hangupBtn.type = "button"; hangupBtn.className = "botgpt-call-hangup";
      hangupBtn.setAttribute("aria-label", "End call"); hangupBtn.setAttribute("title", "End call");
      hangupBtn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.68 13.31a16 16 0 0 0 3.41 2.6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.42 19.42 0 0 1-3.33-2.67m-2.67-3.34a19.79 19.79 0 0 1-3.07-8.63A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91"/><line x1="23" y1="1" x2="1" y2="23"/></svg>';
      callControls.appendChild(talkBtn); callControls.appendChild(hangupBtn);

      callScreen.appendChild(callTop);
      callScreen.appendChild(callBody);
      callScreen.appendChild(callControls);
      wrap.appendChild(callScreen);

      setupCallMode({
        callBtn: callBtn, screen: callScreen, orb: orb, statusEl: statusEl,
        captionEl: captionEl, debugEl: debugEl, talkBtn: talkBtn, hangupBtn: hangupBtn, backBtn: callBack,
      });
    }

    return wrap;
  }

  // ── Apply config ─────────────────────────────────────────────────────────────
  function applyConfig() {
    lang = config.language || "en";
    injectDynamicStyles();
    if (btn) {
      if (config.icon_style === "custom" && config.avatar_url) {
        btn.innerHTML = ""; var bImg = document.createElement("img"); bImg.src = config.avatar_url; bImg.alt = ""; btn.appendChild(bImg);
      } else { btn.innerHTML = ICONS[config.icon_style] || ICONS.message; }
    }
    if (btnWrap) {
      var lbl = btnWrap.querySelector(".botgpt-name-label");
      if (!lbl && config.bot_name) { lbl = document.createElement("div"); lbl.className = "botgpt-name-label"; btnWrap.appendChild(lbl); }
      if (lbl) lbl.textContent = config.bot_name || "";
    }
    if (panel) {
      var titleStrongEl = panel.querySelector(".botgpt-title strong");
      if (titleStrongEl) titleStrongEl.textContent = config.bot_name || "Assistant";
      var hdrAvatar = panel.querySelector(".botgpt-avatar");
      if (hdrAvatar) {
        if (config.icon_style === "custom" && config.avatar_url) {
          hdrAvatar.innerHTML = ""; var avImg2 = document.createElement("img"); avImg2.src = config.avatar_url; avImg2.alt = ""; hdrAvatar.appendChild(avImg2);
        } else {
          hdrAvatar.innerHTML = ICONS[config.icon_style] || ICONS.message;
        }
      }
      if (inputEl) inputEl.placeholder = t("placeholder");
      if (lang === "ar") panel.setAttribute("dir", "rtl");
      else panel.removeAttribute("dir");
    }
  }

  // ── Toggle ───────────────────────────────────────────────────────────────────
  function toggle() {
    if (open) {
      open = false;
      // Tear down any live voice call so audio/mic don't keep running hidden.
      if (_endActiveCall) { try { _endActiveCall(); } catch (_) {} }
      // Exit the maximized state on close so the floating launcher button
      // reappears in its original position (instead of staying hidden) and
      // the panel returns to its embedded size for the next open.
      if (root && root.classList.contains("botgpt-maximized")) {
        root.classList.remove("botgpt-maximized");
        var mb = panel && panel.querySelector(".botgpt-maximize");
        if (mb) {
          mb.innerHTML = MAX_ICON_EXPAND;
          var lbl = t("maximize") || "Maximize";
          mb.setAttribute("aria-label", lbl);
          mb.setAttribute("title", lbl);
        }
      }
      if (panel) {
        panel.classList.remove("animating-in");
        panel.classList.add("animating-out");
        setTimeout(function () { panel.classList.add("hidden"); panel.classList.remove("animating-out"); }, 200);
      }
      // Spec fix: re-show the floating launcher button when the chat closes.
      // The CSS rule that hides it is scoped to this class on root.
      if (root) root.classList.remove("botgpt-panel-open");
    } else {
      loadConfig(function () {
        applyConfig(); open = true;
        if (panel) {
          panel.classList.remove("hidden", "animating-out");
          void panel.offsetWidth;
          panel.classList.add("animating-in");
          renderWelcome();
          if (inputEl) inputEl.focus();
        }
        // Spec fix: mark root as "panel-open" so the @media (max-width:768px)
        // CSS rule hides the floating launcher behind the now-fullscreen chat.
        if (root) root.classList.add("botgpt-panel-open");
      });
    }
  }

  // ── Load config ──────────────────────────────────────────────────────────────
  var CFG_CACHE_KEY = "botgpt_cfg_" + (projectId || "");
  // Apply a config payload (from the server, or the last-known-good cache)
  // onto the live `config` object and (re)inject any custom CSS.
  function applyConfigData(data) {
        if (data) {
          config.bot_name        = data.bot_name        || "Assistant";
          config.avatar_url      = data.avatar_url      || "";
          config.theme_color     = data.theme_color     || config.theme_color;
          config.welcome_message = data.welcome_message || config.welcome_message;
          config.icon_style      = data.icon_style      || config.icon_style;
          config.icon_glow       = !!data.icon_glow;
          config.chat_theme      = data.chat_theme      || config.chat_theme;
          config.button_shape    = data.button_shape    || config.button_shape;
          config.button_size     = data.button_size     || config.button_size;
          config.user_msg_color  = data.user_msg_color  || "";
          config.bot_msg_color   = data.bot_msg_color   || "";
          config.bg_color        = data.bg_color        || "";
          config.text_color      = data.text_color      || "";
          config.input_bg_color  = data.input_bg_color  || "";
          config.ui_accent_color = data.ui_accent_color || "";
          config.language        = data.language        || "en";
          config.starter_questions = Array.isArray(data.starter_questions) ? data.starter_questions : [];
          config.allow_streaming   = data.allow_streaming  !== false;
          config.show_powered_by   = data.show_powered_by  !== false;
          config.themes_available  = data.themes_available || "limited";
          config.custom_css        = data.custom_css       || "";
          // Default OFF on any missing / non-boolean value. Server is the
          // single source of truth — it already ANDs plan + toggle + triggers.
          config.handoff_available = data.handoff_available === true;
          // Voice agent (read-aloud). Server ANDs enabled + embed_in_widget,
          // so a single true here means "show the speaker control".
          config.voice_enabled     = data.voice_enabled === true;
          config.voice             = data.voice || "alloy";
          // Bug 1: bot_status drives the Online/Offline indicator and the
          // input lock. Apply it after the panel is mounted so the DOM is
          // ready — applied here for the initial-config case via the cb,
          // but if the panel mounts later we re-apply (idempotent).
          config.bot_status        = data.bot_status === "offline" ? "offline" : "online";
          if (config.custom_css) {
            // Defence in depth: the server sanitises custom_css via tinycss2,
            // but we ALSO scope every rule to #botgpt-root so even a bypass
            // can't restyle the host page or exfiltrate via universal
            // selectors. Selectors that already mention #botgpt-root are
            // passed through; others are prefixed.
            var scopedCss = (function (raw) {
              // Naive scoping: prefix every selector list with #botgpt-root.
              // Rule boundaries detected by '{' — works for flat rule-sets
              // emitted by our sanitiser (which itself drops nested @-rules
              // except @media/@supports/@keyframes/@font-face).
              try {
                return String(raw).replace(/(^|\})\s*([^{}@]+)\{/g, function (_, brace, sel) {
                  var parts = sel.split(",").map(function (s) {
                    s = s.trim();
                    if (!s) return s;
                    if (s.indexOf("#botgpt-root") !== -1) return s;
                    return "#botgpt-root " + s;
                  });
                  return brace + " " + parts.join(", ") + " {";
                });
              } catch (_) { return ""; }
            })(config.custom_css);
            var existingCustomStyle = document.getElementById("botgpt-custom-css");
            if (existingCustomStyle) existingCustomStyle.parentNode.removeChild(existingCustomStyle);
            var customStyle = document.createElement("style");
            customStyle.id = "botgpt-custom-css";
            customStyle.textContent = scopedCss;
            document.head.appendChild(customStyle);
          }
        }
  }

  function loadConfig(cb, _attempt) {
    _attempt = _attempt || 0;
    var url = apiBase + "/api/widget/config" + (projectId ? "?project_id=" + encodeURIComponent(projectId) : "");
    fetch(url, { method: "GET", headers: { Accept: "application/json" } })
      .then(function (res) {
        // Treat any non-2xx (cold-start 503, transient 5xx) as a failure so we
        // retry / fall back to the saved design instead of rendering defaults.
        if (!res.ok) throw new Error("config HTTP " + res.status);
        return res.json();
      })
      .then(function (data) {
        if (data) {
          applyConfigData(data);
          // Remember the last design that loaded successfully on this browser
          // so a later transient failure never reverts the widget to defaults.
          try { localStorage.setItem(CFG_CACHE_KEY, JSON.stringify(data)); } catch (_) {}
        }
        if (typeof cb === "function") cb();
      })
      .catch(function () {
        // Never silently revert to the built-in defaults. Reuse the last
        // design that successfully loaded on this browser. Only a visitor who
        // has NEVER loaded a config keeps the defaults — and we retry a couple
        // of times first (handles cold-start 503s) to avoid even that.
        var usedCache = false;
        try {
          var cached = localStorage.getItem(CFG_CACHE_KEY);
          if (cached) { applyConfigData(JSON.parse(cached)); usedCache = true; }
        } catch (_) {}
        if (!usedCache && _attempt < 2) {
          setTimeout(function () { loadConfig(cb, _attempt + 1); }, 500 * (_attempt + 1));
          return;
        }
        if (typeof cb === "function") cb();
      });
  }

  // ── Init ─────────────────────────────────────────────────────────────────────
  function init() {
    injectBaseStyles();
    root = document.createElement("div");
    root.id = "botgpt-root";
    if (fullscreen) root.classList.add("botgpt-fullscreen");
    document.body.appendChild(root);
    loadConfig(function () {
      lang = config.language || "en";

      // Auto-adopt pre-load identity injected by the host page (used by the
      // /embed/<id> mobile WebView page which decodes it from URL hash).
      try {
        if (!userIdentity && window.__botgpt_identity) {
          userIdentity = window.__botgpt_identity;
        }
      } catch (_) {}

      var p = createPanel();

      if (!fullscreen) {
        btn = createButton();
        btnWrap = document.createElement("div");
        btnWrap.className = "botgpt-btn-wrap";
        btnWrap.appendChild(btn);
        if (config.bot_name) {
          var lbl = document.createElement("div"); lbl.className = "botgpt-name-label"; lbl.textContent = config.bot_name; btnWrap.appendChild(lbl);
        }
        root.appendChild(btnWrap);
      }
      root.appendChild(p);

      if (btn) btn.addEventListener("click", toggle);
      injectDynamicStyles();

      // Apply the initial bot status now that the DOM is mounted. If the
      // project owner is over quota the indicator + input lock take effect
      // immediately, before the user even tries to send a message.
      setBotStatus(config.bot_status);

      if (fullscreen) {
        // Open immediately — fullscreen mode has no launcher button.
        open = true;
        if (p) {
          p.classList.remove("hidden");
          renderWelcome();
          if (inputEl) inputEl.focus();
        }
        // Forward close-button clicks to the host so iOS/Android WebView can
        // dismiss the chat (handled via WKWebView userContentController or
        // Android's WebChromeClient.onCloseWindow / postMessage handler).
        try {
          var closeBtn = p && p.querySelector(".botgpt-close");
          if (closeBtn) {
            closeBtn.addEventListener("click", function (e) {
              e.preventDefault(); e.stopPropagation();
              try { window.parent && window.parent.postMessage("botgpt:close", "*"); } catch (_) {}
              try { window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.botgpt && window.webkit.messageHandlers.botgpt.postMessage("close"); } catch (_) {}
              try { var _andr = window.BotPlexusAndroid || window.BotBlendAndroid; _andr && _andr.onClose && _andr.onClose(); } catch (_) {}
            }, true);
          }
        } catch (_) {}
      }
    });
  }

  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", init); }
  else { init(); }

  // ── Public API ───────────────────────────────────────────────────────────────
  // Host sites call BotPlexus.identify({email, external_id, signed_jwt}) to pass
  // an authenticated customer identity into the bot session.
  window.BotPlexus = {
    identify: function (identity) {
      if (identity && typeof identity === "object") {
        userIdentity = identity;
        // Clear session so next message creates a fresh session linked to this customer
        if (sessionId) {
          sessionId = null;
          try { localStorage.removeItem("botgpt_session_" + projectId); } catch (_) {}
        }
      }
    },
    open: function () { if (!open) toggle(); },
    close: function () { if (open) toggle(); },
  };
  // Backward-compat alias: host sites that integrated under the old brand call
  // window.BotBlend.identify(...). Keep it pointing at the same API.
  window.BotBlend = window.BotPlexus;
})();
