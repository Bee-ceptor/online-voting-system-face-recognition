from flask import request
from flask_login import current_user

from app.extensions import db
from app.models import AuditLog


def log_audit(action: str, entity_type: str = None, entity_id: int = None, details: str = None) -> None:
    uid = current_user.id if current_user.is_authenticated else None
    ip = request.remote_addr if request else None
    row = AuditLog(
        actor_user_id=uid,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
        ip_address=ip,
    )
    db.session.add(row)


def notify_user(user_id: int, title: str, body: str = "", category: str = "info") -> None:
    from app.models import Notification

    db.session.add(
        Notification(user_id=user_id, title=title, body=body or "", category=category)
    )
