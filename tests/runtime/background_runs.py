"""Drive service-queued parent continuations in tests without a dispatcher process."""

import asyncio


async def finish_background_run(runs, driver, run_id):
    async with asyncio.timeout(40):
        while (await runs.get(run_id)).status == "running":
            claimed = await runs.claim("task-event-continuation")
            if claimed is None:
                await asyncio.sleep(0.02)
            else:
                assert claimed.id == run_id
                await driver.execute(claimed)
