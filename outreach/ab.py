"""A/B report for cold emails (Shlok, 2026-11-30: "heavy A/B testing on the cold mails from now on").

Every email is stamped with `settings [ab].version` when it goes out (send.claim). Emails sent before the
stamp existed count as "v1". The report splits first emails by version and play and shows how many got a
reply, so a change to the email recipe can be judged on replies, not on feel.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

SENT = ("sent", "replied", "bounced")


def version_of(message: dict) -> str:
    return message.get("email_version") or "v1"


def report(messages: list[dict], by: tuple[str, ...] = ("version", "play")) -> list[dict[str, Any]]:
    """One row per group of first emails: sent, replied, bounced, reply rate (replies / delivered)."""
    groups: dict[tuple, dict[str, int]] = defaultdict(lambda: {"sent": 0, "replied": 0, "bounced": 0})
    for m in messages:
        if m.get("kind") != "cold" or m.get("status") not in SENT:
            continue
        key = tuple(version_of(m) if field == "version" else
                    ("resume" if m.get("attached") else "no resume") if field == "attachment" else
                    (m.get(field) or "-") for field in by)
        row = groups[key]
        row["sent"] += 1
        row["replied"] += m.get("status") == "replied"
        row["bounced"] += m.get("status") == "bounced"
    rows = []
    for key, row in sorted(groups.items()):
        delivered = row["sent"] - row["bounced"]
        rows.append({**dict(zip(by, key)), **row,
                     "reply_rate": round(100 * row["replied"] / delivered, 1) if delivered else None})
    return rows


def render(rows: list[dict[str, Any]], by: tuple[str, ...]) -> str:
    if not rows:
        return "No first emails sent yet."
    head = [*by, "sent", "replied", "bounced", "reply %"]
    body = [[str(r[f]) for f in by] + [str(r["sent"]), str(r["replied"]), str(r["bounced"]),
                                       "-" if r["reply_rate"] is None else f"{r['reply_rate']}"] for r in rows]
    widths = [max(len(x) for x in col) for col in zip(head, *body)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(line, widths)) for line in [head, *body]]
    note = ("\nSmall groups mislead: wait for about 30 delivered emails per group before calling a winner.")
    return "\n".join(lines) + note
