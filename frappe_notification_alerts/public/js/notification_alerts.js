// Copyright (c) 2026, Parth Fadadu
// License: MIT. See license.txt
//
// Enhanced alerts for Frappe's standard notification bell.
//
// Integration points (all supported, none of them patch a Frappe file):
//   * frappe.boot.notification_alerts .......... settings + unread count, from `extend_bootinfo`
//   * frappe.realtime.on("notification_alerts:*") this app's own socket.io events
//   * frappe.realtime.on("notification") ....... Frappe's core event, used as a fallback
//   * frappe.realtime.on("indicator_hide") ..... Frappe's core "dropdown was opened" event
//   * $(document).on("toolbar_setup") .......... navbar (re)rendered
//   * $(document).on("page-change") ............ re-apply the browser tab title
//   * DOM: .navbar .dropdown-notifications ..... the stock bell markup

(() => {
	"use strict";

	// Loaded via app_include_js, i.e. only on the Desk, after Frappe's bundles.
	// The guard keeps this file inert anywhere else it might be included.
	if (typeof window.frappe === "undefined" || typeof window.jQuery === "undefined") return;

	const NAMESPACE = "frappe_notification_alerts";
	const LS_SOUND_CLAIM = NAMESPACE + ":sound_claim";
	const SOLID_BELL_SYMBOL = "es-solid-notification";
	const DEFAULT_SOUND_URL = "/assets/frappe_notification_alerts/sounds/notification.wav";
	const TITLE_PREFIX_RE = /^\(\d+\+?\)\s*/;

	// One full cycle of each keyframe animation, in ms. Used to convert the
	// configured "animation duration" into a whole number of iterations, so a
	// burst always ends on a clean frame instead of being cut off mid-shake.
	const CYCLE_MS = {
		Swing: 1200,
		Slide: 1200,
		Shake: 900,
		Bounce: 900,
		Pulse: 1200,
		Glow: 1600,
		"Shake and Glow": 1600,
	};

	const ANIMATION_CLASS = {
		Swing: "nfa-anim-swing",
		Slide: "nfa-anim-slide",
		Shake: "nfa-anim-shake",
		Bounce: "nfa-anim-bounce",
		Pulse: "nfa-anim-pulse",
		Glow: "nfa-anim-glow",
		"Shake and Glow": "nfa-anim-shake-glow",
	};

	const FALLBACK_SETTINGS = {
		enabled: 1,
		enable_bell_animation: 1,
		animation_type: "Swing",
		animation_duration: 2,
		animation_interval: 20,
		continuous_animation: 1,
		animate_only_when_visible: 1,
		highlight_bell_background: 1,
		highlight_style: "Pulsing",
		bell_icon_style: "Solid",
		bell_icon_size: 20,
		always_colour_bell: 1,
		enable_sound: 1,
		sound_volume: 0.5,
		sound_throttle_seconds: 3,
		respect_user_mute: 1,
		cross_tab_sound_dedupe: 1,
		enable_login_attention: 1,
		login_attention_duration: 8,
		play_sound_on_login: 0,
		show_unread_count: 1,
		max_count_display: 99,
		update_page_title: 1,
		refresh_interval: 180,
		debug_logging: 0,
		sound_url: DEFAULT_SOUND_URL,
	};

	class NotificationAlerts {
		constructor() {
			this.settings = Object.assign({}, FALLBACK_SETTINGS);
			this.unread_count = 0;
			this.started = false;

			this.$button = null;
			this.$badge = null;
			this.$glyph = null;
			this.attaching = false;
			this.glyph_attempts = 0;

			this.burst_timer = null;
			this.interval_timer = null;
			this.poll_timer = null;
			this.sync_timer = null;
			this.core_event_timer = null;

			this.audio = null;
			this.pending_sound = false;
			this.unlock_armed = false;
			this.last_sound_at = 0;
			this.last_sync_at = 0;

			this.tab_id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
			this.played_keys = new Set();
			this.channel = null;
		}

		// -------------------------------------------------------------- setup

		init() {
			if (this.started) return;
			if (typeof frappe === "undefined" || !frappe.boot) return;
			if (!frappe.session || frappe.session.user === "Guest") return;

			// Respect the site-level switch that hides the bell entirely.
			if (frappe.boot.desk_settings && !frappe.boot.desk_settings.notifications) return;

			this.started = true;

			const booted = frappe.boot.notification_alerts;
			if (booted && booted.settings) {
				this.settings = Object.assign({}, FALLBACK_SETTINGS, booted.settings);
				this.unread_count = booted.unread_count || 0;
				this.on_ready();
			} else {
				// Boot payload missing (app installed mid-session, or boot hook
				// failed): fetch the state instead of silently doing nothing.
				frappe
					.xcall("frappe_notification_alerts.api.get_state")
					.then((state) => {
						if (state && state.settings) {
							this.settings = Object.assign({}, FALLBACK_SETTINGS, state.settings);
							this.unread_count = state.unread_count || 0;
						}
						this.on_ready();
					})
					.catch(() => this.on_ready());
			}
		}

		on_ready() {
			this.setup_cross_tab_channel();
			this.setup_realtime_listeners();
			this.setup_dom_listeners();
			this.arm_unlock_listener();

			this.attach_to_bell(() => {
				this.apply_count(this.unread_count, { source: "boot" });
				this.login_attention();
			});
		}

		/** Resolve the stock bell button, retrying until the navbar is rendered. */
		attach_to_bell(callback, attempts = 0) {
			const $button = $(".navbar .dropdown-notifications .notifications-icon").first();

			if (!$button.length) {
				this.$button = null;
				this.$badge = null;

				// Only ever keep one retry chain alive, however many callers ask.
				if (attempts === 0 && this.attaching) return;
				this.attaching = true;

				if (attempts < 60) {
					setTimeout(() => this.attach_to_bell(callback, attempts + 1), 250);
				} else {
					this.attaching = false;
					this.log("notification bell not found; giving up");
				}
				return;
			}

			this.attaching = false;
			this.$button = $button;
			$button.addClass("nfa-bell");

			this.$badge = $button.find(".nfa-badge");
			if (!this.$badge.length) {
				this.$badge = $('<span class="nfa-badge" aria-hidden="true"></span>').appendTo($button);
			}

			this.glyph_attempts = 0;
			this.ensure_glyph();

			if (callback) callback();
		}

		/**
		 * Swap in a solid bell glyph, referencing Frappe's own
		 * `es-solid-notification` symbol so there is no duplicated path data.
		 *
		 * Frappe injects its icon sprite asynchronously, so the symbol may not
		 * exist yet - hence the retry. If it never appears (an older or trimmed
		 * icon set), the app quietly leaves Frappe's outline bell in place
		 * rather than rendering an empty box.
		 */
		ensure_glyph() {
			if (!this.$button || !this.$button.length) return;

			if (this.settings.bell_icon_style === "Outline") {
				this.$button.removeClass("nfa-solid");
				return;
			}

			if (!document.getElementById(SOLID_BELL_SYMBOL)) {
				this.$button.removeClass("nfa-solid");
				if (this.glyph_attempts++ < 40) {
					setTimeout(() => this.ensure_glyph(), 250);
				} else {
					this.log(`#${SOLID_BELL_SYMBOL} not in the icon sprite; keeping the outline bell`);
				}
				return;
			}

			this.$glyph = this.$button.find(".nfa-bell-glyph");
			if (!this.$glyph.length) {
				this.$glyph = $(
					'<span class="nfa-bell-glyph" aria-hidden="true">' +
						`<svg class="es-icon icon-sm"><use href="#${SOLID_BELL_SYMBOL}"></use></svg>` +
						"</span>"
				).prependTo(this.$button);
			}

			this.$button.addClass("nfa-solid");
			this.apply_glyph_size();
		}

		/** Size the injected glyph from settings, clamped to sane navbar values. */
		apply_glyph_size() {
			if (!this.$button || !this.$button.length) return;
			const size = Math.max(12, Math.min(32, parseInt(this.settings.bell_icon_size, 10) || 20));
			this.$button[0].style.setProperty("--nfa-bell-size", `${size}px`);
		}

		/**
		 * True if the bell is currently in the DOM. If the navbar was re-rendered
		 * under us this re-resolves it; if it is genuinely gone, a retry chain is
		 * started and this returns false so callers skip painting.
		 */
		ensure_bell() {
			if (this.$button && this.$button.length && document.body.contains(this.$button[0])) {
				return true;
			}
			this.attach_to_bell(null);
			return !!(this.$button && this.$button.length);
		}

		// ---------------------------------------------------------- listeners

		setup_realtime_listeners() {
			if (!frappe.realtime || !frappe.realtime.on) return;

			// This app's own events, published from doc_events on Notification Log.
			frappe.realtime.on("notification_alerts:new", (data) => {
				data = data || {};
				this.cancel_core_event_fallback();
				this.apply_count(data.unread_count, { source: "realtime_new" });
				this.burst(this.settings.animation_duration);
				this.play_sound(data.name ? `n:${data.name}` : this.time_bucket_key());
			});

			frappe.realtime.on("notification_alerts:refresh", (data) => {
				this.apply_count((data || {}).unread_count, { source: "realtime_refresh" });
			});

			frappe.realtime.on("notification_alerts:settings_updated", (data) => {
				if (!data || !data.settings) return;
				this.settings = Object.assign({}, FALLBACK_SETTINGS, data.settings);
				this.log("settings updated", this.settings);
				this.stop_periodic_animation();
				// Clear the running animation too, so a changed animation type
				// is picked up instead of being skipped as "already running".
				this.stop_burst();
				this.stop_polling();
				this.glyph_attempts = 0;
				this.ensure_glyph();
				this.apply_count(this.unread_count, { source: "settings" });
				this.start_polling();
			});

			// Frappe's own event. Normally our `notification_alerts:new` arrives
			// alongside it, so we wait briefly and only act if it did not - which
			// keeps the app working even if doc_events are unavailable.
			frappe.realtime.on("notification", () => {
				this.cancel_core_event_fallback();
				this.core_event_timer = setTimeout(() => {
					this.core_event_timer = null;
					this.log("core notification event without app event; falling back");
					this.refresh_count().then(() => {
						this.burst(this.settings.animation_duration);
						this.play_sound(this.time_bucket_key());
					});
				}, 1500);
			});

			// Fired by Frappe when the user opens the dropdown in any session.
			frappe.realtime.on("indicator_hide", () => this.schedule_sync(400));
		}

		cancel_core_event_fallback() {
			if (this.core_event_timer) {
				clearTimeout(this.core_event_timer);
				this.core_event_timer = null;
			}
		}

		setup_dom_listeners() {
			const $doc = $(document);

			// The navbar can be re-rendered (e.g. by a theme or another app).
			$doc.on("toolbar_setup", () => {
				this.$button = null;
				this.attach_to_bell(() => this.apply_count(this.unread_count, { source: "toolbar" }));
			});

			// Frappe marks notifications read through frappe.db.set_value, which
			// skips document hooks - so we detect the interaction in the DOM and
			// ask the server to recount and broadcast.
			$doc.on(
				"click",
				".dropdown-notifications .mark-all-read, .dropdown-notifications .mark-as-read, .dropdown-notifications .notification-item",
				() => this.schedule_sync(700)
			);

			$doc.on("hidden.bs.dropdown show.bs.dropdown", ".dropdown-notifications", () =>
				this.schedule_sync(700)
			);

			// The router rewrites document.title on every route change.
			$doc.on("page-change", () => this.update_page_title());

			$(window).on("focus", () => this.schedule_sync(200, 10000));

			document.addEventListener("visibilitychange", () => {
				if (document.hidden) {
					this.stop_polling();
					return;
				}
				this.start_polling();
				this.schedule_sync(200, 10000);
				if (this.unread_count > 0) this.start_periodic_animation();
			});

			this.start_polling();
		}

		setup_cross_tab_channel() {
			if (typeof BroadcastChannel === "undefined") return;

			try {
				this.channel = new BroadcastChannel(NAMESPACE);
			} catch (e) {
				return;
			}

			this.channel.onmessage = (message) => {
				const payload = message.data || {};
				if (payload.tab_id === this.tab_id) return;

				if (payload.type === "sound" && payload.key) {
					// Another tab is handling this one.
					this.played_keys.add(payload.key);
				} else if (payload.type === "count") {
					this.apply_count(payload.count, { source: "cross_tab", silent: true });
				}
			};
		}

		broadcast(payload) {
			if (!this.channel) return;
			try {
				this.channel.postMessage(Object.assign({ tab_id: this.tab_id }, payload));
			} catch (e) {
				/* channel closed */
			}
		}

		// ------------------------------------------------------------- counts

		/** Debounced recount that also syncs the user's other sessions. */
		schedule_sync(delay = 500, min_gap = 0) {
			if (!this.settings.enabled) return;
			if (min_gap && Date.now() - this.last_sync_at < min_gap) return;

			clearTimeout(this.sync_timer);
			this.sync_timer = setTimeout(() => {
				this.last_sync_at = Date.now();
				frappe
					.xcall("frappe_notification_alerts.api.sync_unread_count")
					.then((count) => this.apply_count(count, { source: "sync" }))
					.catch(() => {});
			}, delay);
		}

		/** Cheap recount for this tab only. */
		refresh_count() {
			return frappe
				.xcall("frappe_notification_alerts.api.get_unread_count_for_current_user")
				.then((count) => {
					this.apply_count(count, { source: "poll" });
					return count;
				})
				.catch(() => this.unread_count);
		}

		apply_count(count, options = {}) {
			count = parseInt(count, 10);
			if (isNaN(count) || count < 0) count = 0;

			const changed = count !== this.unread_count;
			this.unread_count = count;

			if (!this.settings.enabled) {
				this.clear_visuals();
				return;
			}

			this.render_badge();
			this.update_page_title();

			if (count > 0) {
				this.start_periodic_animation();
			} else {
				this.stop_periodic_animation();
				this.stop_burst();
			}

			if (changed && !options.silent) {
				this.broadcast({ type: "count", count: count });
			}

			this.log(`unread=${count} (${options.source || "unknown"})`);
		}

		render_badge() {
			if (!this.ensure_bell()) return;

			const has_unread = this.unread_count > 0;
			const highlight = has_unread && !!this.settings.highlight_bell_background;
			this.$button
				.toggleClass("nfa-unread", has_unread)
				.toggleClass("nfa-red", has_unread || !!this.settings.always_colour_bell)
				.toggleClass("nfa-highlight", highlight)
				.toggleClass(
					"nfa-halo-pulse",
					highlight && this.settings.highlight_style !== "Static"
				);

			// The injected glyph is aria-hidden and, in solid mode, Frappe's own
			// sr-only labels are hidden with it - so the button carries the
			// accessible name itself. Frappe sets `title` here, not aria-label,
			// so this does not fight its tooltip.
			this.$button.attr(
				"aria-label",
				has_unread
					? __("Notifications, {0} unread", [String(this.unread_count)])
					: __("Notifications")
			);

			if (!this.$badge || !this.$badge.length) return;

			const show = has_unread && !!this.settings.show_unread_count;
			const max = this.settings.max_count_display || 99;

			// Visibility is a class, not jQuery show/hide: .show() would set
			// `display: inline` on the span, and an inline box ignores the
			// badge's width/height.
			this.$badge
				.text(show ? (this.unread_count > max ? `${max}+` : String(this.unread_count)) : "")
				.toggleClass("nfa-badge-visible", show);
		}

		update_page_title() {
			const base = (document.title || "").replace(TITLE_PREFIX_RE, "");

			if (!this.settings.enabled || !this.settings.update_page_title || this.unread_count <= 0) {
				if (document.title !== base) document.title = base;
				return;
			}

			const max = this.settings.max_count_display || 99;
			const label = this.unread_count > max ? `${max}+` : String(this.unread_count);
			const next = `(${label}) ${base}`;
			if (document.title !== next) document.title = next;
		}

		clear_visuals() {
			this.stop_periodic_animation();
			this.stop_burst();
			if (this.$button && this.$button.length) {
				this.$button
					.removeClass("nfa-unread nfa-red nfa-highlight nfa-halo-pulse nfa-solid")
					.removeAttr("aria-label");
			}
			if (this.$badge && this.$badge.length) {
				this.$badge.text("").removeClass("nfa-badge-visible");
			}
			const base = (document.title || "").replace(TITLE_PREFIX_RE, "");
			if (document.title !== base) document.title = base;
		}

		// ---------------------------------------------------------- animation

		/**
		 * Start the bell animation.
		 * @param {number|"infinite"} iterations  whole cycles to run, or "infinite"
		 * @param {string} [type]                 override the configured animation
		 */
		apply_animation(iterations, type) {
			if (!this.settings.enabled || !this.settings.enable_bell_animation) return;
			if (!this.ensure_bell()) return;

			const animation = type || this.settings.animation_type || "Swing";
			const css_class = ANIMATION_CLASS[animation] || ANIMATION_CLASS.Swing;
			const cycle = CYCLE_MS[animation] || CYCLE_MS.Swing;

			this.stop_burst();

			const el = this.$button[0];
			el.style.setProperty("--nfa-iterations", String(iterations));

			// Reflow between removing and re-adding the classes, so an animation
			// that interrupts a running one actually restarts.
			void el.offsetWidth;

			this.$button.addClass(`nfa-animate ${css_class}`);

			if (iterations === "infinite") return;

			// Whole-cycle end, plus a hard stop in case animationend never fires
			// (reduced-motion, background tab throttling, etc).
			this.burst_timer = setTimeout(() => this.stop_burst(), iterations * cycle + 120);
		}

		/**
		 * Run one timed attention burst.
		 * In continuous mode there is nothing to burst - the animation is already
		 * running and must not be replaced by a finite one that would then stop.
		 * @param {number} duration_seconds  how long the burst should last
		 * @param {string} [type]            override the configured animation
		 */
		burst(duration_seconds, type) {
			if (!this.settings.enabled || !this.settings.enable_bell_animation) return;

			if (this.settings.continuous_animation && !type) {
				this.start_continuous_animation();
				return;
			}

			const animation = type || this.settings.animation_type || "Swing";
			const cycle = CYCLE_MS[animation] || CYCLE_MS.Swing;
			const duration = Math.max(0.5, parseFloat(duration_seconds) || 2) * 1000;

			this.apply_animation(Math.max(1, Math.round(duration / cycle)), type);
		}

		/** Animate without stopping, for as long as unread notifications exist. */
		start_continuous_animation() {
			if (!this.ensure_bell()) return;
			// Idempotent: restarting a running loop would visibly reset it.
			if (this.$button.hasClass("nfa-animate") && !this.burst_timer) return;
			this.apply_animation("infinite");
		}

		stop_burst() {
			clearTimeout(this.burst_timer);
			this.burst_timer = null;
			if (this.$button && this.$button.length) {
				this.$button.removeClass(
					"nfa-animate " + Object.values(ANIMATION_CLASS).join(" ")
				);
			}
		}

		start_periodic_animation() {
			if (!this.settings.enabled || !this.settings.enable_bell_animation) return;

			if (this.settings.continuous_animation) {
				this.start_continuous_animation();
				return;
			}

			const interval = parseInt(this.settings.animation_interval, 10);
			if (!interval || interval <= 0) return; // 0 = only animate on arrival
			if (this.interval_timer) return;

			this.interval_timer = setInterval(() => {
				if (this.unread_count <= 0) {
					this.stop_periodic_animation();
					return;
				}
				if (this.settings.animate_only_when_visible && document.hidden) return;
				this.burst(this.settings.animation_duration);
			}, interval * 1000);
		}

		stop_periodic_animation() {
			if (this.interval_timer) {
				clearInterval(this.interval_timer);
				this.interval_timer = null;
			}
		}

		login_attention() {
			if (this.unread_count <= 0) return;
			if (!this.settings.enable_login_attention) return;

			// A longer, one-off burst so the bell is the first thing noticed.
			this.burst(this.settings.login_attention_duration || 8);

			if (this.settings.play_sound_on_login) {
				// Deliberately queued rather than played: browsers block audio
				// until the page has been interacted with, and a page-load sound
				// would be blocked far more often than it would be heard.
				this.queue_sound();
			}
		}

		// -------------------------------------------------------------- sound

		/**
		 * Arm a one-shot listener that plays any queued sound on the user's next
		 * interaction. Re-armed every time a sound is queued, so a sound blocked
		 * long after page load is still heard.
		 */
		arm_unlock_listener() {
			if (this.unlock_armed) return;
			this.unlock_armed = true;

			const events = ["pointerdown", "keydown", "touchstart"];

			const unlock = () => {
				this.unlock_armed = false;
				events.forEach((event) => document.removeEventListener(event, unlock));

				this.get_audio(); // warm the element up inside the gesture

				if (this.pending_sound) {
					this.pending_sound = false;
					this.play_sound(this.time_bucket_key(), { ignore_throttle: true });
				}
			};

			// Whichever gesture happens first unlocks audio.
			events.forEach((event) => {
				document.addEventListener(event, unlock, { passive: true });
			});
		}

		/** Queue a sound for the user's next interaction with the page. */
		queue_sound() {
			this.pending_sound = true;
			this.arm_unlock_listener();
		}

		get_audio() {
			const url = this.settings.sound_url || DEFAULT_SOUND_URL;

			if (!this.audio || this.audio.dataset.nfaSrc !== url) {
				this.audio = new Audio(url);
				this.audio.dataset.nfaSrc = url;
				this.audio.preload = "auto";
			}

			this.audio.volume = Math.max(0, Math.min(1, parseFloat(this.settings.sound_volume) || 0));
			return this.audio;
		}

		time_bucket_key() {
			return `t:${Math.floor(Date.now() / 3000)}`;
		}

		/**
		 * Play at most one sound per notification, per browser.
		 * @param {string} key  stable identifier used for throttling and cross-tab dedupe
		 */
		play_sound(key, options = {}) {
			if (!this.settings.enabled || !this.settings.enable_sound) return;

			if (this.settings.respect_user_mute && frappe.boot.user && frappe.boot.user.mute_sounds) {
				this.log("sound skipped: user muted sounds");
				return;
			}

			const throttle = (parseInt(this.settings.sound_throttle_seconds, 10) || 0) * 1000;
			if (!options.ignore_throttle && throttle && Date.now() - this.last_sound_at < throttle) {
				this.log("sound skipped: throttled");
				return;
			}

			if (key && this.played_keys.has(key)) {
				this.log("sound skipped: already played in another tab");
				return;
			}

			// Small random delay so two tabs waking on the same socket event do
			// not claim the sound in the same millisecond.
			const jitter = this.settings.cross_tab_sound_dedupe ? Math.floor(Math.random() * 120) : 0;

			setTimeout(() => {
				if (key && this.played_keys.has(key)) return;
				if (!this.claim_sound(key)) {
					this.log("sound skipped: claimed by another tab");
					return;
				}

				if (key) {
					this.played_keys.add(key);
					if (this.played_keys.size > 200) this.played_keys.clear();
					this.broadcast({ type: "sound", key: key });
				}

				this.last_sound_at = Date.now();

				const audio = this.get_audio();
				try {
					audio.currentTime = 0;
				} catch (e) {
					/* not seekable yet */
				}

				const played = audio.play();
				if (played && typeof played.catch === "function") {
					played.catch(() => {
						// Autoplay policy blocked us. Queue it and play on the
						// user's next interaction with the page.
						this.queue_sound();
						this.log("sound blocked by autoplay policy; queued for next interaction");
					});
				}
			}, jitter);
		}

		/** localStorage-based claim so only one tab in this browser plays. */
		claim_sound(key) {
			if (!this.settings.cross_tab_sound_dedupe || !key) return true;

			try {
				const raw = window.localStorage.getItem(LS_SOUND_CLAIM);
				if (raw) {
					const previous = JSON.parse(raw);
					if (previous && previous.key === key && Date.now() - previous.ts < 4000) {
						return false;
					}
				}
				window.localStorage.setItem(
					LS_SOUND_CLAIM,
					JSON.stringify({ key: key, ts: Date.now(), tab: this.tab_id })
				);
			} catch (e) {
				// Private mode / storage disabled - fall back to playing.
				return true;
			}

			return true;
		}

		// ------------------------------------------------------------ polling

		start_polling() {
			this.stop_polling();

			const interval = parseInt(this.settings.refresh_interval, 10);
			if (!this.settings.enabled || !interval || interval <= 0) return;

			this.poll_timer = setInterval(() => {
				if (document.hidden) return; // never poll a background tab
				this.refresh_count();
			}, interval * 1000);
		}

		stop_polling() {
			if (this.poll_timer) {
				clearInterval(this.poll_timer);
				this.poll_timer = null;
			}
		}

		// ------------------------------------------------------------- public

		/** Used by the settings form's "Preview Alert" button. */
		preview(overrides = {}) {
			const saved = this.settings;
			this.settings = Object.assign({}, this.settings, overrides, {
				enabled: 1,
				sound_url: (overrides.custom_sound_url || "").trim() || DEFAULT_SOUND_URL,
			});

			// Always finite here - an endless shake inside a settings form would
			// never stop once the preview is over.
			const animation = this.settings.animation_type || "Swing";
			const cycle = CYCLE_MS[animation] || CYCLE_MS.Swing;
			const duration = Math.max(0.5, parseFloat(this.settings.animation_duration) || 2) * 1000;
			this.apply_animation(Math.max(1, Math.round(duration / cycle)));
			this.play_sound(`preview:${Date.now()}`, { ignore_throttle: true });

			setTimeout(() => {
				this.settings = saved;
			}, (parseFloat(overrides.animation_duration) || 2) * 1000 + 500);
		}

		log(...args) {
			if (this.settings && this.settings.debug_logging) {
				console.log("[notification-alerts]", ...args);
			}
		}
	}

	frappe.provide("frappe.notification_alerts");
	const instance = new NotificationAlerts();
	frappe.notification_alerts = instance;

	// desk.js runs frappe.start_app() from its own $(document).ready handler.
	// This file is loaded after desk.bundle.js, so our handler runs after the
	// navbar has been built.
	$(document).ready(() => instance.init());
})();
