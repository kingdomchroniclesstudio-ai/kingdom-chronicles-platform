from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from urllib.parse import urlsplit
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, create_engine, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from app.notifications import normalize_push_subscription, send_resend_email, send_web_push


APP_DIR = Path(__file__).resolve().parent
STATIC_INDEX = APP_DIR / "static" / "index.html"
APP_ENV = os.getenv("APP_ENV", "development").lower()
DASHBOARD_TOKEN = os.getenv("DASHBOARD_TOKEN", "").strip()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def database_url() -> str:
    configured = os.getenv("DATABASE_URL", "sqlite:///./commerce_control.db").strip()
    if configured.startswith("postgres://"):
        configured = configured.replace("postgres://", "postgresql+psycopg://", 1)
    elif configured.startswith("postgresql://"):
        configured = configured.replace("postgresql://", "postgresql+psycopg://", 1)
    return configured


DB_URL = database_url()
engine_options: dict[str, Any] = {"pool_pre_ping": True}
if DB_URL.startswith("sqlite"):
    engine_options["connect_args"] = {"check_same_thread": False}
engine = create_engine(DB_URL, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_webhook_source_external"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32), index=True)
    event_type: Mapped[str] = mapped_column(String(120), index=True)
    external_id: Mapped[str] = mapped_column(String(220))
    status: Mapped[str] = mapped_column(String(32), default="received")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    alerts: Mapped[list["Alert"]] = relationship(back_populates="event", cascade="all, delete-orphan")


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("webhook_events.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20), default="info")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    event: Mapped[WebhookEvent | None] = relationship(back_populates="alerts")


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_type: Mapped[str] = mapped_column(String(80))
    summary: Mapped[str] = mapped_column(String(240))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(String(256))
    auth: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (UniqueConstraint("alert_id", "channel", name="uq_notification_alert_channel"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id"), index=True)
    channel: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    provider_reference: Mapped[str | None] = mapped_column(String(180), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(400), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_dashboard_token(x_dashboard_token: str | None = Header(default=None)) -> None:
    if not DASHBOARD_TOKEN:
        raise HTTPException(status_code=503, detail="Dashboard access is not configured yet.")
    if not x_dashboard_token or not hmac.compare_digest(x_dashboard_token, DASHBOARD_TOKEN):
        raise HTTPException(status_code=401, detail="Dashboard token is missing or invalid.")


def verify_paystack_signature(raw_body: bytes, signature_header: str | None, signing_secret: str) -> bool:
    """Verify current Paystack-Signature (timestamp + HMAC-SHA512)."""
    if not signature_header or not signing_secret:
        return False
    parts: dict[str, list[str]] = {}
    for item in signature_header.split(","):
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        parts.setdefault(key.strip(), []).append(value.strip())
    timestamps = parts.get("t", [])
    if not timestamps:
        return False
    try:
        timestamp = int(timestamps[0])
    except (TypeError, ValueError):
        return False
    if abs(int(time.time()) - timestamp) > 300:
        return False
    message = str(timestamp).encode("ascii") + b"." + raw_body
    expected = hmac.new(signing_secret.encode("utf-8"), message, hashlib.sha512).hexdigest()
    for item in parts.get("v1", []):
        digest = item.split(":", 1)[-1].lower()
        if hmac.compare_digest(expected, digest):
            return True
    return False


def verify_paystack_legacy_signature(raw_body: bytes, signature: str | None, secret_key: str) -> bool:
    if not signature or not secret_key:
        return False
    expected = hmac.new(secret_key.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


def verify_woocommerce_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
    if not signature or not secret:
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, signature.strip())


def verify_printful_signature(raw_body: bytes, signature: str | None, secret_hex: str) -> bool:
    if not signature or not secret_hex:
        return False
    try:
        key = bytes.fromhex(secret_hex.strip())
    except ValueError:
        return False
    expected = hmac.new(key, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


SENSITIVE_KEYS = {
    "billing", "shipping", "recipient", "customer", "email", "phone",
    "first_name", "last_name", "address_1", "address_2", "postcode",
    "zip", "city", "state", "company", "ip_address",
}


def redact_payload(value: Any) -> Any:
    """Keep operational fields while removing customer contact and address details."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            normalised = str(key).lower()
            if normalised in SENSITIVE_KEYS:
                continue
            if any(token in normalised for token in ("email", "phone", "address", "postcode")):
                continue
            cleaned[str(key)] = redact_payload(item)
        return cleaned
    if isinstance(value, list):
        return [redact_payload(item) for item in value[:100]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def amount_label(amount_minor: Any, currency: Any) -> str:
    try:
        amount = float(amount_minor) / 100
        code = str(currency or "").upper()
        return f"{amount:,.2f} {code}".strip()
    except (TypeError, ValueError):
        return f"Amount unavailable ({currency or 'unknown currency'})"


def add_alert(db: Session, event: WebhookEvent, title: str, message: str, severity: str = "info") -> None:
    db.add(Alert(event_id=event.id, title=title, message=message, severity=severity))


def derive_event_alert(db: Session, event: WebhookEvent, payload: dict[str, Any], headers: dict[str, str]) -> None:
    event_type = event.event_type.lower()
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if event.source == "paystack" and event_type == "charge.success":
        amount = amount_label(data.get("amount"), data.get("currency"))
        reference = data.get("reference") or event.external_id
        add_alert(db, event, "Payment confirmed", f"Paystack confirmed a successful charge of {amount}. Reference: {reference}. Verify the related order before fulfilment.", "success")
    elif event.source == "woocommerce":
        order_status = str(data.get("status") or "").lower()
        order_id = data.get("id") or data.get("order_id") or "unknown"
        topic = headers.get("x-wc-webhook-topic", event.event_type)
        if order_status in {"processing", "completed"}:
            add_alert(db, event, "Order status updated", f"WooCommerce order #{order_id} is marked '{order_status}' ({topic}). Check the payment gateway record before treating funds as settled.", "info")
        elif order_status in {"failed", "cancelled", "refunded"}:
            add_alert(db, event, "Order needs attention", f"WooCommerce order #{order_id} is marked '{order_status}'. Review the order and customer communication.", "warning")
    elif event.source == "printful":
        if any(word in event_type for word in ("shipment", "shipped", "package", "order_failed", "order_canceled")):
            add_alert(db, event, "Fulfilment update", f"Printful reported '{event.event_type}'. Review the shipment or order status.", "info")
    event.processed_at = utcnow()
    event.status = "processed"


def _get_delivery_record(db: Session, alert_id: int, channel: str) -> NotificationDelivery | None:
    delivery = db.query(NotificationDelivery).filter_by(alert_id=alert_id, channel=channel).first()
    if delivery and delivery.status in {"sent", "not_configured"}:
        return None
    if not delivery:
        delivery = NotificationDelivery(alert_id=alert_id, channel=channel, status="pending")
        db.add(delivery)
        db.flush()
    return delivery


def deliver_alert_notifications(alert_id: int) -> None:
    """Deliver one owner alert through configured channels and persist each outcome."""
    db = SessionLocal()
    try:
        alert = db.get(Alert, alert_id)
        if not alert:
            return

        public_url = os.getenv("APP_PUBLIC_URL", "").strip()
        email_message = alert.message
        if public_url:
            email_message += f"\n\nOpen Commerce Control: {public_url}"
        email_delivery = _get_delivery_record(db, alert.id, "email")
        if email_delivery:
            api_key = os.getenv("RESEND_API_KEY", "").strip()
            sender = os.getenv("ALERT_EMAIL_FROM", "").strip()
            recipient = os.getenv("ALERT_EMAIL_TO", "").strip()
            if not all((api_key, sender, recipient)):
                email_delivery.status = "not_configured"
                email_delivery.error_message = "Sender domain, API key or owner inbox is not configured."
            else:
                db.commit()
                try:
                    provider_id = send_resend_email(
                        api_key=api_key,
                        from_address=sender,
                        recipient=recipient,
                        subject=f"[Commerce Control] {alert.title}",
                        message=email_message,
                        idempotency_key=f"commerce-alert-{alert.id}",
                    )
                    email_delivery.status = "sent"
                    email_delivery.provider_reference = provider_id[:180]
                    email_delivery.error_message = None
                    email_delivery.sent_at = utcnow()
                except Exception as exc:
                    email_delivery.status = "failed"
                    email_delivery.error_message = str(exc)[:400]
            db.commit()

        push_delivery = _get_delivery_record(db, alert.id, "push")
        if push_delivery:
            public_key = os.getenv("VAPID_PUBLIC_KEY", "").strip()
            private_key = os.getenv("VAPID_PRIVATE_KEY", "").strip()
            subject = os.getenv("VAPID_SUBJECT", "").strip()
            subscriptions = db.query(PushSubscription).all()
            if not all((public_key, private_key, subject)):
                push_delivery.status = "not_configured"
                push_delivery.error_message = "VAPID keys/contact are not configured."
            elif not subscriptions:
                push_delivery.status = "not_configured"
                push_delivery.error_message = "No browser device has enabled push notifications."
            else:
                db.commit()
                sent_count = 0
                failures: list[str] = []
                push_payload = {
                    "title": alert.title,
                    "body": alert.message,
                    "url": "/",
                    "tag": f"commerce-alert-{alert.id}",
                }
                for subscription in subscriptions:
                    try:
                        send_web_push(
                            subscription={
                                "endpoint": subscription.endpoint,
                                "p256dh": subscription.p256dh,
                                "auth": subscription.auth,
                            },
                            payload=push_payload,
                            vapid_private_key=private_key,
                            vapid_subject=subject,
                        )
                        sent_count += 1
                    except Exception as exc:
                        response = getattr(exc, "response", None)
                        status_code = getattr(response, "status_code", None) or getattr(response, "status", None)
                        if status_code in (404, 410):
                            db.delete(subscription)
                        else:
                            failures.append(type(exc).__name__)
                if sent_count:
                    push_delivery.status = "sent"
                    push_delivery.sent_at = utcnow()
                    push_delivery.error_message = (
                        f"{len(failures)} device(s) failed." if failures else None
                    )
                else:
                    push_delivery.status = "failed"
                    push_delivery.error_message = (
                        "Push service could not deliver to any registered device."
                        + (f" Errors: {', '.join(failures[:3])}" if failures else "")
                    )[:400]
            db.commit()
    finally:
        db.close()


def deliver_event_notifications_for_event(event_id: int) -> None:
    db = SessionLocal()
    try:
        alert_ids = [
            row[0] for row in db.query(Alert.id).filter(Alert.event_id == event_id).all()
        ]
    finally:
        db.close()
    for alert_id in alert_ids:
        try:
            deliver_alert_notifications(alert_id)
        except Exception:
            # A notification outage must not change a provider webhook's accepted result.
            continue


def store_event(
    source: str,
    event_type: str,
    external_id: str,
    raw_payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> tuple[bool, int | None]:
    db = SessionLocal()
    try:
        existing = db.query(WebhookEvent).filter_by(source=source, external_id=external_id).first()
        if existing:
            return False, existing.id
        event = WebhookEvent(
            source=source,
            event_type=event_type[:120],
            external_id=external_id[:220],
            status="received",
            payload=redact_payload(raw_payload),
        )
        db.add(event)
        db.flush()
        derive_event_alert(db, event, raw_payload, headers or {})
        db.commit()
        db.refresh(event)
        return True, event.id
    except IntegrityError:
        db.rollback()
        existing = db.query(WebhookEvent).filter_by(source=source, external_id=external_id).first()
        return False, existing.id if existing else None
    finally:
        db.close()


def parse_json_body(raw_body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Webhook body must be valid UTF-8 JSON.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook JSON must be an object.")
    return payload


app = FastAPI(
    title="Commerce Control Agent",
    version="0.1.0",
    description="A protected operations console and signed commerce webhook receiver.",
)


@app.on_event("startup")
def on_startup() -> None:
    Base.metadata.create_all(bind=engine)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "commerce-control-agent", "environment": APP_ENV}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_INDEX)


@app.get("/manifest.webmanifest")
def pwa_manifest() -> FileResponse:
    return FileResponse(APP_DIR / "static" / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker() -> FileResponse:
    return FileResponse(
        APP_DIR / "static" / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@app.get("/icons/icon.svg")
def pwa_icon() -> FileResponse:
    return FileResponse(APP_DIR / "static" / "icons" / "icon.svg", media_type="image/svg+xml")


@app.get("/api/summary", dependencies=[Depends(require_dashboard_token)])
def summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    events_total = db.query(func.count(WebhookEvent.id)).scalar() or 0
    alerts_open = db.query(func.count(Alert.id)).filter(Alert.acknowledged_at.is_(None)).scalar() or 0
    approvals_pending = db.query(func.count(Approval.id)).filter(Approval.status == "pending").scalar() or 0
    successful = (
        db.query(WebhookEvent)
        .filter(WebhookEvent.source == "paystack", WebhookEvent.event_type == "charge.success")
        .order_by(WebhookEvent.received_at.desc())
        .limit(500)
        .all()
    )
    totals: dict[str, float] = {}
    for event in successful:
        data = event.payload.get("data", {}) if isinstance(event.payload, dict) else {}
        currency = str(data.get("currency") or "UNKNOWN").upper()
        try:
            totals[currency] = totals.get(currency, 0.0) + float(data.get("amount") or 0) / 100
        except (TypeError, ValueError):
            continue
    return {
        "events_total": events_total,
        "open_alerts": alerts_open,
        "pending_approvals": approvals_pending,
        "successful_payments_count": len(successful),
        "gross_payments_by_currency": {key: round(value, 2) for key, value in totals.items()},
        "environment": APP_ENV,
    }


@app.get("/api/events", dependencies=[Depends(require_dashboard_token)])
def list_events(limit: int = 50, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 100))
    rows = db.query(WebhookEvent).order_by(WebhookEvent.received_at.desc()).limit(limit).all()
    return [
        {
            "id": row.id,
            "source": row.source,
            "event_type": row.event_type,
            "external_id": row.external_id,
            "status": row.status,
            "received_at": row.received_at.isoformat() if row.received_at else None,
            "payload": row.payload,
        }
        for row in rows
    ]


@app.get("/api/alerts", dependencies=[Depends(require_dashboard_token)])
def list_alerts(limit: int = 50, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 100))
    rows = db.query(Alert).order_by(Alert.created_at.desc()).limit(limit).all()
    return [
        {
            "id": row.id,
            "title": row.title,
            "message": row.message,
            "severity": row.severity,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "acknowledged": row.acknowledged_at is not None,
        }
        for row in rows
    ]


@app.post("/api/alerts/{alert_id}/acknowledge", dependencies=[Depends(require_dashboard_token)])
def acknowledge_alert(alert_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    alert = db.get(Alert, alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")
    alert.acknowledged_at = utcnow()
    db.commit()
    return {"ok": True, "alert_id": alert_id, "acknowledged": True}


@app.get("/api/approvals", dependencies=[Depends(require_dashboard_token)])
def list_approvals(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(Approval).order_by(Approval.created_at.desc()).limit(100).all()
    return [
        {
            "id": row.id,
            "action_type": row.action_type,
            "summary": row.summary,
            "details": row.details,
            "status": row.status,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@app.post("/api/approvals/{approval_id}/decision", dependencies=[Depends(require_dashboard_token)])
async def decide_approval(approval_id: int, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    body = await request.json()
    decision = str(body.get("decision") or "").lower()
    if decision not in {"approved", "rejected"}:
        raise HTTPException(status_code=400, detail="Decision must be 'approved' or 'rejected'.")
    approval = db.get(Approval, approval_id)
    if not approval:
        raise HTTPException(status_code=404, detail="Approval not found.")
    if approval.status != "pending":
        raise HTTPException(status_code=409, detail="This approval has already been decided.")
    approval.status = decision
    approval.decided_at = utcnow()
    db.commit()
    return {
        "ok": True,
        "approval_id": approval_id,
        "status": decision,
        "note": "Decision recorded only. External actions are not enabled in this prototype.",
    }


@app.get("/api/connectors", dependencies=[Depends(require_dashboard_token)])
def connector_status() -> dict[str, Any]:
    return {
        "connectors": [
            {"name": "Paystack", "configured": bool(os.getenv("PAYSTACK_WEBHOOK_SECRET") or os.getenv("PAYSTACK_SECRET_KEY")), "purpose": "Payment events"},
            {"name": "WooCommerce", "configured": bool(os.getenv("WOO_WEBHOOK_SECRET")), "purpose": "Store orders and product events"},
            {"name": "Printful", "configured": bool(os.getenv("PRINTFUL_WEBHOOK_SECRET_HEX")), "purpose": "Production and shipment events"},
            {"name": "Email alerts", "configured": bool(os.getenv("RESEND_API_KEY") and os.getenv("ALERT_EMAIL_TO") and os.getenv("ALERT_EMAIL_FROM")), "purpose": "Owner email notifications via the retail brand's sender domain"},
            {"name": "Browser push", "configured": bool(os.getenv("VAPID_PUBLIC_KEY") and os.getenv("VAPID_PRIVATE_KEY") and os.getenv("VAPID_SUBJECT")), "purpose": "Android/browser push (device permission and subscription required)"},
            {"name": "AI provider", "configured": bool(os.getenv("OPENAI_API_KEY")), "purpose": "Drafts and analysis (future phase)"},
            {"name": "Social publishing", "configured": bool(os.getenv("METRICOOL_BRAND_ID")), "purpose": "Content scheduling (future phase)"},
            {"name": "Paid advertising", "configured": bool(os.getenv("META_ACCESS_TOKEN") and os.getenv("META_AD_ACCOUNT_ID")), "purpose": "Campaign insights and approved ad operations (future phase)"},
        ]
    }


@app.get("/api/notifications/config", dependencies=[Depends(require_dashboard_token)])
def notifications_config() -> dict[str, Any]:
    push_public_key = os.getenv("VAPID_PUBLIC_KEY", "").strip()
    push_private_key = os.getenv("VAPID_PRIVATE_KEY", "").strip()
    push_subject = os.getenv("VAPID_SUBJECT", "").strip()
    email_ready = bool(
        os.getenv("RESEND_API_KEY", "").strip()
        and os.getenv("ALERT_EMAIL_FROM", "").strip()
        and os.getenv("ALERT_EMAIL_TO", "").strip()
    )
    push_ready = bool(push_public_key and push_private_key and push_subject)
    return {
        "email_enabled": email_ready,
        "push_enabled": push_ready,
        "push_public_key": push_public_key if push_ready else None,
    }


@app.get("/api/notifications/status", dependencies=[Depends(require_dashboard_token)])
def notifications_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    deliveries = db.query(NotificationDelivery).order_by(NotificationDelivery.created_at.desc()).limit(12).all()
    return {
        "push_devices": db.query(func.count(PushSubscription.id)).scalar() or 0,
        "recent_deliveries": [
            {
                "channel": row.channel,
                "status": row.status,
                "error": row.error_message,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in deliveries
        ],
    }


@app.post("/api/push/subscribe", dependencies=[Depends(require_dashboard_token)])
async def register_push_subscription(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        subscription = normalize_push_subscription(await request.json())
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    row = db.query(PushSubscription).filter_by(endpoint=subscription["endpoint"]).first()
    if row:
        row.p256dh = subscription["p256dh"]
        row.auth = subscription["auth"]
        row.updated_at = utcnow()
    else:
        db.add(PushSubscription(**subscription))
    db.commit()
    return {"ok": True, "registered": True}


@app.post("/api/push/unsubscribe", dependencies=[Depends(require_dashboard_token)])
async def remove_push_subscription(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="A JSON request body is required.")
    endpoint = str(body.get("endpoint") or "").strip() if isinstance(body, dict) else ""
    parsed = urlsplit(endpoint)
    if not endpoint or len(endpoint) > 2048 or parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="A valid HTTPS push endpoint is required.")
    row = db.query(PushSubscription).filter_by(endpoint=endpoint).first()
    if row:
        db.delete(row)
        db.commit()
    return {"ok": True, "registered": False}


@app.post("/webhooks/paystack")
async def paystack_webhook(request: Request, background_tasks: BackgroundTasks) -> JSONResponse:
    raw = await request.body()
    current_secret = os.getenv("PAYSTACK_WEBHOOK_SECRET", "").strip()
    legacy_secret = os.getenv("PAYSTACK_SECRET_KEY", "").strip()
    signature = request.headers.get("paystack-signature")
    valid = verify_paystack_signature(raw, signature, current_secret)
    if not valid and request.headers.get("x-paystack-signature") and legacy_secret:
        valid = verify_paystack_legacy_signature(raw, request.headers.get("x-paystack-signature"), legacy_secret)
    if not valid:
        if not current_secret and not legacy_secret:
            raise HTTPException(status_code=503, detail="Paystack webhook verification is not configured.")
        raise HTTPException(status_code=401, detail="Invalid Paystack webhook signature.")
    payload = parse_json_body(raw)
    event_type = str(payload.get("event") or "unknown")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    transaction_id = data.get("id") or data.get("reference") or hashlib.sha256(raw).hexdigest()
    external_id = f"{event_type}:{transaction_id}"
    created, event_id = store_event("paystack", event_type, external_id, payload, dict(request.headers))
    if created and event_id is not None:
        background_tasks.add_task(deliver_event_notifications_for_event, event_id)
    return JSONResponse({"ok": True, "duplicate": not created, "event_id": event_id})


@app.post("/webhooks/woocommerce")
async def woocommerce_webhook(request: Request, background_tasks: BackgroundTasks) -> JSONResponse:
    raw = await request.body()
    secret = os.getenv("WOO_WEBHOOK_SECRET", "").strip()
    signature = request.headers.get("x-wc-webhook-signature")
    if not secret:
        raise HTTPException(status_code=503, detail="WooCommerce webhook verification is not configured.")
    if not verify_woocommerce_signature(raw, signature, secret):
        raise HTTPException(status_code=401, detail="Invalid WooCommerce webhook signature.")
    payload = parse_json_body(raw)
    topic = request.headers.get("x-wc-webhook-topic", "unknown")
    delivery_id = request.headers.get("x-wc-webhook-delivery-id")
    stable_id = delivery_id or f"{topic}:{payload.get('id', 'unknown')}:{payload.get('date_modified_gmt', '')}"
    created, event_id = store_event("woocommerce", topic, str(stable_id), payload, dict(request.headers))
    if created and event_id is not None:
        background_tasks.add_task(deliver_event_notifications_for_event, event_id)
    return JSONResponse({"ok": True, "duplicate": not created, "event_id": event_id})


@app.post("/webhooks/printful")
async def printful_webhook(request: Request, background_tasks: BackgroundTasks) -> JSONResponse:
    raw = await request.body()
    secret_hex = os.getenv("PRINTFUL_WEBHOOK_SECRET_HEX", "").strip()
    signature = request.headers.get("x-pf-webhook-signature")
    if not secret_hex:
        raise HTTPException(status_code=503, detail="Printful webhook verification is not configured.")
    if not verify_printful_signature(raw, signature, secret_hex):
        raise HTTPException(status_code=401, detail="Invalid Printful webhook signature.")
    payload = parse_json_body(raw)
    event_type = str(payload.get("type") or payload.get("event") or "unknown")
    event_data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    event_id = event_data.get("id") or payload.get("id") or hashlib.sha256(raw).hexdigest()
    created, stored_id = store_event("printful", event_type, f"{event_type}:{event_id}", payload, dict(request.headers))
    if created and stored_id is not None:
        background_tasks.add_task(deliver_event_notifications_for_event, stored_id)
    return JSONResponse({"ok": True, "duplicate": not created, "event_id": stored_id})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=APP_ENV == "development")
