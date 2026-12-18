"""Mask salary amounts once a payslip leaves the Finance review queue."""

MASKED_AMOUNT = "******"

# Payslip states an admin may still open with real figures in the review queue.
UNPUBLISHED_REVIEW_STATES = frozenset({"draft", "reviewed", "rejected"})

def mask_amount(value):
    """Return the masked placeholder for a present amount, ``None`` otherwise."""
    return None if value is None else MASKED_AMOUNT


def admin_may_view_amounts(payslip) -> bool:
    """Whether an admin reviewer may see real figures for this payslip.

    Only unpublished payslips qualify. A published payslip belongs to the
    employee alone.
    """
    return getattr(payslip, "lifecycle_status", None) in UNPUBLISHED_REVIEW_STATES
