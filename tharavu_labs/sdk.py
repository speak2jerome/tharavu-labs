"""The SDK: what plugins and connectors are written against.

A plugin is a module with ``register(api)``::

    from tharavu_labs.sdk import Arg, Connector, Field, Result, ok, fail, rows_table, rows_to_arrow

    class Inventory(Connector):
        type, label, category = "inventory_api", "Inventory API", "API"
        query_language = "path"
        query_help = "A path such as /stock?site=PNQ"
        fields = [Field("base_url", "Base URL", required=True), Field("token", "API token", "password", secret=True)]

        def test(self) -> str: ...
        def objects(self) -> list[dict]: ...
        def columns(self, schema, name) -> list[dict]: ...
        def read_object(self, schema, name, max_rows) -> Result: ...
        def query(self, query, max_rows) -> Result: ...

    def register(api):
        api.connector(Inventory)

        @api.command("reorder", "Items below their reorder point.", [Arg("--site", "one site", required=False)])
        def reorder(site=None):
            t = api.sql("SELECT sku, on_hand, reorder_point FROM cache.stock WHERE on_hand < reorder_point")
            return ok(f"{t.num_rows} item(s) to reorder", table=rows_table(t.column_names, [list(r.values()) for r in t.to_pylist()]))

        api.skill("skills/cohort.py")                     # runs in the sandbox
        api.guide("inventory", "# Inventory\\n…", route=("Stock levels and reorders", "`da reorder`", "guessing from sales"))

What each name is
-----------------
``Connector``         the base class of a data source. Construct nothing yourself: the gateway builds it from the
                      stored connection (``self.p("key")`` for a parameter, ``self.s("key")`` for a secret).
``Field``             one input of the connection form. ``secret=True`` keeps its value encrypted in the vault and
                      out of every output.
``Result``            what a read returns: a ``pyarrow.Table``, whether it was cut at ``max_rows``, and notes.
``ConnectorError``    raise it with a message the analyst can act on (never one that contains a secret).
``rows_to_arrow`` / ``records_to_arrow`` / ``fetch_cursor``   rows, documents or a DB-API cursor into Arrow.
``Arg``               an argument of a command: ``Arg("table")``, ``Arg("--top", "how many", "int", False, 10)``.
``ok`` / ``fail``     a command's result. ``ok(summary, table=…, text=…, notes=[…], saved=[…], hint=…)``.
``rows_table``        ``{"columns", "rows"}`` in the shape a result's ``table`` takes.
``PluginAPI``         the type of the ``api`` object (see da_server/plugins.py for every method).

Rules a connector must keep
---------------------------
* Read only. A connector with a SQL ``dialect`` calls ``self.guard(query)`` before running anything: it refuses
  statements that write and statements that reveal who is connected. One without SQL must not offer a write.
* Honour ``max_rows``: read at most ``max_rows + 1`` rows and set ``truncated`` when there were more.
* Put no secret in an exception, a note or a column. (The gateway scrubs known secret values from all output as a
  last line of defence; it cannot scrub a secret it has never seen, such as a token you derived.)
* ``close()`` what you opened.

``tharavu_labs.testing.check_connector`` checks these against a live source.
"""
from da_server.commands import Arg, fail, ok, rows_table, table_result
from da_server.connectors.base import Connector, ConnectorError, Field, Result, fetch_cursor, quote_ident, records_to_arrow, rows_to_arrow
from da_server.plugins import PluginAPI, PluginError
from da_server.sqlguard import ReadOnlyViolation

__all__ = ["Arg", "Connector", "ConnectorError", "Field", "PluginAPI", "PluginError", "ReadOnlyViolation", "Result", "fail", "fetch_cursor", "ok",
           "quote_ident", "records_to_arrow", "rows_table", "rows_to_arrow", "table_result"]
