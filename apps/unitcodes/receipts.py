"""
Printable invoice (while unpaid) and receipt (once paid in full) for a sales order.

Both carry the reference code: that is what the stock officer types into the
orders page to find the sale. A paid receipt is also emailed to the company
sales mailbox, once, at the moment the order becomes fully paid.
"""

import logging
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .models import SalesOrder

logger = logging.getLogger(__name__)

LOGO_PATH = Path(__file__).parent / "assets" / "bnl.png"

PAGE_MARGIN = 18 * mm
CONTENT_WIDTH = A4[0] - 2 * PAGE_MARGIN
INK = colors.HexColor("#0f2a3a")
MUTED = colors.HexColor("#64748b")
RULE = colors.HexColor("#e2e8f0")
HEADER_FILL = colors.HexColor("#f1f5f9")


def _money(value):
    # The built-in PDF fonts have no naira sign, so amounts carry the NGN prefix.
    return f"NGN {value:,.2f}"


def _when(moment):
    return timezone.localtime(moment).strftime("%d %b %Y, %H:%M")


def _styles():
    base = getSampleStyleSheet()
    return {
        "company": ParagraphStyle("company", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=INK),
        "doc": ParagraphStyle("doc", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=22, leading=26, alignment=2, textColor=INK),
        "label": ParagraphStyle("label", parent=base["Normal"], fontSize=8, leading=10, textColor=MUTED),
        "value": ParagraphStyle("value", parent=base["Normal"], fontSize=10, leading=13),
        "code": ParagraphStyle("code", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=INK),
        "cell": ParagraphStyle("cell", parent=base["Normal"], fontSize=9, leading=12),
        "note": ParagraphStyle("note", parent=base["Normal"], fontSize=9, leading=13, textColor=MUTED),
    }


def _qr(value, size=32 * mm):
    widget = QrCodeWidget(value)
    left, bottom, right, top = widget.getBounds()
    width, height = right - left, top - bottom
    drawing = Drawing(size, size, transform=[size / width, 0, 0, size / height, 0, 0])
    drawing.add(widget)
    return drawing


def _logo():
    if not LOGO_PATH.exists():
        return None
    return Image(str(LOGO_PATH), width=14 * mm, height=14 * mm, kind="proportional")


def _product_thumbnail(product):
    field = getattr(product, "image", None)
    if not field:
        return ""
    try:
        path = Path(field.path)
    except (ValueError, NotImplementedError):
        return ""
    if not path.exists():
        return ""
    return Image(str(path), width=12 * mm, height=12 * mm, kind="proportional")


def _header(order, styles, title):
    company = Paragraph(escape(settings.COMPANY_NAME), styles["company"])
    logo = _logo()
    left = [logo, Spacer(1, 2), company] if logo else [company]
    right = Paragraph(title, styles["doc"])
    table = Table([[left, right]], colWidths=[CONTENT_WIDTH * 0.55, CONTENT_WIDTH * 0.45])
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return table


def _reference_block(order, styles):
    reference = Table(
        [
            [Paragraph("Reference code", styles["label"]), _qr(order.reference)],
            [Paragraph(escape(order.reference), styles["code"]), ""],
        ],
        colWidths=[CONTENT_WIDTH * 0.7, CONTENT_WIDTH * 0.3],
    )
    reference.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("SPAN", (1, 0), (1, 1)),
        ("ALIGN", (1, 0), (1, 1), "RIGHT"),
    ]))
    return reference


