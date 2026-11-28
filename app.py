"""StockSnap: snap a purchase invoice, check the details, update inventory."""
import hmac
import time

import streamlit as st

import db
from excel_export import build_excel
from invoice_reader import ITEM_KEYS, ReadError, read_invoice

st.set_page_config(page_title="StockSnap", page_icon="📦")
db.init_db()

LABELS = {"item_name": "Item Name *", "item_code": "Item Code *", "hsn_code": "HSN Code",
          "quantity": "Quantity *", "mrp": "MRP (per unit)",
          "purchase_price": "Purchase Price per Unit *"}


def secret(name, default=""):
    try:
        return st.secrets.get(name, default)
    except FileNotFoundError:
        return default


@st.cache_resource
def login_guard():
    return {"fails": 0, "locked_until": 0.0}  # shared by all visitors


def require_password():
    password = str(secret("APP_PASSWORD"))
    if len(password) < 10:
        st.error("Set APP_PASSWORD (at least 10 characters) in Secrets. See README.")
        st.stop()
    if st.session_state.get("signed_in"):
        return
    st.title("📦 StockSnap")
    with st.form("login"):
        entered = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        guard = login_guard()
        if time.time() < guard["locked_until"]:
            st.error("Too many wrong attempts. Wait 5 minutes.")
        elif hmac.compare_digest(entered.encode(), password.encode()):
            guard["fails"] = 0
            st.session_state.signed_in = True
            st.rerun()
        else:
            guard["fails"] += 1
            if guard["fails"] >= 5:
                guard.update(fails=0, locked_until=time.time() + 300)
            st.error("Wrong password.")
    st.stop()


def rupees(value):
    return "—" if value is None else f"₹{value:,.2f}"


def show_date(iso):
    year, month, day = iso.split("-")
    return f"{day}/{month}/{year}"


def plain_table(rows):
    st.dataframe(rows, hide_index=True)


def start_draft(data):
    """A new draft gets a new number so old form values are not reused."""
    st.session_state.draft_no = st.session_state.get("draft_no", 0) + 1
    st.session_state.draft = data


def blank_item():
    return {k: "" for k in ITEM_KEYS}


def home_page():
    st.title("📦 StockSnap")
    stock, rows = db.inventory(), db.purchase_rows()
    left, right = st.columns(2)
    left.metric("Different items", len(stock))
    right.metric("Total purchased value", rupees(sum(i["stock_value"] for i in stock)))
    st.subheader("Recent purchases")
    if not rows:
        st.info("No purchases yet. Choose 'Add Invoice' in the menu.")
    if rows:
        plain_table([{"Date": show_date(r["purchase_date"]), "Supplier": r["supplier"],
                      "Item": r["item_name"], "Qty": r["quantity"],
                      "Amount": rupees(r["amount"])} for r in rows[:10]])


def add_page():
    st.title("Add Invoice")
    if st.session_state.pop("saved", False):
        st.success("Added to inventory.")
    if "draft" in st.session_state:
        review_form()
        return
    photo = st.file_uploader("Take or upload an invoice photo", type=["jpg", "jpeg", "png"])
    st.caption("The photo is sent to Google's Gemini API. On the free tier Google may use it "
               "to improve its products.")
    if photo:
        st.image(photo)
        if st.button("Read invoice", type="primary"):
            if not secret("GEMINI_API_KEY"):
                st.error("GEMINI_API_KEY is missing in Secrets. You can enter details manually.")
            elif not db.use_scan(int(secret("DAILY_SCAN_LIMIT", 20))):
                st.error("Today's scan limit is reached. You can enter details manually.")
            else:
                try:
                    with st.spinner("Reading invoice…"):
                        result = read_invoice(photo.getvalue(), secret("GEMINI_API_KEY"),
                                              secret("GEMINI_MODEL", "gemini-3.8-flash"))
                    start_draft(result)
                    st.rerun()
                except ReadError as error:
                    st.error(f"{error} Press 'Read invoice' to retry, or enter manually.")
    if st.button("Enter manually"):
        start_draft({"supplier": "", "invoice_no": "", "purchase_date": None,
                     "items": [blank_item()]})
        st.rerun()


def review_form():
    draft, n = st.session_state.draft, st.session_state.draft_no
    st.info("Check every value against the invoice. Nothing is saved until you confirm.")
    supplier = st.text_input("Supplier *", draft["supplier"], key=f"{n}-supplier")
    invoice_no = st.text_input("Invoice Number", draft["invoice_no"], key=f"{n}-invoice")
    purchase_date = st.date_input("Purchase Date *", value=draft["purchase_date"],
                                  format="DD/MM/YYYY", key=f"{n}-date")
    items = []
    for index, item in enumerate(draft["items"]):
        with st.expander(f"Item {index + 1}: {item['item_name'] or 'New item'}", expanded=True):
            if st.checkbox("Leave out this item", key=f"{n}-{index}-skip"):
                continue
            values = {k: st.text_input(LABELS[k], item[k], key=f"{n}-{index}-{k}")
                      for k in ITEM_KEYS}
            missing = [LABELS[k].rstrip(" *") for k in ITEM_KEYS if not values[k].strip()]
            if missing:
                st.warning("Missing: " + ", ".join(missing))
            items.append(values)
    if st.button("+ Add another item"):
        draft["items"].append(blank_item())
        st.rerun()

    duplicate = db.is_duplicate(supplier, invoice_no)
    allow = True
    if duplicate:
        st.warning("This supplier and invoice number are already saved.")
        allow = st.checkbox("Save it anyway", key=f"{n}-duplicate")
    if st.button("Confirm & Add", type="primary", disabled=not allow):
        errors = db.validate(supplier, purchase_date, items)
        if errors:
            for error in errors:
                st.error(error)
        else:
            db.add_purchase(supplier, invoice_no, purchase_date, items)
            del st.session_state.draft
            st.session_state.saved = True
            st.rerun()
    if st.button("Cancel"):
        del st.session_state.draft
        st.rerun()


