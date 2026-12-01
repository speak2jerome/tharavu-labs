"""NoSQL connectors: Cassandra and MongoDB."""
from __future__ import annotations

import json
import re

from ..sqlguard import IdentityQuery, ReadOnlyViolation, split_statements, strip_comments_and_literals
from .base import Connector, ConnectorError, Field, Result, records_to_arrow, rows_to_arrow, driver

# what would tell the analyst who or where the connection is (see sqlguard.check_identity)
_CQL_IDENTITY = re.compile(r"\bsystem\.(local|peers|peers_v2)\b|\bsystem_auth\.|\bsystem_traces\.|"
                           r"\bsystem_views\.(clients|settings|system_properties|gossip_info|internode_\w+)\b")
_MONGO_IDENTITY_STAGES = {"$currentOp", "$listSessions", "$listLocalSessions", "$indexStats", "$collStats",
                          "$planCacheStats", "$shardedDataDistribution"}

SYSTEM_KEYSPACES = {"system", "system_schema", "system_auth", "system_distributed", "system_traces",
                    "system_views", "system_virtual_schema"}


# ------------------------------------------------------------------------------------------ Cassandra
class Cassandra(Connector):
    type, label, icon, category = "cassandra", "Cassandra / ScyllaDB", "cassandra", "NoSQL"
    query_language = "CQL"
    query_help = ("CQL. Tables are `keyspace.table`. Filter on the partition key; other filters need ALLOW "
                  "FILTERING. There are no joins or GROUP BY across partitions: pull the rows, then aggregate with "
                  "`da sql`.")
    fields = [
        Field("hosts", "Contact points", required=True, default="localhost", help="Comma-separated hosts"),
        Field("port", "Port", "number", required=True, default=9042),
        Field("keyspace", "Default keyspace"),
        Field("user", "User"),
        Field("password", "Password", "password", secret=True),
        Field("datacenter", "Local datacenter", help="Only needed for multi-datacenter clusters"),
        Field("timeout_s", "Query timeout (seconds)", "number", default=120),
    ]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._cluster = self._session = None

    def session(self):
        if self._session is None:
            driver("cassandra", "Cassandra", "cassandra")
            from cassandra.auth import PlainTextAuthProvider
            # Importing cassandra.cluster needs an event loop it can use. Python 3.12 removed asyncore and the
            # driver has no libev build for Windows, so the `pyasyncore` backport is a required dependency here.
            from cassandra.cluster import Cluster
            from cassandra.policies import DCAwareRoundRobinPolicy, RoundRobinPolicy
            from cassandra.query import tuple_factory
            auth = PlainTextAuthProvider(self.p("user"), self.s("password") or "") if self.p("user") else None
            hosts = [h.strip() for h in str(self.p("hosts")).split(",") if h.strip()]
            policy = DCAwareRoundRobinPolicy(local_dc=self.p("datacenter")) if self.p("datacenter") else RoundRobinPolicy()
            self._cluster = Cluster(contact_points=hosts, port=int(self.p("port")), auth_provider=auth,
                                    connect_timeout=10, load_balancing_policy=policy, protocol_version=4)
            self._session = self._cluster.connect()
            self._session.row_factory = tuple_factory
            self._session.default_timeout = float(self.p("timeout_s"))
            self._session.default_fetch_size = 5000
        return self._session

    def close(self) -> None:
        if self._cluster is not None:
            try:
                self._cluster.shutdown()
            finally:
                self._cluster = self._session = None

    def guard(self, query: str) -> None:
        bare = strip_comments_and_literals(query).strip().lower()
        m = _CQL_IDENTITY.search(bare.replace('"', ""))
        if m:                                    # node addresses, roles, connected clients
            raise IdentityQuery(f"this query asks the source about the connection itself ({m.group(0).rstrip('.')}): "
                                "login names, server addresses and session details are not available to the analyst")
        if self.mode != "read":
            return
        if len(split_statements(query)) != 1:
            raise ReadOnlyViolation("exactly one CQL statement is allowed per call")
        if not bare.startswith("select"):
            raise ReadOnlyViolation("this connection is read-only: only SELECT statements are allowed")

    @staticmethod
    def _plain(v):
        name = type(v).__name__
        if name == "Date":                       # cassandra.util.Date
            return v.date()
        if name == "Time":
            return str(v)
        if name in ("OrderedMapSerializedKey", "OrderedMap"):
            return {str(k): Cassandra._plain(x) for k, x in v.items()}
        if name in ("SortedSet", "ImmutableSortedSet"):
            return [Cassandra._plain(x) for x in v]
        return v

    def _run(self, cql: str, max_rows: int) -> Result:
        rs = self.session().execute(cql)
        names = list(rs.column_names or [])
        rows = []
        for row in rs:                           # pages are fetched as iteration advances
            rows.append([self._plain(v) for v in row])
            if len(rows) > max_rows:
                break
        return Result(rows_to_arrow(names, rows[:max_rows]), len(rows) > max_rows)

    def test(self) -> str:
        row = self.session().execute("SELECT release_version, cluster_name FROM system.local").one()
        return f"Cassandra {row[0]} (cluster {row[1]})"

    def objects(self):
        rows = self.session().execute("SELECT keyspace_name, table_name FROM system_schema.tables")
        out = [{"schema": r[0], "name": r[1], "kind": "table", "rows": None} for r in rows if r[0] not in SYSTEM_KEYSPACES]
        views = self.session().execute("SELECT keyspace_name, view_name FROM system_schema.views")
        out += [{"schema": r[0], "name": r[1], "kind": "view", "rows": None} for r in views if r[0] not in SYSTEM_KEYSPACES]
        return sorted(out, key=lambda o: (o["schema"], o["name"]))

    def columns(self, schema, name):
        rows = self.session().execute(
            "SELECT column_name, type, kind, position FROM system_schema.columns WHERE keyspace_name = %s "
            "AND table_name = %s", (schema or self.p("keyspace"), name))
        order = {"partition_key": 0, "clustering": 1, "static": 2, "regular": 3}
        rows = sorted(rows, key=lambda r: (order.get(r[2], 9), r[3], r[0]))
        return [{"name": r[0], "type": r[1] + ("" if r[2] == "regular" else f" [{r[2].replace('_', ' ')}]")}
                for r in rows]

    def _ident(self, schema, name) -> str:
        ks = schema or self.p("keyspace")
        if not ks:
            raise ConnectorError("give the keyspace: keyspace.table")
        for part in (ks, name):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part):
                raise ConnectorError(f"invalid identifier: {part}")
        return f'"{ks}"."{name}"' if (ks != ks.lower() or name != name.lower()) else f"{ks}.{name}"

    def query(self, query: str, max_rows: int) -> Result:
        self.guard(query)
        return self._run(query.strip().rstrip(";"), max_rows)

    def read_object(self, schema, name, max_rows):
        return self._run(f"SELECT * FROM {self._ident(schema, name)}", max_rows)

    def count(self, schema, name):
        try:
            return int(self.session().execute(f"SELECT COUNT(*) FROM {self._ident(schema, name)}", timeout=30).one()[0])
        except Exception:
            return None                          # a full-table count can time out on a big table: unknown


