# Plugins and the connector SDK

A plugin adds to Tharavu Labs without changing it. It can add:

| What | How | Where it runs |
|---|---|---|
| A kind of data source (a **connector**) | `api.connector(MyConnector)` | in the gateway, with the source's credentials |
| A **command** the analyst can call (`da <name>`) | `@api.command("name", "what it does", [Arg(…)])` | in the gateway, next to the data |
| An analysis **recipe** | `api.skill("skills/name.py")` | in the analyst's sandbox |
| A **guide** and a line in the analyst's routing table | `api.guide(topic, text, route=(…))` | read by the analyst |
| A **look** for decks | `api.deck_theme(name, theme)` | the deck builder |
| A hook when a turn ends | `api.on_turn_end(fn)` | in the gateway |

Everything is written against one module, `tharavu_labs.sdk`. Names imported from there keep working between
versions; `da_server` and `da_client` are implementation and may change.

## Start one

```sh
tharavu plugins new fee_tools        # makes <home>/plugins/fee_tools/plugin.py and plugin.toml
tharavu plugins enable fee_tools     # or: Studio → Settings → Extensions
```

`tharavu where` prints the plugins folder. A plugin is that folder: `plugin.py` with a function `register(api)`,
and an optional `plugin.toml`:

```toml
[plugin]
name = "Fee tools"
version = "0.1.0"
description = "What this plugin adds."
author = "You"
```

To share one as a package instead, declare an entry point; the name on the left is the plugin's id:

```toml
[project.entry-points."tharavu_labs.plugins"]
experiments = "tharavu_experiments"          # a module that has register(api)
```

Two complete examples are in [`examples/plugins`](../examples/plugins): `duckdb_file` (a connector in one file)
and `tharavu-experiments` (a package with a command, a sandbox recipe, a guide and a deck theme).

## What keeps this safe, and what it asks of you

A plugin's code runs inside the gateway with the gateway's rights. It could read the vault. So:

- **Nothing runs until the user switches it on.** Finding a plugin never imports it.
- **Changed code is held back.** Switching a plugin on records a fingerprint of its code; if the code changes, it
  stops loading until the user switches it on again.
- **Nothing is loaded from a workspace.** The plugins folder is outside every workspace and is not mounted into
  the sandbox, so the analyst cannot install or change a plugin.
- What a plugin's command returns goes through the same scrubbing of secrets and the same audit log as every
  built-in command. A plugin that fails to load, or a command that raises, is reported and skipped.

Tell your users what your plugin does with their data. If it calls a service on the internet, say so in its
description.

## A connector

```python
from tharavu_labs.sdk import Connector, ConnectorError, Field, Result, fetch_cursor, quote_ident


class Inventory(Connector):
    type, label, category = "inventory_api", "Inventory API", "API"     # type: a lowercase word, unique
    query_language = "path"
    query_help = "A path such as /stock?site=PNQ"                       # shown to the analyst
    fields = [
        Field("base_url", "Base URL", required=True),
        Field("token", "API token", "password", secret=True),          # encrypted in the vault, never in any output
    ]

    def test(self) -> str: ...                              # connect; return one line about what answered
    def objects(self) -> list[dict]: ...                    # [{"schema", "name", "kind", "rows"}]
    def columns(self, schema, name) -> list[dict]: ...      # [{"name", "type"}]
    def read_object(self, schema, name, max_rows) -> Result: ...
    def query(self, query, max_rows) -> Result: ...         # in the source's own language
    def close(self) -> None: ...


def register(api):
    api.connector(Inventory)
```

You never construct the connector: the gateway builds it from the stored connection. Inside it,
`self.p("base_url")` is a parameter and `self.s("token")` a secret; `self.name` is the connection's name.

`Field(key, label, kind="text", required=False, default=None, secret=False, options=None, help=None)`; kinds:
`text`, `number`, `password`, `select`, `bool`, `path`, `textarea`. The Studio draws the connection form from
`fields`.

A read returns `Result(table, truncated, notes)` with a `pyarrow.Table`. Helpers get you there:
`rows_to_arrow(names, rows)`, `records_to_arrow(list_of_dicts)` (nested fields are flattened as `a_b`), and
`fetch_cursor(cursor, max_rows)` for anything that speaks DB-API.

### Rules a connector must keep

1. **Read only.** A SQL source sets `dialect = "postgres"` (or `mysql`, `tsql`, `oracle`, `duckdb`, …) and calls
   `self.guard(query)` before running a query: it refuses statements that write, and statements that reveal who
   or where the connection is. A source without SQL must simply not offer a write.
2. **Honour `max_rows`.** Read at most `max_rows + 1` rows and set `truncated` when there were more.
3. **No secret in any output**: not in an exception, a note or a column. The gateway scrubs every stored secret
   from all output as a last line of defence, but it cannot scrub one it has never seen (a token you derived).
4. **Errors the analyst can act on.** Raise `ConnectorError("there is no table 'x'; `da schema <conn>` lists them")`,
   not a stack trace. No host names, no login names.
5. **`close()` what you opened.**

### Check it before the analyst uses it

```python
from tharavu_labs.testing import check_class, check_connector

assert check_class(Inventory) == []                            # the declarations: type, label, fields, methods

problems = check_connector(Inventory, params={"base_url": "http://localhost:9000"}, secrets={"token": "…"},
                           sample_query="/stock?site=PNQ")     # a query in the source's own language
assert problems == [], problems
```

Each returns a list of what is wrong, in words; an empty list means the connector keeps the contract.
`check_connector` connects, lists and describes a few objects, reads with a row limit (and checks the limit is
honoured), tries statements that must be refused when the connector speaks SQL, and looks for the secret values
in everything that came back, errors included.

## A command