def inventory_page():
    st.title("Inventory")
    stock = db.inventory()
    if not stock:
        st.info("Your inventory is empty.")
        return
    st.download_button(
        "⬇️ Download Excel", data=build_excel(),
        file_name=f"StockSnap_Inventory_{db.today().isoformat()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    search = st.text_input("Search name, item code or HSN code").strip().lower()
    suppliers = sorted({s for i in stock for s in i["suppliers"]})
    chosen = st.selectbox("Supplier", ["All"] + suppliers)
    shown = [i for i in stock
             if search in f"{i['item_name']} {i['item_code']} {i['hsn_code']}".lower()
             and (chosen == "All" or chosen in i["suppliers"])]
    if not shown:
        st.info("No matching items.")
        return
    st.caption("Quantities are total purchases. Sales are not tracked.")
    plain_table([{"Item": i["item_name"], "Code": i["item_code"], "HSN": i["hsn_code"],
                  "Qty": i["quantity"],
                  "Latest Price/Unit": rupees(i["latest_price"]),
                  "Value": rupees(i["stock_value"])} for i in shown])

    st.subheader("Item details")
    by_code = {i["item_code"]: i for i in shown}
    code = st.selectbox("Choose an item", list(by_code),
                        format_func=lambda c: f"{by_code[c]['item_name']} ({c})")
    item = by_code[code]
    st.write(f"**HSN Code:** {item['hsn_code'] or 'Not entered'}")
    st.write(f"**Quantity:** {item['quantity']:g}")
    st.write(f"**Latest MRP:** {rupees(item['latest_mrp'])}")
    st.write(f"**Latest purchase price:** {rupees(item['latest_price'])}")
    if item["latest_mrp"]:
        margin = (item["latest_mrp"] - item["latest_price"]) / item["latest_mrp"] * 100
        st.write(f"**Possible margin at MRP:** {margin:.1f}% (before tax and other costs)")
    plain_table([{"Date": show_date(r["purchase_date"]), "Supplier": r["supplier"],
                  "Qty": r["quantity"], "Price": rupees(r["price"])}
                 for r in db.purchase_rows() if r["item_code"] == code])


def purchases_page():
    st.title("Purchases")
    if message := st.session_state.pop("deleted", None):
        st.success(message)
    grouped = {}
    for row in db.purchase_rows():
        grouped.setdefault(row["purchase_id"], []).append(row)
    if not grouped:
        st.info("No purchases yet.")
    for pid, rows in grouped.items():
        first = rows[0]
        title = f"{show_date(first['purchase_date'])} · {first['supplier']} · #{pid}"
        with st.expander(title):
            st.write(f"Invoice number: {first['invoice_no'] or 'Not entered'}")
            plain_table([{"Item": r["item_name"], "Code": r["item_code"], "Qty": r["quantity"],
                          "Price": rupees(r["price"]), "Amount": rupees(r["amount"])}
                         for r in rows])
            if st.session_state.get("confirm_delete") != pid:
                if st.button("Delete Purchase", key=f"delete-{pid}"):
                    st.session_state.confirm_delete = pid
                    st.rerun()
            else:
                st.warning(f"Delete this purchase and all {len(rows)} item line(s) above? "
                           "This cannot be undone.")
                if st.button("Cancel", key=f"cancel-{pid}"):
                    del st.session_state.confirm_delete
                    st.rerun()
                if st.button("Delete", key=f"yes-{pid}", type="primary"):
                    db.delete_purchase(pid)
                    del st.session_state.confirm_delete
                    st.session_state.deleted = "Purchase deleted."
                    st.rerun()


def backup_page():
    st.title("Backup")
    st.warning("On Streamlit Community Cloud, saved data can be lost when the app restarts or "
               "is redeployed. Download a backup after every change. Excel is for analysis; "
               "this backup file is for restoring.")
    if message := st.session_state.pop("restored", None):
        st.success(message)
    st.download_button("Download backup", data=db.backup_json(),
                       file_name=f"StockSnap_Backup_{db.today().isoformat()}.json",
                       mime="application/json")
    upload = st.file_uploader("Restore from backup", type=["json"])
    if upload:
        sure = st.checkbox("Replace ALL current data with this backup")
        if st.button("Restore", disabled=not sure):
            try:
                count = db.restore_json(upload.getvalue().decode("utf-8"))
                st.session_state.restored = f"Restored {count} purchase(s)."
                st.rerun()
            except (ValueError, UnicodeDecodeError):
                st.error("This is not a valid StockSnap backup file. Nothing was changed.")


require_password()
PAGES = {"Home": home_page, "Add Invoice": add_page, "Inventory": inventory_page,
         "Purchases": purchases_page, "Backup": backup_page}
page = st.radio("Menu", list(PAGES), horizontal=True, label_visibility="collapsed")
PAGES[page]()
