"""Run with python -m unittest discover -s tests (no Frappe site needed)."""

import importlib
import inspect
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from frappe_notification_alerts import notify

frappe = types.ModuleType("frappe")
frappe._ = lambda value: value
frappe.whitelist = lambda **kwargs: lambda function: function
frappe.scrub = lambda value: value.lower().replace(" ", "_")
frappe.get_doc = MagicMock()
frappe.enqueue = MagicMock()
frappe.db = MagicMock()
frappe.get_cached_doc = MagicMock()
frappe.has_permission = MagicMock()
frappe.DoesNotExistError = type("DoesNotExistError", (Exception,), {})
utils = types.ModuleType("frappe.utils")
utils.cint = lambda value: int(value or 0)
for helper in ("add_to_date", "get_datetime", "get_url", "now_datetime"):
	setattr(utils, helper, MagicMock(name=helper))
rate_limiter = types.ModuleType("frappe.rate_limiter")
rate_limiter.rate_limit = lambda **kwargs: lambda function: function
frappe.rate_limiter = rate_limiter
frappe.defaults = MagicMock()
with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils, "frappe.rate_limiter": rate_limiter}):
	web_push = importlib.import_module("frappe_notification_alerts.web_push")
	delivery = importlib.import_module("frappe_notification_alerts.delivery")
	desktop = importlib.import_module("frappe_notification_alerts.desktop")


def rule(target, mode, doctype=None, event=None, title=None):
	return types.SimpleNamespace(target=target, mode=mode, document_type=doctype, event_key=event,
								 title_override=title, message_override="")


class FakeSettings(types.SimpleNamespace):
	"""Stands in for Notification Alert Settings: channel fields are read as push_<name> /
	desktop_<name> (by channel_settings) and as plain attributes (when passed in directly).
	``push`` / ``desktop`` dicts override one channel only."""

	def get(self, key, default=None):
		for prefix in ("push", "desktop"):
			if key.startswith(prefix + "_"):
				name = key[len(prefix) + 1:]
				overrides = self.__dict__.get(prefix) or {}
				return overrides[name] if name in overrides else getattr(self, name, default)
		return getattr(self, key, default)


def config(*rules, enabled=1, mode="Only enabled rules", show_details=0, push=None, desktop=None):
	return FakeSettings(enabled=enabled, delivery_mode=mode, rules=rules, show_details=show_details,
						default_title="Company ERP", default_message="", vapid_public_key="public",
						contact="mailto:admin@example.com", icon="", push=push, desktop=desktop)


