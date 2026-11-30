"""REST / JSON API connector (also covers PostgREST, OData-style and similar read APIs).

The agent's sandbox has no network. An API is reachable only as a named connection whose base URL the user
configured; the agent supplies a path and query parameters under that base URL, never a host.
"""
from __future__ import annotations

import io
import json
from urllib.parse import urlsplit

import httpx

from ..sqlguard import ReadOnlyViolation
from .base import Connector, ConnectorError, Field, Result, records_to_arrow, rows_to_arrow

RECORD_KEYS = ("data", "items", "results", "records", "value", "rows", "result", "content")


def dig(obj, path: str):
    for part in [p for p in path.split(".") if p]:
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            raise ConnectorError(f"records path '{path}' not found in the response")
    return obj


class Rest(Connector):
    type, label, icon, category = "rest", "REST / JSON API (incl. PostgREST)", "api", "API"
    query_language = "path"
    query_help = ('A path under the base URL, e.g. "/customers?segment=eq.HNI&limit=1000", or JSON: {"path": '
                  '"/customers", "params": {"segment": "eq.HNI"}, "records": "data.items"}. GET only. The response '
                  'must be JSON (a list of objects, or an object containing one) or CSV.')
    fields = [
        Field("base_url", "Base URL", required=True, help="For example https://api.example.com/v1"),
        Field("auth", "Authentication", "select", options=["none", "bearer", "header", "basic", "query"], default="none"),
        Field("auth_name", "Header or query-parameter name", help="For 'header' (e.g. X-API-Key) or 'query' (e.g. api_key)"),
        Field("user", "User (basic auth)"),
        Field("token", "Token / API key / password", "password", secret=True),
        Field("records", "Default records path", help="Where the row list lives in the response, e.g. data.items"),
        Field("endpoints", "Known endpoints", "textarea", help="Optional, one path per line: listed as tables"),
        Field("verify_tls", "Verify TLS certificates", "bool", default=True),
        Field("timeout_s", "Timeout (seconds)", "number", default=60),
    ]

    def _client(self) -> httpx.Client:
        headers, params, auth = {"Accept": "application/json, text/csv;q=0.9"}, {}, None
        kind, token = self.p("auth"), self.s("token")
        if kind == "bearer" and token:
            headers["Authorization"] = f"Bearer {token}"
        elif kind == "header" and token:
            headers[self.p("auth_name") or "X-API-Key"] = token
        elif kind == "basic":
            auth = (self.p("user") or "", token or "")
        elif kind == "query" and token:
            params[self.p("auth_name") or "api_key"] = token
        base = str(self.p("base_url")).rstrip("/")
        if urlsplit(base).scheme not in ("http", "https"):
            raise ConnectorError("the base URL must start with http:// or https://")
        return httpx.Client(base_url=base, headers=headers, params=params, auth=auth, follow_redirects=False,
                            timeout=float(self.p("timeout_s")), verify=bool(self.p("verify_tls")))

    def _get(self, path: str, params: dict | None = None) -> httpx.Response:
        if not path.startswith("/") or path.startswith("//") or "://" in path.split("?")[0]:
            raise ConnectorError('the path must start with "/" and stay under the connection\'s base URL')
        with self._client() as c:
            r = c.get(path.lstrip("/") if str(c.base_url).endswith("/") else path, params=params or None)
        if r.is_redirect:
            raise ConnectorError(f"the API answered with a redirect ({r.status_code}); redirects are not followed")
        if r.status_code >= 400:
            raise ConnectorError(f"the API returned HTTP {r.status_code}: {r.text[:300]}")
        return r

    def test(self) -> str:
        with self._client() as c:
            r = c.get("")
        if r.status_code in (401, 403):
            raise ConnectorError(f"the API rejected the credentials (HTTP {r.status_code})")
        return f"HTTP {r.status_code} from {urlsplit(str(self.p('base_url'))).netloc}"

    def objects(self):
        names = [ln.strip() for ln in str(self.p("endpoints") or "").splitlines() if ln.strip()]
        if not names:
            try:                                 # PostgREST and many others publish an OpenAPI document at the root
                doc = self._get("/").json()
                names = [p for p in (doc.get("paths") or {}) if p not in ("/",) and "{" not in p and not p.startswith("/rpc/")]
            except Exception:
                names = []
        return [{"schema": None, "name": n.strip("/").replace("/", "_") or "root", "kind": "endpoint", "rows": None,
                 "path": n if n.startswith("/") else "/" + n} for n in names]

    def columns(self, schema, name):
        table = self.read_object(schema, name, 50).table
        return [{"name": f.name, "type": str(f.type)} for f in table.schema]

    def read_object(self, schema, name, max_rows):
        path = next((o["path"] for o in self.objects() if o["name"] == name), "/" + name.replace("__", "/"))
        return self.query(path, max_rows)

    def query(self, query: str, max_rows: int) -> Result:
        q = query.strip()
        spec = {"path": q}
        if q.startswith("{"):
            try:
                spec = json.loads(q)
            except ValueError as e:
                raise ConnectorError(f"the request is not valid JSON: {e}") from None
            if (spec.get("method") or "GET").upper() != "GET":
                raise ReadOnlyViolation("only GET requests are allowed")
        r = self._get(str(spec.get("path") or ""), spec.get("params"))
        ctype = r.headers.get("content-type", "")
        if "csv" in ctype:
            import pyarrow.csv as pacsv
            table = pacsv.read_csv(io.BytesIO(r.content))
            return Result(table.slice(0, max_rows), table.num_rows > max_rows)
        try:
            body = r.json()
        except ValueError:
            raise ConnectorError(f"the response is not JSON or CSV (content-type {ctype or 'unknown'})") from None
        path = spec.get("records") or self.p("records")
        if path:
            body = dig(body, path)
        elif isinstance(body, dict):
            for k in RECORD_KEYS:
                if isinstance(body.get(k), list):
                    body = body[k]
                    break
        if isinstance(body, dict):
            body = [body]
        if not isinstance(body, list):
            return Result(rows_to_arrow(["value"], [[body]]))
        records = [x if isinstance(x, dict) else {"value": x} for x in body]
        return Result(records_to_arrow(records[:max_rows]), len(records) > max_rows)
