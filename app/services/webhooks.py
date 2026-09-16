import hashlib
import hmac
import json
import threading
from datetime import datetime, timezone

import requests
from flask import current_app

from app.extensions import db
from app.models.platform import Webhook


def dispatch_webhook(event, payload):
    """Fire matching webhooks in a background thread so the request isn't blocked."""
    app = current_app._get_current_object()

    def _run():
        with app.app_context():
            hooks = Webhook.query.filter_by(is_active=True).all()
            body = json.dumps({"event": event, "payload": payload}, default=str)
            for hook in hooks:
                if event not in hook.events_list():
                    continue
                signature = hmac.new(
                    hook.secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
                ).hexdigest()
                try:
                    resp = requests.post(
                        hook.url,
                        data=body,
                        headers={
                            "Content-Type": "application/json",
                            "X-SeamDeStress-Signature": signature,
                            "X-SeamDeStress-Event": event,
                        },
                        timeout=8,
                    )
                    hook.last_status_code = resp.status_code
                except requests.RequestException:
                    hook.last_status_code = 0
                hook.last_delivered_at = datetime.now(timezone.utc)
                db.session.commit()

    threading.Thread(target=_run, daemon=True).start()
