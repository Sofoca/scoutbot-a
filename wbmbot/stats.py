"""Weekly per-repository flat outcomes, persisted on the log branch as logs/stats.json.

Holds flat hashes (already public in flats.log) and skip-reason keys only: no titles,
rents, applicant details or search limits. Run counts are not stored here (they would
change the log branch on every run); the weekly summary reads them from the Actions API.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

KEEP_WEEKS = 8
# Later outcomes in a week replace earlier ones, except that an application is final.
FINAL = {"applied"}


def week_key(moment):
    year, week, _ = moment.isocalendar()
    return f"{year}-W{week:02d}"


class Stats:
    def __init__(self, path="logs/stats.json", now=None):
        self.path = Path(path)
        self.now = now or datetime.now(timezone.utc)
        try:
            self.data = json.loads(self.path.read_text()) if self.path.exists() else {}
        except ValueError:
            self.data = {}
        if not isinstance(self.data, dict) or not isinstance(self.data.get("weeks"), dict):
            self.data = {"weeks": {}}

    def record_flat(self, flat_hash, outcome):
        if outcome == "already_applied":
            return
        flats = self.data["weeks"].setdefault(week_key(self.now), {})
        if flats.get(flat_hash) in FINAL:
            return
        flats[flat_hash] = outcome

    def save(self):
        for key in sorted(self.data["weeks"])[:-KEEP_WEEKS]:
            del self.data["weeks"][key]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.data, indent=1, sort_keys=True) + "\n")
        temporary.replace(self.path)


def summarize(stats, reasons, nickname=None, runs=None, now=None):
    """Telegram text for the ISO week before `now`.

    runs: {"total": int, "failed": int, "last_run": datetime | None} from the Actions API,
    or None when it could not be read. Returns (text, stale) where stale means no recent run.
    """
    now = now or datetime.now(timezone.utc)
    key = week_key(now - timedelta(days=7))
    outcomes = [o for o in stats.data["weeks"].get(key, {}).values() if o != "already_applied"]
    applied = outcomes.count("applied")
    skipped = {}
    for outcome in outcomes:
        if outcome != "applied":
            skipped[outcome] = skipped.get(outcome, 0) + 1

    who = f" for {nickname}" if nickname else ""
    lines = [f"📊 Scoutbot weekly summary{who} ({key})"]
    if runs is not None:
        lines.append(f"Runs: {runs['total']} ({runs['failed']} failed)")
    lines += [f"New flats checked: {len(outcomes)}", f"Applications sent: {applied}"]
    if skipped:
        lines.append("Skipped:")
        for outcome, count in sorted(skipped.items(), key=lambda item: (-item[1], item[0])):
            lines.append(f"  • {count} × {reasons.get(outcome, outcome)}")

    stale = False
    if runs is not None:
        last_run = runs.get("last_run")
        stale = last_run is None or now - last_run > timedelta(hours=6)
        if stale:
            when = last_run.strftime("%Y-%m-%d %H:%M UTC") if last_run else "more than a week"
            lines.append(f"⚠️ No run since {when}. The trigger worker or its GitHub token may be "
                         "broken: check the Cloudflare worker and the token's expiry.")
    return "\n".join(lines), stale
