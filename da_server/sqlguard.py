"""Read-only guard for queries sent to source databases.

A connection in ``read`` mode (the default) accepts exactly one statement and it must only read. The guard parses
the statement with sqlglot in the source's dialect; when sqlglot cannot parse vendor syntax it falls back to a
conservative keyword check. This is one layer of three: connectors also open read-only transactions where the
database supports them, and the recommended setup is a database account that can only SELECT.
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp


class ReadOnlyViolation(PermissionError):
    pass


# functions that read files, reach the network or run commands from inside a SELECT
_BAD_FUNC = re.compile(
    r"^(pg_read_|pg_ls_|pg_stat_file|lo_import|lo_export|dblink|copy_|load_file|openrowset|opendatasource|openquery|"
    r"xp_|sp_|utl_|dbms_|sys_eval|sys_exec|httpuritype|ctxsys|pg_sleep|sleep$|benchmark$|waitfor)", re.I)
_BAD_WORDS = re.compile(
    r"\b(insert|update|delete|merge|upsert|replace|drop|alter|create|truncate|grant|revoke|exec|execute|call|"
    r"attach|detach|copy|load|install|set|use|commit|rollback|begin|declare|shutdown|kill|backup|restore|"
    r"outfile|dumpfile|openrowset|opendatasource|xp_cmdshell)\b", re.I)
_WRITE_NODES = tuple(getattr(exp, n) for n in (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable", "Command",
    "Grant", "Transaction", "Commit", "Rollback", "Use", "Set", "Copy", "LoadData", "Into", "Attach", "Detach",
    "Pragma", "Kill", "Analyze", "Refresh", "Cache", "Uncache", "Execute") if hasattr(exp, n))
_READ_ROOTS = tuple(getattr(exp, n) for n in ("Select", "Union", "Intersect", "Except", "Subquery", "Values",
                                              "Describe", "Show", "With", "Table", "SetOperation") if hasattr(exp, n))


class IdentityQuery(PermissionError):
    """The query asks the source about the connection itself: who is logged in, from where, on which server."""


# The analyst refers to a source by name and must not learn the login or the server behind it. A query can ask the
# source for exactly that (SELECT CURRENT_USER, @@SERVERNAME, pg_stat_activity …), so those are refused before they
# run. A block list cannot be complete; error messages are scrubbed of host and login names as a second layer.
_GRANT_VIEWS = (r"role_table_grants|role_column_grants|role_routine_grants|role_usage_grants|role_udt_grants|"
                r"table_privileges|column_privileges|routine_privileges|usage_privileges|udt_privileges|"
                r"schema_privileges|user_privileges|applicable_roles|enabled_roles|administrable_role_authorizations|"
                r"user_mappings|user_mapping_options|foreign_servers|foreign_server_options")
_ID_ANY = [r"\b(current_user|session_user|system_user|current_role)\b", rf"\b({_GRANT_VIEWS})\b"]
_ID_BY_DIALECT = {
    "postgres": [
        r"\b(inet_server_addr|inet_server_port|inet_client_addr|inet_client_port|current_setting|pg_get_userbyid|"
        r"pg_conf_load_time|pg_current_logfile)\s*\(",
        r"\bpg_(stat_activity|user|users|roles|authid|auth_members|shadow|group|hba_file_rules|ident_file_mappings|"
        r"settings|file_settings|stat_ssl|stat_gssapi|stat_replication|stat_wal_receiver|stat_subscription|"
        r"subscription|user_mapping|foreign_server|db_role_setting|replication_slots)\b",
        r"^\s*show\s+(all|port|listen_addresses|hba_file|ident_file|config_file|data_directory|"
        r"session_authorization|role|unix_socket_directories|external_pid_file|primary_conninfo|cluster_name|"
        r"krb_\w+|ssl_\w+)\b",
    ],
    "tsql": [
        r"\b(suser_sname|suser_name|suser_id|suser_sid|user_name|original_login|host_name|serverproperty|"
        r"connectionproperty)\s*\(",
        r"@@(servername|servicename|remserver)\b",
        r"\b(dm_exec_connections|dm_exec_sessions|dm_exec_requests|dm_tcp_listener_states|dm_server_services|"
        r"dm_os_host_info|dm_os_cluster_nodes|dm_server_registry|server_principals|sql_logins|database_principals|"
        r"server_permissions|database_permissions|linked_logins|login_token|user_token|sysprocesses|syslogins|"
        r"sysusers|sysservers)\b",
        r"\bsys\.(servers|credentials|database_scoped_credentials|endpoints|tcp_endpoints)\b",
    ],
    "mysql": [
        r"\b(user|session_user|system_user|current_role|connection_id)\s*\(",
        r"@@(global\.|session\.|local\.)?(hostname|port|bind_address|report_host|report_user|socket|server_uuid|"
        r"proxy_user|external_user|admin_address|datadir|basedir|pid_file|log_error|general_log_file|init_connect|"
        r"mysqlx_\w+|ssl_\w+)\b",
        r"\bmysql\.(user|db|tables_priv|columns_priv|procs_priv|proxies_priv|global_grants|role_edges|default_roles|"
        r"servers|password_history)\b",
        r"\bprocesslist\b", r"\bperformance_schema\.",
        r"\bsys\.(session|session_ssl_status|host_summary\w*|user_summary\w*|x\$\w+)\b",
        r"^\s*show\s+(grants|privileges|(full\s+)?processlist|(global\s+|session\s+)?(variables|status)|slave|replica|"
        r"master|binary|binlog|engine|plugins|open\s+tables)\b",
    ],
    "oracle": [
        r"\b(sys_context|userenv)\s*\(", r"\b(ora_login_user|ora_database_name|ora_client_ip_address|global_name)\b",
        r"\b(all_users|dba_users|user_users|dba_roles|session_roles|user_role_privs|dba_role_privs|role_role_privs|"
        r"session_privs|user_sys_privs|dba_sys_privs|user_tab_privs\w*|all_tab_privs\w*|dba_tab_privs\w*|"
        r"all_db_links|dba_db_links|user_db_links|proxy_users|dba_profiles)\b",
        r"\bg?v_?\$\w+",
    ],
}
# USER without parentheses is "who am I" in PostgreSQL, SQL Server and Oracle (a column of that name has to be
# quoted there, so the bare word is always the keyword). In MySQL a column may be called user, so only USER() counts.
_BARE_USER = re.compile(r"""(?<![\w.$#@"`\[])user(?![\w$#"`\]]|\s*[.(])""", re.I)
_ID_COMPILED = {d: [re.compile(p, re.I | re.M) for p in _ID_ANY + pats] for d, pats in _ID_BY_DIALECT.items()}


def check_identity(sql: str, dialect: str | None) -> None:
    """Raise IdentityQuery when `sql` asks the source who or where the connection is."""
    if not sql or dialect not in _ID_COMPILED:
        return
    plain = strip_comments_and_literals(sql)
    unquoted = re.sub(r'["`\[\]]', "", plain)                # "pg_roles", [sys].[servers], `mysql`.`user`
    hit = None
    for rx in _ID_COMPILED[dialect]:
        m = rx.search(unquoted)
        if m:
            hit = m.group(0)
            break
    if hit is None and dialect in ("postgres", "tsql", "oracle"):
        m = _BARE_USER.search(plain)
        hit = m.group(0) if m else None
    if hit:
        hit = " ".join(hit.split()).rstrip("( ").upper()
        raise IdentityQuery(f"this query asks the source about the connection itself ({hit}): login names, server "
                            "addresses and session details are not available to the analyst")


def strip_comments_and_literals(sql: str) -> str:
    """Remove comments and blank out string literals, so keyword checks do not trip on data."""
    out, i, n = [], 0, len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            j = sql.find("\n", i)
            i = n if j < 0 else j
        elif ch == "/" and nxt == "*":
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
        elif ch in ("'", '"', "`"):
            q, j = ch, i + 1
            while j < n:
                if sql[j] == q:
                    if j + 1 < n and sql[j + 1] == q:
                        j += 2
                        continue
                    break
                if sql[j] == "\\" and q == "'" and j + 1 < n:
                    j += 2
                    continue
                j += 1
            out.append(q + q if q == "'" else sql[i:j + 1])
            i = j + 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def split_statements(sql: str) -> list[str]:
    bare = strip_comments_and_literals(sql)
    return [s for s in (p.strip() for p in bare.split(";")) if s]


def check_read_only(sql: str, dialect: str | None = None) -> None:
    """Raise ReadOnlyViolation unless `sql` is a single read-only statement."""
    if not sql or not sql.strip():
        raise ReadOnlyViolation("empty query")
    if len(split_statements(sql)) != 1:
        raise ReadOnlyViolation("exactly one statement is allowed per call (no ';'-separated batches)")
    bare = strip_comments_and_literals(sql).strip().rstrip(";").strip()
    lead = bare.lstrip("( \t\r\n")
    first = re.split(r"[\s(]", lead, maxsplit=1)[0].lower() if lead else ""
    if first not in ("select", "with", "show", "describe", "desc", "explain", "values", "table"):
        raise ReadOnlyViolation(f"this connection is read-only: statements must start with SELECT or WITH, not "
                                f"{first.upper() or 'nothing'}")
    try:
        trees = [t for t in sqlglot.parse(sql, read=dialect) if t is not None]
    except Exception:
        trees = None
    if trees is None:
        # vendor syntax sqlglot cannot parse: fall back to a keyword check on the comment- and literal-free text
        m = _BAD_WORDS.search(bare)
        if m:
            raise ReadOnlyViolation(f"this connection is read-only: '{m.group(1).upper()}' is not allowed")
        return
    if len(trees) != 1:
        raise ReadOnlyViolation("exactly one statement is allowed per call")
    tree = trees[0]
    if not isinstance(tree, _READ_ROOTS):
        raise ReadOnlyViolation(f"this connection is read-only: {type(tree).__name__.upper()} statements are not allowed")
    for node in tree.walk():
        if isinstance(node, _WRITE_NODES):
            raise ReadOnlyViolation(f"this connection is read-only: {type(node).__name__.upper()} is not allowed")
        if isinstance(node, exp.Lock):
            raise ReadOnlyViolation("locking reads (FOR UPDATE / FOR SHARE) are not allowed on a read-only connection")
        if isinstance(node, (exp.Anonymous, exp.Func)):
            name = node.name if isinstance(node, exp.Anonymous) else (node.sql_name() if hasattr(node, "sql_name") else "")
            if name and _BAD_FUNC.match(name):
                raise ReadOnlyViolation(f"function {name.upper()} is not allowed on a read-only connection")
        if isinstance(node, exp.Dot):                       # package.function(), e.g. UTL_HTTP.REQUEST
            head = node.this.name if hasattr(node.this, "name") else ""
            if head and _BAD_FUNC.match(head + "_") or (head and _BAD_FUNC.match(head)):
                raise ReadOnlyViolation(f"{head.upper()} package calls are not allowed on a read-only connection")
