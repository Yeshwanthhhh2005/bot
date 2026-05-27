import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { exportCSV } from "@/lib/csv";

export function ExportButton<T extends Record<string, unknown>>({
  filename,
  rows,
  columns,
  label = "Export CSV",
  disabled,
}: {
  filename: string;
  rows: T[];
  columns?: { key: keyof T; label: string }[];
  label?: string;
  disabled?: boolean;
}) {
  return (
    <Button
      variant="outline"
      size="sm"
      disabled={disabled || !rows.length}
      onClick={() => exportCSV(filename, rows, columns)}
    >
      <Download className="h-4 w-4" />
      {label}
    </Button>
  );
}
