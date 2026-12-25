"""Game WebSocket client (spec section 3, client side).

Owns the connection to the game server: hello, submit_rules,
sense_batch -> executor -> intentions, world_snapshot / world_delta
into a local world mirror. State is shared with the local console HTTP
server through a thread-safe ClientState.
"""
import asyncio
import base64
import ipaddress
import threading
import time
from urllib.parse import urlsplit

import numpy as np

from celltide.shared.chat import CHAT_HISTORY_LIMIT
from celltide.shared.compact_map import FORMAT as COMPACT_FORMAT, MapReceiver
from celltide.shared.compact_sense import OBSERVATION, SenseReceiver
from celltide.shared.manifest import is_legacy
from celltide.shared.models import INTENTION_DTYPE, WorldArrays
from celltide.shared.observation import (
    expand_observation, intentions_to_v2, observation_to_world, remember, to_legacy_batch,
    visual_events,
)
from celltide.shared.protocol import ProtocolError, decode_msg, encode_msg
from celltide.shared.contract import PROTOCOL_VERSION, SUPPORTED_PROTOCOLS
from celltide.shared.profiles import default_color
from celltide.shared.tick_utils import apply_delta
from .orders import OrderBook
from .turns import FaultLog, Inbox, Turns, thinking_seconds

try:
    from websockets.asyncio.client import connect
except ImportError:  # websockets < 13
    from websockets.client import connect


def compression_for(url):
    """Squeeze messages only when they travel: on the same computer that is time lost on both ends."""
    host = urlsplit(url).hostname or ""
    try:
        here = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = False
    return None if here else "deflate"


RESYNC_SECONDS = 3.0      # between requests for a new start of the compact messages
LEADERBOARD_ROWS = 50
LEADERBOARD_NUMBERS = ("rank", "player_id", "cells", "peak", "kills", "alive_ticks")
# Older servers send no objective: they rank by cells.
SCOREBOARD_FIELDS = {"cells": "cells", "peak": "peak", "kills": "kills", "alive": "alive_ticks"}


MODE_LOG = {"mixed": "混合模式：物种程序和实时指挥都可用", "auto": "自动模式：只由物种程序控制",
            "manual": "手动模式：物种程序不运行，用右键圈选下令"}


def read_leaderboard(payload):
    """A checked copy of a server 'leaderboard' message, or None if malformed."""
    entries, records = payload.get("entries"), payload.get("records")
    if not isinstance(entries, list) or not isinstance(records, dict) or type(payload.get("tick")) is not int:
        return None
    rows = []
    for entry in entries[:LEADERBOARD_ROWS]:
        if (not isinstance(entry, dict) or not isinstance(entry.get("name"), str)
                or any(type(entry.get(key)) is not int for key in LEADERBOARD_NUMBERS)):
            return None
        rows.append({**{key: entry[key] for key in LEADERBOARD_NUMBERS}, "name": entry["name"][:40],
                     "color": entry.get("color") if isinstance(entry.get("color"), str) else None,
                     "extinct": entry.get("extinct") is True})
    best = {}
    for key in ("peak", "kills", "alive_ticks"):
        record = records.get(key)
        ok = isinstance(record, dict) and isinstance(record.get("name"), str) and type(record.get("value")) is int
        best[key] = {"name": record["name"][:40], "value": record["value"]} if ok else None
    objective = payload.get("objective") if payload.get("objective") in SCOREBOARD_FIELDS else "cells"
    title = payload.get("title") if isinstance(payload.get("title"), str) else None
    return {"tick": payload["tick"], "objective": objective, "field": SCOREBOARD_FIELDS[objective],
            "title": (title or "")[:24] or None, "entries": rows, "records": best}


