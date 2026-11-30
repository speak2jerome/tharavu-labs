"""List the tools an MCP stdio server exposes and how much context their schemas cost.

Usage:
    python scripts/inspect_mcp.py <label> <command> [args...]
    python scripts/inspect_mcp.py --out tools.json <label> <command> [args...]

Prints one line per tool (name, schema size, first line of the description) and a total.
Token counts are approximated as characters / 3.6, which is close enough for budgeting.
"""
from __future__ import annotations

import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> int:
    argv = sys.argv[1:]
    out = None
    if argv and argv[0] == "--out":
        out, argv = argv[1], argv[2:]
    if len(argv) < 2:
        print(__doc__)
        return 2
    label, command, args = argv[0], argv[1], argv[2:]
    params = StdioServerParameters(command=command, args=args)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            # model_dump(by_alias=True) gives the wire names (inputSchema, serverInfo) whatever
            # attribute spelling this version of the SDK uses.
            init = (await session.initialize()).model_dump(by_alias=True, exclude_none=True)
            tools = [t.model_dump(by_alias=True, exclude_none=True) for t in (await session.list_tools()).tools]
            rows = []
            total = 0
            for t in tools:
                desc = t.get("description") or ""
                blob = json.dumps(
                    {"name": t["name"], "description": desc, "parameters": t.get("inputSchema")},
                    ensure_ascii=False,
                )
                total += len(blob)
                rows.append((t["name"], len(blob), desc.strip().splitlines()[0][:110] if desc.strip() else ""))
            info = init.get("serverInfo", {})
            print(f"== {label}: server={info.get('name')} {info.get('version')} tools={len(tools)} "
                  f"chars={total} ~tokens={int(total / 3.6)}")
            if init.get("instructions"):
                print(f"   instructions: {len(init['instructions'])} chars")
            for name, size, desc in sorted(rows, key=lambda r: -r[1]):
                print(f"   {name:<34} {size:>6}  {desc}")
            if out:
                with open(out, "w", encoding="utf-8") as fh:
                    json.dump(
                        {
                            "label": label,
                            "instructions": init.get("instructions"),
                            "tools": [
                                {"name": t["name"], "description": t.get("description"),
                                 "inputSchema": t.get("inputSchema")}
                                for t in tools
                            ],
                        },
                        fh,
                        indent=1,
                        ensure_ascii=False,
                    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
