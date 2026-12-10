"""Public server API and adapter for notifications already created by Frappe."""

from html import escape
from uuid import uuid4

import frappe

from frappe_notification_alerts import desktop, web_push

CHANNELS = {"desk", "push", "desktop"}


def notify(*, user, title, message="", reference=None, event, channels=("desk", "push")):
	event = web_push.validate_event(event)
	if not isinstance(channels, (tuple, list)) or not channels or set(channels) - CHANNELS:
		raise ValueError("channels must contain desk, push, desktop, or a combination")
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

	result = {"id": None, "desk": "not_requested", "push": "not_requested", "desktop": "not_requested"}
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

	pushed, recorded = fan_out(
		user=user, doctype=doctype, name=name, event=event, title=title, message=message,
		notification_id=notification_id, push="push" in channels, to_desktop="desktop" in channels,
	)
	if "push" in channels:
		result["push"] = "queued_after_commit" if pushed else "skipped"
	if "desktop" in channels:
		result["desktop"] = "queued" if recorded else "skipped"
	if result["desk"] == "created" or pushed or recorded:
		result["id"] = notification_id
	return result


def fan_out(*, user, doctype, name, event, title, message, notification_id, push=True, to_desktop=True):
	"""Send to Browser Push and/or Desktop, honouring the user's single-pop-up choice.

	Desktop (default): if the desktop feed takes it, Browser Push is not sent.
	Browser: Browser Push is sent; the desktop copy is inbox-only when push was queued.
	Both: both pop up.
	Returns (push_queued, desktop_recorded).
	"""
	args = dict(user=user, doctype=doctype, name=name, event=event, title=title,
				message=message, notification_id=notification_id)
	choice = _safe(lambda: desktop.popup_channel(user), "Desktop") if push and to_desktop else "Both"
	pushed = recorded = False
	if choice == "Browser":
		if push:
			pushed = web_push.enqueue(**args)
		if to_desktop:
			recorded = _record_desktop(popup=not pushed, **args)
	else:
		if to_desktop:
			recorded = _record_desktop(popup=True, **args)
		if push and not (choice == "Desktop" and recorded):
			pushed = web_push.enqueue(**args)
	return bool(pushed), bool(recorded)


def _record_desktop(**kwargs):
	"""Desktop must never veto the Notification Log or business transaction it rides on."""
	savepoint = "nfa_desktop"
	try:
		frappe.db.savepoint(savepoint)
		return desktop.record(**kwargs)
	except Exception:
		try:
			frappe.db.rollback(save_point=savepoint)
		except Exception:
			pass
		frappe.logger("frappe_notification_alerts").warning("Could not record a desktop alert", exc_info=True)
		return False


def _safe(fn, default):
	try:
		return fn()
	except Exception:
		return default


def from_notification_log(doc):
	"""Handle Frappe-built alerts without changing their existing Desk behavior."""
	if doc.flags.nfa_explicit_delivery or doc.get("read"):
		return
	try:
		notification_type = frappe.scrub(doc.get("type") or "alert")
		from frappe.utils import strip_html

		# Native subjects can contain HTML; do not use arbitrary native links or bodies.
		title = strip_html(doc.get("title") or doc.get("subject") or "")[:160]
		fan_out(
			user=doc.for_user, doctype=doc.get("document_type"), name=doc.get("document_name"),
			event=f"frappe.notification.{notification_type}", title=title, message="",
			notification_id=doc.name,
		)
	except Exception:
		# Push must never veto another app's Notification Log insert.
		frappe.logger("frappe_notification_alerts").warning("Could not schedule notifications for a Desk alert")
