"""bench commands for this app. Discovered by Frappe through ``<app>.commands.commands``."""

import click
from frappe.commands import get_site, pass_context

#: Stable file names the release workflow uploads next to the versioned installers,
#: so ``.../releases/latest/download/<name>`` always points at the newest build.
RELEASE_ASSETS = {
	"linux_download_url": "Notification-Alerts-linux-amd64.deb",
	"windows_download_url": "Notification-Alerts-windows-x64-setup.exe",
	"macos_download_url": "Notification-Alerts-macos-universal.dmg",
}
DEFAULT_RELEASES = "https://github.com/parthf/frappe_notification_alerts/releases/latest/download"


@click.command("setup-desktop-notifications")
@click.option(
	"--rule", "rules", multiple=True, metavar="DOCTYPE",
	help="DocType whose alerts may go to desktops. Repeatable. Default: Purchase Order.",
)
@click.option(
	"--downloads", default=DEFAULT_RELEASES, show_default=True,
	help="Base URL holding the companion installers. Pass an empty string to leave links unchanged.",
)
@click.option(
	"--show-details/--generic-popups", default=None,
	help="Show record titles in pop-ups, or keep them generic. Unchanged when omitted (new sites: generic).",
)
@pass_context
def setup_desktop_notifications(context, rules, downloads, show_details):
	"""Turn on desktop notifications for a site. Safe to run again: it only adds what is missing."""
	import frappe

	from frappe_notification_alerts.desktop import SETTINGS

	site = get_site(context)
	frappe.init(site=site)
	frappe.connect()
	try:
		if not frappe.db.exists("DocType", SETTINGS):
			raise click.ClickException(f"Run `bench --site {site} migrate` first: this app version is not migrated.")
		rules = rules or ("Purchase Order",)
		for doctype in rules:
			if not frappe.db.exists("DocType", doctype):
				raise click.ClickException(f"DocType not found: {doctype}")

		doc = frappe.get_doc(SETTINGS)
		changes = []
		if not doc.enabled:
			doc.enabled = 1
			changes.append("enabled desktop notifications")
		for doctype in rules:
			row = next((r for r in doc.rules if r.target == "DocType" and r.document_type == doctype), None)
			if row is None:
				doc.append("rules", {"target": "DocType", "document_type": doctype, "mode": "On"})
				changes.append(f"added rule {doctype} = On")
			elif row.mode != "On":
				# An explicit Off was a deliberate admin choice; report it rather than override it.
				click.secho(f"Rule for {doctype} is '{row.mode}', left unchanged.", fg="yellow")
		if downloads:
			base = downloads.rstrip("/")
			for field, asset in RELEASE_ASSETS.items():
				if not doc.get(field):
					doc.set(field, f"{base}/{asset}")
					changes.append(f"set {field}")
		if show_details is not None and bool(doc.show_details) != show_details:
			doc.show_details = int(show_details)
			changes.append(f"show_details = {int(show_details)}")

		if changes:
			doc.flags.ignore_permissions = True
			doc.save()
			frappe.db.commit()
			for change in changes:
				click.echo(f"  ✓ {change}")
		else:
			click.echo("  Nothing to change: already set up.")
		click.secho(
			f"Staff connect their computers at {frappe.utils.get_url('/app/desktop-notifications')}",
			fg="green",
		)
	finally:
		frappe.destroy()


commands = [setup_desktop_notifications]
