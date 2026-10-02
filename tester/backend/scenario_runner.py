"""Compatibility entry point for the shared exploratory testing workflow."""

import asyncio

from tester.backend.exploration_runner import main


if __name__ == "__main__":
    asyncio.run(main())
