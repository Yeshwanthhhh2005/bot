/**
 * BotGPT Embeddable Chat Widget (vanilla JS).
 * Load via: <script src="https://your-api.com/widget.js" data-project-id="UUID" data-api-base="https://your-api.com"></script>
 */
(function () {
  "use strict";

  var script = document.currentScript;
  var projectId = script && script.getAttribute("data-project-id");
  var apiBase = (script && script.getAttribute("data-api-base")) || (window.location.origin || "").replace(/\/$/, "");

  if (!projectId) {
    console.error("BotGPT: data-project-id attribute is required.");
    document.addEventListener("DOMContentLoaded", function () {
      var root = document.createElement("div");
      root.id = "botgpt-root";
      root.style.cssText = "position:fixed;bottom:20px;right:20px;width:300px;padding:16px;background:#fee2e2;color:#991b1b;border-radius:8px;font-family:system-ui;border:1px solid #fecaca;z-index:2147483646;";
      root.innerHTML = "<strong>⚠️ BotGPT Error</strong><br/>Missing data-project-id. Copy the embed code from your dashboard.";
      document.body.appendChild(root);
    });
    return;
  }

  // ── Icon SVGs (exact Lucide stroke paths — match dashboard preview) ──────────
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

  // ── Chat themes ─────────────────────────────────────────────────────────────
  // null means "use theme_color for header, white for background" (default behaviour)
  var THEMES = {
    default: null,
    dark:     { headerBg: "#1e1e2e", panelBg: "#11111b", botMsgBg: "#2a2a3e", userMsgBg: null,      panelText: "#e2e8f0", border: "rgba(255,255,255,.07)", inputBg: "#2a2a3e", inputText: "#e2e8f0", inputBorder: "rgba(255,255,255,.15)" },
    ocean:    { headerBg: "#0ea5e9", panelBg: "#f0f9ff", botMsgBg: "#e0f2fe", userMsgBg: "#0ea5e9", panelText: "#0c4a6e", border: "rgba(14,165,233,.1)",   inputBg: "#fff",    inputText: "#0c4a6e", inputBorder: "rgba(14,165,233,.3)"  },
    sunset:   { headerBg: "#f97316", panelBg: "#fff7ed", botMsgBg: "#ffedd5", userMsgBg: "#f97316", panelText: "#9a3412", border: "rgba(249,115,22,.1)",   inputBg: "#fff",    inputText: "#9a3412", inputBorder: "rgba(249,115,22,.3)"  },
    forest:   { headerBg: "#22c55e", panelBg: "#f0fdf4", botMsgBg: "#dcfce7", userMsgBg: "#22c55e", panelText: "#14532d", border: "rgba(34,197,94,.1)",    inputBg: "#fff",    inputText: "#14532d", inputBorder: "rgba(34,197,94,.3)"   },
    rose:     { headerBg: "#f43f5e", panelBg: "#fff1f2", botMsgBg: "#ffe4e6", userMsgBg: "#f43f5e", panelText: "#881337", border: "rgba(244,63,94,.1)",    inputBg: "#fff",    inputText: "#881337", inputBorder: "rgba(244,63,94,.3)"   },
    midnight: { headerBg: "#4f46e5", panelBg: "#1e1b4b", botMsgBg: "#312e81", userMsgBg: "#6366f1", panelText: "#e0e7ff", border: "rgba(99,102,241,.2)",   inputBg: "#312e81", inputText: "#e0e7ff", inputBorder: "rgba(99,102,241,.3)" },
    purple:   { headerBg: "#9333ea", panelBg: "#faf5ff", botMsgBg: "#f3e8ff", userMsgBg: "#9333ea", panelText: "#581c87", border: "rgba(147,51,234,.1)",   inputBg: "#fff",    inputText: "#581c87", inputBorder: "rgba(147,51,234,.3)" },
    teal:     { headerBg: "#0d9488", panelBg: "#f0fdfa", botMsgBg: "#ccfbf1", userMsgBg: "#0d9488", panelText: "#134e4a", border: "rgba(13,148,136,.1)",   inputBg: "#fff",    inputText: "#134e4a", inputBorder: "rgba(13,148,136,.3)" },
    amber:    { headerBg: "#d97706", panelBg: "#fffbeb", botMsgBg: "#fef3c7", userMsgBg: "#d97706", panelText: "#78350f", border: "rgba(217,119,6,.1)",    inputBg: "#fff",    inputText: "#78350f", inputBorder: "rgba(217,119,6,.3)"  },
    slate:    { headerBg: "#475569", panelBg: "#f8fafc", botMsgBg: "#e2e8f0", userMsgBg: "#475569", panelText: "#1e293b", border: "rgba(71,85,105,.1)",    inputBg: "#fff",    inputText: "#1e293b", inputBorder: "rgba(71,85,105,.3)"  },
    neon:     { headerBg: "#06b6d4", panelBg: "#0a0a1a", botMsgBg: "#1a1a3e", userMsgBg: "#06b6d4", panelText: "#e0f9ff", border: "rgba(6,182,212,.15)",   inputBg: "#1a1a3e", inputText: "#e0f9ff", inputBorder: "rgba(6,182,212,.3)" },
    sakura:   { headerBg: "#ec4899", panelBg: "#fdf2f8", botMsgBg: "#fce7f3", userMsgBg: "#ec4899", panelText: "#831843", border: "rgba(236,72,153,.1)",   inputBg: "#fff",    inputText: "#831843", inputBorder: "rgba(236,72,153,.3)" },
    coffee:   { headerBg: "#7c3f00", panelBg: "#fdf6ee", botMsgBg: "#f5e0c0", userMsgBg: "#7c3f00", panelText: "#3b1f0a", border: "rgba(124,63,0,.1)",     inputBg: "#fff",    inputText: "#3b1f0a", inputBorder: "rgba(124,63,0,.3)"  },
  };

  // ── Session state (B5) ──────────────────────────────────────────────────────
  var sessionId = null;  // persisted across messages in this widget session

  // ── State ───────────────────────────────────────────────────────────────────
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
    bg_color: "",
    text_color: "",
  };

  var messages = [];
  var open = false;
  var btn = null;
  var panel = null;
  var messagesEl = null;
  var inputEl = null;
  var root = null;
  var btnWrap = null;

  // ── Helpers ─────────────────────────────────────────────────────────────────
  function hexToRgba(hex, alpha) {
    var r = parseInt((hex || "#6366f1").slice(1, 3), 16) || 99;
    var g = parseInt((hex || "#6366f1").slice(3, 5), 16) || 102;
    var b = parseInt((hex || "#6366f1").slice(5, 7), 16) || 241;
    return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
  }

  function escapeHtml(s) {
    var div = document.createElement("div");
    div.textContent = s;
    return div.innerHTML;
  }

  // ── Styles ──────────────────────────────────────────────────────────────────
  function injectBaseStyles() {
    var style = document.createElement("style");
    style.id = "botgpt-base-styles";
    style.textContent =
      "#botgpt-root{font-family:system-ui,-apple-system,sans-serif;box-sizing:border-box}" +
      "#botgpt-root *,#botgpt-root *::before,#botgpt-root *::after{box-sizing:border-box}" +
      ".botgpt-btn-wrap{position:fixed;bottom:20px;right:20px;display:flex;flex-direction:column;align-items:center;gap:4px;z-index:2147483646}" +
      ".botgpt-btn{width:56px;height:56px;border:none;cursor:pointer;display:flex;align-items:center;justify-content:center;transition:transform .2s,box-shadow .2s}" +
      ".botgpt-btn:hover{transform:scale(1.08)}" +
      ".botgpt-btn img{width:32px;height:32px;border-radius:50%;object-fit:cover}" +
      ".botgpt-name-label{font-size:11px;font-weight:600;white-space:nowrap;text-align:center;text-shadow:0 1px 3px rgba(0,0,0,.3)}" +
      ".botgpt-panel{position:fixed;bottom:90px;right:20px;width:380px;max-width:calc(100vw - 40px);height:520px;max-height:calc(100vh - 120px);border-radius:16px;box-shadow:0 8px 32px rgba(0,0,0,.2);display:flex;flex-direction:column;z-index:2147483645;overflow:hidden;transition:opacity .2s,transform .2s}" +
      ".botgpt-panel.hidden{opacity:0;pointer-events:none;transform:translateY(8px) scale(0.97)}" +
      ".botgpt-header{padding:14px 16px;display:flex;align-items:center;gap:10px;flex-shrink:0}" +
      ".botgpt-avatar{width:36px;height:36px;border-radius:50%;background:rgba(0,0,0,.2);display:flex;align-items:center;justify-content:center;flex-shrink:0;overflow:hidden}" +
      ".botgpt-avatar img{width:100%;height:100%;object-fit:cover}" +
      ".botgpt-title{flex:1;min-width:0}" +
      ".botgpt-title strong{display:block;font-size:15px;font-weight:600}" +
      ".botgpt-title span{font-size:12px;opacity:.75}" +
      ".botgpt-close{width:32px;height:32px;border:none;border-radius:8px;background:rgba(0,0,0,.15);cursor:pointer;display:flex;align-items:center;justify-content:center;color:inherit;transition:background .15s}" +
      ".botgpt-close:hover{background:rgba(0,0,0,.25)}" +
      ".botgpt-messages{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:10px}" +
      ".botgpt-msg{padding:10px 14px;border-radius:14px;max-width:88%;word-wrap:break-word;font-size:14px;line-height:1.55}" +
      ".botgpt-msg.user{margin-left:auto;border-bottom-right-radius:4px;color:#fff}" +
      ".botgpt-msg.bot{border-bottom-left-radius:4px}" +
      ".botgpt-msg.bot.typing{opacity:.7}" +
      ".botgpt-form{padding:10px 14px 14px;flex-shrink:0;display:flex;gap:8px}" +
      ".botgpt-input{flex:1;padding:10px 14px;border:1px solid rgba(0,0,0,.12);border-radius:20px;font-size:14px;outline:none;background:#fff;color:#1f2937}" +
      ".botgpt-input:focus{box-shadow:0 0 0 2px rgba(99,102,241,.25)}" +
      ".botgpt-send{width:40px;height:40px;border:none;border-radius:50%;cursor:pointer;display:flex;align-items:center;justify-content:center;flex-shrink:0;transition:opacity .15s}" +
      ".botgpt-send:disabled{opacity:.45;cursor:not-allowed}" +
      ".botgpt-feedback{display:flex;gap:4px;margin-top:4px}" +
      ".botgpt-thumb{background:transparent;border:none;cursor:pointer;font-size:14px;opacity:.55;transition:opacity .15s;padding:2px 4px;border-radius:4px}" +
      ".botgpt-thumb:hover{opacity:1}" +
      ".botgpt-thumb.active{opacity:1;background:rgba(99,102,241,.12)}";
    document.head.appendChild(style);
  }

  // Rounded-triangle clip-path: quadratic bezier curves at each corner scaled to button size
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

  // Single source of truth for all theme colours — called on init and every panel open
  function injectDynamicStyles() {
    var t    = (config.chat_theme && config.chat_theme !== "default") ? THEMES[config.chat_theme] : null;
    // theme_color always wins — dashboard sets it to theme.header on theme-select,
    // so this preserves theme defaults while also honouring manual overrides.
    var hdr  = config.theme_color || (t ? t.headerBg : "#6366f1");

    var userBg   = config.user_msg_color || (t ? (t.userMsgBg || hdr) : hdr);
    var botBg    = config.bot_msg_color  || (t ? t.botMsgBg  : "#f3f4f6");
    var botTxt   = config.text_color     || (t ? t.panelText : "#1f2937");
    var panelBg  = config.bg_color       || (t ? t.panelBg   : "#fff");
    var formBg   = t ? t.panelBg    : panelBg;
    var formBdr  = t ? t.border     : "rgba(0,0,0,.07)";
    var inputBg  = t ? t.inputBg    : "#fff";
    var inputTxt = t ? t.inputText  : "#1f2937";
    var inputBdr = t ? t.inputBorder: "rgba(0,0,0,.12)";
    var sendBg   = config.user_msg_color || (t ? (t.userMsgBg || hdr) : hdr);
    var shapeR    = ({
      circle:"50%", rounded:"16px", square:"6px", icon:"50%",
      triangle:"0",
      blob:"40% 60% 60% 40% / 60% 40% 60% 40%",
      drop:"50% 50% 50% 0",
      notch:"50% 50% 0 50%"
    })[config.button_shape] || "50%";
    var sizeMap  = {sm:{btn:44,icon:20},md:{btn:56,icon:26},lg:{btn:64,icon:30},xl:{btn:76,icon:36}};
    var sz       = sizeMap[config.button_size] || sizeMap.md;
    var shapeClip = config.button_shape === "triangle" ? _triPath(sz.btn) : "none";

    // !important ensures these beat any inline styles set during DOM creation
    var css =
      "#botgpt-root .botgpt-msg.user{background:"  + userBg  + "!important}" +
      "#botgpt-root .botgpt-msg.bot{background:"   + botBg   + "!important;color:" + botTxt + "!important}" +
      "#botgpt-root #botgpt-panel{background:"     + panelBg + "!important;color:" + botTxt + "!important}" +
      "#botgpt-root .botgpt-header{background:"    + hdr     + "!important}" +
      "#botgpt-root .botgpt-form{background:"      + formBg  + "!important;border-top-color:" + formBdr + "!important}" +
      "#botgpt-root .botgpt-input{background:"     + inputBg + "!important;color:" + inputTxt + "!important;border-color:" + inputBdr + "!important}" +
      "#botgpt-root .botgpt-send{background:"      + sendBg  + "!important}" +
      "#botgpt-root .botgpt-btn{border-radius:"    + shapeR       + "!important;clip-path:" + shapeClip + "!important;width:"  + sz.btn  + "px!important;height:" + sz.btn  + "px!important}" +
      "#botgpt-root .botgpt-btn svg{width:"        + sz.icon      + "px!important;height:" + sz.icon + "px!important}" +
      "#botgpt-root .botgpt-btn img{width:"        + sz.icon      + "px!important;height:" + sz.icon + "px!important}" +
      "#botgpt-root .botgpt-name-label{color:"     + hdr          + "!important}";

    if (config.button_shape === "icon") {
      css += "#botgpt-root .botgpt-btn{background:transparent!important;box-shadow:none!important;color:" + hdr + "!important}";
    } else {
      css += "#botgpt-root .botgpt-btn{background:" + hdr + "!important;color:#fff!important}";
    }

    if (config.icon_glow && config.button_shape !== "icon") {
      css +=
        "#botgpt-root .botgpt-btn{animation:botgpt-glow 2.2s ease-in-out infinite!important}" +
        "@keyframes botgpt-glow{" +
          "0%,100%{box-shadow:0 0 14px 4px " + hexToRgba(hdr, 0.55) + ",0 4px 10px rgba(0,0,0,.18)}" +
          "50%{box-shadow:0 0 26px 9px "     + hexToRgba(hdr, 0.82) + ",0 4px 10px rgba(0,0,0,.18)}" +
        "}";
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

  // ── Build button ─────────────────────────────────────────────────────────────
  function createButton() {
    var b = document.createElement("button");
    b.className = "botgpt-btn";
    b.type = "button";
    b.setAttribute("aria-label", "Open chat");

    var t = (config.chat_theme && config.chat_theme !== "default") ? THEMES[config.chat_theme] : null;
    var btnColor = config.theme_color || (t ? t.headerBg : "#6366f1");
    var shapeRadii = { circle: "50%", rounded: "16px", square: "6px", icon: "50%" };
    b.style.borderRadius = shapeRadii[config.button_shape] || "50%";

    if (config.button_shape === "icon") {
      b.style.background = "transparent";
      b.style.color = btnColor;
      b.style.boxShadow = "none";
    } else {
      b.style.background = btnColor;
      b.style.color = "#fff";
    }

    if (config.icon_style === "custom" && config.avatar_url) {
      var img = document.createElement("img");
      img.src = config.avatar_url;
      img.alt = "";
      b.appendChild(img);
    } else {
      b.innerHTML = ICONS[config.icon_style] || ICONS.message;
    }
    return b;
  }

  // ── Build panel ──────────────────────────────────────────────────────────────
  function createPanel() {
    var t = (config.chat_theme && config.chat_theme !== "default") ? THEMES[config.chat_theme] : null;
    var hdrColor = config.theme_color || (t ? t.headerBg : "#6366f1");

    var wrap = document.createElement("div");
    wrap.className = "botgpt-panel hidden";
    wrap.id = "botgpt-panel";
    wrap.style.background = t ? t.panelBg : "#fff";
    wrap.style.color = t ? t.panelText : "#1f2937";

    // Header
    var header = document.createElement("div");
    header.className = "botgpt-header";
    header.style.background = hdrColor;
    header.style.color = "#fff";

    var avatar = document.createElement("div");
    avatar.className = "botgpt-avatar";
    if (config.avatar_url) {
      var avImg = document.createElement("img");
      avImg.src = config.avatar_url;
      avImg.alt = "";
      avatar.appendChild(avImg);
    } else {
      avatar.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z"/></svg>';
    }

    var titleDiv = document.createElement("div");
    titleDiv.className = "botgpt-title";
    titleDiv.innerHTML = "<strong>" + escapeHtml(config.bot_name) + "</strong><span>Typically replies instantly</span>";

    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "botgpt-close";
    closeBtn.setAttribute("aria-label", "Close");
    closeBtn.style.color = "#fff";
    closeBtn.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M18 6L6 18M6 6l12 12"/></svg>';

    header.appendChild(avatar);
    header.appendChild(titleDiv);
    header.appendChild(closeBtn);

    // Messages
    var messagesDiv = document.createElement("div");
    messagesDiv.className = "botgpt-messages";
    messagesDiv.setAttribute("role", "log");

    // Form
    var form = document.createElement("form");
    form.className = "botgpt-form";
    form.style.borderTop = "1px solid " + (t ? t.border : "rgba(0,0,0,.07)");
    if (t) form.style.background = t.panelBg;

    var input = document.createElement("input");
    input.type = "text";
    input.className = "botgpt-input";
    input.placeholder = "Type a message…";
    input.autocomplete = "off";
    if (t) {
      input.style.background = t.inputBg;
      input.style.color = t.inputText;
      input.style.borderColor = t.inputBorder;
    }

    var sendBtn = document.createElement("button");
    sendBtn.type = "submit";
    sendBtn.className = "botgpt-send";
    sendBtn.setAttribute("aria-label", "Send");
    sendBtn.style.background = config.user_msg_color || (t ? (t.userMsgBg || hdrColor) : hdrColor);
    sendBtn.style.color = "#fff";
    sendBtn.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>';

    form.appendChild(input);
    form.appendChild(sendBtn);
    wrap.appendChild(header);
    wrap.appendChild(messagesDiv);
    wrap.appendChild(form);

    panel = wrap;
    messagesEl = messagesDiv;
    inputEl = input;

    closeBtn.addEventListener("click", toggle);
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var q = (input.value || "").trim();
      if (!q) return;
      input.value = "";
      sendMessage(q);
    });

    return wrap;
  }

  // ── Messaging ────────────────────────────────────────────────────────────────
  function appendMessage(role, text, isTyping) {
    if (!messagesEl) return null;
    var div = document.createElement("div");
    div.className = "botgpt-msg " + (role === "user" ? "user" : "bot") + (isTyping ? " typing" : "");
    div.setAttribute("role", role === "user" ? "status" : "article");
    div.textContent = text || "";
    messagesEl.appendChild(div);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return div;
  }

  // B5: Add thumbs up/down buttons below a bot message
  function addFeedbackButtons(msgDiv, messageId) {
    if (!msgDiv || !messageId || !sessionId) return;
    var wrap = document.createElement("div");
    wrap.className = "botgpt-feedback";
    var upBtn = document.createElement("button");
    upBtn.className = "botgpt-thumb";
    upBtn.title = "Helpful";
    upBtn.textContent = "👍";
    var downBtn = document.createElement("button");
    downBtn.className = "botgpt-thumb";
    downBtn.title = "Not helpful";
    downBtn.textContent = "👎";
    function sendRating(val, active, other) {
      active.classList.add("active");
      other.disabled = true;
      fetch(apiBase + "/api/sessions/" + sessionId + "/messages/" + messageId + "/satisfaction", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ satisfaction: val }),
      }).catch(function () {});
    }
    upBtn.addEventListener("click", function () { sendRating(1, upBtn, downBtn); });
    downBtn.addEventListener("click", function () { sendRating(-1, downBtn, upBtn); });
    wrap.appendChild(upBtn);
    wrap.appendChild(downBtn);
    msgDiv.parentNode && msgDiv.parentNode.insertBefore(wrap, msgDiv.nextSibling);
  }

  function removeTypingIndicator() {
    var typing = messagesEl && messagesEl.querySelector(".botgpt-msg.bot.typing");
    if (typing) typing.remove();
  }

  // B5: Streaming send with fallback to non-streaming
  function sendMessage(question) {
    messages.push({ role: "user", content: question });
    appendMessage("user", question, false);
    var typingDiv = appendMessage("bot", "Thinking…", true);
    if (inputEl) inputEl.disabled = true;

    var body = { question: question, project_id: projectId };
    if (sessionId) body.session_id = sessionId;

    var streamUrl = apiBase + "/api/widget/query/stream";
    var useStream = typeof window.ReadableStream !== "undefined" && typeof window.TextDecoder !== "undefined";

    if (useStream) {
      fetch(streamUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      })
        .then(function (res) {
          if (!res.ok || !res.body) throw new Error("stream_unavailable");
          return res;
        })
        .then(function (res) {
          removeTypingIndicator();
          var botDiv = appendMessage("bot", "", false);
          var reader = res.body.getReader();
          var decoder = new TextDecoder();
          var buffer = "";
          var fullAnswer = "";
          var lastMessageId = null;

          function pump() {
            return reader.read().then(function (r) {
              if (r.done) {
                if (inputEl) inputEl.disabled = false;
                if (inputEl) inputEl.focus();
                if (lastMessageId) addFeedbackButtons(botDiv, lastMessageId);
                return;
              }
              buffer += decoder.decode(r.value, { stream: true });
              var lines = buffer.split("\n");
              buffer = lines.pop();
              lines.forEach(function (line) {
                if (!line.startsWith("data: ")) return;
                try {
                  var evt = JSON.parse(line.slice(6));
                  if (evt.type === "token") {
                    fullAnswer += evt.content;
                    if (botDiv) botDiv.textContent = fullAnswer;
                    if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
                  } else if (evt.type === "session_id") {
                    sessionId = evt.content;
                  } else if (evt.type === "message_id") {
                    lastMessageId = evt.content;
                  } else if (evt.type === "done") {
                    if (evt.session_id) sessionId = evt.session_id;
                  } else if (evt.type === "error") {
                    if (botDiv) botDiv.textContent = evt.content || "Something went wrong.";
                  }
                } catch (_) {}
              });
              return pump();
            });
          }

          pump().catch(function () {
            if (inputEl) inputEl.disabled = false;
            if (botDiv && !botDiv.textContent) botDiv.textContent = "Something went wrong. Please try again.";
          });
        })
        .catch(function () {
          // Fallback to non-streaming on error
          _sendNonStreaming(question, body, typingDiv);
        });
    } else {
      _sendNonStreaming(question, body, typingDiv);
    }
  }

  function _sendNonStreaming(question, body, existingTypingDiv) {
    if (!existingTypingDiv) appendMessage("bot", "Thinking…", true);
    fetch(apiBase + "/api/widget/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
      .then(function (res) {
        return res.text().then(function (t) {
          var data = null;
          try { data = t ? JSON.parse(t) : null; } catch (_) {}
          if (!res.ok) {
            var detail = (data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : (res.statusText || "Request failed");
            throw new Error(detail);
          }
          return data || {};
        });
      })
      .then(function (data) {
        removeTypingIndicator();
        var answer = (data && data.answer) ? data.answer : "Sorry, I couldn't get an answer.";
        if (data && data.session_id) sessionId = data.session_id;
        messages.push({ role: "bot", content: answer });
        appendMessage("bot", answer, false);
      })
      .catch(function (err) {
        removeTypingIndicator();
        appendMessage("bot", (err && err.message) ? err.message : "Something went wrong. Please try again.", false);
      })
      .finally(function () {
        if (inputEl) inputEl.disabled = false;
        if (inputEl) inputEl.focus();
      });
  }

  function renderWelcome() {
    if (config.welcome_message && messagesEl && messagesEl.children.length === 0) {
      appendMessage("bot", config.welcome_message, false);
    }
  }

  // ── Apply config to live DOM (called after every config reload) ──────────────
  // Colours are handled entirely by injectDynamicStyles() via !important CSS.
  // This function only updates structural/content parts of the DOM.
  function applyConfig() {
    injectDynamicStyles();

    // Button icon (SVG or custom image)
    if (btn) {
      if (config.icon_style === "custom" && config.avatar_url) {
        btn.innerHTML = "";
        var bImg = document.createElement("img");
        bImg.src = config.avatar_url; bImg.alt = "";
        btn.appendChild(bImg);
      } else {
        btn.innerHTML = ICONS[config.icon_style] || ICONS.message;
      }
    }

    // Bot name label below button
    if (btnWrap) {
      var lbl = btnWrap.querySelector(".botgpt-name-label");
      if (!lbl && config.bot_name) {
        lbl = document.createElement("div");
        lbl.className = "botgpt-name-label";
        btnWrap.appendChild(lbl);
      }
      if (lbl) lbl.textContent = config.bot_name || "";
    }

    // Panel: bot name text + avatar (colours handled by CSS)
    if (panel) {
      var titleStrong = panel.querySelector(".botgpt-title strong");
      if (titleStrong) titleStrong.textContent = config.bot_name || "Assistant";

      var hdrAvatar = panel.querySelector(".botgpt-avatar");
      if (hdrAvatar) {
        if (config.avatar_url) {
          hdrAvatar.innerHTML = "";
          var avImg = document.createElement("img");
          avImg.src = config.avatar_url; avImg.alt = "";
          hdrAvatar.appendChild(avImg);
        } else {
          hdrAvatar.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z"/></svg>';
        }
      }
    }
  }

  // ── Toggle ───────────────────────────────────────────────────────────────────
  function toggle() {
    if (open) {
      open = false;
      if (panel) panel.classList.add("hidden");
    } else {
      // Reload latest config then apply before showing
      loadConfig(function () {
        applyConfig();
        open = true;
        if (panel) {
          panel.classList.remove("hidden");
          renderWelcome();
          if (inputEl) inputEl.focus();
        }
      });
    }
  }

  // ── Load config from server ──────────────────────────────────────────────────
  function loadConfig(cb) {
    var url = apiBase + "/api/widget/config" + (projectId ? "?project_id=" + encodeURIComponent(projectId) : "");
    fetch(url, { method: "GET", headers: { Accept: "application/json" } })
      .then(function (res) { return res.ok ? res.json() : Promise.resolve(null); })
      .then(function (data) {
        if (data) {
          config.bot_name      = data.bot_name      || "Assistant";
          config.avatar_url    = data.avatar_url    || "";
          config.theme_color   = data.theme_color   || config.theme_color;
          config.welcome_message = data.welcome_message || config.welcome_message;
          config.icon_style    = data.icon_style    || config.icon_style;
          config.icon_glow     = !!data.icon_glow;
          config.chat_theme    = data.chat_theme    || config.chat_theme;
          config.button_shape  = data.button_shape  || config.button_shape;
          config.button_size   = data.button_size   || config.button_size;
          config.user_msg_color = data.user_msg_color || "";
          config.bot_msg_color  = data.bot_msg_color  || "";
          config.bg_color       = data.bg_color        || "";
          config.text_color     = data.text_color      || "";
        }
        if (typeof cb === "function") cb();
      })
      .catch(function () { if (typeof cb === "function") cb(); });
  }

  // ── Init ─────────────────────────────────────────────────────────────────────
  function init() {
    injectBaseStyles();
    root = document.createElement("div");
    root.id = "botgpt-root";
    document.body.appendChild(root);

    loadConfig(function () {
      btn = createButton();
      var p = createPanel();

      btnWrap = document.createElement("div");
      btnWrap.className = "botgpt-btn-wrap";
      btnWrap.appendChild(btn);

      if (config.bot_name) {
        var nameLabel = document.createElement("div");
        nameLabel.className = "botgpt-name-label";
        nameLabel.textContent = config.bot_name;
        btnWrap.appendChild(nameLabel);
      }

      root.appendChild(btnWrap);
      root.appendChild(p);
      btn.addEventListener("click", toggle);
      injectDynamicStyles();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
