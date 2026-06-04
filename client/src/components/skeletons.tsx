import { Skeleton } from "@/components/ui/skeleton";

// Reusable, content-shaped loading skeletons shared across dashboard pages.
// They mirror the real layouts (header → stat cards → table/form/chart) so the
// page doesn't flash a blank screen or a lone spinner while data is fetched.

export function PageHeaderSkeleton() {
  return (
    <div className="space-y-2">
      <Skeleton className="h-7 w-48" />
      <Skeleton className="h-4 w-72 max-w-full" />
    </div>
  );
}

export function StatCardsSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="rounded-xl border border-border p-5 space-y-3">
          <Skeleton className="h-4 w-20" />
          <Skeleton className="h-8 w-16" />
        </div>
      ))}
    </div>
  );
}

export function ChartSkeleton({ className = "h-72" }: { className?: string }) {
  return (
    <div className="rounded-xl border border-border p-5 space-y-4">
      <Skeleton className="h-5 w-40" />
      <Skeleton className={`w-full ${className}`} />
    </div>
  );
}

export function ListSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="rounded-xl border border-border divide-y divide-border overflow-hidden">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-center gap-4 p-4">
          <Skeleton className="h-9 w-9 rounded-full shrink-0" />
          <div className="flex-1 space-y-2 min-w-0">
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="h-3 w-1/2" />
          </div>
          <Skeleton className="h-4 w-16 shrink-0" />
        </div>
      ))}
    </div>
  );
}

export function FormSkeleton({ sections = 3 }: { sections?: number }) {
  return (
    <div className="space-y-6 max-w-2xl">
      {Array.from({ length: sections }).map((_, i) => (
        <div key={i} className="rounded-xl border border-border p-5 space-y-4">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-11 w-full rounded-lg" />
          <Skeleton className="h-11 w-2/3 rounded-lg" />
        </div>
      ))}
    </div>
  );
}

// Common composite: header + stat cards + a chart/table area.
export function StatsPageSkeleton({ cards = 4, chart = true }: { cards?: number; chart?: boolean }) {
  return (
    <div className="space-y-6">
      <PageHeaderSkeleton />
      <StatCardsSkeleton count={cards} />
      {chart ? <ChartSkeleton /> : <ListSkeleton />}
    </div>
  );
}

// Common composite: header + list/table.
export function ListPageSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-6">
      <PageHeaderSkeleton />
      <ListSkeleton rows={rows} />
    </div>
  );
}

// Common composite: header + form sections (settings/behavior/customization).
export function FormPageSkeleton({ sections = 3 }: { sections?: number }) {
  return (
    <div className="space-y-6">
      <PageHeaderSkeleton />
      <FormSkeleton sections={sections} />
    </div>
  );
}
