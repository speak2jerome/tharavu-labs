import { describe, expect, it } from "vitest";
import { isNumeric, parseDaChain, parseDaCommand, parseDaOutput, parseDaOutputs, shellWords, splitShell } from "../da";

describe("parseDaCommand", () => {
  it("recognises commands and sub-commands", () => {
    expect(parseDaCommand("da status")).toEqual({ name: "status", args: "" });
    expect(parseDaCommand("da conn list")).toEqual({ name: "conn list", args: "" });
    expect(parseDaCommand("da conn test --all")).toEqual({ name: "conn test", args: "--all" });
    expect(parseDaCommand("da pbi shot --page Overview")?.name).toBe("pbi shot");
    expect(parseDaCommand("da")).toEqual({ name: "help", args: "" });
  });
  it("is not fooled by other commands", () => {
    expect(parseDaCommand("ls -la")).toBeNull();
    expect(parseDaCommand("date")).toBeNull();
    expect(parseDaCommand("python analysis.py && da status")).toBeNull();
    expect(parseDaCommand("data.sh")).toBeNull();
  });
  it("extracts the SQL of sql and pull", () => {
    const q = parseDaCommand('da sql "SELECT region, SUM(amount) FROM cache.txns GROUP BY 1" --save-as fees --rows 50');
    expect(q).toMatchObject({ name: "sql", sql: "SELECT region, SUM(amount) FROM cache.txns GROUP BY 1" });
    const p = parseDaCommand(`da pull erp "SELECT * FROM core.accounts WHERE status = 'Active'" --as active --refresh`);
    expect(p).toMatchObject({ name: "pull", conn: "erp", sql: "SELECT * FROM core.accounts WHERE status = 'Active'" });
    expect(parseDaCommand("da sql --save-as x 'SELECT 1'")?.sql).toBe("SELECT 1");
  });
  it("reads a heredoc body", () => {
    const c = parseDaCommand("da sql --save-as fees <<'SQL'\nSELECT a,\n       b\nFROM t\nSQL");
    expect(c).toMatchObject({ name: "sql", sql: "SELECT a,\n       b\nFROM t" });
    const p = parseDaCommand("da pull erp --as t <<Q\nSELECT 1\nQ");
    expect(p).toMatchObject({ name: "pull", conn: "erp", sql: "SELECT 1" });
  });
  it("accepts a leading cd", () => {
    expect(parseDaCommand("cd /workspace && da tables")?.name).toBe("tables");
  });
});

describe("shellWords", () => {
  it("honours quotes and escapes", () => {
    expect(shellWords(`da sql "a \\"b\\" c" 'd e' f`)).toEqual(["da", "sql", 'a "b" c', "d e", "f"]);
    expect(shellWords("  a   b  ")).toEqual(["a", "b"]);
    expect(shellWords(`x ""`)).toEqual(["x", ""]);
  });
});

describe("parseDaOutput", () => {
  it("parses a table result with trailers", () => {
    const o = parseDaOutput(
      "ok: 3 row(s) × 2 column(s) · 42 ms\nregion | fee_income\nWest | 768608.67\nEast | 362186.67\nNorth | 322167\n" +
      "(showing 3 of 5 rows)\nnote: erp.core.accounts: copied 7,583 rows into the cache\ntable: cache.fees\nsaved: cache/results/r_ab12.parquet\nhint: da describe cache.fees");
    expect(o).toMatchObject({
      ok: true, summary: "3 row(s) × 2 column(s) · 42 ms",
      table: { columns: ["region", "fee_income"], rows: [["West", "768608.67"], ["East", "362186.67"], ["North", "322167"]], more: "(showing 3 of 5 rows)" },
      notes: ["erp.core.accounts: copied 7,583 rows into the cache"], savedTable: "cache.fees",
      saved: ["cache/results/r_ab12.parquet"], hint: "da describe cache.fees",
    });
  });
  it("parses an error with a hint", () => {
    const o = parseDaOutput('error: Catalog Error: Table with name x does not exist!\nhint: see what exists with: da tables');
    expect(o).toMatchObject({ ok: false, summary: "Catalog Error: Table with name x does not exist!", hint: "see what exists with: da tables" });
    expect(o?.table).toBeUndefined();
  });
  it("keeps guide text, including Markdown tables, as text", () => {
    const o = parseDaOutput("ok: guide: start\n\n# Working here\n\n| The job | Use |\n|---|---|\n| Join | da sql |\n\nMore: da guide sql");
    expect(o?.table).toBeUndefined();
    expect(o?.text).toContain("| The job | Use |");
  });
  it("keeps free text that precedes nothing tabular", () => {
    const o = parseDaOutput("ok: status\n\nconnections: 2 (erp:sqlserver, crm:postgres)\ncached tables: 0");
    expect(o?.text).toBe("connections: 2 (erp:sqlserver, crm:postgres)\ncached tables: 0");
    expect(o?.table).toBeUndefined();
  });
  it("restores pipes inside cells and handles empty cells", () => {
    const o = parseDaOutput("ok: 1 row(s) × 3 column(s) · 1 ms\na | b | c\nx¦y |  | 3");
    expect(o?.table).toEqual({ columns: ["a", "b", "c"], rows: [["x|y", "", "3"]], more: undefined });
  });
  it("handles a header-only table and one-column tables", () => {
    expect(parseDaOutput("ok: 0 row(s) × 2 column(s) · 1 ms\na | b")?.table).toEqual({ columns: ["a", "b"], rows: [], more: undefined });
    const one = parseDaOutput("ok: 2 row(s) × 1 column(s) · 1 ms\nn\n1\n2");
    expect(one?.table).toBeUndefined();          // a single column has no separator: shown as text, which is fine
    expect(one?.text).toBe("n\n1\n2");
  });
  it("returns null for output that is not from da", () => {
    expect(parseDaOutput("total 12\ndrwxr-xr-x 2 root root")).toBeNull();
    expect(parseDaOutput("")).toBeNull();
  });
});

