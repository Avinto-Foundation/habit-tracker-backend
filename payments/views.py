"""A local stand-in for eSewa's test payment page (ESEWA_MODE=local, DEBUG only).

eSewa's sandbox was down for days (14 Dec onwards), so payments couldn't be tried.
This page does what eSewa's page does, so the rest of the flow is the real one:

1. The app's form is POSTed here (instead of to eSewa). We check its signature,
   like eSewa does, and show "Pay" / "Cancel".
2. "Pay" records a TestPayment and sends the person back to the success address
   with signed `?data=`; "Cancel" sends them to the failure address.
3. The app then checks the payment as usual: in local mode the status check reads
   TestPayment (payments/esewa.py).
"""

import hmac
import uuid

from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.utils.html import format_html, format_html_join
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import esewa
from .models import TestPayment

FIELDS = [
    "amount",
    "tax_amount",
    "total_amount",
    "transaction_uuid",
    "product_code",
    "product_service_charge",
    "product_delivery_charge",
    "success_url",
    "failure_url",
    "signed_field_names",
    "signature",
]

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pretend eSewa (test mode)</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #f9fafb; color: #111827;
         display: flex; justify-content: center; padding: 2rem 1rem; margin: 0; }}
  main {{ background: #fff; border: 1px solid #d1d5db; border-radius: 12px;
         padding: 1.5rem; max-width: 420px; width: 100%; }}
  h1 {{ font-size: 1.5rem; margin: 0 0 .5rem; }}
  .badge {{ display: inline-block; background: #fef3c7; border: 1px solid #92400e;
           color: #92400e; border-radius: 999px; padding: 0 .5rem; font-size: .875rem;
           font-weight: 600; }}
  .amount {{ font-size: 2rem; font-weight: 700; margin: 1rem 0; }}
  .buttons {{ display: flex; gap: .75rem; flex-wrap: wrap; margin-top: 1.5rem; }}
  button {{ font: inherit; font-weight: 600; min-height: 44px; padding: 0 1.25rem;
           border-radius: 8px; cursor: pointer; }}
  .pay {{ background: #166534; color: #fff; border: 2px solid #166534; }}
  .cancel {{ background: #fff; color: #111827; border: 1px solid #6b7280; }}
  button:focus-visible {{ outline: 2px solid #0f766e; outline-offset: 2px; }}
  p {{ color: #4b5563; }}
</style>
</head>
<body>
<main>
  <span class="badge">Test mode: no real money</span>
  <h1>Pretend eSewa</h1>
  <p>A stand-in for eSewa's test page, for development.</p>
  <p class="amount">Rs {amount}</p>
  <p>Payment {transaction_uuid} to HabitSquad.</p>
  <div class="buttons">
    <form method="post" action="{pay_url}">{hidden}
      <button type="submit" class="pay">Pay Rs {amount}</button>
    </form>
    <form method="post" action="{cancel_url}">{hidden}
      <button type="submit" class="cancel">Cancel</button>
    </form>
  </div>
</main>
</body>
</html>"""


def check_form(request) -> dict:
    """The posted form, if it's genuine (signed with our key) and returns to our app.
    Raises Http404 outside local mode, or returns None if it isn't genuine."""
    if not esewa.is_local():
        raise Http404
    values = {name: request.POST.get(name, "") for name in FIELDS}
    try:
        expected = esewa.signed(values, values["signed_field_names"])
        amount = int(values["total_amount"])
    except (KeyError, ValueError):
        return None
    if not hmac.compare_digest(expected, values["signature"]):
        return None
    # Only ever send people back to our own app (no open redirect).
    for name in ("success_url", "failure_url"):
        if not values[name].startswith(f"{settings.FRONTEND_URL}/"):
            return None
    if amount <= 0 or values["product_code"] != settings.ESEWA_PRODUCT_CODE:
        return None
    values["amount_number"] = amount
    return values


def hidden_fields(values: dict):
    return format_html_join(
        "", '<input type="hidden" name="{}" value="{}">', ((n, values[n]) for n in FIELDS)
    )


@csrf_exempt  # a form from another site (the app), like eSewa's own page
@require_POST
def test_esewa(request):
    """The page the app's payment form is posted to."""
    values = check_form(request)
    if values is None:
        return HttpResponseBadRequest("This payment form isn't valid.")
    html = format_html(
        PAGE,
        amount=f"{values['amount_number']:,}",
        transaction_uuid=values["transaction_uuid"],
        pay_url=request.build_absolute_uri("pay/"),
        cancel_url=request.build_absolute_uri("cancel/"),
        hidden=hidden_fields(values),
    )
    return HttpResponse(html)


@csrf_exempt
@require_POST
def test_esewa_pay(request):
    """"Pay": record it and go back to the app with eSewa-style signed `data`."""
    values = check_form(request)
    if values is None:
        return HttpResponseBadRequest("This payment form isn't valid.")
    payment, _ = TestPayment.objects.get_or_create(
        transaction_uuid=values["transaction_uuid"],
        defaults={
            "total_amount": values["amount_number"],
            "ref_id": f"TEST-{uuid.uuid4().hex[:10].upper()}",
        },
    )
    data = esewa.return_data(payment.transaction_uuid, payment.total_amount, payment.ref_id)
    return HttpResponseRedirect(f"{values['success_url']}?data={data}")


@csrf_exempt
@require_POST
def test_esewa_cancel(request):
    """"Cancel": back to the app's failure address, nothing recorded."""
    values = check_form(request)
    if values is None:
        return HttpResponseBadRequest("This payment form isn't valid.")
    return HttpResponseRedirect(values["failure_url"])
