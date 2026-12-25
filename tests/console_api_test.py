"""Exercise console HTTP handlers in-process without opening network sockets."""
import io
import json
import base64
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from client.executor import RuleExecutor
from client.http_server import ConsoleServer
from client.net import ClientState, GameClient
from species.composer import PRESETS
from cellgame.species.flow_design import config_to_design
from server.world import WorldState
import numpy as np


class CompletedFuture:
    def cancelled(self):
        return False
    def exception(self):
        return None
    def add_done_callback(self, callback):
        callback(self)


def finish(coro):
    try:
        coro.send(None)
    except StopIteration:
        return
    raise AssertionError("unexpected async suspension")


class FakeHTTPServer:
    handler = None
    def __init__(self, address, handler):
        FakeHTTPServer.handler = handler
    def serve_forever(self):
        pass


def request(path, body=None, headers=None, expected_status=200):
    handler = object.__new__(FakeHTTPServer.handler)
    handler.path = path
    data = b"" if body is None else json.dumps(body).encode("utf-8")
    handler.headers = {"Content-Length": str(len(data)), "Content-Type": "application/json"}
    if headers:
        handler.headers.update(headers)
    handler.rfile = io.BytesIO(data)
    result = []
    handler._send = lambda code, content, ctype="application/json": result.append((code, json.loads(content)))
    if body is None:
        handler.do_GET()
    else:
        handler.do_POST()
    assert len(result) == 1 and result[0][0] == expected_status
    return result[0][1]


def get_static(path):
    handler = object.__new__(FakeHTTPServer.handler)
    handler.path = path
    result = []
    handler._send = lambda code, content, ctype="application/json": result.append((code, content, ctype))
    handler.do_GET()
    assert len(result) == 1 and result[0][0] == 200
    return result[0][1:]


def read_frame(path):
    """State and layers of a binary /api/state answer, read as the page does (readFrame in world_view.js)."""
    body, content_type = get_static(path)
    assert content_type == "application/octet-stream"
    start = 4 + int.from_bytes(body[:4], "little")
    payload = json.loads(body[4:start])
    area = payload["world_w"] * payload["world_h"]
    assert all((start + offset) % 4 == 0 for offset, _ in payload["layers"].values())
    return payload, {name: np.frombuffer(body, dtype, area, start + offset)
                     for name, (offset, dtype) in payload["layers"].items()}


def check_frame(state):
    """The frame carries the same map as the JSON answer, and a page that is up to date waits for news."""
    text = request("/api/state")
    payload, layers = read_frame("/api/state?format=binary")
    assert payload["players"] == text["players"] and payload["has_map"] and not payload["partial"]
    for name, layer in layers.items():
        assert layer.tobytes() == base64.b64decode(text[f"{name}_b64"]), name
    assert set(layers) == {"owner", "type", "organism", "bonds", "food", "energy", "biome", "material", "blocks", "fauna"}
    since = f"/api/state?format=binary&since={payload['map_version']}"
    with patch("client.http_server.WAIT_SECONDS", .05):
        assert read_frame(since)[1] == {}, "the page already has this map"

    def step():
        with state.lock:
            state.world.owner[0, 0] = 1
            state.next_map()
    timer = threading.Timer(.1, step)
    timer.start()
    started = time.monotonic()
    newer, layers = read_frame(since)
    assert time.monotonic() - started < 1 and newer["map_version"] == payload["map_version"] + 1
    assert layers["owner"][0] == 1
    timer.join()


