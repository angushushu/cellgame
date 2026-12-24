import asyncio
import threading

import numpy as np

from cellgame.client.http_server import ConsoleServer
from cellgame.client.net import ClientState, GameClient
from cellgame.shared.models import INTENTION_DTYPE
from cellgame.species import flow_design
from cellgame.species.runtime import load_rule, to_intentions, world_size

_session = None


class MobileRules:
    ns = True
    last_duration_ms = None
    last_error = None

    def load(self, source):
        # Only validated flowchart-generated source reaches this method. The
        # console rejects custom source and local model routes in mobile mode.
        self.decide = load_rule(source)

    async def run(self, batch):
        try:
            result = await asyncio.to_thread(
                self.decide, batch['cells'], batch['neighborhood'], batch['env'],
                batch['constraints'], batch['tick'], batch.get('observation'))
            self.last_error = None
            return to_intentions(result, batch['cells'], *world_size(batch))
        except Exception as exc:
            self.last_error = str(exc)
            return np.empty(0, dtype=INTENTION_DTYPE)


def start(token):
    global _session
    stop()
    state = ClientState(allow_code=False)
    rules = MobileRules()
    state.species_design = flow_design.DEFAULT_DESIGN
    state.rules_source = flow_design.design_source(state.species_design)
    state.rules_status = '均衡物种已启用'
    state.controller_type = '流程图'
    rules.load(state.rules_source)
    console = ConsoleServer(state, rules, GameClient(state, rules), port=0, mobile_token=token)
    ready = threading.Event()
    loop = asyncio.new_event_loop()

    def run():
        asyncio.set_event_loop(loop)
        state.loop = loop
        loop.call_soon(ready.set)
        loop.run_forever()
        tasks = asyncio.all_tasks(loop)
        for task in tasks:
            task.cancel()
        loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
        loop.run_until_complete(loop.shutdown_default_executor())
        loop.close()

    console.start()
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    ready.wait()
    _session = console, loop, thread
    return console.port


def stop():
    global _session
    if _session is not None:
        console, loop, thread = _session
        _session = None
        console.httpd.shutdown()
        console.httpd.server_close()
        loop.call_soon_threadsafe(loop.stop)
        thread.join()
        console.state.orders.close()
