import { useState } from "react";
import { motion } from "framer-motion";
import { Sparkles, Save } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function Customization() {
  const [primaryColor, setPrimaryColor] = useState("#ffffff");
  const [botName, setBotName] = useState("AI Support");
  const [welcomeMsg, setWelcomeMsg] = useState("👋 Hi there! How can I help you today?");

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="max-w-5xl"
    >
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Widget Customization</h1>
          <p className="text-muted-foreground mt-2">
            Make the AI agent look and feel like a native part of your product.
          </p>
        </div>
        <Button className="rounded-full gap-2">
          <Save className="w-4 h-4" />
          Save Changes
        </Button>
      </div>

      <div className="grid lg:grid-cols-2 gap-12 items-start">
        
        {/* Settings Panel */}
        <div className="space-y-8">
          <div className="glass-card rounded-2xl p-6 border-white/5 space-y-6">
            <h3 className="text-lg font-medium border-b border-white/5 pb-4">Brand Identity</h3>
            
            <div className="space-y-4">
              <div>
                <Label className="text-muted-foreground">Bot Name</Label>
                <Input 
                  value={botName}
                  onChange={(e) => setBotName(e.target.value)}
                  className="mt-2 bg-black/40 border-white/10"
                />
              </div>

              <div>
                <Label className="text-muted-foreground">Primary Color</Label>
                <div className="flex items-center gap-3 mt-2">
                  <div className="relative w-10 h-10 rounded-lg overflow-hidden border border-white/10 shadow-sm">
                    <input 
                      type="color" 
                      value={primaryColor}
                      onChange={(e) => setPrimaryColor(e.target.value)}
                      className="absolute -top-2 -left-2 w-16 h-16 cursor-pointer"
                    />
                  </div>
                  <Input 
                    value={primaryColor}
                    onChange={(e) => setPrimaryColor(e.target.value)}
                    className="flex-1 bg-black/40 border-white/10 font-mono text-sm"
                  />
                </div>
              </div>
            </div>
          </div>

          <div className="glass-card rounded-2xl p-6 border-white/5 space-y-6">
            <h3 className="text-lg font-medium border-b border-white/5 pb-4">Chat Behavior</h3>
            
            <div className="space-y-4">
              <div>
                <Label className="text-muted-foreground">Welcome Message</Label>
                <textarea 
                  value={welcomeMsg}
                  onChange={(e) => setWelcomeMsg(e.target.value)}
                  className="w-full mt-2 bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 min-h-[100px] resize-none"
                />
              </div>
              
              <div>
                <Label className="text-muted-foreground mb-3 block">Launcher Style</Label>
                <div className="flex gap-4">
                  <button className="flex-1 py-3 px-4 border border-primary/50 bg-primary/5 rounded-xl flex items-center justify-center gap-2 transition-colors">
                    <div className="w-6 h-6 rounded-full bg-primary text-primary-foreground flex items-center justify-center">
                      <Sparkles className="w-3 h-3" />
                    </div>
                    <span className="text-sm font-medium">Standard</span>
                  </button>
                  <button className="flex-1 py-3 px-4 border border-white/10 bg-white/5 rounded-xl flex items-center justify-center gap-2 hover:bg-white/10 transition-colors opacity-50 cursor-not-allowed">
                    <span className="text-sm font-medium">Text Pill</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Live Preview Panel */}
        <div className="sticky top-24">
          <div className="absolute inset-0 bg-gradient-to-tr from-primary/5 to-transparent blur-3xl -z-10 rounded-full" />
          <div className="glass-card rounded-3xl border-white/10 shadow-2xl overflow-hidden h-[600px] flex flex-col bg-[url('https://www.transparenttextures.com/patterns/cubes.png')] bg-opacity-10">
            
            <div className="p-4 border-b border-white/5 bg-background/80 backdrop-blur-sm flex justify-between items-center z-10">
              <span className="text-sm font-medium text-muted-foreground">Live Preview</span>
              <div className="flex gap-1.5">
                <span className="w-3 h-3 rounded-full bg-red-500/20 border border-red-500/50" />
                <span className="w-3 h-3 rounded-full bg-yellow-500/20 border border-yellow-500/50" />
                <span className="w-3 h-3 rounded-full bg-green-500/20 border border-green-500/50" />
              </div>
            </div>

            <div className="flex-1 p-6 flex flex-col justify-end relative">
              {/* The Widget */}
              <motion.div 
                className="bg-card border border-white/10 rounded-2xl shadow-2xl w-full max-w-[340px] ml-auto overflow-hidden flex flex-col h-[450px]"
                layout
              >
                {/* Header */}
                <div 
                  className="p-4 flex items-center gap-3 transition-colors duration-300"
                  style={{ backgroundColor: primaryColor }}
                >
                  <div className="w-8 h-8 rounded-full bg-black/20 flex items-center justify-center">
                    <Sparkles className="w-4 h-4 text-white" />
                  </div>
                  <div>
                    <h4 className="text-sm font-medium text-white">{botName}</h4>
                    <p className="text-xs text-white/70">Online 24/7</p>
                  </div>
                </div>
                
                {/* Messages */}
                <div className="flex-1 p-4 space-y-4 overflow-y-auto bg-card">
                  <div className="bg-muted p-3 rounded-2xl rounded-tl-sm text-sm border border-white/5 w-[85%]">
                    {welcomeMsg}
                  </div>
                </div>

                {/* Input */}
                <div className="p-3 border-t border-white/5 bg-black/20">
                  <div className="bg-black/40 border border-white/10 rounded-full px-4 py-2 text-sm text-muted-foreground">
                    Ask me anything...
                  </div>
                </div>
              </motion.div>

              {/* Launcher Button */}
              <div className="mt-4 flex justify-end">
                <motion.button 
                  className="w-14 h-14 rounded-full shadow-lg flex items-center justify-center transition-colors duration-300"
                  style={{ backgroundColor: primaryColor }}
                  whileHover={{ scale: 1.05 }}
                  whileTap={{ scale: 0.95 }}
                >
                  <Sparkles className="w-6 h-6 text-white" />
                </motion.button>
              </div>

            </div>
          </div>
        </div>

      </div>
    </motion.div>
  );
}