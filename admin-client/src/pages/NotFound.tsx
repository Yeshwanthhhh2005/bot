import { Link } from "wouter";
import { Button } from "@/components/ui/button";
import { AdminLayout } from "@/components/layout/AdminLayout";

export default function NotFound() {
  return (
    <AdminLayout title="Not found">
      <div className="flex flex-col items-center justify-center py-20 text-center">
        <p className="text-6xl font-bold text-muted-foreground/40">404</p>
        <h2 className="mt-4 text-lg font-semibold">Page not found</h2>
        <p className="mt-1 text-sm text-muted-foreground">That route doesn't exist in the admin console.</p>
        <Button asChild className="mt-4">
          <Link href="/">Back to Overview</Link>
        </Button>
      </div>
    </AdminLayout>
  );
}
