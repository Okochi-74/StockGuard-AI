"""InvenTrack API application."""
from pathlib import Path
from decimal import Decimal
from datetime import datetime, timedelta, timezone
import os, hmac, hashlib, secrets, uuid, base64, json
import csv
import io

from fastapi import FastAPI, HTTPException, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


from .database import get_connection, get_auth_connection, initialize_database, initialize_auth_database, TENANT, DATABASE_URL
from .finance import calculate_invoice, discount_policy_impact, money, inventory_value_difference
from .ml import find_anomalies



BASE_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="InvenTrack Advanced", version="3.0.0", description="Multi-user inventory, billing, analytics and loss-prevention API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")


# V3 authentication: PBKDF2 password hashes + signed expiring bearer tokens.
TOKEN_SECRET = os.getenv("INVENTRACK_SECRET_KEY", "").strip()
if not TOKEN_SECRET:
    TOKEN_SECRET = secrets.token_urlsafe(48)
    print("WARNING: INVENTRACK_SECRET_KEY is not set; sessions will expire after server restart.")
TOKEN_TTL_HOURS = int(os.getenv("TOKEN_TTL_HOURS", "24"))

class AuthInput(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    store_name: str | None = Field(default=None, max_length=120)

def _b64(data: bytes) -> str: return base64.urlsafe_b64encode(data).decode().rstrip("=")
def _password_hash(password: str) -> str:
    salt=secrets.token_bytes(16); digest=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,310000)
    return f"pbkdf2_sha256$310000${_b64(salt)}${_b64(digest)}"
def _password_ok(password: str, encoded: str) -> bool:
    try:
        algo, rounds, salt, expected=encoded.split("$")
        actual=hashlib.pbkdf2_hmac("sha256",password.encode(),base64.urlsafe_b64decode(salt+"=="),int(rounds))
        return algo=="pbkdf2_sha256" and hmac.compare_digest(_b64(actual),expected)
    except Exception: return False
def _make_token(user_id: str) -> str:
    now=datetime.now(timezone.utc); header=_b64(json.dumps({"alg":"HS256","typ":"JWT"},separators=(",",":")).encode())
    payload=_b64(json.dumps({"sub":user_id,"iat":int(now.timestamp()),"exp":int((now+timedelta(hours=TOKEN_TTL_HOURS)).timestamp())},separators=(",",":")).encode())
    body=f"{header}.{payload}"; sig=_b64(hmac.new(TOKEN_SECRET.encode(),body.encode(),hashlib.sha256).digest())
    return f"{body}.{sig}"
def _read_token(token: str):
    try:
        head,payload,sig=token.split("."); body=f"{head}.{payload}"
        expected=_b64(hmac.new(TOKEN_SECRET.encode(),body.encode(),hashlib.sha256).digest())
        if not hmac.compare_digest(sig,expected): return None
        data=json.loads(base64.urlsafe_b64decode(payload+"=="))
        if int(data["exp"]) < int(datetime.now(timezone.utc).timestamp()): return None
        return data["sub"]
    except Exception: return None

@app.middleware("http")
async def tenant_auth(request: Request, call_next):
    path=request.url.path
    if path.startswith(("/api/auth/", "/api/health", "/assets/")) or path in ("/", "/favicon.ico") or path.startswith(("/docs", "/openapi.json", "/redoc")):
        return await call_next(request)
    auth=request.headers.get("authorization", "")
    user_id=_read_token(auth[7:].strip()) if auth.lower().startswith("bearer ") else None
    if not user_id: return JSONResponse({"detail":"Please sign in to continue."}, status_code=401)
    token=TENANT.set(user_id)
    try: return await call_next(request)
    finally: TENANT.reset(token)

@app.post("/api/auth/register")
def register(payload: AuthInput):
    email=payload.email.strip().lower()
    if "@" not in email or "." not in email.rsplit("@",1)[-1]: raise HTTPException(400,"Enter a valid email address.")
    if not payload.store_name or not payload.store_name.strip(): raise HTTPException(400,"Store name is required.")
    user_id=uuid.uuid4().hex
    try:
        with get_auth_connection() as c:
            c.execute("INSERT INTO users(id,email,password_hash,store_name,role) VALUES (?,?,?,?,?)",(user_id,email,_password_hash(payload.password),payload.store_name.strip(),"owner"))
    except Exception as exc:
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower(): raise HTTPException(409,"An account with this email already exists.")
        raise
    if DATABASE_URL:
        with get_auth_connection() as c: c.execute(f'CREATE SCHEMA IF NOT EXISTS "tenant_{user_id}"')
    token=TENANT.set(user_id)
    try: initialize_database()
    finally: TENANT.reset(token)
    return {"access_token":_make_token(user_id),"token_type":"bearer","user":{"id":user_id,"email":email,"store_name":payload.store_name.strip(),"role":"owner"}}

