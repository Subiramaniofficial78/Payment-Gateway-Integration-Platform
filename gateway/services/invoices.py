from decimal import Decimal
from io import BytesIO
from django.core.files.base import ContentFile
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..models import Customer, Invoice
from .security import generate_unique_id


def build_invoice_pdf_bytes(invoice: Invoice) -> bytes:
    """Render a professional payment receipt PDF using ReportLab."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'InvoiceTitle',
        parent=styles['Heading1'],
        fontSize=20,
        textColor=colors.HexColor('#1E293B'),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        'InvoiceSubtitle',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.HexColor('#64748B'),
        spaceAfter=14,
    )
    section_style = ParagraphStyle(
        'SectionHeading',
        parent=styles['Heading3'],
        fontSize=11,
        textColor=colors.HexColor('#334155'),
        spaceBefore=10,
        spaceAfter=6,
    )

    txn = invoice.transaction
    user = invoice.customer.user
    subtotal = (invoice.total_amount - invoice.tax_amount + invoice.discount_amount).quantize(Decimal('0.01'))

    elements = [
        Paragraph('PayFlow Gateway Platform', title_style),
        Paragraph('Official Payment Receipt & Tax Invoice', subtitle_style),
    ]

    meta_data = [
        ['Invoice Number:', invoice.invoice_number, 'Invoice Date:', invoice.invoice_date.strftime('%Y-%m-%d %H:%M UTC')],
        ['Transaction ID:', txn.transaction_id, 'Gateway Ref:', txn.gateway_transaction_id or 'N/A'],
        ['Customer:', f'{user.get_full_name() or user.username} ({user.email or "N/A"})', 'Payment Status:', 'PAID' if invoice.is_paid else 'UNPAID'],
        ['Payment Method:', txn.get_payment_method_display(), 'Currency:', txn.currency],
    ]
    if txn.card_last_four:
        meta_data.append(['Card Details:', f'{txn.card_type or "Card"} •••• {txn.card_last_four}', 'Gateway:', txn.gateway_name.title()])

    meta_table = Table(meta_data, colWidths=[34 * mm, 55 * mm, 34 * mm, 47 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
                ('TEXTCOLOR', (0, 0), (-1, -1), colors.HexColor('#1E293B')),
                ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
                ('FONTNAME', (2, 0), (2, -1), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, -1), 9),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
                ('INNERGRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#E2E8F0')),
            ]
        )
    )
    elements.append(meta_table)
    elements.append(Spacer(1, 10 * mm))

    elements.append(Paragraph('Payment Breakdown', section_style))
    items_data = [
        ['Description', 'Qty', 'Amount'],
        [txn.description or 'Payment Gateway Transaction', '1', f'{txn.currency} {subtotal:,.2f}'],
        ['Included Taxes / GST (18% inclusive)', '-', f'{txn.currency} {invoice.tax_amount:,.2f}'],
        ['Discount', '-', f'- {txn.currency} {invoice.discount_amount:,.2f}'],
        ['Total Paid', '', f'{txn.currency} {invoice.total_amount:,.2f}'],
    ]
    items_table = Table(items_data, colWidths=[105 * mm, 25 * mm, 40 * mm])
    items_table.setStyle(
        TableStyle(
            [
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#4F46E5')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
                ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EEF2FF')),
                ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
                ('FONTSIZE', (0, 0), (-1, -1), 9.5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 8),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
                ('INNERGRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#E2E8F0')),
            ]
        )
    )
    elements.append(items_table)
    elements.append(Spacer(1, 12 * mm))
    elements.append(
        Paragraph(
            'This is a computer-generated receipt and requires no physical signature. '
            'Secured with HMAC-SHA256 gateway verification.',
            subtitle_style,
        )
    )

    doc.build(elements)
    return buffer.getvalue()


def create_invoice_for_transaction(transaction) -> Invoice:
    """Ensure a Customer profile and paid Invoice (with PDF receipt) exist for a completed transaction."""
    existing = transaction.invoices.first()
    if existing:
        if not existing.pdf_file:
            pdf_bytes = build_invoice_pdf_bytes(existing)
            existing.pdf_file.save(f'{existing.invoice_number}.pdf', ContentFile(pdf_bytes), save=True)
        return existing

    customer, _ = Customer.objects.get_or_create(
        user=transaction.user,
        defaults={'default_payment_method': transaction.payment_method},
    )

    # Calculate 18% inclusive tax portion for receipt transparency
    tax_amount = (transaction.amount * Decimal('0.18') / Decimal('1.18')).quantize(Decimal('0.01'))
    invoice = Invoice.objects.create(
        transaction=transaction,
        invoice_number=generate_unique_id('INV'),
        customer=customer,
        due_date=transaction.completed_at or timezone.now(),
        total_amount=transaction.amount,
        tax_amount=tax_amount,
        discount_amount=Decimal('0.00'),
        is_paid=(transaction.status == 'completed'),
    )
    pdf_bytes = build_invoice_pdf_bytes(invoice)
    invoice.pdf_file.save(f'{invoice.invoice_number}.pdf', ContentFile(pdf_bytes), save=True)
    return invoice


def build_transactions_excel_bytes(transactions_queryset) -> bytes:
    """Export filtered payment transactions and summary metrics to an Excel (.xlsx) workbook."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Transactions'

    headers = [
        'Transaction ID',
        'Gateway Ref',
        'Gateway',
        'User',
        'Amount',
        'Currency',
        'Payment Method',
        'Card Last 4',
        'Card Brand',
        'Status',
        'Description',
        'Created At (UTC)',
        'Completed At (UTC)',
    ]
    header_fill = PatternFill(start_color='4F46E5', end_color='4F46E5', fill_type='solid')
    header_font = Font(color='FFFFFF', bold=True)

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center')

    total_volume = Decimal('0.00')
    completed_count = 0
    failed_count = 0
    refunded_count = 0

    for txn in transactions_queryset:
        ws.append([
            txn.transaction_id,
            txn.gateway_transaction_id or '',
            txn.gateway_name.title(),
            txn.user.username,
            float(txn.amount),
            txn.currency,
            txn.get_payment_method_display(),
            txn.card_last_four or '',
            txn.card_type or '',
            txn.get_status_display(),
            txn.description,
            txn.created_at.strftime('%Y-%m-%d %H:%M:%S') if txn.created_at else '',
            txn.completed_at.strftime('%Y-%m-%d %H:%M:%S') if txn.completed_at else '',
        ])
        if txn.status == 'completed':
            total_volume += txn.amount
            completed_count += 1
        elif txn.status == 'failed':
            failed_count += 1
        elif txn.status == 'refunded':
            refunded_count += 1

    # Format amount column
    for row in ws.iter_rows(min_row=2, min_col=5, max_col=5):
        for cell in row:
            cell.number_format = '#,##0.00'

    # Auto-size columns reasonably
    for column_cells in ws.columns:
        max_len = max(len(str(c.value or '')) for c in column_cells)
        ws.column_dimensions[column_cells[0].column_letter].width = min(max_len + 4, 42)

    # Summary sheet
    summary_ws = wb.create_sheet(title='Summary')
    summary_rows = [
        ['Metric', 'Value'],
        ['Generated At (UTC)', timezone.now().strftime('%Y-%m-%d %H:%M:%S')],
        ['Total Transactions Exported', transactions_queryset.count()],
        ['Completed Transactions', completed_count],
        ['Failed Transactions', failed_count],
        ['Refunded Transactions', refunded_count],
        ['Completed Volume (Sum)', float(total_volume)],
    ]
    for r_idx, row_data in enumerate(summary_rows, start=1):
        summary_ws.append(row_data)
        if r_idx == 1:
            for c_idx in (1, 2):
                summary_ws.cell(row=1, column=c_idx).fill = header_fill
                summary_ws.cell(row=1, column=c_idx).font = header_font
    summary_ws.column_dimensions['A'].width = 30
    summary_ws.column_dimensions['B'].width = 24

    output = BytesIO()
    wb.save(output)
    return output.getvalue()
