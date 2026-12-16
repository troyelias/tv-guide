"""Self-test: rehearses the morning check-up and the guide merge against made-up services and listings.
Nothing real is contacted and nothing real is changed. Exit code 0 = all good.

Usage: python3 tests/selftest.py
"""
import gzip, json, os, re, shutil, subprocess, sys, tempfile, time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the rehearsal must never see (or be thrown by) the real logins and keys the morning job carries
for _k in ("PRO", "PRO_2", "DBX_KEY", "DBX_SECRET", "DBX_PATH", "STATE_KEY", "TRIAL", "SPOT_FILE", "MEASURE_LEAD"):
    os.environ.pop(_k, None)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)
from catalog_lib import match_lineup  # noqa: E402

failures, passed = [], 0


def check(cond, what):
    global passed
    if cond:
        passed += 1
    else:
        failures.append(what)
        print("  FAIL:", what)


# ------------------------------------------------------------------ 1. several pretend mornings
def fake_lineup(catalog, base):
    cats = [{"category_id": "1", "category_name": "INDIA"}, {"category_id": "2", "category_name": "UK"},
            {"category_id": "3", "category_name": "PAKISTAN"}]
    cid_for = {"in": "1", "uk": "2", "pk": "3", "us": "1"}
    streams = [{"num": i, "name": c["name"], "stream_id": base + i, "category_id": cid_for.get(c["regions"][0], "1"),
                "epg_channel_id": "", "tv_archive": 0} for i, c in enumerate(catalog)]
    return {"categories": cats, "streams": streams}


def parse_playlist(text):
    out = []
    lines = text.splitlines()
    for i, l in enumerate(lines):
        if l.startswith("#EXTINF"):
            name = l.rsplit(",", 1)[1]
            group = re.search(r'group-title="([^"]*)"', l).group(1)
            chno = re.search(r'tvg-chno="(\d+)"', l)
            out.append({"title": name, "group": group, "url": lines[i + 1], "chno": int(chno.group(1)) if chno else None})
    return out


