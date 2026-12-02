"""命令行界面辅助：颜色与输入解析。"""

from __future__ import annotations

import os
import sys

RESET = '\033[0m'
RED = '\033[31m'
GREEN = '\033[32m'
YELLOW = '\033[33m'
BLUE = '\033[34m'
CYAN = '\033[36m'
BOLD = '\033[1m'
DIM = '\033[2m'


def _supports_color() -> bool:
    if os.environ.get('NO_COLOR'):
        return False
    return sys.stdout.isatty()


def colorize(text: str, color: str) -> str:
    if not _supports_color():
        return text
    return f'{color}{text}{RESET}'


def title(text: str) -> str:
    return colorize(text, BOLD + CYAN)


def ok(text: str) -> str:
    return colorize(text, GREEN)


def warn(text: str) -> str:
    return colorize(text, YELLOW)


def error(text: str) -> str:
    return colorize(text, RED)


def dim(text: str) -> str:
    return colorize(text, DIM)


def clear_screen() -> None:
    if sys.stdout.isatty() and os.environ.get('TERM'):
        os.system('cls' if os.name == 'nt' else 'clear')


def parse_selection(raw: str, total: int) -> list[int] | None:
    """解析 1,3,5 / 1-3 / a 这类选择，返回 0 基索引列表。

    返回 None 表示输入非法；返回全部索引表示全选。
    """
    text = (raw or '').strip().lower()
    if not text:
        return None
    if text in {'a', 'all', '全部', '*'}:
        return list(range(total))

    indexes: list[int] = []
    for chunk in text.replace('，', ',').split(','):
        chunk = chunk.strip()
        if not chunk:
            continue
        if '-' in chunk or '~' in chunk:
            parts = chunk.replace('~', '-').split('-', 1)
            if not parts[0].isdigit() or not parts[1].isdigit():
                return None
            start, end = int(parts[0]), int(parts[1])
            if start > end:
                start, end = end, start
            candidates = range(start, end + 1)
        elif chunk.isdigit():
            candidates = [int(chunk)]
        else:
            return None
        for number in candidates:
            if number < 1 or number > total:
                return None
            if number - 1 not in indexes:
                indexes.append(number - 1)
    return indexes or None


def ask(prompt: str) -> str:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit(0)
