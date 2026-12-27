"""Local development CLI to advance an order through the deterministic simulator."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import configure_logging, get_settings  # noqa: E402
from app.core.database import SessionLocal, init_db  # noqa: E402
from app.models.order import Order  # noqa: E402
from app.services import order_simulator  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Advance a Twiggy Genie order through its simulated lifecycle.",
    )
    parser.add_argument("order_id", help="Exact order ID to advance.")
    parser.add_argument(
        "--steps",
        type=int,
        default=1,
        help="Number of lifecycle steps to advance (default: 1).",
    )
    parser.add_argument(
        "--description",
        type=str,
        default=None,
        help="Optional description recorded on the order event.",
    )
    return parser


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)

    if settings.app_env.lower() == "production" or not settings.enable_order_simulator:
        print("ERROR: Order simulator is disabled in this environment.", file=sys.stderr)
        return 1

    args = build_parser().parse_args()
    if args.steps < 1:
        print("ERROR: --steps must be >= 1.", file=sys.stderr)
        return 1

    init_db()
    with SessionLocal() as session:
        order = session.get(Order, args.order_id)
        if order is None:
            print(f"ERROR: Order '{args.order_id}' not found.", file=sys.stderr)
            return 1

        for _ in range(args.steps):
            prev = order.status
            try:
                order = order_simulator.advance_order(
                    session,
                    order,
                    description=args.description,
                )
            except order_simulator.InvalidOrderTransitionError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1
            print(f"Order {order.id}: {prev} -> {order.status}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
