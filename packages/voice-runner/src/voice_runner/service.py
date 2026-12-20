"""``uv run voice-runner-serve`` — the dev-only call service the dashboard's
"Generate call" button ends up at (care-api forwards to it).

Two servers in one process, on purpose:

- ``--public-port`` (default 8765): what the ngrok/cloudflared tunnel points
  at. Twilio's signed answer webhook and token-gated media stream only.
- ``--control-port`` (default 8766): where care-api asks for a call. Bound to
  127.0.0.1 and never tunnelled, so the public URL cannot start a call.

See README.md ("Starting a call from the dashboard") for the full setup.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import sys
from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session

from care_api.config import get_settings as get_care_api_settings
from care_api.db import make_engine, make_session_factory
from content_service.config import get_settings as get_content_service_settings
from content_service.seed.run import seed_all
from providers.carrier.twilio import (
    TwilioCarrierProvider,
    TwilioDevOnlyError,
    parse_allowed_numbers,
)
from voice_runner import persistence
from voice_runner.call_service import MAX_CALL_S, CallService, create_control_app
from voice_runner.config import get_settings as get_voice_runner_settings
from voice_runner.twilio_call import _start_server, _stop_server
from voice_runner.twilio_server import CallRegistry, create_registry_app

_SWEEP_INTERVAL_S = 60.0


async def _sweep_stale_calls(session_factory: Callable[[], Session]) -> None:
    """Every minute, end any call left open past the cap (also catches calls
    orphaned by a restart of this process)."""
    while True:
        with session_factory() as session:
            ended = persistence.close_stale_calls(
                session,
                now=datetime.datetime.now(datetime.UTC),
                max_age=datetime.timedelta(seconds=MAX_CALL_S),
            )
        if ended:
            print(f"ended {len(ended)} stale call(s) as disconnected")
        await asyncio.sleep(_SWEEP_INTERVAL_S)


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="voice-runner-serve", description=__doc__)
    parser.add_argument("--public-port", type=int, default=8765)
    parser.add_argument("--control-port", type=int, default=8766)
    return parser


async def _run(args: argparse.Namespace) -> int:
    care_api_settings = get_care_api_settings()
    settings = get_voice_runner_settings()
    content_settings = get_content_service_settings()

    carrier: TwilioCarrierProvider | None = None
    if settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from_number:
        try:
            carrier = TwilioCarrierProvider(
                settings.twilio_account_sid,
                settings.twilio_auth_token,
                settings.twilio_from_number,
                environment=care_api_settings.environment,
                allowed_to_numbers=parse_allowed_numbers(settings.twilio_allowed_to_numbers),
            )
        except (TwilioDevOnlyError, ValueError) as exc:
            print(f"refusing to start: {exc}", file=sys.stderr)
            return 1

    public_url = settings.public_webhook_base_url or ""
    if not public_url.startswith("https://"):
        # Start anyway: the dashboard then reports exactly what is missing,
        # instead of the button failing with "service unreachable".
        print(
            "PUBLIC_WEBHOOK_BASE_URL is not an https URL yet — calls will be refused "
            "until it is set and this service restarted",
            file=sys.stderr,
        )
        public_url = "https://not-configured.invalid"

    # DB-05: care_system (BYPASSRLS) — same role and reason as voice_runner.cli.
    engine = make_engine(care_api_settings.database_url_system)
    session_factory = make_session_factory(engine)
    with session_factory() as session:
        seed_all(session)  # idempotent; nothing else seeds the approved-content library
        session.commit()

    registry = CallRegistry()
    service = CallService(
        carrier=carrier,
        registry=registry,
        settings=settings,
        care_api_settings=care_api_settings,
        content_settings=content_settings,
        session_factory=session_factory,
    )
    public = await _start_server(
        create_registry_app(
            auth_token=settings.twilio_auth_token or "",
            public_base_url=public_url,
            registry=registry,
        ),
        port=args.public_port,
    )
    control = await _start_server(create_control_app(service), port=args.control_port)
    print(f"public (tunnel this) on 127.0.0.1:{public.port}; control on 127.0.0.1:{control.port}")
    missing = service.missing_settings()
    if missing:
        print(f"not ready — fill in .env: {', '.join(missing)}", file=sys.stderr)
    else:
        print("ready: allowlisted patients can be called from the dashboard")
    sweeper = asyncio.create_task(_sweep_stale_calls(session_factory))
    try:
        await asyncio.gather(public.task, control.task)
    finally:
        sweeper.cancel()
        await _stop_server(public)
        await _stop_server(control)
        if carrier is not None:
            carrier.close()
        engine.dispose()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":  # pragma: no cover - exercised via the console script
    raise SystemExit(main())
