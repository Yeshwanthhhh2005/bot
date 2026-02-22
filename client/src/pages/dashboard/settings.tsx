import { motion } from "framer-motion";
import { User, Key, CreditCard, Trash2, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function Settings() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-4xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Settings</h1>
        <p className="text-muted-foreground mt-2">
          Manage your account, API keys, and billing.
        </p>
      </div>

      <div className="space-y-6">
        
        {/* Account Info */}
        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-6 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <User className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">Profile Information</h3>
          </div>
          <div className="p-6 space-y-6">
            <div className="grid sm:grid-cols-2 gap-6">
              <div>
                <Label className="text-muted-foreground">Full Name</Label>
                <Input defaultValue="John Doe" className="mt-2 bg-black/40 border-white/10" />
              </div>
              <div>
                <Label className="text-muted-foreground">Email Address</Label>
                <Input defaultValue="john@company.com" disabled className="mt-2 bg-black/20 border-white/5 text-muted-foreground" />
              </div>
            </div>
            <Button>Save Changes</Button>
          </div>
        </div>

        {/* API Keys */}
        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-6 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <Key className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">API Keys</h3>
          </div>
          <div className="p-6 space-y-4">
            <p className="text-sm text-muted-foreground">
              These keys allow you to authenticate API requests. Keep them secure.
            </p>
            <div className="flex gap-4 items-center">
              <Input value="bgpt_live_948f2a1b9c3d4e5f6g7h8i9j0" readOnly className="bg-black/40 border-white/10 font-mono text-sm text-muted-foreground" />
              <Button variant="secondary">Copy Key</Button>
            </div>
            <Button variant="outline" className="border-white/10 mt-2">Generate New Key</Button>
          </div>
        </div>

        {/* Billing */}
        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-6 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <CreditCard className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">Billing & Plan</h3>
          </div>
          <div className="p-6">
            <div className="flex items-center justify-between p-4 rounded-xl border border-primary/20 bg-primary/5 mb-6">
              <div>
                <div className="font-medium text-primary mb-1">Pro Plan</div>
                <div className="text-sm text-muted-foreground">$49/month • Renews on Oct 15, 2026</div>
              </div>
              <Button variant="outline" className="border-primary/20 hover:bg-primary/10 text-primary">Manage Plan</Button>
            </div>
            
            <h4 className="font-medium text-sm mb-3">Payment Method</h4>
            <div className="flex items-center gap-3 text-sm text-muted-foreground border border-white/5 rounded-lg p-3 w-fit bg-black/40">
              <div className="w-8 h-5 rounded bg-white/10" />
              <span>Visa ending in 4242</span>
            </div>
          </div>
        </div>

        {/* Danger Zone */}
        <div className="glass-card rounded-2xl border-red-500/20 overflow-hidden relative">
          <div className="absolute inset-0 bg-red-500/5 pointer-events-none" />
          <div className="p-6 border-b border-red-500/10 flex items-center gap-3">
            <ShieldAlert className="w-5 h-5 text-red-500" />
            <h3 className="font-medium text-red-500">Danger Zone</h3>
          </div>
          <div className="p-6 space-y-4 relative z-10">
            <p className="text-sm text-muted-foreground">
              Once you delete your account, there is no going back. Please be certain.
            </p>
            <Button variant="destructive" className="bg-red-500/20 text-red-500 hover:bg-red-500 hover:text-white border border-red-500/20">
              <Trash2 className="w-4 h-4 mr-2" />
              Delete Account
            </Button>
          </div>
        </div>

      </div>
    </motion.div>
  );
}