"""Minimal Background portal for tests on the session bus.

Usage: python3 fake_portal.py <logfile> <response> <autostart granted 0|1>
Every RequestBackground goes to the log as a JSON line and is answered with
the given response code (0 = allowed, 1 = denied by the user).
"""

import json
import sys

from gi.repository import Gio, GLib

XML = """
<node>
  <interface name="org.freedesktop.portal.Background">
    <method name="RequestBackground">
      <arg type="s" direction="in"/><arg type="a{sv}" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
  </interface>
</node>
"""


def main():
    log = open(sys.argv[1], "a", buffering=1)
    code = int(sys.argv[2])
    granted = sys.argv[3] == "1"
    node = Gio.DBusNodeInfo.new_for_xml(XML)

    def on_call(conn, sender, _path, _iface, _method, params, invocation):
        _parent, options = params.unpack()
        log.write(json.dumps(options) + "\n")
        handle = ("/org/freedesktop/portal/desktop/request/"
                  f"{sender[1:].replace('.', '_')}/{options['handle_token']}")
        invocation.return_value(GLib.Variant("(o)", (handle,)))
        results = {"background": GLib.Variant("b", code == 0),
                   "autostart": GLib.Variant("b", granted and options["autostart"])}

        def respond():
            conn.emit_signal(sender, handle, "org.freedesktop.portal.Request", "Response",
                             GLib.Variant("(ua{sv})", (code, results)))
            return False
        GLib.timeout_add(20, respond)

    def on_bus(conn, _name):
        conn.register_object("/org/freedesktop/portal/desktop", node.interfaces[0],
                             on_call, None, None)

    Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.portal.Desktop",
                     Gio.BusNameOwnerFlags.NONE, on_bus,
                     lambda _b, _n: print("fake_portal: ready", flush=True), None)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