@app.post("/api/auth/login")
def login(payload: AuthInput):
    email=payload.email.strip().lower()
    with get_auth_connection() as c: user=c.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
    if not user or not _password_ok(payload.password,user["password_hash"]): raise HTTPException(401,"Email or password is incorrect.")
    user_id=user["id"]
    if DATABASE_URL:
        with get_auth_connection() as c: c.execute(f'CREATE SCHEMA IF NOT EXISTS "tenant_{user_id}"')
    token=TENANT.set(user_id)
    try: initialize_database()
    finally: TENANT.reset(token)
    return {"access_token":_make_token(user_id),"token_type":"bearer","user":{"id":user_id,"email":user["email"],"store_name":user["store_name"],"role":user["role"]}}

@app.get("/api/auth/me")
def current_user(request: Request):
    token=request.headers.get("authorization", "")[7:]
    user_id=_read_token(token) if token else None
    if not user_id: raise HTTPException(401,"Session expired. Please sign in again.")
    with get_auth_connection() as c: user=c.execute("SELECT id,email,store_name,role,created_at FROM users WHERE id=?",(user_id,)).fetchone()
    if not user: raise HTTPException(401,"Account not found.")
    return dict(user)

class ProductInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sku: str = Field(min_length=1, max_length=40)
    category: str = "General"
    cost_price: float = Field(ge=0)
    selling_price: float = Field(ge=0)
    stock: int = Field(ge=0)
    reorder_level: int = Field(ge=0, default=5)
    supplier: str = ""


class InvoiceLine(BaseModel):
    product_id: int
    quantity: int = Field(gt=0)

class InvoiceInput(BaseModel):
    items: list[InvoiceLine] = Field(min_length=1)
    discount_percent: float = Field(ge=0, le=100, default=0)

class StockAdjustmentInput(BaseModel):
    change: int = Field(ne=0, ge=-100000, le=100000)
    reason: str = Field(min_length=3, max_length=240)

class CaseStatusInput(BaseModel):
    status: str
class PolicyInput(BaseModel):
    max_discount_percent: float = Field(ge=0, le=100)
    gst_percent: float = Field(ge=0, le=100)




def log_action(connection, action: str, details: str) -> None:
    connection.execute("INSERT INTO audit_logs(action, details) VALUES (?, ?)", (action, details))


@app.on_event("startup")
def startup_event() -> None:
    initialize_auth_database()


@app.get("/")
def home():
    return FileResponse(FRONTEND_DIR / "index.html")

@app.get("/api/health")
def health():
    return {"status": "ok", "app": "InvenTrack Advanced", "version": "3.0.0", "database": "PostgreSQL" if DATABASE_URL else "SQLite (isolated per account)"}


