// The two Node functions the contrast test reads the stylesheet with (the Studio itself has no Node types).
declare module "node:fs" { export function readFileSync(path: string, encoding: "utf8"): string; }
declare module "node:path" { export function resolve(...parts: string[]): string; }
declare const __dirname: string;