def rehearsal():
    print("1. Morning check-up rehearsal (8 pretend mornings)")
    catalog = json.load(open(os.path.join(ROOT, "catalog.json"), encoding="utf-8"))
    lu = {"main": fake_lineup(catalog, 10000), "backup": fake_lineup(catalog, 20000)}
    m = {p: match_lineup(catalog, lu[p]["streams"], lu[p]["categories"]) for p in lu}
    both = [c for c in catalog if m["main"].get(c["id"]) and m["backup"].get(c["id"])]
    plain = [c for c in both if not c.get("must")]
    musts = [c for c in both if c.get("must")]
    check(len(both) > 100 and len(musts) >= 3, f"enough channels matched for the rehearsal ({len(both)})")
    if failures:
        return
    A, B, D, E = plain[0], plain[1], plain[2], plain[3]
    C, M2, M3 = musts[0], musts[1], musts[2]
    # M3 gets a second, sharper copy on the main service
    i3 = catalog.index(M3)
    extra = dict(lu["main"]["streams"][i3], stream_id=90000 + i3)
    lu["main"]["streams"].append(extra)
    m = {p: match_lineup(catalog, lu[p]["streams"], lu[p]["categories"]) for p in lu}
    crowd = plain[10:40]  # 30 channels that all fail on the main service one morning
    sid = lambda p, c: m[p][c["id"]]  # noqa: E731  (every copy of the channel on that service)
    work = tempfile.mkdtemp()
    try:
        shutil.copy(os.path.join(ROOT, "catalog.json"), work)
        os.makedirs(os.path.join(work, "secure"))
        env = dict(os.environ, DBX_SECRET="selftest-secret", PRO="http://main.test/get.php?username=u&password=p",
                   PRO_2="http://backup.test/get.php?username=u&password=p", PAUSE="0", GITHUB_REPOSITORY="owner/repo")
        env.pop("BACKUP_SLOT", None)
        SP = next(c for c in both if c["folder"] == "Sports" and c.get("prefer") == "backup")  # backup picture measured as good
        SN = next(c for c in both if c["folder"] == "Sports" and not c.get("prefer"))  # backup ahead but not chosen
        json.dump({"lead": {x["name"]: {"ahead": "backup", "secs": 5.0, "utc": "2026-01-01 02:30"} for x in (SP, SN)}},
                  open(os.path.join(work, "spot.json"), "w"))
        env["SPOT_FILE"] = os.path.join(work, "spot.json")
        start = datetime(2026, 1, 1, 22, 40)  # 4:10 AM India time the next day
        base = lambda extra=(): {"main": [sid("main", B), sid("main", C)] + list(extra),  # noqa: E731
                                 "backup": [sid("backup", B), sid("backup", C)]}
        n1 = base([sid("main", A), sid("main", E), sid("main", M2)])
        n1["backup"].append(sid("backup", D))
        T = next((c for c in both if c.get("trial")), None)  # a channel on trial, dead on both services this morning
        if T:
            n1["main"] += sid("main", T)
            n1["backup"] += sid("backup", T)
        nights = [  # (dead, flaky, minutes late)
            (n1, {"main": [sid("main", D)]}, 0),                        # morning 1 (Fri)
            (base(), {}, 0),                                            # 2
            (base([sid("main", E)]), {}, 0),                            # 3: E fails again -> flaky
            (base(), {}, 0),                                            # 4 (Mon: weekly report)
            (base(), {}, 0),                                            # 5
            (base([sid("main", c) for c in crowd]), {}, 0),             # 6: main loses 30 channels
            (base(), {}, 0),                                            # 7
            ({"main": [sid("main", C)], "backup": [sid("backup", C)]}, {}, 40),  # 8: starts 40 minutes late
            (base(), {}, 0),                                            # 9: both services send half their list
            (base(), {}, 0),                                            # 10: back to normal
        ]
        results = []
        for n, (dead, flaky, late) in enumerate(nights, 1):
            plan = os.path.join(work, "plan.json")
            lus = lu
            if n == 9:
                lus = {p: {"categories": v["categories"], "streams": v["streams"][: len(v["streams"]) // 2]} for p, v in lu.items()}
            json.dump({"lineups": lus, "dead": dead, "flaky": flaky,
                       "height": {f"main:{m['main'][M3['id']][0]}": 576, f"main:{90000 + i3}": 1080}}, open(plan, "w"))
            out = os.path.join(work, f"out{n}")
            e = dict(env, TEST_NOW=(start + timedelta(days=n - 1, minutes=late)).isoformat())
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "_night.py"), SCRIPTS, plan, out],
                               cwd=work, env=e, capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                check(False, f"morning {n} ran without errors:\n{r.stderr[-2000:]}")
                return
            summ = json.load(open(os.path.join(out, "channels.json")))
            pl = parse_playlist(open(os.path.join(work, "uploaded.m3u"), encoding="utf-8").read())
            results.append((summ, pl))

        def find(pl, c, group=None):
            return [x for x in pl if x["title"].replace(" ⚠", "") == c["name"] and (group is None or x["group"] == group)]

        s1, p1 = results[0]
        a = find(p1, A, A["folder"])
        check(a and "backup.test" in a[0]["url"], "morning 1: a channel broken on the main service switches to the backup")
        b = find(p1, B, B["folder"])
        check(b and b[0]["title"].endswith("⚠"), "morning 1: a channel broken on both services gets the warning mark")
        d = find(p1, D, D["folder"])
        check(d and not d[0]["title"].endswith("⚠") and "main.test" in d[0]["url"],
              "morning 1: a channel that was only briefly down is rescued by the later second try")
        check((s1.get("second_try") or {}).get("recovered", 0) >= 1, "morning 1: second try reports what came back")
        check(not find(p1, C, "Backup"), "morning 1: a favourite that doesn't play is left out of the Backup folder")
        check(len([x for x in p1 if x["group"] == "Backup"]) >= 1, "morning 1: the Backup folder still has working favourites")
        check("backup.test" in find(p1, SP, SP["folder"])[0]["url"] and "main.test" in find(p1, SN, SN["folder"])[0]["url"],
              "sports: a channel marked 'prefer backup' plays from the backup while it runs ahead; an unmarked one stays on main")
        check(p1[0]["group"] == "Favourites" and p1[0]["chno"] == 1, "Favourites folder comes first, numbered from 1")
        if T:
            T2 = next(c for c in both if c.get("trial") and c["id"] != T["id"])
            check(not find(p1, T) and find(p1, T2),
                  "a channel on trial appears only when it plays (no warning mark, no 'Not working' folder)")
        favs = [x for x in p1 if x["group"] == "Favourites"]
        check([x["chno"] for x in favs] == list(range(1, len(favs) + 1)) and not any(x["title"] == C["name"] + " \u26a0" for x in favs),
              "favourites are numbered 1, 2, 3... and a favourite playing nowhere is left out of that folder")
        nums = {c["name"]: c.get("number") for c in catalog}
        own = [x for x in p1 if x["group"] not in ("Favourites", "Backup", "Not working")]
        check(own and all(x["chno"] == nums[x["title"].replace(" \u26a0", "")] for x in own),
              "every channel carries its fixed channel number (Tata Play's where it has one)")
        check(len({x["chno"] for x in own}) == len(own), "no two channels share a number")
        check(all(x["chno"] > 5000 for x in p1 if x["group"] == "Backup"), "Backup-folder copies have their own numbers (5001+)")
        groups = {}
        for x in p1:
            groups.setdefault(x["group"], []).append(x["chno"] or 99999)
        check(all(v == sorted(v) for v in groups.values()), "inside every folder, channels are in channel-number order")
        s2, p2 = results[1]
        check("backup.test" in find(p2, A, A["folder"])[0]["url"], "morning 2: one good morning isn't enough to switch back")
        s3, p3 = results[2]
        check("main.test" in find(p3, A, A["folder"])[0]["url"], "morning 3: switches back after two good mornings")
        check(C["name"] in (s3.get("replacements") or {}), "morning 3: a favourite down 3 mornings gets replacement ideas")
        alts = (s3.get("replacements") or {}).get(C["name"], [])
        check(alts and all(any(x["name"] == n and x["folder"] == C["folder"] for x in catalog) for n in alts),
              "morning 3: replacement ideas come from the same folder")
        s6, p6 = results[5]
        check(find(p6, B, B["folder"]) and not find(p6, B, "Not working"), "morning 6: still in its own folder before 7 mornings")
        s7, p7 = results[6]
        check(find(p7, B, "Not working") and not find(p7, B, B["folder"]), "morning 7: down 7 mornings -> 'Not working' folder")
        check(p7[-1]["group"] in ("Not working",), "morning 7: the 'Not working' folder is at the very bottom")
        s8, p8 = results[7]
        b8 = find(p8, B, B["folder"])
        check(b8 and not b8[0]["title"].endswith("⚠") and not find(p8, B, "Not working"),
              "morning 8: back in its own folder with no mark once it plays again")
        check(s8.get("channels", 0) >= len(both), "every matched channel stays in the playlist")
        m3 = find(p1, M3, M3["folder"])
        check(m3 and m3[0]["url"].endswith(f"/{90000 + i3}.ts"), "the sharper of two copies is chosen for a favourite")
        check(M3["name"] in (s1.get("best_copy") or {}).get("switched_to_better_copy", {}).get("main", []),
              "the report says which favourites moved to a better copy")
        check("576p -> 1080p" in ((s1.get("best_copy") or {}).get("details") or {}).get(M3["name"], ""),
              "the report says what the switch gained (e.g. 576p -> 1080p)")
        # smarter switching: E failed on the main service on mornings 1 and 3 -> needs 4 good mornings in a row
        check("backup.test" in find(results[4][1], E, E["folder"])[0]["url"], "morning 5: a flaky channel isn't switched back after 2 good mornings")
        check("main.test" in find(results[6][1], E, E["folder"])[0]["url"], "morning 7: ...but is after 4 good mornings in a row")
        check(any(E["name"] in f for f in (results[6][0].get("week") or {}).get("flaky", [])), "weekly report lists the flaky channel")
        # Backup folder uses the service the main copy isn't using
        s2m = find(results[1][1], M2, M2["folder"])
        s2b = find(results[1][1], M2, "Backup")
        check(s2m and "backup.test" in s2m[0]["url"] and s2b and "main.test" in s2b[0]["url"],
              "a favourite playing from the backup service gets its Backup-folder copy from the main service")
        s3b = find(results[2][1], M2, "Backup")
        check(s3b and "backup.test" in s3b[0]["url"], "once back on the main service, its Backup-folder copy comes from the backup service")
        # health drop, late start, weekly report
        check("main" in (results[5][0].get("drops") or {}), "morning 6: a sudden loss of 30 channels on one service is flagged")
        check(not results[4][0].get("drops") and not results[6][0].get("drops"), "normal mornings don't raise the drop warning")
        check(results[7][0].get("late_start_ist") == "04:50", "morning 8: a check-up that started late is flagged")
        check(not results[6][0].get("late_start_ist"), "an on-time check-up isn't flagged as late")
        check([bool(r[0].get("weekly_due")) for r in results] == [False, False, False, True, False, False, False, False, False, False],
              "the weekly report card is due on Monday mornings only")
        wk = results[6][0].get("week") or {}
        check(wk.get("mornings") == 7 and set(wk.get("reliability", {})) == {"main", "backup"},
              "weekly report covers 7 mornings and both services")
        check(B["name"] in wk.get("down_all_week", []), "weekly report lists channels down all week")
        # safety gate: a half-empty channel list from the services must not replace the TV's playlist
        s9, p9 = results[8]
        check(bool(s9.get("upload_blocked")) and not s9.get("uploaded"), "morning 9: a much smaller playlist is held back")
        check(len(p9) == len(results[7][1]), "morning 9: the TV keeps the previous full playlist")
        # dedicated memory key: adding STATE_KEY migrates the memory; after that the Dropbox secret can change freely
        for n, extra in ((11, {"STATE_KEY": "selftest-state-key"}), (12, {"STATE_KEY": "selftest-state-key", "DBX_SECRET": "changed"})):
            json.dump({"lineups": lu, "dead": base(), "flaky": {}}, open(os.path.join(work, "plan.json"), "w"))
            out = os.path.join(work, f"out{n}")
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "_night.py"), SCRIPTS, os.path.join(work, "plan.json"), out],
                               cwd=work, env=dict(env, TEST_NOW=(start + timedelta(days=n - 1)).isoformat(), **extra),
                               capture_output=True, text=True, timeout=600)
            sm = json.load(open(os.path.join(out, "channels.json"))) if r.returncode == 0 else {}
            check(r.returncode == 0 and not sm.get("state_note") and len(sm.get("trend", [])) == n,
                  f"morning {n}: memory still readable " + ("after adding the dedicated key" if n == 11 else "after the Dropbox secret changed"))
        s10, p10 = results[9]
        check(not s10.get("upload_blocked") and len(p10) >= len(results[7][1]) - 2, "morning 10: back to normal, full playlist")
        # ---- the rare paths: running late, a night where everything "fails", lost memory, outage, undo ----
        keys = {"STATE_KEY": "selftest-state-key", "DBX_SECRET": "changed"}
        upl = os.path.join(work, "uploaded.m3u")

        def night(n, plan_extra, late=0, extra_env=None, lineups=None):
            json.dump({"lineups": lineups or lu, "dead": base(), "flaky": {}, **plan_extra}, open(os.path.join(work, "plan.json"), "w"))
            out = os.path.join(work, f"out{n}")
            before = open(upl, encoding="utf-8").read()
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "_night.py"), SCRIPTS, os.path.join(work, "plan.json"), out],
                               cwd=work, env=dict(env, TEST_NOW=(start + timedelta(days=n - 1, minutes=late)).isoformat(),
                                                  **{**keys, **(extra_env or {})}), capture_output=True, text=True, timeout=600)
            sm = json.load(open(os.path.join(out, "channels.json"))) if r.returncode == 0 else {"error": r.stderr[-1500:]}
            return sm, before, open(upl, encoding="utf-8").read()

        # 13: one channel's main copy disappears (so the list would change), but it's 6:59 AM by the time of the upload
        A2 = next(c for c in both if not c.get("must") and c["id"] not in (A["id"], B["id"], C["id"], D["id"], E["id"]))
        lu13 = {"main": {"categories": lu["main"]["categories"],
                         "streams": [x for x in lu["main"]["streams"] if x["stream_id"] not in m["main"][A2["id"]]]},
                "backup": lu["backup"]}
        sm, before, after = night(13, {}, late=139, extra_env={"TEST_ELAPSED_MIN": "30"}, lineups=lu13)
        check("too late" in str(sm.get("upload_blocked")) and before == after,
              "running late: nothing reaches the TV after 6:55 AM " + str(sm.get("error", ""))[:600])
        # 14: every copy of every channel "fails" (a testing problem, not 400 channels dying at once)
        alldead = {p: [x["stream_id"] for x in lu[p]["streams"]] for p in lu}
        sm, before, after = night(14, {"dead": alldead})
        check("not playing anywhere" in str(sm.get("upload_blocked")) and before == after,
              "a night where nearly everything fails to play keeps yesterday's playlist " + str(sm.get("error", sm.get("upload_blocked")))[:600])
        # 15: the memory can't be opened (a key changed): nothing uploaded, memory left as it was
        st_before = open(os.path.join(work, "secure", "state.enc"), "rb").read()
        sm, before, after = night(15, {}, extra_env={"STATE_KEY": "wrong-key", "DBX_SECRET": "wrong-too"})
        check("unreadable" in str(sm.get("state_note")) and before == after and
              open(os.path.join(work, "secure", "state.enc"), "rb").read() == st_before,
              "unreadable memory: nothing uploaded and the memory is not overwritten " + str(sm.get("error", ""))[:600])
        sm, before, after = night(16, {})
        check(not sm.get("state_note") and not os.path.exists(os.path.join(work, "secure", "unreadable_mornings")),
              "...and with the right key back, the memory opens again as before")
        # 17: outage switch while the backup service sends an empty list: the TV keeps what it has
        lu_empty = {"main": lu["main"], "backup": {"categories": lu["backup"]["categories"], "streams": []}}
        sm, before, after = night(17, {"mode": "outage"}, late=600, lineups=lu_empty)
        check(sm.get("upload_blocked") and before == after, "an outage switch never uploads an empty list " + str(sm.get("error", ""))[:600])
        sm, before, after = night(18, {"mode": "outage"}, late=600)
        pl = parse_playlist(after)
        check(sm.get("uploaded") and pl and all("backup.test" in x["url"] for x in pl),
              "an outage switch with a working backup moves every channel to it")
        night(19, {"mode": "restore"}, late=600)
        _, _, full20 = night(20, {})  # a normal morning first
        # 21-23: the backup service can't be reached three mornings running: held back every time, never "accepted"
        held = [night(n, {"unreachable": ["backup"]}) for n in (21, 22, 23)]
        check(all(sm.get("upload_blocked") and "backup" in sm.get("unreachable", []) and not sm.get("shrink_accepted")
                  and b == a for sm, b, a in held),
              "backup service unreachable 3 mornings: the TV keeps its list and it is never accepted as a real shrink "
              + str([sm.get("error", sm.get("upload_blocked")) for sm, _, _ in held])[:600])
        sm, before, after = night(24, {})
        check(not sm.get("upload_blocked") and not sm.get("unreachable") and after == full20 and len(parse_playlist(after)) > 20,
              "...and once it answers again, the full list is back with no hold "
              + str(sm.get("error", sm.get("upload_blocked")))[:400])
        # undo pressed twice: the second press must not bring the newer list back
        runner = os.path.join(work, "undo_run.py")
        open(runner, "w").write(
            "import runpy, sys\n"
            "scripts = sys.argv[1]\n"
            "sys.path.insert(0, scripts)\n"
            "import dropbox_upload\n"
            "dropbox_upload.upload = lambda t: open('uploaded.m3u', 'w', encoding='utf-8').write(t)\n"
            "sys.argv = ['undo.py', 'restore']\n"
            "runpy.run_path(scripts + '/undo.py', run_name='__main__')\n")
        got = []
        for _ in range(2):
            r = subprocess.run([sys.executable, runner, SCRIPTS], cwd=work, env=dict(env, **keys), capture_output=True, text=True, timeout=60)
            got.append((r.returncode, open(upl, encoding="utf-8").read(), r.stderr[-400:]))
        check(got[0][0] == 0 and got[1][0] == 0 and got[0][1] == got[1][1],
              "pressing undo twice keeps the earlier playlist " + got[0][2] + got[1][2])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def alert_titles_test():
    print("1c. Every alert the robot can raise is one it also opens and closes")
    src = open(os.path.join(SCRIPTS, "alerts.py"), encoding="utf-8").read()
    raised = set(re.findall(r'alerts\["([^"]+)"\]', src))
    known = set(re.findall(r'"([^"]+)"', src.split("KNOWN = [", 1)[1].split("]", 1)[0]))
    missing = sorted(raised - known)
    check(not missing, "alert titles missing from the open/close list: " + ", ".join(missing))


