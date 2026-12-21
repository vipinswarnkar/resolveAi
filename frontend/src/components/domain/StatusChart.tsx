import { Table2, BarChart3 } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { titleCase } from "@/lib/utils";

interface Row { status: string; count: number }

/** One series (complaints per status): a single hue, direct end labels, tooltip, and a table view. */
export function StatusChart({ data }: { data: Row[] }) {
  const [table, setTable] = useState(false);
  const rows = data.filter((d) => d.count > 0).map((d) => ({ ...d, label: titleCase(d.status) }));
  const height = Math.max(120, rows.length * 34 + 24);

  return (
    <div>
      <div className="mb-2 flex justify-end">
        <Button variant="ghost" size="sm" onClick={() => setTable(!table)} aria-pressed={table}>
          {table ? <BarChart3 /> : <Table2 />}{table ? "Show chart" : "View as table"}
        </Button>
      </div>
      {table ? (
        <table className="w-full text-sm">
          <caption className="sr-only">Complaints by status</caption>
          <thead><tr className="border-b border-line text-left text-xs text-ink-500"><th className="py-2 font-medium">Status</th><th className="py-2 text-right font-medium">Complaints</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.status} className="border-b border-line last:border-0"><td className="py-2">{r.label}</td><td className="py-2 text-right tabular-nums">{r.count}</td></tr>)}</tbody>
        </table>
      ) : (
        <div style={{ height }} role="img" aria-label={`Complaints by status: ${rows.map((r) => `${r.label} ${r.count}`).join(", ")}`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 32, bottom: 4, left: 0 }}>
              <CartesianGrid horizontal={false} stroke="#e6ebf3" />
              <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: "#64768f" }} axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="label" width={140} tick={{ fontSize: 12, fill: "#2c4268" }} axisLine={false} tickLine={false} />
              <Tooltip
                cursor={{ fill: "#eef2f7" }}
                content={({ active, payload }) => active && payload?.length ? (
                  <div className="rounded-md border border-line bg-white px-3 py-2 text-xs shadow-pop">
                    <p className="font-medium text-ink-950">{payload[0].payload.label}</p>
                    <p className="text-ink-600">{payload[0].value} complaint{payload[0].value === 1 ? "" : "s"}</p>
                  </div>
                ) : null}
              />
              <Bar dataKey="count" fill="#3a68d4" barSize={16} radius={[0, 4, 4, 0]} isAnimationActive={false}>
                <LabelList dataKey="count" position="right" style={{ fontSize: 12, fill: "#0f2142", fontVariantNumeric: "tabular-nums" }} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