describe("chained da calls", () => {
  const two = "da sql <<'SQL'\nSELECT 'a;b' AS x\nFROM t\nSQL\n\nda sql --save-as y <<'SQL'\nSELECT 2\nSQL";
  it("splits statements without breaking quotes or heredocs", () => {
    expect(splitShell("da status && da conn list")).toEqual(["da status", "da conn list"]);
    expect(splitShell(`da sql "SELECT 1;\nSELECT 2" ; echo done`)).toEqual([`da sql "SELECT 1;\nSELECT 2"`, "echo done"]);
    expect(splitShell(two)).toEqual(["da sql <<'SQL'\nSELECT 'a;b' AS x\nFROM t\nSQL", "da sql --save-as y <<'SQL'\nSELECT 2\nSQL"]);
    expect(splitShell("a || b")).toEqual(["a", "b"]);
  });
  it("recognises a chain of da calls and reads each one", () => {
    expect(parseDaChain("da status && da conn list")?.map((c) => c.name)).toEqual(["status", "conn list"]);
    expect(parseDaChain("da schema crm; echo ---; da schema digital")?.map((c) => c.args)).toEqual(["crm", "digital"]);
    const c = parseDaChain(two);
    expect(c?.map((x) => x.sql)).toEqual(["SELECT 'a;b' AS x\nFROM t", "SELECT 2"]);
  });
  it("leaves single calls and mixed commands alone", () => {
    expect(parseDaChain("da status")).toBeNull();
    expect(parseDaChain("cd /workspace && da tables")).toBeNull();
    expect(parseDaChain("python x.py && da status")).toBeNull();
    expect(parseDaChain("for c in a b; do da conn test $c; done")).toBeNull();
    expect(parseDaChain(`da sql "SELECT 1; SELECT 2"`)).toBeNull();
  });
  it("splits combined output into one part per call", () => {
    const out = parseDaOutputs("ok: status\n\nconnections: 2\n---\nok: 2 connection(s)\nname | type\ncrm | PostgreSQL\nerp | SQL Server\n" +
      "error: Binder Error: column x\nhint: da describe t\n\n\nCommand exited with code 1");
    expect(out?.parts.map((p) => p.ok)).toEqual([true, true, false]);
    expect(out?.parts[0]?.text).toBe("connections: 2");
    expect(out?.parts[1]?.table).toEqual({ columns: ["name", "type"], rows: [["crm", "PostgreSQL"], ["erp", "SQL Server"]], more: undefined });
    expect(out?.parts[2]).toMatchObject({ summary: "Binder Error: column x", hint: "da describe t" });
    expect(out?.exit).toBe("Command exited with code 1");
  });
  it("keeps what was printed before the first call, and returns null for other output", () => {
    expect(parseDaOutputs("crm\nok: crm: 2 object(s)\nreference | kind\ncrm.crm.customers | table")?.lead).toBe("crm");
    expect(parseDaOutputs("total 12\ndrwxr-xr-x 2 root root")).toBeNull();
  });
});

describe("isNumeric", () => {
  it("spots numbers for right alignment", () => {
    for (const s of ["1", "-2.5", "1,234,567.89", "12%", "3e5", ".5"]) expect(isNumeric(s)).toBe(true);
    for (const s of ["", "BR001", "2026-01-31", "1 2", "N/A"]) expect(isNumeric(s)).toBe(false);
  });
});
