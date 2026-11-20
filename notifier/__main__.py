"""Command line for the Notifier.

python -m notifier --demo --channel console      show a campsite alert on screen, send nothing
python -m notifier --check-numbers +12075550101  which numbers can the Twilio trial text? (read-only)
python -m notifier --demo --channel sms --really-send --to +12075550101   ONE real text (ask first)
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, date, datetime

from schemas import Contact, Opening, Provenance, Watch

from .channels import Channel, ConsoleChannel, SmtpEmailChannel, TwilioSmsChannel
from .directory import InMemoryDirectory
from .errors import ChannelError, NotifyFailed
from .sent_log import InMemorySentLog
from .service import Notifier
from .twilio_numbers import check_numbers


def _demo_objects(now: datetime, phone: str | None, email: str | None):
    prov = Provenance(source="notifier demo", fetched_at=now)
    opening = Opening(
        opening_id="demo-watch|100|2026-11-20|2026-11-22",
        watch_id="demo-watch",
        campground_id=232447,
        campsite_id="100",
        site_name="100",
        loop="Upper Pines",
        start_date=date(2026, 11, 20),
        end_date=date(2026, 11, 22),
        nights=2,
        first_seen_at=now,
        provenance=prov,
    )
    watch = Watch(
        watch_id="demo-watch",
        nickname="Demo: Upper Pines, 20-25 Nov",
        campground_ids=(232447,),
        start_date=date(2026, 11, 20),
        end_date=date(2026, 11, 25),
        min_nights=2,
        contact_ref="demo-user",
        provenance=prov,
    )
    contact = Contact(
        contact_id="demo-user", user_id="demo", role="self", name="Demo user",
        phone=phone, email=email, provenance=prov,
    )  # fmt: skip
    return opening, watch, contact


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m notifier")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--channel", choices=["console", "sms", "email"], default="console")
    p.add_argument(
        "--really-send", action="store_true", help="allow ONE real SMS or email"
    )
    p.add_argument("--to", help="phone (+1...) or email for a real send")
    p.add_argument("--check-numbers", nargs="+", metavar="PHONE")
    args = p.parse_args(argv)

    if args.check_numbers:
        env = os.environ
        for var in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN"):
            if not env.get(var):  # empty counts as not set (a blank .env line)
                print(f"{var} is not set (see .env.example)", file=sys.stderr)
                return 2
        try:
            from twilio.rest import Client

            client = Client(env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"])
            result = check_numbers(client, args.check_numbers)
        except Exception as err:  # noqa: BLE001 - one plain line, never a traceback
            print(
                f"could not read the Twilio verified numbers ({type(err).__name__})",
                file=sys.stderr,
            )
            return 2
        for n in result.verified:
            print(f"verified      {n}")
        for n in result.not_verified:
            print(
                f"NOT verified  {n}  -> add it in the Twilio console (Verified Caller IDs)"
            )
        return 0 if not result.not_verified else 1

    if not args.demo:
        p.print_help()
        return 2

    now = datetime.now(UTC)
    channels: dict[str, Channel]
    if args.channel == "console":
        phone, email = "+12075550100", "demo@example.com"
        channels = {"sms": ConsoleChannel("sms"), "email": ConsoleChannel("email")}
    else:
        if not args.really_send:
            print(
                "refusing to send a real message: add --really-send (and --to)",
                file=sys.stderr,
            )
            return 2
        if not args.to:
            print("--to is needed for a real send", file=sys.stderr)
            return 2
        try:
            if args.channel == "sms":
                phone, email = args.to, None
                channels = {"sms": TwilioSmsChannel.from_env(os.environ)}
            else:
                phone, email = None, args.to
                channels = {"email": SmtpEmailChannel.from_env(os.environ)}
        except ChannelError as err:
            print(err, file=sys.stderr)
            return 2

    opening, watch, contact = _demo_objects(now, phone, email)
    notifier = Notifier(InMemoryDirectory([contact]), channels, InMemorySentLog())
    try:
        alert = notifier.notify_opening(opening, watch, now)
    except NotifyFailed as err:
        print(f"not sent: {err}", file=sys.stderr)
        return 1
    print(f"alert {alert.alert_id} via {alert.channel}; link: {alert.link}")
    if args.channel == "console":
        print("(console channel: nothing was sent)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
