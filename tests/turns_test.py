"""The client answers every tick in time, whatever the species program does."""
import asyncio
import socket
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from celltide.client.executor import RuleExecutor
from celltide.client.external_agent import ExternalAgentExecutor
from celltide.client.net import ClientState, GameClient
from celltide.client.turns import FAULT_TICKS, FaultLog, Inbox, Turns, thinking_seconds
from celltide.shared.models import INTENTION_DTYPE
from celltide.shared.protocol import decode_msg, encode_msg

WINDOW_MS = 200


class Program:
    """Takes a set time to decide; its actions say for which tick they are."""

    def __init__(self, *seconds):
        self.seconds, self.ns = list(seconds), {"on": True}
        self.last_error, self.last_duration_ms, self.asked = None, 1.0, []

    async def run(self, batch):
        self.asked.append(batch["tick"])
        await asyncio.sleep(self.seconds.pop(0) if self.seconds else 0)
        actions = np.zeros(1, dtype=INTENTION_DTYPE)
        actions["param"] = batch["tick"]
        return actions


class Socket:
    latency = 0.0

    def __init__(self, messages=()):
        self.messages, self.sent, self.closed = messages, [], False

    async def send(self, message):
        self.sent.append(decode_msg(message))

    async def close(self):
        self.closed = True

    async def __aiter__(self):
        for message in self.messages:
            yield message


def sense(tick):
    return {"tick": tick, "cells": np.zeros((1, 5), np.int32), "neighborhood": np.zeros((1, 9, 4), np.int32),
            "env": np.zeros((1, 4), np.float32), "constraints": {}}


def params(actions):
    return [int(value) for value in actions["param"]]


async def test_a_late_result_is_never_used():
    program = Program(.25)
    turns = Turns(program)
    turn = await turns.decide(sense(1), .1)
    assert params(turn.actions) == [] and "没有及时响应" in turn.error and turn.ms >= 90
    turn = await turns.decide(sense(2), .1)              # still busy with tick 1: not asked again
    assert params(turn.actions) == [] and turn.error and program.asked == [1]
    turn = await turns.decide(sense(3), .1)              # it finishes tick 1 during this one
    assert params(turn.actions) == [3] and turn.error is None and program.asked == [1, 3]


async def test_no_time_left_means_no_question():
    program = Program()
    turn = await Turns(program).decide(sense(1), 0)
    assert params(turn.actions) == [] and turn.error and program.asked == []


async def test_errors_of_the_program_are_passed_on():
    program = Program()
    program.last_error = "规则出错: x"
    turn = await Turns(program).decide(sense(1), 1)
    assert turn.error == "规则出错: x" and turn.ms == 1.0


def test_the_time_to_think_leaves_room_for_the_rest():
    normal, fast = thinking_seconds(833, 0), thinking_seconds(416, 0)
    assert .5 < normal < .7 and .3 < fast < .35
    assert thinking_seconds(833, .1) < normal, "the way to the server and back takes some of it"
    assert 0 < thinking_seconds(416, 5) < .1
    for damaged in (None, "833", 0, -5, True, float("nan")):
        assert thinking_seconds(damaged, 0) == normal


def test_only_lasting_trouble_is_logged():
    faults = FaultLog()
    assert [faults.note(error) for error in ("a", None, "a", "b", None)] == [None] * 5
    lines = [faults.note("本地服务没有响应") for _ in range(FAULT_TICKS + 5)]
    assert [i for i, line in enumerate(lines) if line] == [FAULT_TICKS - 1] and "本地服务没有响应" in lines[FAULT_TICKS - 1]
    assert "恢复" in faults.note(None) and faults.note(None) is None


async def test_an_observation_is_old_once_a_newer_one_waits():
    messages = [encode_msg("sense_batch", tick=1), encode_msg("chat_message", text="sense_batch"), b"\x03abc", b"\x02abc"]
    inbox, newer = Inbox(), []
    await inbox.fill(Socket(messages))
    while (raw := await inbox.next()) is not None:
        newer.append((raw, inbox.has_newer_observation))
    assert newer == [(messages[0], True), (messages[1], True), (messages[2], False), (messages[3], False)]


async def play(messages, program):
    state = ClientState()
    game, state.ws = GameClient(state, program), Socket(messages)
    started = time.monotonic()
    try:
        await game.listen(state.ws)
    finally:
        state.orders.close()
    return state, time.monotonic() - started


def welcome(**extra):
    return encode_msg("welcome", player_id=1, intention_window_ms=WINDOW_MS, players=[], **extra)


async def test_a_backlog_is_skipped():
    program = Program(5)
    messages = [welcome(), *(encode_msg("sense_batch", **sense(tick)) for tick in range(1, 13))]
    state, seconds = await play(messages, program)
    assert program.asked == [12] and state.last_sense_tick == 12
    assert [payload["tick"] for kind, payload in state.ws.sent if kind == "intentions"] == [12]
    assert seconds < 3 * WINDOW_MS / 1000, seconds
    assert state.last_exec_error


async def test_a_species_taken_for_gone_ends_the_session():
    left = [encode_msg("player_left", player_id=pid, reason="timeout") for pid in (2, 1)]
    state, _ = await play([welcome(), left[0]], Program())
    assert not state.ws.closed and state.connection_error is None
    state, _ = await play([welcome(), *left], Program())
    assert state.ws.closed and "掉线" in state.connection_error


async def test_a_dead_service_is_named():
    with socket.socket() as taken:        # bound but not listening
        taken.bind(("127.0.0.1", 0))
        executor = RuleExecutor(timeout=.2)
        try:
            executor.load_service(f"http://127.0.0.1:{taken.getsockname()[1]}/decide")
            batch = {**sense(1), "observation": None}
            assert len(await executor.run(batch)) == 0
            assert "本地服务没有响应" in executor.last_error, executor.last_error
            turn = await Turns(executor).decide(batch, .001)
            assert "本地服务没有响应" in turn.error
            await asyncio.sleep(.5)
        finally:
            executor.close()


async def test_slow_rules_and_agents_do_not_delay_the_answer():
    rules = RuleExecutor(timeout=.3)
    rules.load("import time\ndef decide(cells, neighborhood, env, constraints, tick):\n    time.sleep(60)")
    agent = ExternalAgentExecutor([sys.executable, "-c", "import time; time.sleep(60)"], timeout=.3)
    for executor in (rules, agent):
        turns = Turns(executor)
        try:
            for tick in range(1, 9):
                started = time.monotonic()
                turn = await turns.decide({**sense(tick), "observation": None}, .1)
                assert len(turn.actions) == 0 and "超时" in turn.error
                assert time.monotonic() - started < .3
        finally:
            executor.close()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            if asyncio.iscoroutinefunction(test):
                asyncio.run(test())
            else:
                test()
    print("TURNS TEST PASSED")