class Notifications(unittest.TestCase):
	def setUp(self):
		frappe.get_doc.reset_mock()
		frappe.get_doc.side_effect = None
		frappe.db.reset_mock()
		frappe.db.get_value.return_value = True
		frappe.db.exists.return_value = True
		frappe.enqueue.reset_mock()
		frappe.get_cached_doc.return_value = config(mode="All notifications")
		frappe.has_permission.reset_mock()
		frappe.has_permission.return_value = True

	def call_api(self, **overrides):
		args = dict(user="approver@example.com", event="my_app.purchase.approval",
					title="Approval needed", message="<test>")
		args.update(overrides)
		with patch.dict(sys.modules, {"frappe": frappe}):
			return notify(**args)

	def test_native_alerts_do_not_duplicate_public_api_delivery(self):
		log = MagicMock()
		log.flags = types.SimpleNamespace()
		log.name = "notification-123"
		frappe.get_doc.return_value = log
		# Simulate the hook being called by Frappe during insert.
		log.insert.side_effect = lambda **kwargs: delivery.from_notification_log(log)
		result = self.call_api()
		self.assertEqual(result, {"id": log.name, "desk": "created", "push": "queued_after_commit",
								  "desktop": "not_requested"})
		frappe.enqueue.assert_called_once()
		self.assertTrue(frappe.enqueue.call_args.kwargs["enqueue_after_commit"])
		self.assertEqual(frappe.enqueue.call_args.kwargs["user_id"], "approver@example.com")
		self.assertEqual(frappe.get_doc.call_args.args[0]["email_content"], "&lt;test&gt;")

	def test_desk_only_does_not_queue_web_push(self):
		self.assertEqual(self.call_api(channels=("desk",))["push"], "not_requested")
		frappe.enqueue.assert_not_called()

	def test_disabled_push_does_not_turn_off_desk(self):
		frappe.get_cached_doc.return_value = config(enabled=0, mode="All notifications")
		self.assertEqual(self.call_api()["desk"], "created")
		frappe.enqueue.assert_not_called()

	def test_permission_denied_skips_both_channels(self):
		frappe.has_permission.return_value = False
		result = self.call_api(reference=("Purchase Order", "PO-1"))
		self.assertEqual(result, {"id": None, "desk": "skipped", "push": "skipped", "desktop": "not_requested"})
		frappe.enqueue.assert_not_called()

	def test_no_subscription_does_not_enqueue(self):
		frappe.db.exists.return_value = False
		self.assertEqual(self.call_api(channels=("push",)), {"id": None, "desk": "not_requested", "push": "skipped",
														"desktop": "not_requested"})
		frappe.get_doc.assert_not_called()

	def test_bad_event_and_channel_fail_before_side_effects(self):
		for args in ({"event": "invalid"}, {"channels": ("sms",)}, {"user": "Guest"}):
			with self.subTest(args=args), self.assertRaises(ValueError):
				self.call_api(**args)
		frappe.enqueue.assert_not_called()
		frappe.get_doc.assert_not_called()

	def test_all_mode_honors_explicit_off(self):
		conf = config(rule("DocType", "Off", "Purchase Order"),
					  rule("Event", "On", event="a.event"), mode="All notifications")
		self.assertFalse(web_push.rule_for(conf, "Purchase Order", "a.event")[0])

	def test_only_enabled_rules_and_native_no_doctype(self):
		conf = config(rule("No DocType", "On"))
		self.assertTrue(web_push.rule_for(conf, None, "a.event")[0])
		self.assertFalse(web_push.rule_for(conf, "Purchase Order", "a.event")[0])

	def test_generic_lock_screen_and_encoded_reference(self):
		payload = web_push._payload(config(), (), "Purchase Order", "PO #1?", "Secret", "Amount", "id")
		self.assertEqual(payload["title"], "Company ERP")
		self.assertEqual(payload["body"], "You have a new notification.")
		self.assertEqual(payload["url"], "/app/purchase-order/PO%20%231%3F")

	def test_event_title_overrides_doctype_when_details_enabled(self):
		conf = config(rule("DocType", "On", "Purchase Order", title="Type title"),
					  rule("Event", "Inherit", event="a.event", title="Event title"), show_details=1)
		allowed, rules = web_push.rule_for(conf, "Purchase Order", "a.event")
		self.assertTrue(allowed)
		self.assertEqual(web_push._payload(conf, rules, "Purchase Order", "PO-1", "Default", "", "id")["title"], "Event title")

	def test_provider_endpoints(self):
		for url in (
			"https://fcm.googleapis.com/fcm/send/a",
			"https://abc.notify.windows.com/a",
			"https://web.push.apple.com/a",
			"https://updates.push.services.mozilla.com/a",
		):
			self.assertEqual(web_push._endpoint(url), url)

	def test_no_arbitrary_urls_or_navigation_tokens(self):
		for url in (
			"http://fcm.googleapis.com/send/a", "https://localhost/send",
			"https://fcm.googleapis.com@localhost/send", "https://fcm.googleapis.com:443/send",
			"https://fcm.googleapis.com.evil.test/send", "https://fcm.googleapis.com/send#fragment",
			"https://fcm.googleapis.com/send\nnext",
		):
			with self.subTest(url=url), self.assertRaises(ValueError):
				web_push._endpoint(url)
		self.assertEqual(web_push._payload(config(), (), "Purchase Order", "..", "", "", "id")["url"], "/app")

	def test_worker_rechecks_policy_and_read_permission(self):
		values = dict(user_id="staff@example.com", document_type="Purchase Order", document_name="PO-1",
					  event_key="a.event", title="Secret", message="", notification_id="x")
		frappe.get_cached_doc.return_value = config(enabled=0)
		web_push.deliver(**values)
		frappe.has_permission.assert_not_called()
		frappe.get_cached_doc.return_value = config(mode="All notifications")
		frappe.has_permission.return_value = False
		web_push.deliver(**values)
		frappe.has_permission.assert_called_once()


	def test_normal_and_test_jobs_forward_event_key_to_worker(self):
		def capture_enqueue(method, *, queue, enqueue_after_commit, event=None, **kwargs):
			# Frappe v15 passes only kwargs to the target; 'event' is RQ metadata.
			self.assertIsNone(event)
			self.assertTrue(enqueue_after_commit)
			self.assertEqual(method, "frappe_notification_alerts.web_push.deliver")
			return inspect.signature(web_push.deliver).bind(**kwargs).arguments

		captured = []

		def enqueue(*args, **kwargs):
			captured.append(capture_enqueue(*args, **kwargs))

		with (
			patch.object(frappe, "enqueue", side_effect=enqueue),
			patch.object(frappe, "session", types.SimpleNamespace(user="approver@example.com"), create=True),
			patch.object(frappe, "cache", MagicMock(), create=True),
			patch.object(frappe, "only_for", MagicMock(), create=True),
		):
			self.call_api(channels=("push",))
			self.assertEqual(web_push.send_test(), {"status": "queued_after_commit"})

		self.assertEqual(captured[0]["event_key"], "my_app.purchase.approval")
		self.assertEqual(captured[1]["event_key"], "notification_alerts.test")
		self.assertTrue(captured[1]["test"])
