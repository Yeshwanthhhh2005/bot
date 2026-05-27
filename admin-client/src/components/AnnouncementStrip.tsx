import { useQuery } from "@tanstack/react-query";
import { Info, AlertTriangle, AlertOctagon } from "lucide-react";
import { getSettings } from "@/lib/api";
import { cn } from "@/lib/utils";

export function AnnouncementStrip() {
  const { data } = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const banner = data?.announcement_banner;
  if (!banner?.enabled || !banner.message) return null;

  const Icon = banner.severity === "critical" ? AlertOctagon : banner.severity === "warning" ? AlertTriangle : Info;

  return (
    <div
      className={cn(
        "flex items-center gap-2 px-6 py-2 text-xs border-b border-border",
        banner.severity === "critical" && "bg-destructive text-destructive-foreground",
        banner.severity === "warning" && "bg-[hsl(var(--warning))] text-[hsl(var(--warning-foreground))]",
        banner.severity === "info" && "bg-secondary text-secondary-foreground"
      )}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" />
      <span className="font-medium">Global banner:</span>
      <span className="truncate">{banner.message}</span>
    </div>
  );
}