@app.get("/api/summary")
def summary():
    with get_connection() as connection:
        product_rows = connection.execute("SELECT * FROM products").fetchall()
        invoice_rows = connection.execute("SELECT * FROM invoices").fetchall()
        case_rows = connection.execute("SELECT * FROM loss_cases").fetchall()
        low_stock = [dict(row) for row in product_rows if row["stock"] <= row["reorder_level"]]
        revenue = sum(row["total"] for row in invoice_rows)
        potential = sum(row["potential_impact"] for row in case_rows if row["status"] not in ("Dismissed", "Resolved"))
        return {
            "product_count": len(product_rows), "invoice_count": len(invoice_rows),
            "revenue": round(revenue, 2), "low_stock_count": len(low_stock),
            "potential_impact": round(potential, 2), "open_cases": sum(row["status"] not in ("Dismissed", "Resolved") for row in case_rows),
            "low_stock_products": low_stock,
            "recent_invoices": [dict(row) for row in connection.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 6")],
            "recent_cases": [dict(row) for row in connection.execute("SELECT * FROM loss_cases ORDER BY id DESC LIMIT 5")],
        }

@app.get("/api/products")
def list_products(search: str = ""):
    with get_connection() as connection:
        if search.strip():
            pattern = f"%{search.strip()}%"
            rows = connection.execute("SELECT * FROM products WHERE name LIKE ? OR sku LIKE ? OR category LIKE ? ORDER BY name", (pattern, pattern, pattern)).fetchall()
        else:
            rows = connection.execute("SELECT * FROM products ORDER BY name").fetchall()
        return [dict(row) for row in rows]

@app.post("/api/products")
def create_product(product: ProductInput):
    with get_connection() as connection:
        try:
            cursor = connection.execute(
                "INSERT INTO products(name, sku, category, cost_price, selling_price, stock, reorder_level, supplier) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (product.name, product.sku, product.category, product.cost_price, product.selling_price, product.stock, product.reorder_level, product.supplier),
            )
        except Exception as error:
            if "unique" in str(error).lower():
                raise HTTPException(status_code=409, detail="SKU already exists.")
            raise
        log_action(connection, "Product created", f"Added {product.name} ({product.sku})")
        return {"id": cursor.lastrowid, "message": "Product added successfully"}

@app.put("/api/products/{product_id}")
def update_product(product_id: int, product: ProductInput):
    with get_connection() as connection:
        existing = connection.execute("SELECT id FROM products WHERE id=?", (product_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Product not found")
        try:
            connection.execute("UPDATE products SET name=?, sku=?, category=?, cost_price=?, selling_price=?, stock=?, reorder_level=?, supplier=? WHERE id=?", (product.name, product.sku, product.category, product.cost_price, product.selling_price, product.stock, product.reorder_level, product.supplier, product_id))
        except Exception as error:
            if "unique" in str(error).lower():
                raise HTTPException(status_code=409, detail="SKU already exists.")
            raise
        log_action(connection, "Product updated", f"Updated {product.name} ({product.sku})")
        return {"message": "Product updated"}

@app.delete("/api/products/{product_id}")
def delete_product(product_id: int):
    with get_connection() as connection:
        product = connection.execute("SELECT name FROM products WHERE id=?", (product_id,)).fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        try:
            connection.execute("DELETE FROM products WHERE id=?", (product_id,))
        except Exception:
            raise HTTPException(status_code=409, detail="This product has invoice history and cannot be deleted.")
        log_action(connection, "Product deleted", product["name"])
        return {"message": "Product deleted"}

@app.post("/api/products/import-csv")
async def import_products_csv(file: UploadFile = File(...)):
    """Import products from CSV. Required headers: name, sku, cost_price, selling_price, stock."""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Please upload a .csv file")
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(status_code=413, detail="CSV must be smaller than 2 MB")
    try:
        text_data = raw.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text_data))
        required = {"name", "sku", "cost_price", "selling_price", "stock"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise HTTPException(status_code=400, detail="Required CSV headers: name, sku, cost_price, selling_price, stock")
        rows = list(reader)
        if len(rows) > 5000:
            raise HTTPException(status_code=400, detail="Maximum 5,000 products per import")
        validated = []
        errors = []
        for line_number, row in enumerate(rows, start=2):
            try:
                name, sku = row.get("name", "").strip(), row.get("sku", "").strip()
                cost, price, stock = float(row["cost_price"]), float(row["selling_price"]), int(row["stock"])
                reorder = int(row.get("reorder_level") or 5)
                if not name or not sku or min(cost, price, stock, reorder) < 0:
                    raise ValueError("name and SKU are required; numeric values cannot be negative")
                validated.append((name, sku, (row.get("category") or "General").strip() or "General", cost, price, stock, reorder, (row.get("supplier") or "").strip()))
            except (ValueError, TypeError, KeyError) as exc:
                errors.append({"row": line_number, "error": str(exc)})
        if errors:
            return {"imported": 0, "errors": errors[:100], "message": "No rows imported because the file contains invalid rows."}
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV must use UTF-8 encoding")
    imported, duplicates = 0, []
    with get_connection() as connection:
        for row in validated:
            try:
                connection.execute("INSERT INTO products(name, sku, category, cost_price, selling_price, stock, reorder_level, supplier) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
                imported += 1
            except Exception as exc:
                if "unique" in str(exc).lower(): duplicates.append(row[1])
                else: raise
        log_action(connection, "Products imported", f"Imported {imported}; duplicate SKUs skipped: {len(duplicates)}")
    return {"imported": imported, "duplicate_skus": duplicates, "errors": [], "message": f"Imported {imported} products."}

@app.patch("/api/products/{product_id}/stock")
def adjust_stock(product_id: int, payload: StockAdjustmentInput):
    with get_connection() as connection:
        product = connection.execute("SELECT name, stock FROM products WHERE id=?", (product_id,)).fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        new_stock = product["stock"] + payload.change
        if new_stock < 0:
            raise HTTPException(status_code=400, detail="Stock cannot become negative")
        connection.execute("UPDATE products SET stock=? WHERE id=?", (new_stock, product_id))
        log_action(connection, "Stock adjusted", f"{product['name']}: {product['stock']} → {new_stock}. Reason: {payload.reason}")
        return {"product_id": product_id, "previous_stock": product["stock"], "new_stock": new_stock}

@app.get("/api/analytics/profit")
def profit_analytics():
    with get_connection() as connection:
        row = connection.execute("SELECT COALESCE(SUM(ii.quantity * ii.unit_price),0) AS gross_sales, COALESCE(SUM(ii.quantity * ii.unit_cost),0) AS cost_of_goods, COUNT(DISTINCT i.id) AS invoice_count FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id").fetchone()
        gross_sales = float(row["gross_sales"])
        cost = float(row["cost_of_goods"])
        return {"gross_sales": round(gross_sales, 2), "cost_of_goods": round(cost, 2), "gross_profit": round(gross_sales-cost, 2), "invoice_count": row["invoice_count"], "note": "Profit is calculated from saved unit-cost snapshots and excludes operating expenses and tax."}

@app.post("/api/invoices")
def create_invoice(payload: InvoiceInput):
    with get_connection() as connection:
        policy = connection.execute("SELECT * FROM policies WHERE id=1").fetchone()
        if payload.discount_percent > policy["max_discount_percent"]:
            # Exceeding a policy is allowed but logged and flagged; it is not labeled fraud.
            log_action(connection, "Discount policy exception", f"Invoice discount {payload.discount_percent}% exceeds configured {policy['max_discount_percent']}%")
        cart = []
        subtotal = Decimal("0.00")
        for line in payload.items:
            product = connection.execute("SELECT * FROM products WHERE id=?", (line.product_id,)).fetchone()
            if not product:
                raise HTTPException(status_code=404, detail=f"Product ID {line.product_id} not found")
            if product["stock"] < line.quantity:
                raise HTTPException(status_code=400, detail=f"Insufficient stock for {product['name']}")
            line_total = money(Decimal(str(product["selling_price"])) * line.quantity)
            subtotal += line_total
            cart.append({"product": product, "quantity": line.quantity})
        totals = calculate_invoice(subtotal, Decimal(str(payload.discount_percent)), Decimal(str(policy["gst_percent"])))
        invoice_number = f"INV-{datetime.now():%y%m%d}-{datetime.now():%H%M%S%f}"[-22:]
        cursor = connection.execute("INSERT INTO invoices(invoice_number, subtotal, discount, gst, total) VALUES (?, ?, ?, ?, ?)", (invoice_number, float(totals["subtotal"]), float(totals["discount"]), float(totals["gst"]), float(totals["total"])))
        invoice_id = cursor.lastrowid
        for line in cart:
            product = line["product"]
            quantity = line["quantity"]
            connection.execute("INSERT INTO invoice_items(invoice_id, product_id, product_name, quantity, unit_price, unit_cost) VALUES (?, ?, ?, ?, ?, ?)", (invoice_id, product["id"], product["name"], quantity, product["selling_price"], product["cost_price"]))
            connection.execute("UPDATE products SET stock=stock-? WHERE id=?", (quantity, product["id"]))
        log_action(connection, "Invoice generated", f"{invoice_number} · ₹{totals['total']}")
        return {"invoice_id": invoice_id, "invoice_number": invoice_number, **{key: float(value) for key, value in totals.items()}}

@app.get("/api/invoices")
def list_invoices():
    with get_connection() as connection:
        invoices = [dict(row) for row in connection.execute("SELECT * FROM invoices ORDER BY id DESC")]
        for invoice in invoices:
            invoice["items"] = [dict(row) for row in connection.execute("SELECT * FROM invoice_items WHERE invoice_id=?", (invoice["id"],))]
        return invoices

@app.get("/api/loss-cases")
def list_loss_cases():
    with get_connection() as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM loss_cases ORDER BY id DESC")]
@app.patch("/api/loss-cases/{case_id}")
def update_loss_case(case_id: int, payload: CaseStatusInput):
    allowed = {"New", "Under Investigation", "Approved", "Dismissed", "Resolved"}
    if payload.status not in allowed:
        raise HTTPException(status_code=400, detail="Invalid case status")
    with get_connection() as connection:
        case = connection.execute("SELECT title FROM loss_cases WHERE id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")
        connection.execute("UPDATE loss_cases SET status=? WHERE id=?", (payload.status, case_id))
        log_action(connection, "Loss case status changed", f"{case['title']} → {payload.status}")
        return {"message": "Case updated"}
@app.get("/api/policies")
def get_policies():
    with get_connection() as connection:
        return dict(connection.execute("SELECT * FROM policies WHERE id=1").fetchone())
@app.put("/api/policies")
def update_policies(payload: PolicyInput):
    with get_connection() as connection:
        connection.execute("UPDATE policies SET max_discount_percent=?, gst_percent=? WHERE id=1", (payload.max_discount_percent, payload.gst_percent))
        log_action(connection, "Policies updated", f"Discount max {payload.max_discount_percent}% · GST {payload.gst_percent}%")
        return {"message": "Policies saved"}
@app.post("/api/ml/analyze")
def analyze_recorded_transactions():
    """Analyze actual saved invoice records; no synthetic transactions are mixed in."""
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT i.invoice_number AS transaction, i.total AS amount,
                   COUNT(ii.id) AS item_count,
                   CASE WHEN i.subtotal > 0 THEN (i.discount / i.subtotal) * 100 ELSE 0 END AS discount_percent
            FROM invoices i LEFT JOIN invoice_items ii ON ii.invoice_id=i.id
            GROUP BY i.id ORDER BY i.id
        """).fetchall()
    transactions = [dict(row) for row in rows]
    if len(transactions) < 5:
        return {"mode": "recorded invoice data", "status": "insufficient_data", "required_transactions": 5, "available_transactions": len(transactions), "results": [], "message": "Create at least five invoices before running anomaly detection."}
    return {"mode": "recorded invoice data", "status": "analyzed", "available_transactions": len(transactions), "results": find_anomalies(transactions), "disclaimer": "An anomaly is a signal for human review, not proof of fraud or employee wrongdoing."}

@app.get("/api/audit")
def audit_log():
    with get_connection() as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 100")]
@app.get("/api/reports/products-template.csv")
def products_csv_template():
    content = "name,sku,category,cost_price,selling_price,stock,reorder_level,supplier\nSample Item,SKU-100,General,100,150,20,5,Sample Supplier\n"
    return StreamingResponse(iter([content]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=inventrack-products-template.csv"})

@app.get("/api/reports/cases.csv")
def export_cases():
    with get_connection() as connection:
        cases = connection.execute("SELECT id, title, category, severity, potential_impact, status, created_at FROM loss_cases ORDER BY id DESC").fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Case ID", "Title", "Category", "Severity", "Potential Impact INR", "Status", "Created At"])
    writer.writerows([tuple(row) for row in cases])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=inventrack-loss-cases.csv"})
@app.get("/api/reports/invoices.csv")
def export_invoices():
    with get_connection() as connection:
        invoices = connection.execute("SELECT invoice_number, subtotal, discount, gst, total, created_at FROM invoices ORDER BY id DESC").fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Invoice Number", "Subtotal", "Discount", "GST", "Total", "Created At"])
    writer.writerows([tuple(row) for row in invoices])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=inventrack-invoices.csv"})
@app.post("/api/assistant")
def assistant_query(payload: dict):
    question = str(payload.get("question", "")).lower()
    with get_connection() as connection:
        products = [dict(row) for row in connection.execute("SELECT * FROM products")]
        invoices = [dict(row) for row in connection.execute("SELECT * FROM invoices")]
        cases = [dict(row) for row in connection.execute("SELECT * FROM loss_cases")]
    low_stock = [product for product in products if product["stock"] <= product["reorder_level"]]
    if any(term in question for term in ("low stock", "stock low", "reorder")):
        answer = "Low-stock products: " + (", ".join(f"{item['name']} ({item['stock']} left, threshold {item['reorder_level']})" for item in low_stock) if low_stock else "No products are currently below their reorder threshold.")
    elif "sales" in question or "revenue" in question:
        answer = f"Recorded invoice revenue is ₹{sum(invoice['total'] for invoice in invoices):,.2f} across {len(invoices)} invoices. Demo data is included; this total changes as you create bills."
    elif "loss" in question or "case" in question or "risk" in question:
        answer = f"There are {sum(case['status'] not in ('Dismissed', 'Resolved') for case in cases)} open review cases. Potential impact is an estimate; review the evidence before treating it as a confirmed loss."
    elif "product" in question or "inventory" in question:
        answer = f"The catalog contains {len(products)} products. {len(low_stock)} are at or below their reorder thresholds. Open Inventory to review stock and pricing."
    else:
        answer = "I can help with demo business data. Try asking about sales, low stock, inventory, products, or loss cases. This assistant is rule-based in the starter version."
    return {"answer": answer, "mode": "rule-based demo assistant"}



if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
