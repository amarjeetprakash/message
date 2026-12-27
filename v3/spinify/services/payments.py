"""Payments service — order records, optional Razorpay payment links, and admin approval (no QR)."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from spinify.core.config import get_settings
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import payments as payments_repo
from spinify.db.repositories import plans as plans_repo
from spinify.services import referrals
from spinify.services.log_formatter import fmt_payment_event
from spinify.services.notifications import notify_log_channel

logger = logging.getLogger(__name__)


def create_razorpay_link(record_id: str, amount_inr: float, plan_label: str, user_id: int) -> Optional[str]:
    """Create a Razorpay Payment Link when credentials are configured."""
    s = get_settings()
    if not s.razorpay_enabled:
        return None
    try:
        import razorpay

        client = razorpay.Client(auth=(s.razorpay_key_id, s.razorpay_key_secret))
        res = client.payment_link.create({
            "amount": int(round(amount_inr * 100)),
            "currency": "INR",
            "accept_partial": False,
            "description": f"{s.brand_name} — {plan_label} ({record_id})",
            "reference_id": record_id,
            "notes": {"user_id": str(user_id), "record_id": record_id},
        })
        return res.get("short_url")
    except Exception as exc:
        logger.warning(f"Razorpay payment link creation failed: {exc}")
        return None


async def create_order(user_id: int, plan_key: str) -> Tuple[Dict[str, Any], Optional[str]]:
    """
    Create a pending payment order without QR generation.
    Returns (record, razorpay_short_url).
    """
    s = get_settings()
    amount = float(s.plan_prices[plan_key])
    days = int(s.plan_durations[plan_key])
    label = s.plan_labels.get(plan_key, plan_key)

    method = "razorpay" if s.razorpay_enabled else "upi"
    record = await payments_repo.create_payment_record(
        user_id=user_id,
        plan_type=plan_key,
        amount_inr=amount,
        days=days,
        status="pending",
        method=method,
    )
    rzp_url = create_razorpay_link(record["record_id"], amount, label, user_id)
    if rzp_url:
        await payments_repo.update_payment_status(record["record_id"], "pending", note=rzp_url)
    return record, rzp_url


async def approve_order(record_id: str, admin_id: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    rec = await payments_repo.get_payment(record_id)
    if not rec:
        return False, "Order not found.", None
    if rec.get("status") == "verified":
        return False, "Order already verified.", rec

    updated = await payments_repo.update_payment_status(record_id, "verified", recorded_by=admin_id)
    user_id = int(rec["user_id"])
    days = int(rec["days"])
    plan_type = rec["plan_type"]
    await plans_repo.extend_plan(user_id, days, plan_type=plan_type)
    await referrals.grant_upgrade_bonus(user_id)
    await logs_repo.log_event(
        event_type="admin",
        scope="admin",
        actor_id=admin_id,
        user_id=user_id,
        summary=f"Approved {record_id}: +{days}d ({plan_type}) ₹{rec['amount_inr']:.0f}",
    )
    await notify_log_channel(
        fmt_payment_event(record_id, user_id, plan_type, float(rec["amount_inr"]), "verified", rec.get("reference", ""))
    )
    return True, f"Approved {record_id} (+{days}d granted to {user_id}).", updated


async def reject_order(record_id: str, admin_id: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    rec = await payments_repo.get_payment(record_id)
    if not rec:
        return False, "Order not found.", None
    updated = await payments_repo.update_payment_status(record_id, "rejected", recorded_by=admin_id)
    await logs_repo.log_event(
        event_type="admin",
        scope="admin",
        actor_id=admin_id,
        user_id=int(rec["user_id"]),
        summary=f"Rejected payment {record_id}",
    )
    await notify_log_channel(
        fmt_payment_event(record_id, int(rec["user_id"]), rec["plan_type"], float(rec["amount_inr"]), "rejected", rec.get("reference", ""))
    )
    return True, f"Rejected {record_id}.", updated
