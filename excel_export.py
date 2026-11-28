"""Builds the two-sheet Excel download."""
import io
from datetime import date

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

import db


def _sheet(ws, headers, rows):
    ws.append(headers)
    for row in rows:
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in row])
    for cells in ws.iter_rows(min_row=2):
        for cell in cells:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # keep as text, never run as a formula
                cell.number_format = "@"
            elif isinstance(cell.value, date):
                cell.number_format = "DD/MM/YYYY"
    for cell in ws[1]:
        cell.font = Font(bold=True)
        ws.column_dimensions[cell.column_letter].width = 22
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def build_excel():
    book = Workbook()
    stock = book.active
    stock.title = "Inventory"
    _sheet(stock,
           ["Item Code", "Item Name", "HSN Code", "Current Quantity", "Latest MRP",
            "Latest Purchase Price", "Stock Value", "Last Purchase Date"],
           [[i["item_code"], i["item_name"], i["hsn_code"], i["quantity"], i["latest_mrp"],
             i["latest_price"], i["stock_value"], date.fromisoformat(i["last_date"])]
            for i in db.inventory()])
    _sheet(book.create_sheet("Purchases"),
           ["Purchase ID", "Purchase Date", "Party", "Invoice No", "Item Code", "Item Name",
            "HSN Code", "Quantity", "MRP", "Purchase Price", "Total Amount"],
           [[r["purchase_id"], date.fromisoformat(r["purchase_date"]), r["supplier"],
             r["invoice_no"], r["item_code"], r["item_name"], r["hsn_code"], r["quantity"],
             r["mrp"], r["price"], r["amount"]] for r in db.purchase_rows()])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
