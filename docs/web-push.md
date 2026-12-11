# Web Push and the developer API

`frappe_notification_alerts.notify` is the public Python API for trusted server code in an installed Frappe app. It does not patch the `frappe` namespace or expose an RPC that can send to arbitrary users.

```python
from frappe_notification_alerts import notify

notify(
    user=approver,
    title="Purchase order needs approval",
    message="Open ERPNext to review it.",
    reference=(doc.doctype, doc.name),
    event="my_app.purchase_order.pending_approval",
    channels=("desk", "push"),
)
```

- `user` is the exact enabled Frappe User ID. A recipient without read permission on the supplied reference is skipped. Always derive the recipient from trusted workflow data, not client-provided input.
- `event` is a stable, lowercase, namespaced key. Add an Event rule in Desk using that same key. Integrators don't have to register a new DocType or write to this app to add an event.
- `reference` is optional; without one the push opens Desk. Titles and messages are plain text. Use `("desk",)` or `("push",)` to request a single channel, and add `"desktop"` for the [desktop companion](desktop.md). Calling with several channels does not schedule any of them twice.
- The result has `id`, `desk`, `push` and `desktop` keys. Desk can be `created`; Push can be `queued_after_commit`; Desktop can be `queued`; all can be `skipped` or `not_requested`. These results do not confirm device delivery. The caller owns the transaction. Don't commit inside document hooks.
- Call once per business transition (for example, use `doc.has_value_changed("workflow_state")`). Repeated calls are separate notifications. Click-through requires ordinary ERPNext login and permissions.
- From JavaScript, call your own whitelisted business action. Authorize it, resolve the recipients on the server, and call `notify()` there. Do not expose the sender as a generic endpoint. Day-to-day manual alerts can use an ERPNext **Notification** with the **System Notification** channel.

## Enable on a v15 test site

1. Install or update the app, install the new Python dependencies with Bench (`bench setup requirements --python`), migrate the test site, restart the bench workers, and reload Desk. Use HTTPS, except for local loopback development. The server needs outbound HTTPS to browser push providers.
2. As System Manager open **Notification Alert Settings** (`/app/notification-alert-settings`) → **Browser Push** tab. Set the VAPID contact to a monitored `mailto:` address and save. Click **Browser Push → Generate Keys**. The private key stays in Frappe's encrypted password store. Don't regenerate it routinely: browsers subscribe to the matching public key.
3. Add one **Event → On** rule with your event key, or a **DocType → On** rule to cover relevant native alerts for that DocType. Leave the default set to **Only enabled rules**, then turn on **Enable Browser Push**. **All notifications** still honors explicit Off rules and per-device opt-in. An Off match wins over an On match. For alerts without a reference use **No DocType**; for native alerts you can use keys like `frappe.notification.assignment` or `frappe.notification.alert` based on the Notification Log type.
4. As the intended recipient open **Browser Notifications** (`/app/notification-push`) and choose **Enable on this device**. On iPhone/iPad, first add the site to the Home Screen and open it from the icon. Start with Chrome/Edge on desktop for UAT; browser and OS notification policy still apply. Use **Disable on all my devices** to revoke old browsers or shared devices. Remind users to disable alerts when giving up a shared device.
5. Optional: use **Browser Push → Preview Generic Message** and **Browser Push → Test My Browser Devices** on the settings form to check a System Manager’s own subscribed browsers without adding a rule. Close the ERPNext tab. Trigger the business event using a separate session, and check the OS notification, exact record link, and the recipient's existing bell. Test denied document access, an Off rule, no subscription, and re-enabling. Also test a transaction rollback. Repeat the opt-in/closed-tab test on each supported OS and browser before rollout.

Web Push defaults to **off** and does not change the bell master switch. For existing `Notification Log` entries only new inserts are eligible; a read-state update or login does not re-send historical alerts. Delivery checks the policy, subscription, and document permissions again in the worker. The worker removes expired endpoints that return 404 or 410. Delivery is best-effort; the Desk alert remains the persistent record if requested.

Lock-screen titles and bodies are generic by default. A System Manager can set generic title/body/icon and enable detailed copy and per-rule overrides. Don't include customer, payroll, legal, or financial data in lock-screen copy. Native OS pop-ups do not inherit ERPNext CSS and the OS controls sound, placement and appearance. Disabling push can't retract alerts already handed to a browser's push provider.
