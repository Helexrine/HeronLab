"""Example cards for trying the knowledge map: p-block chemistry and a little calculus."""
from __future__ import annotations

from typing import Any


def _card(
    title: str,
    body: str = "",
    aliases: tuple[str, ...] = (),
    related: dict[str, list[str]] | None = None,
    **branches: list[str],
) -> dict[str, Any]:
    return {
        "title": title,
        "body": body,
        "aliases": list(aliases),
        "branches": branches,
        "related": related or {},
    }


SAMPLE_CARDS: list[dict[str, Any]] = [
    _card(
        "氮族",
        aliases=("第 15 族",),
        特性=["氮族的价电子构型", "氮族的氧化态", "氮族的金属性递变", "惰性电子对效应", "氮族氢化物的碱性"],
        元素=["氮", "磷", "砷", "锑", "铋"],
    ),
    _card("氮族的价电子构型", r"价电子构型都是 $ns^2np^3$，p 轨道半充满。"),
    _card("氮族的氧化态", "常见氧化态为 $-3$、$+3$ 和 $+5$。\n\n从上到下，$+5$ 的稳定性总体下降，到铋时以 $+3$ 最稳定。"),
    _card("氮族的金属性递变", "从上到下金属性增强：\n\n- 氮、磷：非金属\n- 砷、锑：类金属\n- 铋：金属"),
    _card("惰性电子对效应", r"较重的 p 区元素中，$ns^2$ 电子对不易参与成键，因此比族价低 2 的氧化态更稳定。" "\n\n例如 $+5$ 价的铋是强氧化剂。"),
    _card("氮族氢化物的碱性", r"碱性从上到下减弱：" "\n\n" r"$$\mathrm{NH_3 > PH_3 > AsH_3}$$"),
    _card("氮", aliases=("N", "Nitrogen"), 特性=["氮气的稳定性", "氮气的工业制法"], 经典化合物=["氨", "硝酸"]),
    _card("氮气的稳定性", r"$\mathrm{N_2}$ 分子中有氮氮三键，键能约 $945\ \mathrm{kJ\,mol^{-1}}$，所以常温下很不活泼。"),
    _card("氮气的工业制法", "由液态空气分馏得到。氮的沸点比氧低，先从液态空气中蒸出。"),
    _card(
        "氨",
        "工业上用哈伯法合成：\n\n"
        r"$$\mathrm{N_2 + 3H_2 \rightleftharpoons 2NH_3}\qquad \Delta H < 0$$"
        "\n\n正反应放热且气体分子数减少，所以加压有利于提高平衡产率；温度则要兼顾产率与速率。",
        aliases=("NH3", "Ammonia"),
        related={"相关": ["氮族氢化物的碱性"]},
    ),
    _card(
        "硝酸",
        "工业上用奥斯特瓦尔德法：\n\n1. 氨催化氧化成 $\\mathrm{NO}$\n"
        "2. $\\mathrm{NO}$ 与氧气生成 $\\mathrm{NO_2}$\n3. $\\mathrm{NO_2}$ 与水、氧气作用得到硝酸",
        aliases=("HNO3", "Nitric acid"),
        related={"相关": ["氨"]},
    ),
    _card("磷", aliases=("P", "Phosphorus"), 特性=["磷的同素异形体"], 经典化合物=["PCl₃", "PCl₅"]),
    _card("磷的同素异形体", "常见的有白磷、红磷和黑磷。\n\n白磷由 $\\mathrm{P_4}$ 四面体分子构成，最活泼，在空气中可自燃，通常保存在水中。"),
    _card("砷", "类金属。常温下最稳定的同素异形体是灰砷。", ("As", "Arsenic")),
    _card("锑", "类金属，银白色，质脆。", ("Sb", "Antimony")),
    _card("铋", "金属，$+3$ 是最稳定的氧化态。", ("Bi", "Bismuth")),
    _card(
        "PCl₃",
        "无色液体，分子为三角锥形。遇水剧烈水解：\n\n"
        r"$$\mathrm{PCl_3 + 3H_2O \rightarrow H_3PO_3 + 3HCl}$$",
        ("三氯化磷", "Phosphorus trichloride"),
    ),
    _card(
        "PCl₅",
        "固态时由 $\\mathrm{[PCl_4]^+}$ 和 $\\mathrm{[PCl_6]^-}$ 构成，气态分子为三角双锥形。受热分解：\n\n"
        r"$$\mathrm{PCl_5 \rightleftharpoons PCl_3 + Cl_2}$$",
        ("五氯化磷", "Phosphorus pentachloride"),
    ),
    _card("卤素", aliases=("第 17 族",), 特性=["卤素的氧化性递变"], 元素=["氟", "氯", "溴", "碘"]),
    _card("卤素的氧化性递变", r"单质的氧化性从上到下减弱：" "\n\n" r"$$\mathrm{F_2 > Cl_2 > Br_2 > I_2}$$"),
    _card("氟", "电负性最大的元素，单质是淡黄色气体。", ("F", "Fluorine")),
    _card("氯", aliases=("Cl", "Chlorine"), 特性=["氯气的性质"], 经典化合物=["PCl₃", "PCl₅"]),
    _card("氯气的性质", "常温下是黄绿色气体，有毒。\n\n与水反应：\n\n" r"$$\mathrm{Cl_2 + H_2O \rightleftharpoons HCl + HClO}$$"),
    _card("溴", "常温下是深红棕色液体，易挥发。", ("Br", "Bromine")),
    _card("碘", "常温下是紫黑色固体，受热易升华。", ("I", "Iodine")),
    _card("微积分", aliases=("Calculus",), 核心概念=["极限", "导数", "定积分"], 关键定理=["微积分基本定理"]),
    _card("极限", "自变量趋近某一点时，函数值趋近的值。导数和定积分都用极限定义。", ("Limit",)),
    _card(
        "导数",
        r"$$f'(x)=\lim_{h\to 0}\frac{f(x+h)-f(x)}{h}$$" "\n\n几何意义是曲线在该点切线的斜率。",
        ("Derivative",),
        related={"依赖": ["极限"], "联系": ["微积分基本定理"]},
    ),
    _card(
        "定积分",
        r"$$\int_a^b f(x)\,dx=\lim_{n\to\infty}\sum_{i=1}^{n}f(x_i^*)\,\Delta x$$" "\n\n可以理解为曲线下的有向面积。",
        ("Definite integral",),
        related={"依赖": ["极限"], "联系": ["微积分基本定理"]},
    ),
    _card(
        "微积分基本定理",
        r"若 $f$ 在 $[a,b]$ 上连续，且 $F'=f$，则" "\n\n" r"$$\int_a^b f(x)\,dx=F(b)-F(a)$$" "\n\n它把求导和积分联系起来。",
        ("Fundamental theorem of calculus",),
    ),
]
