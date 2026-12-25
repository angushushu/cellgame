"""强化学习物种：每个个体（entity）各有一份跨 tick 的记忆，由训练出的策略网络做决定。

用法（在项目目录里）：
    venv\\Scripts\\python.exe -m client.main --rules examples\\rl_species\\rules.py
或者把本文件的内容贴进物种实验室的“编程 IDE”，点“启用代码”。

奖励、观察特征、动作和记忆的规定见同目录的 README_zh.md。
"""
from celltide.examples.rl_species.network import WEIGHTS_FILE, load
from celltide.examples.rl_species.scene import scene_from_observation
from celltide.examples.rl_species.species import RLSpecies

PLAYER_API_VERSION = 1
SPECIES = RLSpecies(load(WEIGHTS_FILE))     # 记忆在这个对象里，随规则进程一起结束


def decide(cells, neighborhood, env, constraints, tick, observation=None):
    if observation is None:
        raise ValueError("这个服务器没有提供个体编号，无法为每个个体保存记忆")
    return SPECIES.decide(scene_from_observation(observation)).rows
