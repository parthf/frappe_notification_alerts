"""Public server API and adapter for notifications already created by Frappe."""

from html import escape
from uuid import uuid4

import frappe

from frappe_notification_alerts import web_push


def notify(*, user, title, message="", reference=None, event, channels=("desk", "push")):
	event = web_push.validate_event(event)
	if not isinstance(channels, (tuple, list)) or not channels or set(channels) - {"desk", "push"}:
		raise ValueError("channels must contain desk, push, or both")
	if not isinstance(user, str) or not user or user == "Guest":
		raise ValueError("user must be an enabled Frappe user")
	if not isinstance(title, str) or not title.strip() or not isinstance(message, str):
		raise ValueError("title must be non-empty text and message must be text")
	if len(title) > 160 or len(message) > 2000:
		raise ValueError("title is limited to 160 characters and message to 2000")
	doctype, name = None, None
	if reference is not None:
		if (
			not isinstance(reference, (tuple, list)) or len(reference) != 2
			or not all(isinstance(part, str) and part.strip() for part in reference)
		):
			raise ValueError("reference must be (doctype, name)")
		doctype, name = reference

	result = {"id": None, "desk": "not_requested", "push": "not_requested"}
	if not web_push.can_receive(user, doctype, name):
		for channel in channels:
			result[channel] = "skipped"
		return result

	notification_id = uuid4().hex
	if "desk" in channels:
		log = frappe.get_doc({
			"doctype": "Notification Log", "type": "Alert", "for_user": user,
			"subject": escape(title), "email_content": escape(message),
			"document_type": doctype, "document_name": name,
		})
		# The generic hook still updates the bell, but must not send this a second time.
		log.flags.nfa_explicit_delivery = True
		log.insert(ignore_permissions=True)
		notification_id = log.name
		result["desk"] = "created"

	if "push" in channels:
		result["push"] = "queued_after_commit" if web_push.enqueue(
			user=user, doctype=doctype, name=name, event=event,
			title=title, message=message, notification_id=notification_id,
		) else "skipped"
	if result["desk"] == "created" or result["push"] == "queued_after_commit":
		result["id"] = notification_id
	return result


def from_notification_log(doc):
	"""Handle Frappe-built alerts without changing their existing Desk behavior."""
	if doc.flags.nfa_explicit_delivery or doc.get("read"):
		return
	try:
		notification_type = frappe.scrub(doc.get("type") or "alert")
		from frappe.utils import strip_html

		# Native subjects can contain HTML; do not use arbitrary native links or bodies.
		title = strip_html(doc.get("title") or doc.get("subject") or "")[:160]
		web_push.enqueue(
			user=doc.for_user, doctype=doc.get("document_type"), name=doc.get("document_name"),
			event=f"frappe.notification.{notification_type}", title=title, message="",
			notification_id=doc.name,
		)
	except Exception:
		# Push must never veto another app's Notification Log insert.
		frappe.logger("frappe_notification_alerts").warning("Could not schedule Web Push for a Desk notification")
