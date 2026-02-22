import { useState } from "react";
import { motion } from "framer-motion";
import { Copy, CheckCircle2, Globe, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";

const MOCK_SNIPPET = `<script>
  window.botGPT = {
    apiKey: "bgpt_live_948f2a1b9",
    theme: "dark"
  };
</script>
<script src="https://cdn.botgpt.app/widget.js" async></script>`;

export default function EmbedWidget() {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    navigator.clipboard.writeText(MOCK_SNIPPET);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-5xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Embedded Widget</h1>
        <p className="text-muted-foreground mt-2">
          Deploy your AI agent to any website with a single line of code.
        </p>
      </div>

      <div className="grid lg:grid-cols-2 gap-8">
        {/* Code Snippet Panel */}
        <div className="space-y-6">
          <div className="glass-card rounded-2xl border-white/10 overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-white/5 bg-white/[0.02]">
              <div className="flex items-center gap-2">
                <Globe className="w-4 h-4 text-muted-foreground" />
                <span className="text-sm font-medium">Installation Snippet</span>
              </div>
              <Button 
                variant="ghost" 
                size="sm" 
                onClick={handleCopy}
                className="h-8 text-xs hover:bg-white/10"
              >
                {copied ? <CheckCircle2 className="w-4 h-4 mr-2 text-green-500" /> : <Copy className="w-4 h-4 mr-2" />}
                {copied ? "Copied" : "Copy Code"}
              </Button>
            </div>
            <div className="p-4 bg-black/40">
              <pre className="text-sm text-blue-300/80 font-mono overflow-x-auto leading-relaxed">
                <code>{MOCK_SNIPPET}</code>
              </pre>
            </div>
          </div>

          <div className="glass-card rounded-2xl border-white/10 p-6">
            <h3 className="font-medium flex items-center gap-2 mb-4">
              <Sparkles className="w-4 h-4 text-primary" />
              Custom Domain Allowed Origins
            </h3>
            <p className="text-sm text-muted-foreground mb-4">
              Restrict your widget to specific domains to prevent unauthorized usage.
            </p>
            <div className="flex gap-2">
              <input 
                type="text" 
                placeholder="https://yourwebsite.com" 
                className="flex-1 bg-black/40 border border-white/10 rounded-lg px-3 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
              />
              <Button variant="secondary">Add Domain</Button>
            </div>
          </div>
        </div>

        {/* Live Preview Panel */}
        <div className="relative">
          <div className="absolute inset-0 bg-gradient-to-br from-primary/5 to-transparent blur-2xl -z-10 rounded-3xl" />
          <div className="glass-card rounded-2xl border-white/10 h-[500px] flex flex-col overflow-hidden relative shadow-2xl">
            <div className="px-4 py-3 border-b border-white/5 bg-white/[0.02]">
              <span className="text-sm font-medium">Live Preview</span>
            </div>
            
            {/* Mock Chat Interface */}
            <div className="flex-1 p-6 flex flex-col justify-end bg-[url('https://www.transparenttextures.com/patterns/cubes.png')] bg-opacity-10 bg-repeat bg-fixed">
              <div className="bg-card border border-white/10 rounded-2xl shadow-xl w-full max-w-[320px] ml-auto overflow-hidden flex flex-col h-[400px]">
                {/* Chat Header */}
                <div className="bg-primary p-4 flex items-center gap-3">
                  <div className="w-8 h-8 rounded-full bg-black/20 flex items-center justify-center">
                    <Sparkles className="w-4 h-4 text-primary-foreground" />
                  </div>
                  <div>
                    <h4 className="text-sm font-medium text-primary-foreground">AI Support</h4>
                    <p className="text-xs text-primary-foreground/70">Typically replies instantly</p>
                  </div>
                </div>
                
                {/* Chat Body */}
                <div className="flex-1 p-4 space-y-4 overflow-y-auto bg-card">
                  <div className="bg-muted p-3 rounded-2xl rounded-tl-sm text-sm border border-white/5 w-[85%]">
                    👋 Hi there! How can I help you today?
                  </div>
                  <div className="bg-primary/20 p-3 rounded-2xl rounded-tr-sm text-sm border border-primary/20 w-[80%] ml-auto">
                    I need help with pricing.
                  </div>
                  <div className="bg-muted p-3 rounded-2xl rounded-tl-sm text-sm border border-white/5 w-[85%]">
                    <span className="flex gap-1">
                      <span className="w-1.5 h-1.5 bg-foreground/50 rounded-full animate-bounce" />
                      <span className="w-1.5 h-1.5 bg-foreground/50 rounded-full animate-bounce [animation-delay:0.2s]" />
                      <span className="w-1.5 h-1.5 bg-foreground/50 rounded-full animate-bounce [animation-delay:0.4s]" />
                    </span>
                  </div>
                </div>

                {/* Chat Input */}
                <div className="p-3 border-t border-white/5 bg-black/20">
                  <div className="bg-black/40 border border-white/10 rounded-full px-4 py-2 text-sm text-muted-foreground">
                    Type a message...
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  );
}