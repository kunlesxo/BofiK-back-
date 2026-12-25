"""
Daily sales export: the day's successful sales, the units and products they
moved, and a per-rep table that finance balances against the cash on the table.

A sale counts on the day it was paid in full, released or not. Cancelled sales
are left out. The workbook is protected; the only cells finance can type in are
the "Finance count" cells on the Remittance sheet.
"""

import hashlib
import json
from datetime import datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter

from .models import SalesOrder
from .services import _require

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

HEADER_FILL = PatternFill("solid", fgColor="0F2A3A")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TOTAL_FONT = Font(bold=True)
MONEY = "#,##0.00"
WHOLE = "#,##0"
DATETIME = "dd mmm yyyy hh:mm"


def day_bounds(day):
    """Midnight to midnight in the company's time zone."""
    zone = ZoneInfo(settings.TIME_ZONE)
    start = datetime.combine(day, time.min, tzinfo=zone)
    return start, start + timedelta(days=1)


def successful_orders_on(day):
    start, end = day_bounds(day)
    return list(
        SalesOrder.objects.filter(
            payment_status=SalesOrder.PaymentStatus.PAID,
            paid_at__gte=start,
            paid_at__lt=end,
        )
        .exclude(status=SalesOrder.Status.CANCELLED)
        .select_related("location", "created_by")
        .prefetch_related("lines__unit_code__product")
        .order_by("paid_at", "reference")
    )


def _person(user):
    name = f"{user.first_name} {user.last_name}".strip()
    return name or user.email


def _sales_rows(orders):
    rows = []
    for order in orders:
        lines = list(order.lines.all())
        rows.append({
            "Reference": order.reference,
            "Paid at": timezone.localtime(order.paid_at).replace(tzinfo=None),
            "Branch": order.location.code,
            "Sold by": _person(order.created_by),
            "Customer": order.customer_name,
            "Items (unit code, product)": "; ".join(
                f"{line.quantity} x {line.unit_code.code} ({line.unit_code.product.name})"
                for line in lines
            ),
            "Units": sum(line.quantity for line in lines),
            "Total (NGN)": order.total_amount,
            "Collected (NGN)": order.amount_paid,
            "Goods released": "Yes" if order.status == SalesOrder.Status.RELEASED else "No",
        })
    return rows


def _unit_rows(orders):
    totals = {}
    for order in orders:
        for line in order.lines.all():
            code = line.unit_code
            row = totals.setdefault(code.code, {
                "Product": code.product.name,
                "Unit code": code.code,
                "Branch": order.location.code,
                "Units sold": 0,
                "Value (NGN)": Decimal("0.00"),
            })
            row["Units sold"] += line.quantity
            row["Value (NGN)"] += line.line_total
    return sorted(totals.values(), key=lambda r: (r["Product"], r["Unit code"]))


def _product_rows(unit_rows):
    totals = {}
    for row in unit_rows:
        total = totals.setdefault(row["Product"], {
            "Product": row["Product"], "Units sold": 0, "Value (NGN)": Decimal("0.00"),
        })
        total["Units sold"] += row["Units sold"]
        total["Value (NGN)"] += row["Value (NGN)"]
    return sorted(totals.values(), key=lambda r: r["Product"])


def _branch_rows(orders):
    totals = {}
    for order in orders:
        total = totals.setdefault(order.location.code, {
            "Branch": order.location.code, "Orders": 0, "Value (NGN)": Decimal("0.00"),
        })
        total["Orders"] += 1
        total["Value (NGN)"] += order.total_amount
    return sorted(totals.values(), key=lambda r: r["Branch"])


def _rep_rows(orders):
    totals = {}
    for order in orders:
        name = _person(order.created_by)
        total = totals.setdefault(name, {"Sold by": name, "Orders": 0, "Collected (NGN)": Decimal("0.00")})
        total["Orders"] += 1
        total["Collected (NGN)"] += order.amount_paid
    return sorted(totals.values(), key=lambda r: r["Sold by"])


def _fingerprint(sales_rows):
    """A SHA-256 of the sales copy. Any later change to a sale changes it."""
    canonical = json.dumps(
        [{key: str(value) for key, value in row.items()} for row in sales_rows],
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _header(ws, headers, row=1):
    for column, title in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=column, value=title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _widths(ws, widths):
    for column, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(column)].width = width


def _table(ws, headers, rows, formats, widths, total_columns=()):
    """Write a header and rows, then a totals row summing the given columns."""
    _header(ws, headers)
    for row_number, row in enumerate(rows, start=2):
        for column, key in enumerate(headers, start=1):
            cell = ws.cell(row=row_number, column=column, value=row[key])
            if key in formats:
                cell.number_format = formats[key]
    if rows and total_columns:
        total_row = len(rows) + 2
        ws.cell(row=total_row, column=1, value="Total").font = TOTAL_FONT
        for column, key in enumerate(headers, start=1):
            if key in total_columns:
                letter = get_column_letter(column)
                cell = ws.cell(row=total_row, column=column, value=f"=SUM({letter}2:{letter}{total_row - 1})")
                cell.font = TOTAL_FONT
                cell.number_format = formats.get(key, WHOLE)
    _widths(ws, widths)


def _protect(ws):
    ws.protection.sheet = True


