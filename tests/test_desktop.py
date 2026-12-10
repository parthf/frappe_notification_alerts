"""Desktop channel tests. Run with python -m unittest discover -s tests (no Frappe site needed)."""

import json
import sys
import types
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from test_web_push import config, delivery, desktop, frappe, rule, utils

AuthError = type("AuthenticationError", (Exception,), {})
Thrown = type("Thrown", (Exception,), {})


def throw(message, exc=None):
	raise (exc or Thrown)(message)


def alert(name, *, created, doctype="Purchase Order", docname="PO-1", event="frappe.notification.alert", popup=1):
	return frappe._dict(
		name=name, creation=created, event_key=event, title="PO-1 needs approval", message="Amount 5,000",
		document_type=doctype, document_name=docname, popup=popup,
	)


class Desktop(unittest.TestCase):
	def setUp(self):
		frappe._dict = lambda **kw: types.SimpleNamespace(**kw)
		frappe.get_doc.reset_mock()
		frappe.get_doc.side_effect = None
		frappe.db.reset_mock()
		frappe.db.get_value.side_effect = None
		frappe.db.get_value.return_value = True
		frappe.db.exists.return_value = True
		frappe.enqueue.reset_mock()
		frappe.has_permission.reset_mock()
		frappe.has_permission.return_value = True
		frappe.defaults.reset_mock()
		frappe.defaults.get_user_default.return_value = None
		frappe.get_cached_doc.return_value = config(mode="All notifications")
		self.patches = [
			patch.object(frappe, "AuthenticationError", AuthError, create=True),
			patch.object(frappe, "PermissionError", Thrown, create=True),
			patch.object(frappe, "throw", throw, create=True),
			patch.object(frappe, "logger", MagicMock(), create=True),
			patch.object(frappe, "safe_decode", lambda v: v.decode() if isinstance(v, bytes) else v, create=True),
		]
		for p in self.patches:
			p.start()

	def tearDown(self):
		for p in self.patches:
			p.stop()

	def inserted_alerts(self):
		return [c.args[0] for c in frappe.get_doc.call_args_list
				if isinstance(c.args[0], dict) and c.args[0].get("doctype") == desktop.ALERT]

	def fan_out(self, **kw):
		args = dict(user="approver@example.com", doctype="Purchase Order", name="PO-1",
					event="frappe.notification.alert", title="PO-1", message="", notification_id="n1")
		args.update(kw)
		return delivery.fan_out(**args)

	# --- the user's single pop-up choice --------------------------------------------------------

	def test_default_choice_sends_desktop_and_suppresses_browser_push(self):
		self.assertEqual(self.fan_out(), (False, True))
		frappe.enqueue.assert_not_called()
		self.assertEqual(self.inserted_alerts()[0]["popup"], 1)

	def test_browser_choice_keeps_desktop_copy_in_inbox_only(self):
		frappe.defaults.get_user_default.return_value = "Browser"
		self.assertEqual(self.fan_out(), (True, True))
		self.assertEqual(self.inserted_alerts()[0]["popup"], 0)

	def test_both_choice_pops_up_twice(self):
		frappe.defaults.get_user_default.return_value = "Both"
		self.assertEqual(self.fan_out(), (True, True))
		self.assertEqual(self.inserted_alerts()[0]["popup"], 1)

	def test_desktop_not_eligible_falls_back_to_browser_push(self):
		frappe.get_cached_doc.return_value = config(rule("DocType", "Off", "Purchase Order"), mode="All notifications")
		self.assertEqual(self.fan_out(), (False, False))
		frappe.get_cached_doc.return_value = config(enabled=0)
		frappe.get_cached_doc.side_effect = lambda doctype: (
			config(enabled=0) if doctype == desktop.SETTINGS else config(mode="All notifications")
		)
		try:
			self.assertEqual(self.fan_out(), (True, False))
		finally:
			frappe.get_cached_doc.side_effect = None

	# --- recording ---------------------------------------------------------------------------

	def test_disabled_rule_no_device_or_no_access_records_nothing(self):
		cases = [
			("rule off", lambda: setattr(frappe.get_cached_doc, "return_value",
										 config(rule("DocType", "Off", "Purchase Order"), mode="All notifications"))),
			("only enabled rules", lambda: setattr(frappe.get_cached_doc, "return_value", config())),
			("no device", lambda: setattr(frappe.db.exists, "return_value", False)),
			("no access", lambda: setattr(frappe.has_permission, "return_value", False)),
		]
		for label, arrange in cases:
			with self.subTest(label):
				self.setUp()
				arrange()
				self.assertFalse(desktop.record(user="u@example.com", doctype="Purchase Order", name="PO-1",
												event="frappe.notification.alert", title="t", message="",
												notification_id="n"))
				self.assertEqual(self.inserted_alerts(), [])

	def test_one_enabled_rule_records_one_alert(self):
		frappe.get_cached_doc.return_value = config(rule("DocType", "On", "Purchase Order"))
		self.assertTrue(desktop.record(user="u@example.com", doctype="Purchase Order", name="PO-1",
									   event="frappe.notification.alert", title="t", message="", notification_id="n"))
		self.assertEqual(len(self.inserted_alerts()), 1)

	def test_desktop_failure_never_vetoes_the_notification_log(self):
		original = frappe.get_doc.side_effect

		def get_doc(arg, *rest):
			if isinstance(arg, dict) and arg.get("doctype") == desktop.ALERT:
				raise RuntimeError("db down")
			return MagicMock()

		frappe.get_doc.side_effect = get_doc
		log = MagicMock(for_user="u@example.com", flags=types.SimpleNamespace(nfa_explicit_delivery=False))
		log.get = lambda key, default=None: {"type": "Alert", "subject": "PO", "document_type": "Purchase Order",
											 "document_name": "PO-1"}.get(key, default)
		with (
			patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils}),
			patch.object(utils, "strip_html", lambda v: v, create=True),
		):
			delivery.from_notification_log(log)
		frappe.db.rollback.assert_called_with(save_point="nfa_desktop")
		frappe.enqueue.assert_called_once()  # desktop failed, so Browser Push still goes out
		frappe.get_doc.side_effect = original

	# --- device token --------------------------------------------------------------------------

	def test_device_token_is_required_and_looked_up_by_hash(self):
		for token in ("", "short", "x" * 200):
			with self.subTest(token=token), patch.object(frappe, "get_request_header", lambda h: token, create=True):
				with self.assertRaises(AuthError):
					desktop._device()
		token = "a" * 43
		frappe.db.get_value.side_effect = lambda doctype, filters, *a, **k: (
			None if doctype == desktop.DEVICE else True
		)
		with patch.object(frappe, "get_request_header", lambda h: token, create=True), self.assertRaises(AuthError):
			desktop._device()
		lookup = [c for c in frappe.db.get_value.call_args_list if c.args[0] == desktop.DEVICE][0]
		self.assertEqual(lookup.args[1], {"token_hash": desktop._hash(token)})
		self.assertNotIn(token, json.dumps(lookup.args[1]))

	def test_pairing_code_is_one_use_and_tied_to_the_session(self):
		cache = MagicMock()
		cache.make_key = lambda key: key
		stored = {"value": json.dumps({"user": "u@example.com", "sid": "sid1"}).encode()}
		cache.getdel = lambda key: stored.pop("value", None)
		frappe.db.count.return_value = 0
		frappe.get_cached_doc.return_value.poll_seconds = 0
		with (
			patch.object(frappe, "cache", cache, create=True),
			patch.object(desktop, "latest_id", lambda user: 7),
			patch.object(desktop, "_session_alive", lambda sid, user: sid == "sid1"),
			patch.object(desktop, "get_url", lambda: "https://erp.example.com"),
			patch.object(frappe, "utils", MagicMock(), create=True),
		):
			result = desktop.claim("abcd-efgh", device_name="Laptop", platform="linux")
			self.assertEqual(result["cursor"], 7)
			self.assertGreaterEqual(len(result["token"]), 40)
			device = self.inserted_device()
			self.assertEqual(device["token_hash"], desktop._hash(result["token"]))
			self.assertNotIn("token", {k for k in device if k != "token_hash"})
			with self.assertRaises(AuthError):
				desktop.claim("ABCD-EFGH")
			stored["value"] = json.dumps({"user": "u@example.com", "sid": "ended"}).encode()
			with self.assertRaises(AuthError):
				desktop.claim("ABCDEFGH")

	def inserted_device(self):
		return [c.args[0] for c in frappe.get_doc.call_args_list
				if isinstance(c.args[0], dict) and c.args[0].get("doctype") == desktop.DEVICE][-1]

	# --- feed contents -------------------------------------------------------------------------

	def test_popups_are_generic_by_default_and_inbox_keeps_details(self):
		now = datetime(2026, 12, 10, 12, 0)
		with patch.object(desktop, "get_datetime", lambda v: v):
			out = desktop._visible(config(mode="All notifications"), [alert(5, created=now)], "u", now)
		self.assertEqual(out[0]["notification"], {"title": "Company ERP", "body": "You have a new notification."})
		self.assertEqual(out[0]["inbox"]["title"], "PO-1 needs approval")
		self.assertEqual(out[0]["url"], "/app/purchase-order/PO-1")
		self.assertTrue(out[0]["popup"])

	def test_old_alerts_after_a_long_outage_go_to_inbox_without_popup(self):
		now = datetime(2026, 12, 10, 12, 0)
		with patch.object(desktop, "get_datetime", lambda v: v):
			out = desktop._visible(config(mode="All notifications"),
								   [alert(5, created=now - timedelta(days=2)), alert(6, created=now, popup=0)], "u", now)
		self.assertEqual([a["popup"] for a in out], [False, False])

	def test_feed_rechecks_rule_and_record_access(self):
		now = datetime(2026, 12, 10, 12, 0)
		rows = [alert(1, created=now), alert(2, created=now, doctype=None, docname=None, event="notification_alerts.test")]
		with patch.object(desktop, "get_datetime", lambda v: v):
			out = desktop._visible(config(), rows, "u", now)  # no rule is On any more
			self.assertEqual([a["id"] for a in out], [2])
			self.assertEqual(out[0]["notification"]["title"], "PO-1 needs approval")  # test text is never generic
			frappe.has_permission.return_value = False
			out = desktop._visible(config(mode="All notifications"), rows[:1], "u", now)
			self.assertEqual(out, [])


if __name__ == "__main__":
	unittest.main()
