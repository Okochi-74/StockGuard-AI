"""Tenant-aware database connections for InvenTrack V3.

SQLite mode stores one database per account. PostgreSQL mode stores each
account in an isolated schema in the configured DATABASE_URL database.
"""
from pathlib import Path
from contextvars import ContextVar
import os, re, sqlite3

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "inventrack.sqlite3"
TENANT = ContextVar("inventrack_tenant", default=None)
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

class HybridRow(dict):
    def __getitem__(self, key):
        if isinstance(key, int): return list(self.values())[key]
        return super().__getitem__(key)

def _pg_connection(schema="public"):
    try:
        import psycopg
        from psycopg import sql
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError("PostgreSQL mode requires psycopg[binary]. Install backend requirements.") from exc
    def hybrid_factory(cursor):
        names=[column.name for column in cursor.description] if cursor.description else []
        return lambda values: HybridRow(zip(names, values))
    conn = psycopg.connect(DATABASE_URL, row_factory=hybrid_factory)
    safe = re.sub(r"[^a-zA-Z0-9_]", "", schema)
    conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(safe)))
    return conn

class PGCursor:
    def __init__(self, cursor, lastrowid=None): self.cursor, self.lastrowid = cursor, lastrowid
    def fetchone(self): return self.cursor.fetchone()
    def fetchall(self): return self.cursor.fetchall()
    def __iter__(self): return iter(self.cursor)
    @property
    def rowcount(self): return self.cursor.rowcount

class PGConnection:
    def __init__(self, conn): self.conn=conn
    def __enter__(self): return self
    def __exit__(self, typ, value, tb):
        if typ: self.conn.rollback()
        else: self.conn.commit()
        self.conn.close()
    def execute(self, query, params=()):
        q=query.strip()
        q=re.sub(r"INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY", q, flags=re.I)
        ignored=bool(re.match(r"INSERT OR IGNORE INTO", q, re.I))
        q=re.sub(r"INSERT OR IGNORE INTO", "INSERT INTO", q, flags=re.I)
        q=q.replace("?", "%s")
        if ignored: q += " ON CONFLICT DO NOTHING"
        if re.match(r"INSERT INTO (products|invoices)\b", q, re.I) and "RETURNING" not in q.upper(): q += " RETURNING id"
        cur=self.conn.execute(q, params)
        last=None
        if "RETURNING id" in q.upper():
            row=cur.fetchone(); last=row["id"] if row else None
        return PGCursor(cur,last)
    def executemany(self, query, rows):
        q=query.strip().replace("?", "%s")
        ignored=bool(re.match(r"INSERT OR IGNORE INTO", q, re.I))
        q=re.sub(r"INSERT OR IGNORE INTO", "INSERT INTO", q, flags=re.I)
        if ignored: q += " ON CONFLICT DO NOTHING"
        return PGCursor(self.conn.cursor().executemany(q.replace("?", "%s"), rows))
    def executescript(self, script):
        cur=None
        for statement in script.split(";"):
            if statement.strip(): cur=self.execute(statement)
        return cur

def get_auth_connection():
    if DATABASE_URL:
        return PGConnection(_pg_connection("public"))
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c=sqlite3.connect(DB_PATH); c.row_factory=sqlite3.Row; c.execute("PRAGMA foreign_keys=ON"); return c

def get_connection():
    tenant=TENANT.get()
    if DATABASE_URL:
        schema = "tenant_" + str(tenant) if tenant else "public"
        return PGConnection(_pg_connection(schema))
    if tenant:
        path=ROOT / "data" / "tenants" / f"{tenant}.sqlite3"
    else: path=DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    c=sqlite3.connect(path); c.row_factory=sqlite3.Row; c.execute("PRAGMA foreign_keys=ON"); return c

def initialize_auth_database():
    with get_auth_connection() as c:
        if DATABASE_URL:
            c.execute("""CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, store_name TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'owner', created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        else:
            c.execute("""CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, store_name TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'owner', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")

def initialize_database():
    """Create tenant tables and demo data once for the active tenant."""
    with get_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, sku TEXT UNIQUE NOT NULL, category TEXT NOT NULL DEFAULT 'General', cost_price REAL NOT NULL DEFAULT 0, selling_price REAL NOT NULL DEFAULT 0, stock INTEGER NOT NULL DEFAULT 0, reorder_level INTEGER NOT NULL DEFAULT 5, supplier TEXT DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS invoices (id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_number TEXT UNIQUE NOT NULL, subtotal REAL NOT NULL, discount REAL NOT NULL DEFAULT 0, gst REAL NOT NULL DEFAULT 0, total REAL NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS invoice_items (id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE, product_id INTEGER NOT NULL REFERENCES products(id), product_name TEXT NOT NULL, quantity INTEGER NOT NULL, unit_price REAL NOT NULL, unit_cost REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS loss_cases (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT NOT NULL, severity TEXT NOT NULL, potential_impact REAL NOT NULL, details TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'New', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS policies (id INTEGER PRIMARY KEY CHECK (id = 1), max_discount_percent REAL NOT NULL DEFAULT 10, gst_percent REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            """
        )
        product_count = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if product_count == 0:
            demo_products = [("Wireless Mouse","IT-001","Accessories",350,599,28,6,"TechSupply"),("USB-C Cable","IT-002","Accessories",90,199,42,10,"TechSupply"),("Keyboard","IT-003","Accessories",480,799,15,5,"TechSupply"),("Notebook A5","ST-101","Stationery",28,55,8,12,"PaperMart"),("Desk Lamp","HM-201","Home",600,999,7,3,"BrightHome"),("Water Bottle","OT-301","Lifestyle",160,299,31,8,"DailyGoods"),("Power Bank 10k","IT-004","Electronics",850,1299,4,5,"TechSupply")]
            connection.executemany("INSERT INTO products(name,sku,category,cost_price,selling_price,stock,reorder_level,supplier) VALUES (?,?,?,?,?,?,?,?)", demo_products)
            connection.executemany("INSERT INTO loss_cases(title,category,severity,potential_impact,details,status) VALUES (?,?,?,?,?,?)", [("Discount above policy","Discount","High",1200,"Recent bills exceeded the configured discount limit. Review before confirming a loss.","New"),("Stock count mismatch","Inventory","Medium",1800,"A manual count differs from recorded Power Bank stock.","Under Investigation"),("Slow-moving stock","Purchasing","Low",2400,"Desk Lamp stock has low sales activity; this is capital tied up, not confirmed loss.","New")])
        connection.execute("INSERT OR IGNORE INTO policies(id,max_discount_percent,gst_percent) VALUES (1,10,5)")

