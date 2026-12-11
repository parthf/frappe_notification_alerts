__version__ = "1.8.0"

def notify(*, user, title, message="", reference=None, event, channels=("desk", "push")):
	"""Send a notification from trusted Frappe server code. See docs/web-push.md."""
	from frappe_notification_alerts.delivery import notify as send

	return send(user=user, title=title, message=message, reference=reference, event=event, channels=channels)
