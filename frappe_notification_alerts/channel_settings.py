"""All settings live on one Single, `Notification Alert Settings`, in three tabs.

Browser Push fields are prefixed `push_` and Desktop App fields `desktop_`. Each channel
reads its own fields through ChannelSettings by their short names, so `push_rules` is
`config.rules` in web_push.py and `desktop_poll_seconds` is `config.poll_seconds` in desktop.py.
"""

import frappe

SETTINGS = "Notification Alert Settings"


class ChannelSettings:
	__slots__ = ("_doc", "_prefix")

	def __init__(self, doc, prefix):
		self._doc = doc
		self._prefix = prefix

	def __getattr__(self, name):
		return self._doc.get(f"{self._prefix}_{name}")

	def get_password(self, name, raise_exception=False):
		return self._doc.get_password(f"{self._prefix}_{name}", raise_exception=raise_exception)


def channel(prefix):
	return ChannelSettings(frappe.get_cached_doc(SETTINGS), prefix)