class ClientState:
    """Thread-safe state shared between the asyncio game client and the
    local console HTTP server."""

    def __init__(self, *, allow_code=True):
        self.lock = threading.Lock()
        self.map_changed = threading.Condition(self.lock)
        # Counts the versions of the map; starts high, so a restarted client never repeats one.
        self.map_version = int(time.time()) * 1000
        self.connected = False
        self.connecting = False
        self.connection_error = None
        self.player_id = None
        self.manifest = None       # None until welcome; servers before 0.2 send none
        self.known = None          # non-legacy worlds: remembered map (WorldArrays)
        self.seen = None           # 0 never seen, 1 perceived now, 2 remembered
        self.previous_cells = None # own cells in the previous observation (animations)
        self.player_name = "player"
        self.player_color = None
        self.profile_pending = None
        self.profile_error = None
        self.server_url = "ws://localhost:8765"
        self.tick = 0
        self.world = None          # WorldArrays mirror
        self.players = {}          # pid -> {"name": ..., "color": ...}
        self.leaderboard = None    # latest server standings, None when the server has none
        self.log = []              # (tick, text)
        self.rules_source = ""
        self.custom_rules_source = ""
        self.rules_status = "未加载规则"
        self.controller_type = "未设置"
        self.controller_endpoint = ""
        self.species_design = None
        self.last_sense_tick = -1
        self.last_sense_cells = 0
        self.constraints = {}      # world rules from the latest observation
        self.last_exec_ms = None
        self.last_exec_error = None
        self.organism_stats = {}
        self.orders = OrderBook(allow_code=allow_code)   # selection and real-time orders
        self.visual_events = []
        self.visual_seq = 0
        self.chat_messages = []
        self.chat_session = 0
        self.chat_available = False
        self.chat_pending = None
        self.chat_error = None
        self.chat_last_result = None
        self.loop = None
        self.ws = None
        self._pending_submit = None  # (source, species_name) to send

    def next_map(self):
        """Wake everyone waiting for the map to change. Call with the lock held."""
        self.map_version += 1
        self.map_changed.notify_all()

    def wait_for_map(self, version, seconds):
        """Wait until the map is newer than a version, or for some seconds."""
        with self.lock:
            self.map_changed.wait_for(lambda: self.map_version != version, seconds)

    def add_log(self, text):
        with self.lock:
            self.log.append((self.tick, text))
            self.log = self.log[-200:]

    def queue_submit(self, source, species_name):
        with self.lock:
            self._pending_submit = (source, species_name)

    def take_pending_submit(self):
        with self.lock:
            item = self._pending_submit
            self._pending_submit = None
            return item


