"""Web Push policy, subscriptions and delivery. Only device/setup RPCs are public."""

import base64
import hashlib
import json
import re
from urllib.parse import quote, urlsplit

import frappe
from frappe import _
from frappe.utils import cint

from frappe_notification_alerts.channel_settings import SETTINGS, channel

SUBSCRIPTION = "Web Push Device"
EVENT = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")
KEY = re.compile(r"[A-Za-z0-9_-]+")
CONTACT = re.compile(r"mailto:[^@\s]+@[^@\s]+\.[^@\s]+")
ICON = "/assets/frappe_notification_alerts/push/icon-192.png"
DEVICE_LIMIT = 12


def validate_event(value):
	if not isinstance(value, str) or len(value) > 140 or not EVENT.fullmatch(value):
		raise ValueError("event must be a namespaced key, e.g. my_app.purchase_order.approval")
	return value


def can_receive(user, doctype=None, name=None):
	if not user or user == "Guest" or not frappe.db.get_value("User", user, "enabled"):
		return False
	if not doctype:
		return not name
	if not name:
		return False
	try:
		doc = frappe.get_doc(doctype, name)
	except frappe.DoesNotExistError:
		return False
	return bool(frappe.has_permission(doctype, "read", doc=doc, user=user))


def settings():
	return channel("push")


def _active(config):
	return bool(
		cint(config.enabled) and config.vapid_public_key
		and CONTACT.fullmatch(config.contact or "")
	)


def rule_for(config, doctype, event):
	"""An explicit Off always wins. Event copy overrides DocType copy."""
	matches = [
		row for row in config.rules
		if (row.target == "DocType" and row.document_type == doctype)
		or (row.target == "No DocType" and not doctype)
		or (row.target == "Event" and row.event_key == event)
	]
	if any(row.mode == "Off" for row in matches):
		return False, ()
	allowed = config.delivery_mode == "All notifications" or any(row.mode == "On" for row in matches)
	return allowed, tuple(sorted(matches, key=lambda row: row.target == "Event", reverse=True))


def enqueue(*, user, doctype, name, event, title, message, notification_id):
	config = settings()
	if not _active(config) or not rule_for(config, doctype, event)[0]:
		return False
	if not user or user == "Guest" or not frappe.db.exists(SUBSCRIPTION, {"user": user}):
		return False
	# Frappe reserves `event` for queue metadata. Pass `event_key` to the worker.
	frappe.enqueue(
		"frappe_notification_alerts.web_push.deliver", queue="short",
		enqueue_after_commit=True, user_id=user, document_type=doctype, document_name=name,
		event_key=event, title=title, message=message, notification_id=notification_id,
	)
	return True


def _endpoint(endpoint):
	"""Accept only known browser push providers, not user-chosen outbound hosts."""
	if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048 or any(
		not 33 <= ord(ch) <= 126 for ch in endpoint
	) or "\\" in endpoint:
		raise ValueError("Invalid Web Push endpoint")
	try:
		url = urlsplit(endpoint)
	except ValueError:
		raise ValueError("Invalid Web Push endpoint") from None
	# Match the full authority: no userinfo, custom port or trailing dot.
	host = (url.netloc or "").lower()
	if (
		url.scheme != "https" or url.fragment or not url.path.startswith("/")
		or not (
			host in {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
			or re.fullmatch(r"[a-z0-9-]+\.web\.push\.apple\.com", host)
			or re.fullmatch(r"[a-z0-9-]+\.notify\.windows\.com", host)
		)
	):
		raise ValueError("Unsupported browser push service")
	return endpoint


def _decode(value, length):
	if not isinstance(value, str) or not KEY.fullmatch(value) or len(value) > 100:
		raise ValueError("Invalid subscription key")
	try:
		raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
	except ValueError:
		raise ValueError("Invalid subscription key") from None
	if len(raw) != length:
		raise ValueError("Invalid subscription key")
	return raw


def _b64(value):
	return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _session_user():
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw(_("Sign in to manage notifications."), frappe.PermissionError)
	return user


@frappe.whitelist(methods=["GET"])
def device_config():
	_session_user()
	config = settings()
	return {"enabled": _active(config), "public_key": config.vapid_public_key or ""}


@frappe.whitelist(methods=["POST"])
def subscribe(subscription):
	user = _session_user()
	config = settings()
	if not _active(config):
		frappe.throw(_("Browser notifications are not enabled for this site."))
	from cryptography.hazmat.primitives.asymmetric import ec

	try:
		if isinstance(subscription, str):
			if len(subscription) > 4096:
				raise ValueError()
			subscription = json.loads(subscription)
		endpoint = _endpoint(subscription["endpoint"])
		keys = subscription["keys"]
		p256dh, auth = keys["p256dh"], keys["auth"]
		ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _decode(p256dh, 65))
		_decode(auth, 16)
	except (KeyError, TypeError, ValueError):
		frappe.throw(_("Invalid or unsupported browser push subscription."))
	digest = hashlib.sha256(endpoint.encode()).hexdigest()
	existing = frappe.db.get_value(SUBSCRIPTION, digest, "user")
	if existing and existing != user:
		frappe.throw(_("This browser subscription is linked to a different account. Disable it on this browser, then enable it again."))
	if existing:
		frappe.db.set_value(SUBSCRIPTION, digest, {"p256dh": p256dh, "auth": auth})
	elif frappe.db.count(SUBSCRIPTION, {"user": user}) >= DEVICE_LIMIT:
		frappe.throw(_("Device limit reached. Remove a device before adding another."))
	else:
		frappe.get_doc({
			"doctype": SUBSCRIPTION, "endpoint_hash": digest, "user": user,
			"endpoint": endpoint, "p256dh": p256dh, "auth": auth,
		}).insert(ignore_permissions=True)
	return {"enabled": True}


