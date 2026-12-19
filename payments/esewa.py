"""eSewa ePay v2, test mode only. Used by pledges and premium.

1. We make a signed form; the browser sends it to eSewa, where the person logs in
   with a test eSewa ID and pays.
2. eSewa sends them back to our success page with `?data=` (base64 JSON, signed
   by eSewa), or to our failure page.
3. We never trust that alone: the payment counts only after eSewa's status check
   says COMPLETE for the right amount.

The signature is HMAC-SHA256 (base64) of "field=value,field=value" for the fields
listed in `signed_field_names`, with the merchant's secret key.

Two modes (`ESEWA_MODE`):

* `sandbox` (default): eSewa's own test servers.
* `local`: our stand-in for eSewa's test page (payments/views.py), for development
  when the sandbox is down. Same form, same signed answer, and the status check reads
  our TestPayment table instead. Needs DEBUG on (payments/checks.py).
"""

import base64
import binascii
import hashlib
import hmac
import json

import requests
from django.conf import settings
from django.urls import reverse

# eSewa's test (sandbox) servers. Anything else would be real money.
SANDBOX_HOSTS = ("rc-epay.esewa.com.np", "rc.esewa.com.np")
MODES = ("sandbox", "local")
SIGNED_FIELDS = "total_amount,transaction_uuid,product_code"
TIMEOUT = 10  # seconds


class EsewaError(Exception):
    """eSewa couldn't be reached or answered something unexpected."""


def sign(message: str) -> str:
    digest = hmac.new(
        settings.ESEWA_SECRET_KEY.encode(), message.encode(), hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode()


def signed(values: dict, names: str) -> str:
    return sign(",".join(f"{name}={values[name]}" for name in names.split(",")))


def is_local() -> bool:
    return settings.ESEWA_MODE == "local"


def form_url(request) -> str:
    """Where the browser POSTs the payment form."""
    if is_local():
        return request.build_absolute_uri(reverse("test-esewa"))
    return settings.ESEWA_FORM_URL


def payment_form(amount: int, transaction_uuid: str, success_url: str, failure_url: str) -> dict:
    """The form fields the browser POSTs to `settings.ESEWA_FORM_URL`."""
    fields = {
        "amount": str(amount),
        "tax_amount": "0",
        "total_amount": str(amount),
        "transaction_uuid": transaction_uuid,
        "product_code": settings.ESEWA_PRODUCT_CODE,
        "product_service_charge": "0",
        "product_delivery_charge": "0",
        "success_url": success_url,
        "failure_url": failure_url,
        "signed_field_names": SIGNED_FIELDS,
    }
    fields["signature"] = signed(fields, SIGNED_FIELDS)
    return fields


def read_return_data(data: str) -> dict | None:
    """The `?data=` eSewa adds when sending the person back, if it's genuine
    (signed with our key); otherwise None."""
    try:
        values = json.loads(base64.b64decode(data, validate=True))
        names = values["signed_field_names"]
        if not hmac.compare_digest(signed(values, names), values["signature"]):
            return None
    except (ValueError, KeyError, TypeError, binascii.Error):
        return None
    return values


def amount_of(value) -> float:
    """eSewa writes amounts like "500.0" or "1,000.0"."""
    return float(str(value).replace(",", ""))


def check_status(transaction_uuid: str, amount: int) -> dict:
    """Ask eSewa what happened to a payment. Returns its answer, e.g.
    {"status": "COMPLETE", "ref_id": "...", "total_amount": 500.0, ...}."""
    if is_local():
        return local_status(transaction_uuid)
    try:
        response = requests.get(
            settings.ESEWA_STATUS_URL,
            params={
                "product_code": settings.ESEWA_PRODUCT_CODE,
                "total_amount": amount,
                "transaction_uuid": transaction_uuid,
            },
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        answer = response.json()
    except (requests.RequestException, ValueError) as error:
        raise EsewaError(str(error)) from error
    if not isinstance(answer, dict) or "status" not in answer:
        raise EsewaError(f"Unexpected answer: {answer!r}")
    return answer


def local_status(transaction_uuid: str) -> dict:
    """The status check in local mode: paid on our stand-in page, or not found."""
    from .models import TestPayment

    payment = TestPayment.objects.filter(transaction_uuid=transaction_uuid).first()
    if payment is None:
        return {"status": "NOT_FOUND", "transaction_uuid": transaction_uuid}
    return {
        "status": "COMPLETE",
        "ref_id": payment.ref_id,
        "total_amount": float(payment.total_amount),
        "transaction_uuid": transaction_uuid,
    }


# The fields eSewa signs in the `data` it sends back after a payment.
RETURN_FIELDS = "transaction_code,status,total_amount,transaction_uuid,product_code,signed_field_names"


def return_data(transaction_uuid: str, amount: int, ref_id: str) -> str:
    """The `?data=` eSewa adds to the success address (made by our stand-in page)."""
    values = {
        "transaction_code": ref_id,
        "status": "COMPLETE",
        "total_amount": f"{amount}.0",
        "transaction_uuid": transaction_uuid,
        "product_code": settings.ESEWA_PRODUCT_CODE,
        "signed_field_names": RETURN_FIELDS,
    }
    values["signature"] = signed(values, RETURN_FIELDS)
    return base64.b64encode(json.dumps(values).encode()).decode()