class GameClient:
    def __init__(self, state, executor):
        self.state = state
        self.executor = executor
        self.map_receiver = MapReceiver()     # the compact messages of this connection
        self.sense_receiver = None            # None until a server agrees to send them
        self._resync_asked = 0.0
        self.turns, self.faults, self.inbox = Turns(executor), FaultLog(), Inbox()
        self.window_ms = None                 # how long the server waits for an answer

    async def connect_and_run(self, url, player_name):
        st = self.state
        with st.lock:
            if st.connected or st.connecting:
                raise ValueError("已有服务器连接")
            st.connecting = True
            st.connection_error = None
            st.server_url = url
            st.player_name = player_name
        try:
            await self._connect_session(url, player_name)
        except Exception as exc:
            with st.lock:
                st.connection_error = str(exc)
            st.add_log(f"连接失败: {exc}")
            raise
        finally:
            with st.lock:
                st.connecting = False

    async def _connect_session(self, url, player_name):
        st = self.state
        async with connect(url, max_size=32 * 1024 * 1024, compression=compression_for(url)) as ws:
            st.ws = ws
            st.loop = asyncio.get_running_loop()
            with st.lock:
                st.connected = True
                st.connecting = False
            st.add_log(f"已连接 {url}")
            self.map_receiver, self.sense_receiver, self._resync_asked = MapReceiver(), None, 0.0
            # Like compression, the compact form is for messages that travel: it costs more time.
            compact = COMPACT_FORMAT if compression_for(url) else 0
            await ws.ping()        # measures the round trip, before the download of the world
            await ws.send(encode_msg("hello", player_name=player_name, compact=compact,
                                     player_color=st.player_color,
                                     protocol_version=PROTOCOL_VERSION, protocol_versions=list(SUPPORTED_PROTOCOLS)))
            try:
                await self.listen(ws)
            finally:
                with st.lock:
                    st.connected = False
                    st.ws = None
                    st.next_map()
                    st.chat_available = False
                    if st.chat_pending:
                        st.chat_error = "连接已断开，消息未确认"
                        st.chat_last_result = {"request_id": st.chat_pending, "error": st.chat_error}
                        st.chat_pending = None
                    if st.profile_pending:
                        st.profile_error = "连接已断开，资料未确认"
                        st.profile_pending = None
                st.add_log("与服务端断开（本局细胞已死亡）")

    async def listen(self, ws):
        """Handle the messages in order. They are received ahead of that, to know which are old."""
        self.inbox, self.faults = Inbox(), FaultLog()
        reader = asyncio.create_task(self.inbox.fill(ws))
        try:
            while (raw := await self.inbox.next()) is not None:
                if isinstance(raw, bytes) and self.sense_receiver is not None:
                    await self.handle_compact(raw)
                    continue
                try:
                    mtype, payload = decode_msg(raw)
                except Exception:
                    continue
                await self.handle(mtype, payload)
            await reader           # raises what ended the connection
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    async def handle_compact(self, raw):
        """A map or perception message in the forms of shared/compact_map.py and compact_sense.py."""
        try:
            if raw[:1] == bytes([OBSERVATION]):
                observation = await asyncio.to_thread(self.sense_receiver.read, raw)
                await self.on_compact_observation(observation)
            else:
                self.show_update(await asyncio.to_thread(self.map_receiver.read, raw))
        except ProtocolError as exc:
            await self.ask_resync(exc)

    async def ask_resync(self, reason):
        """The compact messages build on each other: after a gap, ask the server to start again."""
        now, ws = time.monotonic(), self.state.ws
        if ws is None or now - self._resync_asked < RESYNC_SECONDS:
            return
        self._resync_asked = now
        self.state.add_log(f"地图数据不连续，正在重新同步（{reason}）")
        await ws.send(encode_msg("resync"))

    def show_update(self, update):
        """Put the compact map's new state where the pages read it."""
        st, world = self.state, self.map_receiver.world()
        with st.lock:
            st.world, st.tick = world, update.picture.tick
            st.organism_stats = dict(update.picture.organisms)
            self.add_visual_events(update.events)
            st.next_map()

    def add_visual_events(self, events):
        """Queue animations for the page. Call with the lock held."""
        st = self.state
        if isinstance(events, list) and events:
            st.visual_seq += 1
            st.visual_events = [*st.visual_events, {"seq": st.visual_seq, "events": events[:256]}][-8:]

    async def on_compact_observation(self, observation):
        with self.state.lock:
            manifest = self.state.manifest
        if is_legacy(manifest):
            await self.on_sense(to_legacy_batch(expand_observation(observation, manifest)), compact=True)
        else:
            await self.on_observation(observation, compact=True)

    async def handle(self, mtype, payload):
        st = self.state
        if mtype == "welcome":
            selected = payload.get("protocol_version", 1)
            if type(selected) is not int or selected not in SUPPORTED_PROTOCOLS:
                raise ValueError("服务器选择了本客户端不支持的协议版本")
            manifest = payload.get("manifest")
            self.window_ms = payload.get("intention_window_ms")
            with st.lock:
                st.player_id = payload["player_id"]
                st.manifest = manifest if isinstance(manifest, dict) else None
                st.world = None
                st.known = None
                st.seen = None
                st.previous_cells = None
                features = payload.get("features") if isinstance(payload.get("features"), dict) else {}
                st.chat_available = features.get("chat") is True
                if features.get("compact") == COMPACT_FORMAT and st.manifest is not None:
                    self.sense_receiver = SenseReceiver(st.manifest)
                st.leaderboard = None
                st.chat_messages = []
                st.chat_session += 1
                st.chat_pending = None
                st.chat_error = None
                st.chat_last_result = None
                st.orders.reset()
                st.orders.set_mode(features.get("game_mode"))
                st.player_name = payload.get("player_name", st.player_name)
                st.player_color = payload.get("player_color", default_color(st.player_id))
                st.players = {
                    int(p["player_id"]): {"name": p["name"], "color": p["color"]}
                    for p in payload.get("players", [])
                }
                st.players.setdefault(st.player_id, {"name": st.player_name, "color": st.player_color})
            st.add_log(f"加入成功，玩家 id={payload['player_id']}，{MODE_LOG[st.orders.mode]}")
        elif mtype == "world_snapshot":
            arrays = {k: v for k, v in payload["arrays"].items()}
            import numpy as np
            from celltide.shared.protocol import b64_to_array
            decoded = {k: b64_to_array(v) for k, v in arrays.items()}
            with st.lock:
                st.visual_events = []
                st.organism_stats = payload.get("organisms", {})
                st.world = WorldArrays.from_dict(
                    decoded, decoded["owner"].shape[1], decoded["owner"].shape[0])
                st.tick = payload["tick"]
                st.next_map()
        elif mtype == "sense_batch":
            local = payload.pop("local_observation", None)
            if local is not None:
                with st.lock:
                    manifest = st.manifest
                if manifest is not None:
                    payload["observation"] = expand_observation(local, manifest)
            await self.on_sense(payload)
        elif mtype == "observation":
            await self.on_observation(payload)
        elif mtype == "world_delta":
            with st.lock:
                if st.world is not None:
                    apply_delta(st.world, payload["changes"])
                    for field, value in payload.get("environment", {}).items():
                        setattr(st.world, field, value.copy())
                    st.tick = payload["tick"]
                    st.organism_stats.update(payload.get("organism_updates", {}))
                    for key in payload.get("organism_removed", []):
                        st.organism_stats.pop(key, None)
                    self.add_visual_events(payload.get("visual_events", []))
                    st.next_map()
        elif mtype == "leaderboard":
            board = read_leaderboard(payload)
            if board is not None:
                with st.lock:
                    st.leaderboard = board
        elif mtype in ("chat_history", "chat_message"):
            messages = payload.get("messages", []) if mtype == "chat_history" else [payload]
            if isinstance(messages, list):
                with st.lock:
                    by_id = {m["id"]: m for m in st.chat_messages}
                    for message in messages[-CHAT_HISTORY_LIMIT:]:
                        if (not isinstance(message, dict) or type(message.get("id")) is not int
                                or message["id"] < 1 or not isinstance(message.get("name"), str)
                                or not isinstance(message.get("text"), str)):
                            continue
                        by_id[message["id"]] = message
                        if (message.get("player_id") == st.player_id
                                and message.get("request_id") == st.chat_pending):
                            st.chat_last_result = {"request_id": st.chat_pending, "error": None}
                            st.chat_pending = None
                            st.chat_error = None
                    st.chat_messages = sorted(by_id.values(), key=lambda m: m["id"])[-CHAT_HISTORY_LIMIT:]
        elif mtype == "chat_error":
            with st.lock:
                if st.chat_pending is not None and payload.get("request_id") == st.chat_pending:
                    st.chat_error = str(payload.get("message", "消息发送失败"))
                    st.chat_last_result = {"request_id": st.chat_pending, "error": st.chat_error}
                    st.chat_pending = None
        elif mtype == "player_joined":
            with st.lock:
                pid = payload["player_id"]
                st.players[pid] = {"name": payload["species_name"],
                                   "color": payload.get("color", default_color(pid))}
            st.add_log(f"玩家 {payload['species_name']} 加入")
        elif mtype == "player_updated":
            with st.lock:
                pid = payload["player_id"]
                st.players[pid] = {"name": payload["name"], "color": payload["color"]}
                if pid == st.player_id:
                    st.player_name = payload["name"]
                    st.player_color = payload["color"]
                    if st.profile_pending == payload.get("request_id"):
                        st.profile_pending = None
                        st.profile_error = None
            st.add_log(f"玩家资料已更新：{payload['name']}")
        elif mtype == "player_left":
            with st.lock:
                st.players.pop(payload["player_id"], None)
            st.add_log(f"玩家 #{payload['player_id']} 离开，细胞死亡 "
                       f"({payload.get('reason', '')})")
            if payload["player_id"] == st.player_id:
                await self.taken_for_gone()
        elif mtype == "error":
            if payload.get("code") == "profile_error":
                with st.lock:
                    if st.profile_pending == payload.get("request_id"):
                        st.profile_pending = None
                        st.profile_error = payload.get("message", "资料更新失败")
            st.add_log(f"服务端错误: {payload.get('message')}")

    async def taken_for_gone(self):
        """The server sends this species nothing more: do not go on showing its last state as live."""
        st = self.state
        with st.lock:
            st.connection_error = "服务器很久没有收到行动，判定本物种掉线，细胞已全部死亡；请重新连接"
        st.add_log(st.connection_error)
        if st.ws is not None:
            await st.ws.close()

    async def send_chat(self, text, request_id):
        st = self.state
        with st.lock:
            ws = st.ws
            available = st.connected and st.chat_available
        if ws is None or not available:
            raise ConnectionError("当前服务器未连接或不支持聊天")
        await ws.send(encode_msg("chat_send", text=text, request_id=request_id))
        def expire():
            with st.lock:
                if st.chat_pending == request_id:
                    st.chat_error = "服务器未确认消息，请检查连接"
                    st.chat_last_result = {"request_id": st.chat_pending, "error": st.chat_error}
                    st.chat_pending = None
        asyncio.get_running_loop().call_later(5, expire)

    async def update_profile(self, name, color, request_id):
        st = self.state
        with st.lock:
            ws = st.ws
        if ws is None:
            raise ConnectionError("服务器尚未连接")
        await ws.send(encode_msg("update_profile", name=name, color=color, request_id=request_id))
        def expire():
            with st.lock:
                if st.profile_pending == request_id:
                    st.profile_pending = None
                    st.profile_error = "服务器未确认资料更新，请检查服务器版本或连接"
        asyncio.get_running_loop().call_later(5, expire)

    async def on_observation(self, observation, compact=False):
        """Observation v2: refresh the perceived map, run rules, answer in v2."""
        st = self.state
        with st.lock:
            manifest = st.manifest
            pid = st.player_id
        if manifest is None or is_legacy(manifest):
            st.add_log("服务端发送了观察 v2，但未声明非 legacy 世界清单，已忽略")
            return
        world = manifest["world"]
        try:
            expanded = expand_observation(observation, manifest)
            view = observation_to_world(observation, pid, world["width"], world["height"])
        except (KeyError, ValueError, IndexError) as exc:
            st.add_log(f"无法解析服务端观察: {exc}")
            return
        with st.lock:
            if st.known is None or (st.known.w, st.known.h) != (view.w, view.h):
                st.known = WorldArrays(view.w, view.h)
                st.seen = np.zeros((view.h, view.w), dtype=np.uint8)
            remember(st.known, st.seen, view, observation, pid)
            events = visual_events(st.previous_cells, observation, pid)
            st.previous_cells = observation["cells"]
            self.add_visual_events(events)
            st.world = view
            st.tick = observation["tick"]
            st.next_map()
        await self.on_sense(to_legacy_batch(expanded), expanded, compact)

    def answer(self, tick, intentions, observation, compact):
        """The message with a tick's intentions, in the form its observation came in."""
        message = self.sense_receiver.answer(intentions) if compact else None
        if message is not None:
            return message
        if observation is None:
            return encode_msg("intentions", tick=tick, data=intentions)
        return encode_msg("intentions", tick=tick, format=2, data=intentions_to_v2(intentions, observation))

    async def ask_program(self, batch):
        """The program's turn, empty when it is not ready in time."""
        round_trip = getattr(self.state.ws, "latency", 0.0)
        turn = await self.turns.decide(batch, thinking_seconds(self.window_ms, round_trip) - self.inbox.age)
        line = self.faults.note(turn.error)
        if line is not None:
            self.state.add_log(line)
        return turn

    async def on_sense(self, batch, observation=None, compact=False):
        st = self.state
        n = len(batch["cells"])
        with st.lock:
            st.last_sense_tick = batch["tick"]
            st.last_sense_cells = n
            st.constraints = dict(batch.get("constraints") or {})
        if self.inbox.has_newer_observation:
            return                 # the server no longer takes an answer to this one
        manual = not self.executor.ns or st.orders.paused
        if manual:
            # No program (or paused): an empty answer still counts as a heartbeat,
            # and the order book adds orders plus the eating reflex below.
            intentions = np.empty((0,), dtype=INTENTION_DTYPE)
            error, exec_ms = self.executor.last_error, self.executor.last_duration_ms
        else:
            intentions, error, exec_ms = await self.ask_program(batch)
        try:
            intentions = await asyncio.to_thread(st.orders.apply, batch, intentions, manual)
        except Exception as exc:  # noqa: BLE001 - a broken order must not stop the species
            st.add_log(f"指令执行出错，本刻按程序行动：{exc}")
        with st.lock:
            st.last_exec_ms = exec_ms
            st.last_exec_error = error
        message = self.answer(batch["tick"], intentions, observation, compact)
        if st.ws is not None:
            try:
                await st.ws.send(message)
            except Exception:
                pass
        # flush a pending rule submission right after the tick's work
        pending = st.take_pending_submit()
        if pending is not None and st.ws is not None:
            source, species_name = pending
            try:
                await st.ws.send(encode_msg(
                    "submit_rules", species_name=species_name))
                st.add_log(f"已提交规则 ({species_name})")
            except Exception:
                pass

    async def submit_rules_now(self, source, species_name):
        st = self.state
        if st.ws is None:
            st.queue_submit(source, species_name)
            return False
        await st.ws.send(encode_msg("submit_rules", species_name=species_name))
        return True
