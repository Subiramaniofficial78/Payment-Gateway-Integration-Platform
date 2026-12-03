import hashlib
import hmac
import re
import uuid
from datetime import datetime
from django.utils import timezone

UPI_REGEX = re.compile(r'^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z]{2,64}$')


def generate_unique_id(prefix: str = 'TXN') -> str:
    """Generate a collision-resistant uppercase identifier."""
    stamp = timezone.now().strftime('%Y%m%d%H%M%S')
    token = uuid.uuid4().hex[:8].upper()
    return f'{prefix}-{stamp}-{token}'


def sanitize_digits(value: str) -> str:
    return re.sub(r'\D', '', value or '')


def luhn_check(card_number: str) -> bool:
    """Validate a payment card number using the Luhn (mod-10) algorithm."""
    digits = sanitize_digits(card_number)
    if not (13 <= len(digits) <= 19):
        return False

    total = 0
    reverse_digits = digits[::-1]
    for index, ch in enumerate(reverse_digits):
        num = int(ch)
        if index % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def detect_card_type(card_number: str) -> str:
    """Detect card network brand from IIN/BIN prefix without storing full PAN."""
    digits = sanitize_digits(card_number)
    if digits.startswith('4'):
        return 'Visa'
    if re.match(r'^(5[1-5]|222[1-9]|22[3-9]\d|2[3-6]\d{2}|27[01]\d|2720)', digits):
        return 'Mastercard'
    if re.match(r'^(34|37)', digits):
        return 'Amex'
    if re.match(r'^(60|6521|6522|508)', digits):
        return 'RuPay'
    if re.match(r'^(6011|65|64[4-9])', digits):
        return 'Discover'
    return 'Card'


def extract_masked_card(card_number: str) -> tuple[str, str]:
    """Validate card number and return only (last_four, card_type)."""
    digits = sanitize_digits(card_number)
    if not luhn_check(digits):
        raise ValueError('Invalid card number (failed Luhn check).')
    return digits[-4:], detect_card_type(digits)


def validate_expiry(month_str: str, year_str: str) -> bool:
    """Ensure card expiry MM/YY or MM/YYYY is not in the past."""
    try:
        month = int(str(month_str).strip())
        year_raw = str(year_str).strip()
        year = int(year_raw)
        if len(year_raw) == 2:
            year += 2000
        if not (1 <= month <= 12):
            return False
        now = datetime.utcnow()
        return (year > now.year) or (year == now.year and month >= now.month)
    except (ValueError, TypeError):
        return False


def validate_upi_id(upi_id: str) -> bool:
    """Validate UPI Virtual Payment Address format (e.g. user@oksbi)."""
    return bool(UPI_REGEX.match((upi_id or '').strip()))


def generate_hmac_signature(secret: str, payload: str) -> str:
    """Compute hex HMAC-SHA256 signature."""
    return hmac.new(
        (secret or '').encode('utf-8'),
        (payload or '').encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def verify_hmac_signature(secret: str, payload: str, signature: str) -> bool:
    """Constant-time HMAC-SHA256 verification."""
    if not secret or not signature:
        return False
    expected = generate_hmac_signature(secret, payload)
    return hmac.compare_digest(expected, signature.strip())


def verify_stripe_webhook_header(secret: str, payload_bytes: bytes, sig_header: str) -> bool:
    """
    Verify Stripe-Signature header (`t=<timestamp>,v1=<hmac>`).
    Supports standard Stripe HMAC-SHA256 signed_payload format.
    """
    if not secret or not sig_header:
        return False
    parts = {}
    for item in sig_header.split(','):
        if '=' in item:
            k, v = item.split('=', 1)
            parts[k.strip()] = v.strip()
    timestamp = parts.get('t')
    v1_sig = parts.get('v1')
    if not timestamp or not v1_sig:
        return False
    signed_payload = f'{timestamp}.{payload_bytes.decode("utf-8", errors="replace")}'
    return verify_hmac_signature(secret, signed_payload, v1_sig)