def _details(order, styles, is_receipt):
    when = order.paid_at if is_receipt else order.created_at
    sold_by = order.created_by.get_full_name() or order.created_by.email
    rows = [
        [Paragraph("Customer", styles["label"]), Paragraph(escape(order.customer_name), styles["value"]),
         Paragraph("Date", styles["label"]), Paragraph(_when(when), styles["value"])],
        [Paragraph("Branch", styles["label"]), Paragraph(escape(order.location.name), styles["value"]),
         Paragraph("Sold by", styles["label"]), Paragraph(escape(sold_by), styles["value"])],
    ]
    table = Table(rows, colWidths=[22 * mm, CONTENT_WIDTH * 0.42 - 22 * mm, 22 * mm, CONTENT_WIDTH * 0.58 - 22 * mm])
    table.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _items(order, styles):
    header = ["", "Item", "Qty", "Unit price", "Amount"]
    rows = [header]
    for line in order.lines.all():
        product = line.unit_code.product
        rows.append([
            _product_thumbnail(product),
            Paragraph(f"<b>{escape(product.name)}</b><br/>Unit code {escape(line.unit_code.code)}", styles["cell"]),
            str(line.quantity),
            _money(line.unit_price),
            _money(line.line_total),
        ])
    widths = [16 * mm, CONTENT_WIDTH - 16 * mm - 14 * mm - 32 * mm - 32 * mm, 14 * mm, 32 * mm, 32 * mm]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_FILL),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _totals(order):
    balance = order.total_amount - order.amount_paid
    rows = [
        ["Total", _money(order.total_amount)],
        ["Paid", _money(order.amount_paid)],
        ["Balance due", _money(balance)],
    ]
    table = Table(rows, colWidths=[40 * mm, 40 * mm], hAlign="RIGHT")
    table.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("LINEABOVE", (0, 2), (-1, 2), 0.8, INK),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _payment_note(order, styles, is_receipt):
    if is_receipt:
        return Paragraph(f"Paid in full on {_when(order.paid_at)}. Thank you.", styles["value"])
    account = getattr(order, "virtual_account", None)
    if account is None:
        return Paragraph("Payment is due before goods are released.", styles["value"])
    return Paragraph(
        "Pay the balance by bank transfer to "
        f"<b>{escape(account.bank_name)}</b>, account number <b>{escape(account.account_number)}</b>. "
        "The order is confirmed automatically when the payment arrives.",
        styles["value"],
    )


def receipt_pdf(order):
    """The invoice or receipt for one order, as PDF bytes."""
    styles = _styles()
    is_receipt = order.payment_status == SalesOrder.PaymentStatus.PAID
    title = "Receipt" if is_receipt else "Invoice"

    story = [
        _header(order, styles, title),
        Spacer(1, 10 * mm),
        _reference_block(order, styles),
        Spacer(1, 6 * mm),
        _details(order, styles, is_receipt),
        Spacer(1, 4 * mm),
        _items(order, styles),
        Spacer(1, 4 * mm),
        _totals(order),
        Spacer(1, 8 * mm),
        _payment_note(order, styles, is_receipt),
        Spacer(1, 3 * mm),
        Paragraph(
            f"Quote reference <b>{escape(order.reference)}</b> when collecting goods at the stock office.",
            styles["note"],
        ),
    ]

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=PAGE_MARGIN,
        rightMargin=PAGE_MARGIN,
        topMargin=PAGE_MARGIN,
        bottomMargin=PAGE_MARGIN,
        title=f"{title} {order.reference}",
        author=settings.COMPANY_NAME,
    )
    document.build(story)
    return buffer.getvalue()


def queue_receipt_email(order_pk):
    """Send the receipt once the surrounding transaction has committed."""
    transaction.on_commit(lambda: send_receipt_email(order_pk))


def send_receipt_email(order_pk):
    """Email the paid receipt to the company sales mailbox. Returns True if it was sent."""
    recipient = settings.COMPANY_SALES_EMAIL
    if not recipient:
        return False

    try:
        order = (
            SalesOrder.objects.select_related("location", "created_by")
            .prefetch_related("lines__unit_code__product")
            .get(pk=order_pk)
        )
    except SalesOrder.DoesNotExist:
        return False
    if order.payment_status != SalesOrder.PaymentStatus.PAID:
        return False

    try:
        message = EmailMessage(
            subject=f"Paid in full: {order.reference}",
            body=(
                f"{order.customer_name} paid {_money(order.total_amount)} for {order.reference} "
                f"at {order.location.name}. The receipt is attached."
            ),
            to=[recipient],
        )
        message.attach(f"receipt-{order.reference}.pdf", receipt_pdf(order), "application/pdf")
        message.send(fail_silently=False)
    except Exception:
        logger.exception("Could not email the receipt for %s", order.reference)
        return False
    return True
