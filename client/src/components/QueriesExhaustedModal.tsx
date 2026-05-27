/**
 * Modal shown when the user's query balance hits 0. Two entry points:
 *
 *   • Auto: <AutoQueriesExhausted /> mounted near the app root listens to the
 *     balance and opens itself when remaining drops to 0.
 *   • Manual: <QueriesExhaustedModal open onClose /> for explicit triggers
 *     (e.g. when a chat request returns 402 from the server).
 */
import { Link } from "wouter";
import { AnimatePresence, motion } from "framer-motion";
import { Zap, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useQueryBalance } from "@/hooks/usePlan";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function QueriesExhaustedModal({ open, onClose }: Props) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
          onClick={onClose}
        >
          <motion.div
            initial={{ scale: 0.94, y: 10 }}
            animate={{ scale: 1, y: 0 }}
            exit={{ scale: 0.94, y: 10 }}
            transition={{ duration: 0.18 }}
            className="bg-background rounded-2xl border border-border p-6 max-w-md w-full shadow-2xl space-y-4 relative"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              onClick={onClose}
              className="absolute top-3 right-3 p-1 rounded-lg hover:bg-muted text-muted-foreground"
              aria-label="Close"
            >
              <X className="w-4 h-4" />
            </button>

            <div className="w-12 h-12 rounded-full bg-rose-500/10 border border-rose-500/20 flex items-center justify-center">
              <Zap className="w-6 h-6 text-rose-500" />
            </div>

            <div>
              <h3 className="text-xl font-bold tracking-tight">
                You've used all your queries
              </h3>
              <p className="text-sm text-muted-foreground mt-1.5 leading-relaxed">
                Top up to keep chatting — query packs are one-time and never
                expire. Pick the size that fits.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded-xl border border-border p-3">
                <div className="font-semibold">Starter</div>
                <div className="text-muted-foreground">$5 · 700 queries</div>
              </div>
              <div className="rounded-xl border border-primary/40 bg-primary/5 p-3">
                <div className="font-semibold text-primary">Pro</div>
                <div className="text-muted-foreground">$25 · 3,500 queries</div>
              </div>
            </div>

            <div className="flex gap-3 pt-1">
              <Button
                variant="outline"
                className="flex-1 rounded-xl border-border"
                onClick={onClose}
              >
                Not now
              </Button>
              <Link href="/app/pricing" className="flex-1">
                <Button className="w-full rounded-xl font-semibold">
                  Buy More Queries
                </Button>
              </Link>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/**
 * Self-managing variant. Mount once near the app root — it opens itself when
 * the user's balance drops to 0 and stays closed otherwise. The user can
 * dismiss it; we won't re-open during the same session unless balance
 * transitions from positive → 0 again (e.g. after a refresh).
 */
import { useEffect, useState, useRef } from "react";

export function AutoQueriesExhausted() {
  const { balance } = useQueryBalance();
  const [open, setOpen] = useState(false);
  const dismissedAt = useRef<number | null>(null);

  useEffect(() => {
    if (!balance) return;
    if (balance.remaining <= 0) {
      // Only auto-open if the user hasn't dismissed within the last 5 min.
      const since = dismissedAt.current ? Date.now() - dismissedAt.current : Infinity;
      if (since > 5 * 60 * 1000) setOpen(true);
    } else {
      dismissedAt.current = null;
      setOpen(false);
    }
  }, [balance?.remaining]);

  return (
    <QueriesExhaustedModal
      open={open}
      onClose={() => {
        dismissedAt.current = Date.now();
        setOpen(false);
      }}
    />
  );
}