A command runs in the gateway: it can use the analytics engine (every source, the cache, the workspace's files)
and returns a result the analyst reads.

```python
from tharavu_labs.sdk import Arg, fail, ok, rows_table


def register(api):
    @api.command("reorder", "Items below their reorder point.",
                 [Arg("--site", "one site only", required=False), Arg("--top", "how many", "int", False, 20)],
                 examples=["da reorder --site PNQ"])
    def reorder(site: str | None = None, top: int = 20) -> dict:
        if site and not site.isalnum():                     # text you were given goes into SQL only once you know what it is
            return fail("a site is a code such as PNQ")
        where = "on_hand < reorder_point" + (f" AND site = '{site}'" if site else "")
        t = api.sql(f"SELECT sku, on_hand, reorder_point FROM cache.stock WHERE {where} "
                    f"ORDER BY reorder_point - on_hand DESC LIMIT {int(top)}")
        if t.num_rows == 0:
            return ok("nothing is below its reorder point")
        api.save_table("reorder_now", t)
        return ok(f"{t.num_rows} item(s) to reorder", table=rows_table(t.column_names, [list(r.values()) for r in t.to_pylist()]),
                  saved_table="cache.reorder_now", hint="chart it, or join it to cache.suppliers")
```

- A name is one or two lowercase words (`reorder`, `stock check`). Names of built-in commands are taken.
- `Arg(name, help, kind="str", required=True, default=None)`: a name without dashes is positional, `--name` is
  a flag; kinds `str`, `int`, `float`, `bool`, `json`.
- Return `ok(summary, table=…, text=…, notes=[…], saved=[…], hint=…)` or `fail(error, hint)`. The summary is
  the first thing the analyst reads: make it the finding.
- `api.sql(query)` runs DuckDB SQL over `cache.*`, `files.*` and `<connection>.<schema>.<table>`;
  `api.save_table(name, table)` keeps a result as `cache.<name>`; `api.path("outputs/x.png")` is a path inside
  the calling chat's workspace (anything outside is refused); `api.setting(key)` reads a setting.

## A recipe for the sandbox

A recipe is a Python file the analyst runs with `da skill run <name>`. It runs in the sandbox (no network, the
workspace only), like the built-in ones (`da_client/skills`). The first line of its docstring is its name and
what it answers; the rest is its usage:

```python
"""cohort: do they come back? Retention by cohort.

usage:
  da skill run cohort --table cache.orders --id customer_id --date order_date [--period month]
"""
from _common import fail, load, need, out_path, parser, plotting, table


def main() -> None:
    p = parser(__doc__)                    # adds --table / --sql and --out
    p.add_argument("--id", required=True)
    a = p.parse_args()
    df = load(a, [a.id])                   # a pandas DataFrame, through the gateway
    need(df, a.id)                         # a clear error when a column is missing
    …
    table(result)                          # prints a table the analyst can read
    print(f"saved: {out_path(a, 'cohort.png')}")


if __name__ == "__main__":
    main()
```

Register it with `api.skill("skills/cohort.py")` (a path inside your plugin). The gateway copies it to a folder
that is mounted read-only into the sandbox: the analyst can run it, not change it.

## A guide, and a line in the routing table

The analyst only uses what it knows about. A guide is a topic for `da guide <topic>`; a route is one line in its
standing instructions, read on every turn, so keep it short:

```python
api.guide("inventory", "# Inventory\n\n`da reorder` lists items below their reorder point…",
          route=("Stock levels and what to reorder", "`da reorder`", "guessing from sales"))
#                 the job                             what to use     what not to do instead
```

## A deck theme

```python
api.deck_theme("acme", {
    "about": "Acme's house style",
    "colors": {"bg": "FFFFFF", "fg": "1B1F24", "accent": "0B6E4F", "accent2": "F2A541", "muted": "5F6B76"},
    "fonts": {"heading": "Georgia", "body": "Calibri"},
    "style": {"header": "bar", "cover": "band", "cards": "outline", "radius": 0.08},
    "series": ["0B6E4F", "F2A541", "3A7CA5", "9B5DE5"],
})
```

The analyst can then ask for `"theme": "acme"` in a deck. Pairings that would be unreadable are refused when the
plugin loads, with what to change.

## Testing a plugin

A plugin is ordinary Python: test its functions as you would any. To test it loaded, point Tharavu Labs at a
scratch home and enable it:

```python
import os, tempfile
os.environ["THARAVU_HOME"] = tempfile.mkdtemp()          # before importing anything of Tharavu Labs

from da_server import commands, config, plugins
# copy your plugin folder into config.PLUGINS, then:
plugins.enable("fee_tools")
assert commands.dispatch("fee_tools hello", {"name": "Asha"})["ok"]
```

## The `api` object

| Member | What it does |
|---|---|
| `api.connector(cls)` | adds a source type |
| `api.command(name, summary, args=None, group=None, examples=None, stdin=None)` | decorator: adds `da <name>` |
| `api.skill(path)` | adds a sandbox recipe |
| `api.guide(topic, text, route=None)` | adds a guide, and optionally a routing line |
| `api.deck_theme(name, theme)` | adds a look for decks |
| `api.on_turn_end(fn)` | calls `fn(session_id, turn_number, status)` after each turn; it must not raise or block |
| `api.sql(query)` | DuckDB SQL over the engine → `pyarrow.Table` |
| `api.save_table(name, table, query=None)` | keeps a table as `cache.<name>` |
| `api.workspace`, `api.path(relative, must_exist=False)` | the calling chat's workspace; a path inside it |
| `api.setting(key, default=None)` | a setting, read only |
| `api.log(message)` | a line in the server's log |
| `api.id`, `api.name`, `api.version` | the plugin's own |