@frappe.whitelist(methods=["POST"])
def unsubscribe(endpoint=None, all_devices=False):
	user = _session_user()
	if cint(all_devices):
		frappe.db.delete(SUBSCRIPTION, {"user": user})
	elif endpoint:
		digest = hashlib.sha256(_endpoint(endpoint).encode()).hexdigest()
		frappe.db.delete(SUBSCRIPTION, {"name": digest, "user": user})
	return {"enabled": False}


@frappe.whitelist(methods=["POST"])
def device_status(endpoint):
	user = _session_user()
	digest = hashlib.sha256(_endpoint(endpoint).encode()).hexdigest()
	return {"subscribed": bool(frappe.db.exists(SUBSCRIPTION, {"name": digest, "user": user}))}


@frappe.whitelist(methods=["POST"])
def generate_keys():
	frappe.only_for("System Manager")
	frappe.has_permission(SETTINGS, "write", throw=True)
	from cryptography.hazmat.primitives import serialization
	from cryptography.hazmat.primitives.asymmetric import ec

	config = frappe.get_doc(SETTINGS)
	if config.push_vapid_public_key:
		return {"public_key": config.push_vapid_public_key}
	private = ec.generate_private_key(ec.SECP256R1())
	config.push_vapid_private_key = _b64(private.private_numbers().private_value.to_bytes(32, "big"))
	config.push_vapid_public_key = _b64(private.public_key().public_bytes(
		serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
	))
	config.save()
	return {"public_key": config.push_vapid_public_key}


def record_url(doctype, name):
	"""Site-relative Desk URL for a record, or /app when there is none or it looks unsafe."""
	if doctype and name:
		slug = frappe.scrub(doctype).replace("_", "-")
		# Reject path navigation and special segments even if a malformed name slips in.
		if re.fullmatch(r"[a-z0-9-]+", slug) and name not in (".", ".."):
			return f"/app/{slug}/{quote(name, safe='')}"
	return "/app"


def _payload(config, rules, doctype, name, title, message, notification_id):
	url = record_url(doctype, name)
	if cint(config.show_details):
		title = next((row.title_override for row in rules if row.title_override), None) or title
		message = next((row.message_override for row in rules if row.message_override), None) or message
	else:
		title, message = "", ""
	return {
		"title": str(title or config.default_title or "ERPNext")[:100],
		"body": str(message or config.default_message or "You have a new notification.")[:300],
		"icon": config.icon or ICON, "url": url, "tag": f"nfa-{notification_id}",
	}


def deliver(*, user_id, document_type, document_name, event_key, title, message, notification_id, test=False):
	"""Runs after commit. Recheck current policy, access and active subscriptions."""
	config = settings()
	allowed, rules = rule_for(config, document_type, event_key)
	if not _active(config) or (not test and not allowed) or not can_receive(user_id, document_type, document_name):
		return
	private = config.get_password("vapid_private_key", raise_exception=False)
	if not private:
		return

	import requests
	from pywebpush import WebPushException, webpush

	class NoRedirectSession(requests.Session):
		def post(self, url, **kwargs):
			return super().post(_endpoint(url), **{**kwargs, "allow_redirects": False})

	data = json.dumps(_payload(config, rules, document_type, document_name, title, message, notification_id))
	rows = frappe.get_all(
		SUBSCRIPTION, filters={"user": user_id}, fields=["name", "endpoint", "p256dh", "auth"],
		limit_page_length=DEVICE_LIMIT,
	)
	with NoRedirectSession() as client:
		for row in rows:
			try:
				webpush(
					subscription_info={
						"endpoint": _endpoint(row.endpoint),
						"keys": {"p256dh": row.p256dh, "auth": row.auth},
					},
					data=data, vapid_private_key=private, vapid_claims={"sub": config.contact},
					ttl=900, timeout=5, requests_session=client,
				)
			except WebPushException as error:
				status = error.response.status_code if error.response is not None else None
				if status in (404, 410):
					frappe.db.delete(SUBSCRIPTION, {
						"name": row.name, "user": user_id, "p256dh": row.p256dh, "auth": row.auth,
					})
				else:
					frappe.logger("frappe_notification_alerts").warning("Web Push provider rejected delivery (%s)", status)
			except (ValueError, requests.RequestException):
				frappe.logger("frappe_notification_alerts").warning("Web Push delivery failed")


@frappe.whitelist(methods=["POST"])
def send_test():
	"""A rate-limited generic test to the System Manager's own devices."""
	frappe.only_for("System Manager")
	user = _session_user()
	config = settings()
	if not _active(config):
		frappe.throw(_("Enable Browser Push first."))
	if not frappe.db.exists(SUBSCRIPTION, {"user": user}):
		frappe.throw(_("Enable browser notifications on one of your devices first."))
	from uuid import uuid4

	# Site-prefixed key, set atomically so concurrent requests cannot bypass the limit.
	cache = frappe.cache
	key = cache.make_key(f"nfa:push_test:{user}")
	if not cache.set(key, "1", nx=True, ex=60):
		frappe.throw(_("Wait a minute before sending another test."))
	frappe.enqueue(
		"frappe_notification_alerts.web_push.deliver", queue="short", enqueue_after_commit=True,
		user_id=user, document_type=None, document_name=None, event_key="notification_alerts.test",
		title="", message="", notification_id=uuid4().hex, test=True,
	)
	return {"status": "queued_after_commit"}
