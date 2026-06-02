import { useState } from "react";
import { motion } from "framer-motion";
import { ArrowRight, Building2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { supabase } from "@/lib/supabase";
import { useAuth } from "@/hooks/useAuth";
import { friendlyAuthError } from "@/lib/authErrors";

/**
 * Shown once, right after a Google/GitHub sign-in, to collect the few details
 * the normal email signup form already asks for (since OAuth skips that form):
 * full name, business / platform name, and an optional description.
 *
 * Saved to the user's Supabase profile (user_metadata), the same place the
 * email signup stores name + business_name.
 */
export default function ProfileSetup({ onDone }: { onDone: () => void }) {
  const { user } = useAuth();
  const [name, setName] = useState(user?.name ?? "");
  const [business, setBusiness] = useState("");
  const [description, setDescription] = useState("");
  const [errors, setErrors] = useState<{ name?: string; business?: string }>({});
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (ev: React.FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    setError(null);
    const e: typeof errors = {};
    if (!name.trim()) e.name = "Please enter your name.";
    if (!business.trim()) e.business = "Please enter your business or platform name.";
    setErrors(e);
    if (Object.keys(e).length) return;

    setSaving(true);
    try {
      const { error: uErr } = await supabase.auth.updateUser({
        data: {
          name: name.trim(),
          business_name: business.trim(),
          description: description.trim() || null,
        },
      });
      if (uErr) throw uErr;
      onDone();
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setSaving(false);
    }
  };

  const inputCls = "bg-background border-input h-11 rounded-lg focus-visible:ring-primary/50";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <motion.div
        initial={{ opacity: 0, scale: 0.95, y: 16 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        transition={{ type: "spring", damping: 20, stiffness: 280 }}
        className="w-full max-w-lg bg-card border border-border rounded-2xl shadow-2xl overflow-hidden"
      >
        <div className="px-6 sm:px-8 pt-7 pb-2 text-center">
          <div className="mx-auto w-12 h-12 rounded-full bg-primary/10 flex items-center justify-center mb-3">
            <Building2 className="w-6 h-6 text-primary" />
          </div>
          <h2 className="text-xl font-semibold tracking-tight">Tell us a bit about you</h2>
          <p className="mt-1.5 text-sm text-muted-foreground">
            Just a couple of quick details to set up your workspace.
          </p>
        </div>

        <form className="px-6 sm:px-8 py-6 space-y-4" onSubmit={handleSubmit} noValidate>
          <div>
            <Label htmlFor="ps-name" className="text-muted-foreground">Full Name</Label>
            <Input id="ps-name" value={name} onChange={(e) => setName(e.target.value)} className={`mt-1 ${inputCls}`} placeholder="Enter your full name" />
            {errors.name && <p className="mt-1 text-xs text-red-400">{errors.name}</p>}
          </div>
          <div>
            <Label htmlFor="ps-business" className="text-muted-foreground">Business/Platform Name</Label>
            <Input id="ps-business" value={business} onChange={(e) => setBusiness(e.target.value)} className={`mt-1 ${inputCls}`} placeholder="Enter your business name" />
            {errors.business && <p className="mt-1 text-xs text-red-400">{errors.business}</p>}
          </div>
          <div>
            <Label htmlFor="ps-desc" className="text-muted-foreground">
              Description <span className="text-xs font-normal">(optional)</span>
            </Label>
            <textarea
              id="ps-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={3}
              className="mt-1 w-full rounded-lg border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 resize-none"
              placeholder="What does your business do? What will your bot help with?"
            />
          </div>

          {error && <p className="text-sm text-red-400 text-center">{error}</p>}

          <Button type="submit" disabled={saving} className="w-full h-11 rounded-lg text-base group">
            {saving ? "Saving..." : (<>Continue<ArrowRight className="w-4 h-4 ml-2 opacity-50 group-hover:opacity-100 group-hover:translate-x-1 transition-all" /></>)}
          </Button>
        </form>
      </motion.div>
    </div>
  );
}