# ------------------------------------------------------------------------------------------ MongoDB
_WRITE_STAGES = {"$out", "$merge"}
_CODE_OPERATORS = {"$where", "$function", "$accumulator"}


def _system_collection(spec: dict) -> str | None:
    """A `system.*` collection (users, profile, sessions …) named as the target or inside $lookup / $unionWith."""
    def walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if (k in ("from", "coll", "collection", "$unionWith") and isinstance(v, str)
                        and v.lower().startswith("system.")):
                    return v
                hit = walk(v)
                if hit:
                    return hit
        elif isinstance(obj, list):
            for v in obj:
                hit = walk(v)
                if hit:
                    return hit
        return None
    return walk({"collection": spec.get("collection"), "pipeline": spec.get("pipeline")})


def _find_keys(obj, keys: set[str]) -> str | None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys:
                return k
            hit = _find_keys(v, keys)
            if hit:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = _find_keys(v, keys)
            if hit:
                return hit
    return None


class MongoDB(Connector):
    type, label, icon, category = "mongodb", "MongoDB", "mongodb", "NoSQL"
    query_language = "JSON"
    query_help = ('A JSON request: {"collection": "c", "filter": {...}, "projection": {...}, "sort": {"f": -1}, '
                  '"limit": n} or {"collection": "c", "pipeline": [ ...aggregation stages... ]}. Dates use extended '
                  'JSON: {"$date": "2026-01-01T00:00:00Z"}. Nested fields come back flattened as a_b.')
    fields = [
        Field("host", "Host", required=True, default="localhost"),
        Field("port", "Port", "number", required=True, default=27017),
        Field("database", "Database", required=True),
        Field("user", "User"),
        Field("password", "Password", "password", secret=True),
        Field("auth_source", "Authentication database", default="admin"),
        Field("tls", "Use TLS", "bool", default=False),
        Field("uri", "Connection URI (optional, replaces the fields above)", "password", secret=True,
              help="mongodb+srv://… Stored encrypted because it may contain a password."),
        Field("timeout_s", "Query timeout (seconds)", "number", default=120),
    ]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._client = None

    def db(self):
        if self._client is None:
            driver("pymongo", "MongoDB")
            from pymongo import MongoClient
            common = dict(serverSelectionTimeoutMS=8000, connectTimeoutMS=8000,
                          socketTimeoutMS=int(self.p("timeout_s")) * 1000, appname="Tharavu Labs")
            if self.s("uri"):
                self._client = MongoClient(self.s("uri"), **common)
            else:
                auth = dict(username=self.p("user"), password=self.s("password") or "",
                            authSource=self.p("auth_source")) if self.p("user") else {}
                self._client = MongoClient(host=self.p("host"), port=int(self.p("port")), tls=bool(self.p("tls")),
                                           **auth, **common)
        return self._client[self.p("database")]

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None

    @staticmethod
    def _plain(doc):
        if isinstance(doc, dict):
            return {k: MongoDB._plain(v) for k, v in doc.items()}
        if isinstance(doc, list):
            return [MongoDB._plain(v) for v in doc]
        name = type(doc).__name__
        if name == "ObjectId":
            return str(doc)
        if name == "Decimal128":
            return doc.to_decimal()
        if name in ("Int64",):
            return int(doc)
        if name in ("Binary",):
            return bytes(doc)
        return doc

    def test(self) -> str:
        info = self.db().client.server_info()
        self.db().list_collection_names()        # proves the user can read this database
        return f"MongoDB {info.get('version')}"

    def objects(self):
        db = self.db()
        out = []
        for spec in db.list_collections():
            name = spec["name"]
            if name.startswith("system."):
                continue
            kind = "view" if spec.get("type") == "view" else "collection"
            rows = None
            if kind == "collection":
                try:
                    rows = int(db[name].estimated_document_count())
                except Exception:
                    rows = None
            out.append({"schema": None, "name": name, "kind": kind, "rows": rows})
        return sorted(out, key=lambda o: o["name"])

    def columns(self, schema, name):
        docs = [self._plain(d) for d in self.db()[name].find({}, limit=200)]
        table = records_to_arrow(docs)
        return [{"name": f.name, "type": str(f.type)} for f in table.schema]

    def count(self, schema, name):
        try:
            return int(self.db()[name].estimated_document_count())
        except Exception:
            return None

    def read_object(self, schema, name, max_rows):
        docs = [self._plain(d) for d in self.db()[name].find({}, limit=max_rows + 1)]
        return Result(records_to_arrow(docs[:max_rows]), len(docs) > max_rows)

    def query(self, query: str, max_rows: int) -> Result:
        from bson import json_util
        try:
            spec = json_util.loads(query)
        except (ValueError, TypeError) as e:
            raise ConnectorError(f"the MongoDB request must be JSON ({e}). {self.query_help}") from None
        if not isinstance(spec, dict) or not spec.get("collection"):
            raise ConnectorError('the request needs a "collection". ' + self.query_help)
        unknown = set(spec) - {"collection", "filter", "projection", "sort", "limit", "skip", "pipeline"}
        if unknown:
            raise ConnectorError(f"unknown keys in the request: {sorted(unknown)}. " + self.query_help)
        if self.mode == "read":
            stage = _find_keys(spec.get("pipeline"), _WRITE_STAGES)
            if stage:
                raise ReadOnlyViolation(f"this connection is read-only: the {stage} stage writes data")
        code = _find_keys(spec, _CODE_OPERATORS)
        if code:
            raise ReadOnlyViolation(f"{code} runs JavaScript on the server and is not allowed")
        who = _find_keys(spec.get("pipeline"), _MONGO_IDENTITY_STAGES) or _system_collection(spec)
        if who:
            raise IdentityQuery(f"this request asks the source about the connection itself ({who}): login names, "
                                "server addresses and session details are not available to the analyst")
        coll = self.db()[spec["collection"]]
        if "pipeline" in spec:
            if not isinstance(spec["pipeline"], list):
                raise ConnectorError('"pipeline" must be a list of stages')
            cur = coll.aggregate(spec["pipeline"], allowDiskUse=True, maxTimeMS=int(self.p("timeout_s")) * 1000)
            limit = max_rows
        else:
            limit = min(int(spec.get("limit") or max_rows), max_rows)
            sort = spec.get("sort")
            if isinstance(sort, dict):
                sort = list(sort.items())
            cur = coll.find(spec.get("filter") or {}, spec.get("projection"), sort=sort,
                            skip=int(spec.get("skip") or 0), limit=limit + 1,
                            max_time_ms=int(self.p("timeout_s")) * 1000)
        docs = []
        for d in cur:
            docs.append(self._plain(d))
            if len(docs) > limit:
                break
        notes = []
        if docs and any(isinstance(v, (dict, list)) for v in docs[0].values()):
            notes.append("nested objects were flattened to a_b columns; arrays are JSON text")
        return Result(records_to_arrow(docs[:limit]), len(docs) > limit, notes)


def describe_json(value) -> str:
    return json.dumps(value, default=str)[:200]