def build_daily_workbook(day):
    """The export for one day, as .xlsx bytes. No permission check: callers decide who may run it."""
    orders = successful_orders_on(day)
    sales = _sales_rows(orders)
    units = _unit_rows(orders)
    products = _product_rows(units)
    reps = _rep_rows(orders)
    branches = _branch_rows(orders)

    workbook = Workbook()

    summary = workbook.active
    summary.title = "Summary"
    summary["A1"] = f"{settings.COMPANY_NAME} sales for {day:%d %B %Y}"
    summary["A1"].font = Font(bold=True, size=14)
    summary["A2"] = "Generated"
    summary["B2"] = timezone.localtime(timezone.now()).strftime("%d %b %Y %H:%M")
    _header(summary, ["Measure", "Value"], row=4)
    measures = [
        ("Successful orders", len(orders), WHOLE),
        ("Units sold", sum(row["Units"] for row in sales), WHOLE),
        ("Sales value (NGN)", sum((row["Total (NGN)"] for row in sales), Decimal("0.00")), MONEY),
        ("Collected (NGN)", sum((row["Collected (NGN)"] for row in sales), Decimal("0.00")), MONEY),
    ]
    for offset, (label, value, number_format) in enumerate(measures, start=5):
        summary.cell(row=offset, column=1, value=label)
        cell = summary.cell(row=offset, column=2, value=value)
        cell.number_format = number_format

    branch_top = 5 + len(measures) + 1
    for column, title in enumerate(["Branch", "Orders", "Value (NGN)"], start=1):
        cell = summary.cell(row=branch_top, column=column, value=title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
    for offset, row in enumerate(branches, start=branch_top + 1):
        summary.cell(row=offset, column=1, value=row["Branch"])
        summary.cell(row=offset, column=2, value=row["Orders"]).number_format = WHOLE
        summary.cell(row=offset, column=3, value=row["Value (NGN)"]).number_format = MONEY

    fingerprint_row = branch_top + len(branches) + 2
    summary.cell(row=fingerprint_row, column=1, value="Fingerprint (SHA-256 of Sales copy)")
    summary.cell(row=fingerprint_row, column=2, value=_fingerprint(sales))
    summary.cell(
        row=fingerprint_row + 1, column=1,
        value="Sheets are protected. Only the Finance count column on Remittance takes figures.",
    )
    _widths(summary, [36, 66, 16])
    _protect(summary)

    sales_sheet = workbook.create_sheet("Sales copy")
    if sales:
        _table(
            sales_sheet,
            list(sales[0].keys()),
            sales,
            formats={"Paid at": DATETIME, "Total (NGN)": MONEY, "Collected (NGN)": MONEY, "Units": WHOLE},
            widths=[18, 17, 9, 22, 24, 60, 8, 16, 16, 15],
            total_columns=("Units", "Total (NGN)", "Collected (NGN)"),
        )
    else:
        sales_sheet["A1"] = "No successful sales on this day."
    _protect(sales_sheet)

    units_sheet = workbook.create_sheet("Units sold")
    if units:
        _table(
            units_sheet,
            ["Product", "Unit code", "Branch", "Units sold", "Value (NGN)"],
            units,
            formats={"Value (NGN)": MONEY, "Units sold": WHOLE},
            widths=[40, 18, 10, 12, 16],
            total_columns=("Units sold", "Value (NGN)"),
        )
    else:
        units_sheet["A1"] = "No units sold on this day."
    _protect(units_sheet)

    products_sheet = workbook.create_sheet("Products")
    if products:
        _table(
            products_sheet,
            ["Product", "Units sold", "Value (NGN)"],
            products,
            formats={"Value (NGN)": MONEY, "Units sold": WHOLE},
            widths=[40, 12, 16],
            total_columns=("Units sold", "Value (NGN)"),
        )
    else:
        products_sheet["A1"] = "No products sold on this day."
    _protect(products_sheet)

    remittance = workbook.create_sheet("Remittance")
    headers = ["Sold by", "Orders", "Collected (NGN)", "Finance count (NGN)", "Difference (count minus collected)"]
    _header(remittance, headers)
    for row_number, row in enumerate(reps, start=2):
        remittance.cell(row=row_number, column=1, value=row["Sold by"])
        remittance.cell(row=row_number, column=2, value=row["Orders"]).number_format = WHOLE
        remittance.cell(row=row_number, column=3, value=row["Collected (NGN)"]).number_format = MONEY
        count = remittance.cell(row=row_number, column=4)
        count.number_format = MONEY
        count.protection = Protection(locked=False)
        difference = remittance.cell(
            row=row_number, column=5,
            value=f'=IF(D{row_number}="","",D{row_number}-C{row_number})',
        )
        difference.number_format = MONEY
    if reps:
        total_row = len(reps) + 2
        remittance.cell(row=total_row, column=1, value="Total").font = TOTAL_FONT
        for column, number_format in ((2, WHOLE), (3, MONEY), (4, MONEY), (5, MONEY)):
            letter = get_column_letter(column)
            cell = remittance.cell(row=total_row, column=column, value=f"=SUM({letter}2:{letter}{total_row - 1})")
            cell.font = TOTAL_FONT
            cell.number_format = number_format
    else:
        remittance.cell(row=2, column=1, value="No successful sales on this day.")
    _widths(remittance, [28, 10, 18, 22, 32])
    _protect(remittance)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def daily_workbook_for(user, day):
    """The export for a person. Company-wide, so it needs the view-all permission."""
    _require(user, "view_all_unit_codes")
    return build_daily_workbook(day)