def shadow_test():
    print("1b. Shadow mode for a proposed rule change")
    catalog = json.load(open(os.path.join(ROOT, "catalog.json"), encoding="utf-8"))
    lu = {"main": fake_lineup(catalog, 10000), "backup": fake_lineup(catalog, 20000)}
    m = {p: match_lineup(catalog, lu[p]["streams"], lu[p]["categories"]) for p in lu}
    A = next(c for c in catalog if m["main"].get(c["id"]) and m["backup"].get(c["id"]) and not c.get("must"))
    work = tempfile.mkdtemp()
    try:
        shutil.copytree(SCRIPTS, os.path.join(work, "scripts"))
        open(os.path.join(work, "scripts", "rules_candidate.py"), "w").write(
            '"""Proposal: switch back after one good morning."""\n'
            "from rules import decide as _d\n"
            "def decide(st, m_ok, b_ok, has):\n"
            "    if st.get('use') == 'backup' and m_ok and has['main']:\n"
            "        return 'main'\n"
            "    return _d(st, m_ok, b_ok, has)\n")
        shutil.copy(os.path.join(ROOT, "catalog.json"), work)
        os.makedirs(os.path.join(work, "secure"))
        env = dict(os.environ, DBX_SECRET="selftest-secret", PRO="http://main.test/get.php?username=u&password=p",
                   PRO_2="http://backup.test/get.php?username=u&password=p", PAUSE="0")
        outs = []
        for n, dead in enumerate(({"main": m["main"][A["id"]], "backup": []}, {"main": [], "backup": []}), 1):
            json.dump({"lineups": lu, "dead": dead, "flaky": {}}, open(os.path.join(work, "plan.json"), "w"))
            out = os.path.join(work, f"o{n}")
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "_night.py"), os.path.join(work, "scripts"),
                                os.path.join(work, "plan.json"), out], cwd=work, capture_output=True, text=True, timeout=600,
                               env=dict(env, TEST_NOW=(datetime(2026, 1, 1, 22, 40) + timedelta(days=n - 1)).isoformat()))
            if r.returncode:
                check(False, "shadow rehearsal ran:\n" + r.stderr[-1500:])
                return
            outs.append(json.load(open(os.path.join(out, "channels.json"))))
        diff = (outs[1].get("shadow") or {}).get("differs", [])
        check(any(A["name"] in d for d in diff), "shadow mode reports where a proposed rule would choose differently")
        check(A["name"] in outs[1].get("on_backup", []), "...while the current rules stay in charge")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def spot_test():
    print("1c. Daytime spot check")
    catalog = json.load(open(os.path.join(ROOT, "catalog.json"), encoding="utf-8"))
    lu = {"main": fake_lineup(catalog, 10000), "backup": fake_lineup(catalog, 20000)}
    m = {p: match_lineup(catalog, lu[p]["streams"], lu[p]["categories"]) for p in lu}
    musts = [c for c in catalog if c.get("must") and m["main"].get(c["id"]) and m["backup"].get(c["id"])]
    X, Y = musts[0], musts[1]
    work = tempfile.mkdtemp()
    try:
        spot = os.path.join(work, "spot.json")
        plan = os.path.join(work, "plan.json")
        json.dump({"lineups": lu, "dead": {"main": m["main"][X["id"]], "backup": m["backup"][X["id"]]},
                   "other": [f"backup:{m['backup'][Y['id']][0]}"]}, open(plan, "w"))
        for _ in range(2):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "_spot.py"), SCRIPTS, plan, spot],
                               capture_output=True, text=True, timeout=120, env=dict(os.environ, PRO="http://main.test/get.php?username=u&password=p",
                                                                                     PRO_2="http://backup.test/get.php?username=u&password=p"))
            if r.returncode:
                check(False, "spot check ran:\n" + r.stderr[-1500:])
                return
        summ = json.load(open(spot))["summary"]
        check(X["name"] in summ["down_now"], "a favourite dead at two spot checks in a row is flagged")
        check(not any(n in summ["down_now"] for n in (Y["name"],)), "a working favourite isn't flagged as down")
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ 2. guide merge
def merge_test():
    print("2. Guide merge rehearsal")
    work = tempfile.mkdtemp()
    try:
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        t = lambda h, mi=0: (now + timedelta(hours=h, minutes=mi)).strftime("%Y%m%d%H%M%S +0000")  # noqa: E731
        p = lambda ch, a, b, title: f'<programme start="{a}" stop="{b}" channel="{ch}"><title>{title}</title></programme>'  # noqa: E731
        a = ('<tv><channel id="X1"><display-name>X1</display-name></channel>'
             + p("X1", t(0), t(1), "Show One") + p("X1", t(1), t(1, 2), "Filler / Promo") + p("X1", t(1, 2), t(3), "Show Two")
             + p("X1", t(3), t(5), "Movie") + p("X1", t(5), t(8), "Long Promo Block Show") + "</tv>")
        b = ('<tv><channel id="X1"><display-name>X1</display-name></channel>'
             + p("X1", t(3), t(5), "The Real Film") + p("X2", t(0), t(5), "Something") + "</tv>")
        open(os.path.join(work, "a.xml"), "w").write(a)
        open(os.path.join(work, "b.xml"), "w").write(b)
        open(os.path.join(work, "ids.txt"), "w").write("X1\nX2\n")
        json.dump({"down_guide_ids": ["X2"]}, open(os.path.join(work, "notes.json"), "w"))
        open(os.path.join(work, "c.xml"), "w").write('<tv><channel id="OTHER.ID"><display-name>X3</display-name></channel>'
                                                     + p("OTHER.ID", t(0), t(2), "Mapped Show") + "</tv>")
        open(os.path.join(work, "ids.txt"), "a").write("X3\n")
        json.dump({"m1": {"NOTHING": "X1"}}, open(os.path.join(work, "map1.json"), "w"))
        json.dump({"m2": {"OTHER.ID": "X3"}}, open(os.path.join(work, "map2.json"), "w"))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "merge.py"), "ids.txt", "out.xml.gz", "R.md", "s.json",
                            "--notes=notes.json", "--map=map1.json", "--map=map2.json", "A=a.xml", "B=b.xml", "C=c.xml#m2"],
                           cwd=work, capture_output=True, text=True, timeout=120)
        check(r.returncode == 0, "merge runs without errors" + ("" if r.returncode == 0 else ":\n" + r.stderr[-1500:]))
        if r.returncode:
            return
        x = gzip.open(os.path.join(work, "out.xml.gz")).read().decode()
        check("Filler / Promo" not in x, "1-2 minute filler is folded into the show before it")
        check(f'stop="{t(1, 2)}" channel="X1"><title>Show One' in x, "the show before the filler is extended over it")
        check("The Real Film" in x and ">Movie<" not in x, "a 'Movie' placeholder gets the real title from another source")
        check("⚠ Not available right now" in x, "a channel down on both services gets the guide note")
        check('channel="X3"><title>Mapped Show' in x, "a shared guide's own channel names are mapped to ours (several map files)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def guide_gate_test():
    print("2b. Guide safety gate")
    work = tempfile.mkdtemp()
    try:
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        t = lambda h: (now + timedelta(hours=h)).strftime("%Y%m%d%H%M%S +0000")  # noqa: E731
        ids = [f"C{i}" for i in range(60)]
        open(os.path.join(work, "ids.txt"), "w").write("\n".join(ids) + "\n")
        prev = "<tv>" + "".join(f'<programme start="{t(0)}" stop="{t(30)}" channel="{c}"><title>Old {c}</title></programme>' for c in ids) + "</tv>"
        open(os.path.join(work, "prev.xml"), "w").write(prev)
        thin = "<tv>" + "".join(f'<programme start="{t(0)}" stop="{t(30)}" channel="{c}"><title>New {c}</title></programme>' for c in ids[:10]) + "</tv>"
        open(os.path.join(work, "thin.xml"), "w").write(thin)
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "merge.py"), "ids.txt", "out.xml.gz", "R.md", "s.json",
                            "--previous=prev.xml", "A=thin.xml"], cwd=work, capture_output=True, text=True, timeout=120)
        st = json.load(open(os.path.join(work, "s.json"))) if r.returncode == 0 else {}
        out = open(os.path.join(work, "out.xml.gz"), "rb").read() if os.path.exists(os.path.join(work, "out.xml.gz")) else b""
        check(st.get("guide_held") and out == prev.encode(), "a guide with far fewer channels is held back (current guide kept)")
        full = "<tv>" + "".join(f'<programme start="{t(0)}" stop="{t(30)}" channel="{c}"><title>New {c}</title></programme>' for c in ids) + "</tv>"
        open(os.path.join(work, "full.xml"), "w").write(full)
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "merge.py"), "ids.txt", "out.xml.gz", "R.md", "s.json",
                            "--previous=prev.xml", "A=full.xml"], cwd=work, capture_output=True, text=True, timeout=120)
        st = json.load(open(os.path.join(work, "s.json")))
        check(not st.get("guide_held") and b"New C59" in gzip.open(os.path.join(work, "out.xml.gz")).read(), "a normal guide is published")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def leak_test():
    print("2c. Leak check")
    work = tempfile.mkdtemp()
    try:
        env = dict(os.environ, PRO="http://tv.secret-host.test:8080/get.php?username=fam1ly&password=pw98765")
        for k in ("PRO_2", "DBX_KEY", "DBX_SECRET", "DBX_PATH", "TRIAL"):
            env.pop(k, None)
        d = os.path.join(work, "out")
        os.makedirs(d)
        open(os.path.join(d, "ok.txt"), "w").write("Colors HD family fun pw98765x")
        run = lambda *a: subprocess.run([sys.executable, os.path.join(SCRIPTS, "leakcheck.py"), *a], env=env,  # noqa: E731
                                        capture_output=True, text=True, timeout=60)
        check(run(d).returncode == 0, "clean files pass the leak check")
        open(os.path.join(d, "bad.txt"), "w").write("see http://tv.secret-host.test:8080/live/fam1ly/pw98765/1.ts")
        r = run(d)
        check(r.returncode == 1 and "secret-host" not in r.stdout + r.stderr, "a login in a file stops publishing (and isn't printed)")
        os.remove(os.path.join(d, "bad.txt"))
        g = os.path.join(d, "guide.xml.gz")
        open(g, "wb").write(gzip.compress(b'<tv><channel id="a"><icon src="http://tv.secret-host.test:8080/i.png"/></channel></tv>'))
        check(run("--fix", d).returncode == 0 and b"secret-host" not in gzip.open(g).read(),
              "service picture links are stripped from the guide automatically")
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ 3. black "dead channel" filler detection
def filler_test():
    print("3. Dead-channel filler detection")
    if not shutil.which("ffmpeg"):
        print("  (skipped: ffmpeg not installed here)")
        return
    import streamtest
    work = tempfile.mkdtemp()
    try:
        def make(name, video, audio, extra):
            path = os.path.join(work, name)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", video, "-f", "lavfi", "-i", audio,
                            "-t", "8", "-c:v", "libx264"] + extra + ["-c:a", "aac", "-f", "mpegts", path], check=True, timeout=120)
            return open(path, "rb").read()[:streamtest.SAMPLE]
        filler = make("f.ts", "color=black:size=1280x720:rate=25", "anullsrc=r=48000:cl=stereo", ["-g", "1", "-b:v", "300k"])
        real = make("r.ts", "testsrc2=size=1280x720:rate=25", "sine", ["-g", "50", "-b:v", "4M"])
        still_music = make("s.ts", "color=blue:size=1280x720:rate=25", "sine", ["-g", "1", "-b:v", "100k"])
        check(streamtest.is_filler(filler), "a silent black picture counts as not playing")
        check(not streamtest.is_filler(real), "a normal moving picture counts as playing")
        check(not streamtest.is_filler(still_music), "a still picture with sound (e.g. a music slide) still counts as playing")
        sound_only = os.path.join(work, "a.ts")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine", "-t", "8", "-c:a", "aac",
                        "-f", "mpegts", sound_only], check=True, timeout=120)
        check(streamtest.is_filler(open(sound_only, "rb").read()[:streamtest.SAMPLE]),
              "sound with no picture at all counts as not playing (a blank screen on the TV)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ 4. outage rule and alerts
def outage_and_alerts_test():
    print("4. Outage rule and alerts")
    work = tempfile.mkdtemp()
    try:
        w = os.path.join(work, "w.json")
        env = dict(os.environ, PRO="http://127.0.0.1:9/get.php?username=u&password=p")
        run = lambda: subprocess.run([sys.executable, os.path.join(SCRIPTS, "outage_watch.py"), w], env=env,  # noqa: E731
                                     capture_output=True, text=True, timeout=120).stdout.strip()
        check(run() == "none" and run() == "none", "two failed checks minutes apart don't switch everything")
        d = json.load(open(w))
        d["last_fail"] -= 45 * 60
        json.dump(d, open(w, "w"))
        check(run() == "switch", "failed checks 40+ minutes apart do switch everything")
        json.dump({"fails": 1, "last_fail": time.time() - 4 * 3600, "switched": False}, open(w, "w"))
        check(run() == "none", "two failures hours apart (with no checks in between) don't switch everything")
        json.dump({}, open(w, "w"))
        r1 = subprocess.run([sys.executable, os.path.join(SCRIPTS, "outage_watch.py"), w], env=dict(env, CONFIRM_MIN="0.01"),
                            capture_output=True, text=True, timeout=120).stdout.strip()
        check(r1 == "switch", "one run confirms an outage by itself (fails, waits, fails again)")
        # backup service login watch (alert only; never changes the TV)
        bw = os.path.join(work, "b.json")
        benv = dict(os.environ, PRO_2="http://127.0.0.1:9/get.php?username=u&password=p")
        brun = lambda e=benv: subprocess.run([sys.executable, os.path.join(SCRIPTS, "backup_watch.py"), bw], env=e,  # noqa: E731
                                             capture_output=True, text=True, timeout=120).stdout.strip()
        check(brun() == "none" and brun() == "none", "backup watch: two failures minutes apart raise nothing")
        d = json.load(open(bw)); d["b_last_fail"] -= 45 * 60; json.dump(d, open(bw, "w"))  # noqa: E702
        check(brun() == "alert", "backup watch: failures 40+ minutes apart raise the alert")
        d = json.load(open(bw)); d["b_last_fail"] -= 45 * 60; json.dump(d, open(bw, "w"))  # noqa: E702
        check(brun() == "none", "backup watch: ...only once")
        import http.server, threading
        class OK(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"user_info": {"auth": 1, "status": "Active"}}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()  # noqa: E702
                self.wfile.write(body)
            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), OK)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        okenv = dict(os.environ, PRO_2=f"http://127.0.0.1:{srv.server_port}/get.php?username=u&password=p")
        check(brun(okenv) == "clear" and brun(okenv) == "none", "backup watch: answering again clears the alert")
        srv.shutdown()
        json.dump({}, open(os.path.join(work, "s.json"), "w"))
        fav = next(c["name"] for c in json.load(open(os.path.join(ROOT, "catalog.json"), encoding="utf-8")) if c.get("must"))
        json.dump({"down_on_both": [fav], "down_days": {fav: 4},
                   "replacements": {fav: ["Some Other Channel"]}}, open(os.path.join(work, "c.json"), "w"))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "alerts.py"), "s.json", "c.json"], cwd=work,
                           env={k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GITHUB_REPOSITORY")},
                           capture_output=True, text=True, timeout=60)
        shutil.copy(os.path.join(ROOT, "catalog.json"), work)
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "alerts.py"), "s.json", "c.json"], cwd=work,
                           env={k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GITHUB_REPOSITORY")},
                           capture_output=True, text=True, timeout=60)
        check(r.returncode == 0 and "Must-have channel down" in r.stdout, "a dead favourite raises the must-have alert")
        json.dump({"late_start_ist": "05:07", "drops": {"main": {"now": 300, "before": 360, "week_avg": 358}}},
                  open(os.path.join(work, "c.json"), "w"))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "alerts.py"), "s.json", "c.json"], cwd=work,
                           env={k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GITHUB_REPOSITORY")},
                           capture_output=True, text=True, timeout=60)
        check("Check-up started late" in r.stdout and "A service lost channels overnight" in r.stdout,
              "late start and lost channels raise their alerts")
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "alerts.py"), "s.json", "c.json"], cwd=work,
                           env=dict({k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GITHUB_REPOSITORY")},
                                    CHECKUP_RESULT="failure"), capture_output=True, text=True, timeout=60)
        check("Morning check-up failed" in r.stdout and "Check-up started late" not in r.stdout,
              "a failed check-up raises its own alert and doesn't act on yesterday's results")
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ 5. files parse
def files_test():
    print("5. Files are readable")
    for f in os.listdir(SCRIPTS):
        if f.endswith(".py"):
            r = subprocess.run([sys.executable, "-m", "py_compile", os.path.join(SCRIPTS, f)], capture_output=True)
            check(r.returncode == 0, f"{f} compiles")
    try:
        import yaml
        wf = os.path.join(ROOT, ".github", "workflows")
        for f in os.listdir(wf):
            try:
                yaml.safe_load(open(os.path.join(wf, f)))
                check(True, f)
            except Exception as e:
                check(False, f"{f} is valid ({e})")
    except ImportError:
        pass
    cat = json.load(open(os.path.join(ROOT, "catalog.json"), encoding="utf-8"))
    check(len({c["id"] for c in cat}) == len(cat), "channel list has no duplicate entries")
    ids = {l.strip() for l in open(os.path.join(ROOT, "channel-ids.txt")) if l.strip() and not l.startswith("#")}
    missing = sorted({c["guide_id"] for c in cat if c.get("guide_id")} - ids)
    check(len(ids) > 100 and not missing, "every channel's guide ID is in the guide's list (channel-ids.txt)"
          + (f" - missing: {missing[:5]}" if missing else f" ({len(ids)})"))


for t in (files_test, rehearsal, shadow_test, alert_titles_test, spot_test, merge_test, guide_gate_test, leak_test, filler_test, outage_and_alerts_test):
    try:
        t()
    except Exception as e:  # a crash inside a test is a failure, not a crash of the whole self-test
        check(False, f"{t.__name__} crashed: {type(e).__name__}: {e}")
print(f"\nSelf-test: {passed} checks passed, {len(failures)} failed.")
sys.exit(1 if failures else 0)
