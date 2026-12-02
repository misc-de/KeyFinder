"""Switch the background service on or off, derived from the saved tags.

It runs exactly when at least one tag has "Remember location" on. The app
calls this on every change and at start, install.sh after every update, so
the state never depends on a manual step outside the app.

Two ways: a native install uses a systemd user unit; inside Flatpak (no
systemctl in the sandbox) the Background portal starts it at the next login,
flatpak-spawn right now. The portal writes the autostart entry itself, so the
sandbox needs no write access to ~/.config/autostart. Switched off, the
service ends by itself as soon as it finds no tag with the option (after one
round at the latest).
"""

import os
import subprocess
import uuid

from gi.repository import Gio, GLib

from . import settings
from .i18n import _

UNIT = "keyfinder-tracker.service"
TRACKER_NAME = "io.github.miscde.KeyFinder.Tracker"
APP_ID = "io.github.miscde.KeyFinder"
PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
BACKGROUND = "org.freedesktop.portal.Background"
REQUEST = "org.freedesktop.portal.Request"
PORTAL_WAIT_S = 120     # the portal may ask the user first


def in_flatpak():
    if "KEYFINDER_FLATPAK" in os.environ:
        return os.environ["KEYFINDER_FLATPAK"] == "1"
    return os.path.exists("/.flatpak-info")


def tracker_running():
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        (owned,) = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                 "org.freedesktop.DBus", "NameHasOwner",
                                 GLib.Variant("(s)", (TRACKER_NAME,)), GLib.VariantType("(b)"),
                                 Gio.DBusCallFlags.NONE, 2000, None).unpack()
        return owned
    except GLib.Error:
        return False


def request_autostart(enable, callback):
    """Background portal: start the service at login or not.

    callback(error_or_None) once the portal has answered (main loop)."""
    sub = None
    answered = []

    def finish(error):
        if answered:
            return
        answered.append(error)
        if sub is not None:
            bus.signal_unsubscribe(sub)
        if error:
            print("keyfinder: autostart:", error, flush=True)
        callback(error)

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as e:
        return finish(e.message)

    # Subscribe before the call, or the answer may come first.
    token = "keyfinder_" + uuid.uuid4().hex
    sender = bus.get_unique_name()[1:].replace(".", "_")
    handle = f"{PORTAL_PATH}/request/{sender}/{token}"

    def on_response(_conn, _sender, _path, _iface, _signal, params):
        code, results = params.unpack()
        if code != 0:
            finish("denied" if code == 1 else "portal error")
        elif enable and not results.get("autostart", False):
            finish("autostart not allowed")
        else:
            finish(None)

    sub = bus.signal_subscribe(PORTAL, REQUEST, "Response", handle, None,
                               Gio.DBusSignalFlags.NONE, on_response)
    options = {
        "handle_token": GLib.Variant("s", token),
        "reason": GLib.Variant("s", _("Remembers in the background where the tag was "
                                      "last seen")),
        "autostart": GLib.Variant("b", enable),
        "commandline": GLib.Variant("as", ["keyfinder", "--tracker"]),
        "dbus-activatable": GLib.Variant("b", False),
    }

    def called(conn, result):
        try:
            conn.call_finish(result)
        except GLib.Error as e:
            finish(e.message)

    bus.call(PORTAL, PORTAL_PATH, BACKGROUND, "RequestBackground",
             GLib.Variant("(sa{sv})", ("", options)), GLib.VariantType("(o)"),
             Gio.DBusCallFlags.NONE, PORTAL_WAIT_S * 1000, None, called)


def start_now():
    """Starts the service in its own sandbox, so it survives closing the app."""
    if tracker_running():
        return None
    spawn = os.environ.get("KEYFINDER_SPAWN", "flatpak-spawn").split()
    try:
        Gio.Subprocess.new(spawn + ["keyfinder", "--tracker"],
                           Gio.SubprocessFlags.STDOUT_SILENCE
                           | Gio.SubprocessFlags.STDERR_SILENCE)
    except GLib.Error as e:
        print("keyfinder: background service:", e.message, flush=True)
        return e.message
    return None


def _sync_flatpak(store, callback):
    """Autostart through the portal, and start the service right away.

    The portal is asked only when something changes: switching autostart off
    that was never on would otherwise ask the user at every app start."""
    on = wanted(store)
    if not on and not settings.load().get("autostart"):
        if callback:
            GLib.idle_add(lambda: callback(None) and False)
        return
    error = start_now() if on else None

    def done(portal_error):
        if not portal_error:
            settings.set_value("autostart", on)
        if callback:
            callback(error or portal_error)
    request_autostart(on, done)


def systemctl():
    return os.environ.get("KEYFINDER_SYSTEMCTL", "systemctl")


def wanted(store):
    return any(t.get("track") for t in store.tags)


def command(store, restart=False):
    if wanted(store):
        if restart:   # reads the changed tag list right away
            return [[systemctl(), "--user", "enable", UNIT],
                    [systemctl(), "--user", "restart", UNIT]]
        return [[systemctl(), "--user", "enable", "--now", UNIT]]
    return [[systemctl(), "--user", "disable", "--now", UNIT]]


def sync(store, callback=None, restart=False):
    """Asynchronous (for the app); callback(error_or_None)."""
    if in_flatpak():
        _sync_flatpak(store, callback)
        return
    steps = command(store, restart)

    def run(i):
        if i == len(steps):
            if callback:
                callback(None)
            return
        try:
            proc = Gio.Subprocess.new(steps[i], Gio.SubprocessFlags.STDOUT_SILENCE
                                      | Gio.SubprocessFlags.STDERR_PIPE)
        except Exception as e:  # no systemctl
            if callback:
                callback(str(e))
            return

        def done(p, result):
            try:
                _ok, _out, err = p.communicate_utf8_finish(result)
            except Exception as e:
                err = str(e)
            if p.get_exit_status() != 0:
                print("keyfinder:", " ".join(steps[i][1:]), "→", (err or "").strip(), flush=True)
                if callback:
                    callback((err or "").strip() or "systemctl failed")
                return
            run(i + 1)
        proc.communicate_utf8_async(None, None, done)
    run(0)


def sync_blocking(store, restart=False):
    if in_flatpak():
        box = []
        _sync_flatpak(store, box.append)
        context = GLib.MainContext.default()
        timeout = GLib.timeout_add_seconds(PORTAL_WAIT_S, lambda: box.append("timeout") and False)
        while not box:
            context.iteration(True)
        if box[0] != "timeout":
            GLib.source_remove(timeout)
        return 1 if box[0] else 0
    for step in command(store, restart):
        result = subprocess.run(step, capture_output=True, text=True)
        if result.returncode != 0:
            print("keyfinder:", " ".join(step[1:]), "→", result.stderr.strip())
            return 1
    return 0
