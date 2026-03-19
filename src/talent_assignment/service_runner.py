"""CLI entrypoint for running a single service."""

from __future__ import annotations

import argparse

import uvicorn

from talent_assignment.app_factory import create_service_app
from talent_assignment.shared.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a talent-assignment service.")
    parser.add_argument(
        "service_name",
        choices=["gateway", "orchestrator", "indexer", "graph_query", "code_analyst", "memory"],
    )
    args = parser.parse_args()

    settings = get_settings()
    app = create_service_app(args.service_name, settings)
    service_settings = settings.gateway if args.service_name == "gateway" else settings.service_settings(
        args.service_name,
    )
    uvicorn.run(app, host=service_settings.host, port=service_settings.port)


if __name__ == "__main__":
    main()
