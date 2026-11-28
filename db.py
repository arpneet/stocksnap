"""SQLite storage. Money is stored in paise (whole numbers) to avoid rounding errors."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

DB_PATH = "stocksnap.db"
IST = timezone(timedelta(hours=5, minutes=30))

SCHEMA = """
CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier TEXT NOT NULL,
    invoice_no TEXT NOT NULL DEFAULT '',
    purchase_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
    item_code TEXT NOT NULL,
    item_name TEXT NOT NULL,
    hsn_code TEXT NOT NULL DEFAULT '',
    quantity REAL NOT NULL CHECK (quantity > 0),
    mrp_paise INTEGER,
    price_paise INTEGER NOT NULL CHECK (price_paise >= 0)
);
CREATE TABLE IF NOT EXISTS scans (day TEXT PRIMARY KEY, count INTEGER NOT NULL);
"""


def today():
    return datetime.now(IST).date()


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with con:  # commits on success, rolls back on error
            yield con
    finally:
        con.close()


def init_db():
    with connect() as con:
        con.executescript(SCHEMA)


def parse_number(value):
    """'₹1,250.50' -> Decimal('1250.50'). Returns None if blank or invalid."""
    text = str(value if value is not None else "").replace(",", "").replace("₹", "").strip()
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() and 0 <= number <= Decimal("1000000000") else None


def to_paise(value):
    number = parse_number(value)
    return None if number is None else int((number * 100).quantize(Decimal("1"), ROUND_HALF_UP))


def clean(value):
    return str(value if value is not None else "").strip()


def validate(supplier, purchase_date, items):
    errors = []
    if not clean(supplier):
        errors.append("Supplier is required.")
    if not isinstance(purchase_date, date):
        errors.append("Purchase date is required.")
    elif purchase_date > today():
        errors.append("Purchase date cannot be in the future.")
    if not items:
        errors.append("Add at least one item.")
    for n, item in enumerate(items, 1):
        if not clean(item.get("item_code")):
            errors.append(f"Item {n}: item code is required.")
        if not clean(item.get("item_name")):
            errors.append(f"Item {n}: item name is required.")
        qty = parse_number(item.get("quantity"))
        if qty is None or qty <= 0:
            errors.append(f"Item {n}: quantity must be a number above 0.")
        if parse_number(item.get("purchase_price")) is None:
            errors.append(f"Item {n}: purchase price per unit is required (numbers only).")
        if clean(item.get("mrp")) and parse_number(item.get("mrp")) is None:
            errors.append(f"Item {n}: MRP must be a number.")
    return errors


def is_duplicate(supplier, invoice_no):
    if not clean(invoice_no):
        return False
    with connect() as con:
        return con.execute(
            "SELECT 1 FROM purchases WHERE lower(supplier)=lower(?) AND lower(invoice_no)=lower(?)",
            (clean(supplier), clean(invoice_no)),
        ).fetchone() is not None


def _insert(con, supplier, invoice_no, purchase_date, items):
    pid = con.execute(
        "INSERT INTO purchases (supplier, invoice_no, purchase_date) VALUES (?,?,?)",
        (clean(supplier), clean(invoice_no), purchase_date.isoformat()),
    ).lastrowid
    for item in items:
        con.execute(
            "INSERT INTO lines (purchase_id, item_code, item_name, hsn_code, quantity,"
            " mrp_paise, price_paise) VALUES (?,?,?,?,?,?,?)",
            (pid, clean(item["item_code"]).upper(), clean(item["item_name"]),
             clean(item.get("hsn_code")), float(parse_number(item["quantity"])),
             to_paise(item.get("mrp")), to_paise(item["purchase_price"])),
        )
    return pid


def add_purchase(supplier, invoice_no, purchase_date, items):
    errors = validate(supplier, purchase_date, items)
    if errors:
        raise ValueError(" ".join(errors))
    with connect() as con:
        return _insert(con, supplier, invoice_no, purchase_date, items)


def delete_purchase(purchase_id):
    with connect() as con:
        con.execute("DELETE FROM purchases WHERE id=?", (purchase_id,))


def purchase_rows():
    """One row per item per purchase, newest first."""
    with connect() as con:
        rows = con.execute(
            "SELECT p.id AS purchase_id, p.purchase_date, p.supplier, p.invoice_no,"
            " l.id AS line_id, l.item_code, l.item_name, l.hsn_code, l.quantity,"
            " l.mrp_paise, l.price_paise FROM lines l JOIN purchases p ON p.id=l.purchase_id"
            " ORDER BY p.purchase_date DESC, p.id DESC, l.id"
        ).fetchall()
    result = []
    for r in rows:
        row = dict(r)
        row["mrp"] = None if row["mrp_paise"] is None else row["mrp_paise"] / 100
        row["price"] = row["price_paise"] / 100
        row["amount"] = round(row["quantity"] * row["price_paise"]) / 100
        result.append(row)
    return result


def inventory():
    """One row per item code. 'Latest' values come from the newest purchase."""
    items = {}
    for row in purchase_rows():
        item = items.get(row["item_code"])
        if item is None:
            item = items[row["item_code"]] = {
                "item_code": row["item_code"], "item_name": row["item_name"],
                "hsn_code": row["hsn_code"], "quantity": 0, "latest_mrp": row["mrp"],
                "latest_price": row["price"], "stock_value": 0,
                "last_date": row["purchase_date"], "suppliers": set(),
            }
        item["quantity"] = round(item["quantity"] + row["quantity"], 3)
        item["stock_value"] = round(item["stock_value"] + row["amount"], 2)
        item["suppliers"].add(row["supplier"])
    return sorted(items.values(), key=lambda i: i["item_name"].lower())


def use_scan(limit):
    """Count one invoice scan. Returns False once today's limit is reached."""
    day = today().isoformat()
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO scans VALUES (?, 0)", (day,))
        cur = con.execute("UPDATE scans SET count=count+1 WHERE day=? AND count<?", (day, limit))
        return cur.rowcount == 1


def backup_json():
    purchases = {}
    for r in purchase_rows():
        p = purchases.setdefault(r["purchase_id"], {
            "supplier": r["supplier"], "invoice_no": r["invoice_no"],
            "purchase_date": r["purchase_date"], "items": []})
        p["items"].append({
            "item_code": r["item_code"], "item_name": r["item_name"],
            "hsn_code": r["hsn_code"], "quantity": r["quantity"],
            "mrp": "" if r["mrp"] is None else r["mrp"], "purchase_price": r["price"]})
    ordered = [purchases[k] for k in sorted(purchases)]
    return json.dumps({"app": "StockSnap", "purchases": ordered}, indent=2)


def restore_json(text):
    """Replace all data with a backup. Nothing changes if the file is invalid."""
    try:
        data = json.loads(text)
        if data["app"] != "StockSnap":
            raise ValueError
        parsed = []
        for p in data["purchases"]:
            d = date.fromisoformat(p["purchase_date"])
            if validate(p["supplier"], d, p["items"]):
                raise ValueError
            parsed.append((p["supplier"], p.get("invoice_no", ""), d, p["items"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError("This is not a valid StockSnap backup file.")
    with connect() as con:
        con.execute("DELETE FROM purchases")
        for entry in parsed:
            _insert(con, *entry)
    return len(parsed)
