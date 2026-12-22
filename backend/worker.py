"""Standalone scheduler, publication and cleanup worker entry point."""
import asyncio
import logging
import signal

import main  # Register the same ORM models as the API.
from background import start_background_tasks
from payslips.render_payslip import close_pdf_renderer


async def run():
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(signum, stop.set)
        except NotImplementedError:
            signal.signal(signum, lambda *_: loop.call_soon_threadsafe(stop.set))
    tasks = start_background_tasks(stop)
    try:
        await stop.wait()
    finally:
        stop.set()
        await asyncio.gather(*tasks)
        close_pdf_renderer()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
