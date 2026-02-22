import { motion } from "framer-motion";
import { Activity, Server, Database, AlertCircle } from "lucide-react";
import { Progress } from "@/components/ui/progress";

export default function Performance() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-5xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">System Performance</h1>
        <p className="text-muted-foreground mt-2">
          Monitor your API usage, token limits, and system health.
        </p>
      </div>

      <div className="grid lg:grid-cols-3 gap-6">
        
        {/* Token Usage Card */}
        <div className="lg:col-span-2 glass-card rounded-2xl border-white/5 p-8">
          <div className="flex items-center justify-between mb-8">
            <div>
              <h3 className="text-lg font-medium">Monthly Token Usage</h3>
              <p className="text-sm text-muted-foreground mt-1">Resetting in 14 days</p>
            </div>
            <div className="px-3 py-1.5 bg-primary/10 text-primary text-sm font-medium rounded-full border border-primary/20">
              Pro Plan
            </div>
          </div>

          <div className="space-y-8">
            <div>
              <div className="flex justify-between text-sm mb-2">
                <span className="text-muted-foreground">GPT-4o Requests</span>
                <span className="font-medium text-foreground">14,200 / 50,000</span>
              </div>
              <Progress value={28} className="h-3 bg-white/5" />
            </div>

            <div>
              <div className="flex justify-between text-sm mb-2">
                <span className="text-muted-foreground">Embeddings Storage</span>
                <span className="font-medium text-foreground">1.2 GB / 5.0 GB</span>
              </div>
              <Progress value={24} className="h-3 bg-white/5" />
            </div>
          </div>
        </div>

        {/* System Health */}
        <div className="glass-card rounded-2xl border-white/5 p-8 flex flex-col">
          <h3 className="text-lg font-medium mb-6">System Health</h3>
          
          <div className="flex-1 flex flex-col items-center justify-center">
            <div className="relative w-32 h-32 mb-6">
              <svg className="w-full h-full transform -rotate-90" viewBox="0 0 100 100">
                <circle cx="50" cy="50" r="40" stroke="currentColor" strokeWidth="8" fill="transparent" className="text-white/5" />
                <circle cx="50" cy="50" r="40" stroke="currentColor" strokeWidth="8" fill="transparent" strokeDasharray="251.2" strokeDashoffset="10" className="text-green-500 transition-all duration-1000 ease-in-out" />
              </svg>
              <div className="absolute inset-0 flex items-center justify-center flex-col">
                <span className="text-3xl font-semibold">99%</span>
                <span className="text-xs text-muted-foreground">Uptime</span>
              </div>
            </div>
            <div className="flex items-center gap-2 text-sm text-green-500">
              <Activity className="w-4 h-4" />
              <span>All systems operational</span>
            </div>
          </div>
        </div>

      </div>

      {/* Services Breakdown */}
      <h3 className="text-xl font-medium pt-4">Service Status</h3>
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { name: "Inference API", status: "Operational", ping: "45ms", icon: Server },
          { name: "Vector Database", status: "Operational", ping: "12ms", icon: Database },
          { name: "Document Parser", status: "Operational", ping: "89ms", icon: Activity },
          { name: "Widget CDN", status: "Operational", ping: "24ms", icon: Globe },
        ].map((service, i) => (
          <div key={i} className="glass-card p-5 rounded-2xl border-white/5">
            <div className="flex items-center gap-3 mb-4">
              <div className="w-10 h-10 rounded-xl bg-white/5 flex items-center justify-center">
                <service.icon className="w-5 h-5 text-muted-foreground" />
              </div>
              <div>
                <h4 className="font-medium text-sm">{service.name}</h4>
                <div className="flex items-center gap-1.5 mt-0.5">
                  <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse" />
                  <span className="text-xs text-muted-foreground">{service.status}</span>
                </div>
              </div>
            </div>
            <div className="flex justify-between items-center text-sm border-t border-white/5 pt-3">
              <span className="text-muted-foreground">Latency</span>
              <span className="font-mono text-xs text-foreground/80">{service.ping}</span>
            </div>
          </div>
        ))}
      </div>
    </motion.div>
  );
}

// Temporary fallback for missing globe icon since it wasn't imported from lucide
function Globe(props: any) {
  return (
    <svg
      {...props}
      xmlns="http://www.w3.org/2000/svg"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <circle cx="12" cy="12" r="10" />
      <line x1="2" y1="12" x2="22" y2="12" />
      <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
    </svg>
  );
}