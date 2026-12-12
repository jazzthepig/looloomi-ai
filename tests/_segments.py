"""一个 AST 节点对应的那段源码 —— `ast.get_source_segment` 的同一算法,行表每份源码只切一次。

S-984(2026-12-09)。标准库那个函数每调用一次都把**整份源码**重新切成行(纯 Python 逐字符循环)。
对一个 44 万字符的 `main.py` 里的几千个调用节点各取一次,就是几千次 × 44 万。量到的:

    tests/test_cg_call_sites.py          66.4 秒(八个测试各把仓库扫一遍,一遍 8 秒)
    tests/test_cg_single_live_path.py    41.5 秒
    tests/test_cg_global_single_path.py   7.2 秒

三个文件合计 115 秒,占 preflight 的 9%。判据一个字没动,换掉的只是取那段源码的办法。
逐个对拍过:`src/` 下 2,316 个文件、152,766 个调用节点与标准库零差异;整仓扫描结果 41 个调用点逐项相同。
常驻的对拍在 `tests/test_cg_call_sites.py::test_快的切片和标准库的逐个相等`。

不是测试文件(名字不以 test_ 开头),pytest 不收集它。
"""
from __future__ import annotations

import ast
import re

# 按 \n / \r\n / \r 切行并保留行尾 —— 和解析器数行号的办法一致。
# `str.splitlines` 不行:它在换页符、U+2028 等字符上也切,行号会和 AST 的对不上。
_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")


def split_lines(text: str) -> list[str]:
    return _LINE_RE.findall(text)


class Segments:
    """`Segments(text)(node)` == `ast.get_source_segment(text, node)`。列偏移是 UTF-8 字节,中文行照样对。"""

    def __init__(self, text: str):
        self._lines = split_lines(text)

    def __call__(self, node: ast.AST) -> str | None:
        end_lineno = getattr(node, "end_lineno", None)
        end_col = getattr(node, "end_col_offset", None)
        if end_lineno is None or end_col is None:
            return None
        lineno, col = node.lineno - 1, node.col_offset
        end_lineno -= 1
        lines = self._lines
        if end_lineno == lineno:
            return lines[lineno].encode()[col:end_col].decode()
        first = lines[lineno].encode()[col:].decode()
        last = lines[end_lineno].encode()[:end_col].decode()
        return "".join([first, *lines[lineno + 1:end_lineno], last])
