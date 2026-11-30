import { memo, useMemo } from "react";
import { isNumeric } from "../da";
import { cn } from "../ui";

function show(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-US") : v.toLocaleString("en-US", { maximumFractionDigits: 4 });
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** A result table: sticky header, horizontal scroll, numbers right-aligned in tabular figures. */
export const DataTable = memo(function DataTable({ columns, rows, maxHeight = 320, footer, dense }: {
  columns: string[]; rows: unknown[][]; maxHeight?: number; footer?: string; dense?: boolean;
}) {
  const numeric = useMemo(
    () => columns.map((_, c) => {
      const sample = rows.slice(0, 40).map((r) => r[c]).filter((v) => v !== null && v !== undefined && v !== "");
      return sample.length > 0 && sample.every((v) => typeof v === "number" || (typeof v === "string" && isNumeric(v)));
    }),
    [columns, rows],
  );
  return (
    <div className="overflow-hidden rounded-md border border-line bg-surface">
      <div className="overflow-auto" style={{ maxHeight }}>
        <table className="w-full border-collapse text-[12.5px]" style={{ fontVariantNumeric: "tabular-nums" }}>
          <thead>
            <tr>
              {columns.map((c, i) => (
                <th key={i} scope="col" className={cn("sticky top-0 z-10 whitespace-nowrap border-b border-line bg-sunken px-2.5 font-semibold text-muted",
                  dense ? "py-1" : "py-1.5", numeric[i] ? "text-right" : "text-left")}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={ri} className="border-b border-line last:border-0 hover:bg-sunken/60">
                {columns.map((_, ci) => {
                  const text = show(r[ci]);
                  return (
                    <td key={ci} title={text.length > 60 ? text : undefined}
                      className={cn("max-w-[340px] truncate px-2.5 font-mono", dense ? "py-[3px]" : "py-1", numeric[ci] && "text-right", text === "" && "text-faint")}>
                      {text === "" ? "·" : text}
                    </td>
                  );
                })}
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={Math.max(1, columns.length)} className="px-2.5 py-3 text-center text-muted">No rows</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {footer && <div className="border-t border-line bg-sunken px-2.5 py-1 text-[11.5px] text-muted">{footer}</div>}
    </div>
  );
});
