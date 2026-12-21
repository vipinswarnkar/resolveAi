import hashlib
from typing import Any

from app.integrations.base import OCRProvider, OCRResult


class MockOCRProvider(OCRProvider):
    """Returns realistic, deterministic OCR-style text, consistent with the complaint hints.

    The output is SIMULATED: it is not read from the uploaded image.
    """

    name = "mock-ocr"
    is_simulated = True

    def extract_text(
        self, data: bytes, mime_type: str, filename: str, hints: dict[str, Any] | None = None
    ) -> OCRResult:
        hints = hints or {}
        company = hints.get("company_name") or "Example Retail Pvt Ltd"
        amount = hints.get("transaction_amount") or 4999.0
        date_s = hints.get("transaction_date") or "2025-01-15"
        order = hints.get("order_reference") or "OD" + hashlib.sha1(data).hexdigest()[:10].upper()
        product = hints.get("product_or_service") or "Product"
        fn = filename.lower()

        if any(k in fn for k in ("invoice", "receipt", "bill")):
            body = (
                f"TAX INVOICE\nSold by: {company}\nOrder ID: {order}\nInvoice date: {date_s}\n"
                f"Item: {product}\nTotal amount paid: Rs {float(amount):,.2f}\n"
                "Payment method: UPI\nThank you for shopping with us."
            )
        elif any(k in fn for k in ("warranty", "guarantee")):
            body = (
                f"WARRANTY CARD\nProduct: {product}\nSold by: {company}\n"
                f"Date of purchase: {date_s}\nOrder ID: {order}\n"
                "This product carries a 12 month warranty against manufacturing defects. "
                "Physical damage and unauthorised repairs are not covered."
            )
        elif any(k in fn for k in ("screenshot", "chat", "email", "mail", "support")):
            body = (
                f"Company: {company}\nFrom: support@{company.split()[0].lower()}.example\nDate: {date_s}\n"
                f"Subject: Re: Your request for order {order}\n"
                "Thank you for contacting us. After review, we are unable to process a refund "
                "for this order as it is outside the return window. We apologise for the "
                "inconvenience."
            )
        else:
            body = (
                f"TAX INVOICE\nSold by: {company}\nOrder ID: {order}\nInvoice date: {date_s}\n"
                f"Item: {product}\nTotal amount paid: Rs {float(amount):,.2f}\n"
                "Payment method: UPI\nThank you for shopping with us."
            )
        return OCRResult(
            text=f"[SIMULATED OCR - not read from the uploaded file]\n{body}",
            confidence=0.9,
            is_simulated=True,
            engine=self.name,
        )
