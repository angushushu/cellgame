"""主动推理物种：每个个体（entity）各有一份对环境的信念，按期望自由能选择动作。

用法（在项目目录里）：
    venv\\Scripts\\python.exe -m client.main --rules examples\\active_inference\\rules.py
或者把本文件的内容贴进物种实验室的“编程 IDE”，点“启用代码”。说明见同目录的 README_zh.md。
"""
from celltide.examples.active_inference.model import MODEL_FILE, load
from celltide.examples.active_inference.species import AIFSpecies
from celltide.examples.rl_species.scene import scene_from_observation

PLAYER_API_VERSION = 1
SPECIES = AIFSpecies(load(MODEL_FILE))     # 信念在这个对象里，随规则进程一起结束


def decide(cells, neighborhood, env, constraints, tick, observation=None):
    if observation is None:
        raise ValueError("这个服务器没有提供个体编号，无法为每个个体保存信念")
    return SPECIES.decide(scene_from_observation(observation)).rows
