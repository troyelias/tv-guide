"""Login check of the backup service during the day (uses no viewing connection, opens no channel).
The backup is otherwise only checked at the early-morning check-up, so a backup that stops answering
(for example after the service moves to a new address) would go unnoticed for a day or more.
Usage: backup_watch.py WATCH.json -> prints 'alert' when it has failed on two checks at least 40 minutes apart,
'clear' when it answers again after an alert, otherwise 'none'. Nothing on the TV changes either way."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from streamtest import Provider  # noqa: E402

path = sys.argv[1]
try:
    w = json.load(open(path))
except Exception:
    w = {}


def login_ok():
    try:
        u = Provider("backup", os.environ.get("PRO_2")).api(timeout=60).get("user_info", {})
        return u.get("auth") == 1 and str(u.get("status", "")).lower() == "active"
    except Exception:
        return False


if not os.environ.get("PRO_2"):
    print("none")
    sys.exit(0)
ok, now = login_ok(), time.time()
if ok:
    action = "clear" if w.get("b_alerted") else "none"
    w["b_fails"], w["b_alerted"] = 0, False
else:
    if now - w.get("b_last_fail", 0) > 8 * 3600:
        w["b_fails"] = 0  # the last failure was long ago: start a new count
    if now - w.get("b_last_fail", 0) >= 40 * 60:  # a blip minutes apart counts once
        w["b_fails"] = w.get("b_fails", 0) + 1
        w["b_last_fail"] = now
    action = "alert" if w["b_fails"] >= 2 and not w.get("b_alerted") else "none"
    if action == "alert":
        w["b_alerted"] = True
json.dump(w, open(path, "w"))
print(action)