def main():
    state = ClientState()
    executor = RuleExecutor()
    client = GameClient(state, executor)
    console = ConsoleServer(state, executor, client)
    try:
        with patch("client.http_server.ThreadingHTTPServer", FakeHTTPServer):
            console.start()
        generated = request("/api/compose/source", {"config": PRESETS["spider"]})
        assert generated["ok"] and "spider" in generated["source"]
        assert not request("/api/compose/source", {"config": {}})["ok"]
        guide, ctype = get_static("/guide")
        assert b"decide_cell" in guide and "text/html" in ctype
        asset, ctype = get_static("/world-view.js")
        assert b"CellWorldView" in asset and "javascript" in ctype
        style, ctype = get_static("/ui.css")
        assert b"[data-theme=light]" in style and ctype.startswith("text/css")
        theme, ctype = get_static("/theme.js")
        assert b"cellgame:theme" in theme and "javascript" in ctype
        models, ctype = get_static("/world-view-models.js")
        assert b"Models" in models and "javascript" in ctype
        rejected = request("/api/service/apply", {"url": "http://localhost:9000/decide"},
                           headers={"Host": "localhost:8081", "Origin": "https://example.com"},
                           expected_status=403)
        assert not rejected["ok"] and state.controller_type == "未设置"
        assert request("/api/profile", {"name": "新玩家", "color": "#112233"})["ok"]
        assert state.player_name == "新玩家" and state.player_color == "#112233"
        state.connected = True
        state.player_id = 1
        state.loop = object()
        def schedule(coro, loop):
            coro.close()
            return CompletedFuture()
        with patch("client.http_server.asyncio.run_coroutine_threadsafe", side_effect=schedule):
            sent = request("/api/profile", {"name": "更新昵称", "color": "#abcdef"})
        assert sent["pending"] and state.profile_pending
        request_id = state.profile_pending
        finish(client.handle("player_updated", {"player_id": 1, "name": "更新昵称",
                                                "color": "#ABCDEF", "request_id": request_id}))
        assert state.profile_pending is None and state.player_name == "更新昵称"
        state.world = WorldState(8, 8).arrays
        state.world.owner[2, 3] = state.world.species[2, 3] = 1
        state.world.cell_type[2, 3] = 1
        state.world.owner[4, 5] = state.world.species[4, 5] = 300
        state.players[300] = {"name": "另一个玩家", "color": "#123456"}
        payload = request("/api/state")
        assert payload["players"][0]["color"] == "#ABCDEF"
        assert np.frombuffer(base64.b64decode(payload["owner_b64"]), dtype="<i4").reshape(8, 8)[2, 3] == 1
        assert np.frombuffer(base64.b64decode(payload["owner_b64"]), dtype="<i4").reshape(8, 8)[4, 5] == 300
        assert np.frombuffer(base64.b64decode(payload["type_b64"]), dtype="<i2").reshape(8, 8)[2, 3] == 1
        check_frame(state)
        state.connected = False
        state.loop = None
        assert set(request("/api/presets")["presets"]) == set(PRESETS)
        config = PRESETS["hunter"]
        assert request("/api/compose/apply", {"config": config})["ok"]
        assert request("/api/state")["controller_type"] == "流程图"
        assert request("/api/state")["species_design"] == config_to_design(config)
        drawn = {"flow": {"start": "e", "nodes": [{"id": "e", "do": "eat"}]}, "settings": {}}
        assert request("/api/compose/apply", {"design": drawn})["ok"]
        assert request("/api/state")["species_design"]["flow"]["nodes"] == [{"id": "e", "do": "eat"}]
        assert "b.eat(cell) or b.wait(cell)" in request("/api/compose/source", {"design": drawn})["source"]
        assert not request("/api/compose/apply", {"design": {"flow": {"start": "x", "nodes": []}}})["ok"]
        assert request("/api/preview", {"design": drawn, "ticks": 4})["ok"]
        checked = request("/api/compose/check", {"config": PRESETS["spider"]})
        assert checked["ok"] and checked["design"] == config_to_design(PRESETS["spider"])
        assert "回路" in request("/api/compose/check", {"design": {"flow": {"start": "a", "nodes": [
            {"id": "a", "do": "eat", "else": "a"}]}}})["error"]
        library = request("/api/presets")
        assert library["presets"]["hunter"]["design"] == config_to_design(config)
        assert any(w["id"] == "share" and w["value"] for w in library["vocabulary"]["actions"])
        preview = request("/api/preview", {"config": config, "ticks": 8})
        assert preview["ok"] and preview["ticks"] == 8
        custom = "def decide(cells, neighborhood, env, constraints, tick):\n    return []"
        assert request("/api/rules", {"source": custom})["ok"]
        assert request("/api/compose/apply", {"config": PRESETS["balanced"]})["ok"]
        assert request("/api/rules")["source"] == custom
        assert request("/api/service/apply", {"url": "http://localhost:9000/decide"})["ok"]
        assert request("/api/state")["controller_type"] == "本地模型"
        bad = request("/api/service/apply", {"url": "http://example.com:9000/decide"})
        assert not bad["ok"] and request("/api/state")["controller_type"] == "本地模型"
        assert request("/api/compose/apply", {"config": config})["ok"]
        assert executor.service_url is None
    finally:
        executor.close()
    print("CONSOLE API TEST PASSED")


if __name__ == "__main__":
    main()
