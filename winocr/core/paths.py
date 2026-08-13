# -*- coding: utf-8 -*-
"""路径解析 — 全应用唯一的「文件在哪」真相来源。

WinOCR2.0 的问题：每个模块各自用 os.path.dirname(os.path.abspath(__file__)) 往上拼，
换个目录结构就全线崩。3.0 把所有路径集中在这里，其余模块只调用函数。

支持两种部署形态：
  - 便携模式：项目根存在 config.toml → 配置与数据都放项目内（U 盘可带走）
  - 常规模式：配置放 ~/.winocr/（跨版本升级不丢设置）
环境变量 WINOCR_HOME 可强制指定数据目录。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List

_PKG_DIR = Path(__file__).resolve().parent.parent          # <root>/winocr
_PROJECT_ROOT = _PKG_DIR.parent                            # <root>


def package_dir() -> Path:
    """winocr 包所在目录。"""
    return _PKG_DIR


def project_root() -> Path:
    """项目根目录（含 main.py / models / vendor）。"""
    return _PROJECT_ROOT


def is_portable() -> bool:
    """项目根存在 config.toml 即视为便携模式。"""
    return (_PROJECT_ROOT / "config.toml").is_file()


def user_dir() -> Path:
    """用户数据目录（配置、历史、下载的模型）。"""
    env = os.environ.get("WINOCR_HOME")
    p = Path(env) if env else (_PROJECT_ROOT if is_portable() else Path.home() / ".winocr")
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return p


def config_path() -> Path:
    """配置文件路径（便携优先）。"""
    portable = _PROJECT_ROOT / "config.toml"
    if portable.is_file():
        return portable
    return user_dir() / "config.toml"


def history_path() -> Path:
    return user_dir() / "history.json"


def ocr_model_dir() -> Path:
    """内置 PP-OCRv6 模型目录。"""
    return _PROJECT_ROOT / "models" / "v6_tiny"


def argos_search_dirs() -> List[Path]:
    """Argos 离线翻译模型包的搜索顺序（先找到先用）。

    顺序设计：环境变量 > 用户目录 > 项目内 vendor > argos-translate 官方默认位置。
    这样「下载一次，多版本共用」与「项目自带、拷走即用」两种诉求都能满足。
    """
    dirs: List[Path] = []
    env = os.environ.get("ARGOS_PACKAGES_DIR")
    if env:
        dirs.append(Path(env))
    dirs.append(user_dir() / "models" / "argos")
    dirs.append(_PROJECT_ROOT / "vendor" / "argos_packages")
    dirs.append(Path.home() / ".local" / "share" / "argos-translate" / "packages")
    return dirs


def argos_install_dir() -> Path:
    """下载器写入位置（项目内 vendor 优先，保证「拷走即用」）。"""
    d = _PROJECT_ROOT / "vendor" / "argos_packages"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = user_dir() / "models" / "argos"
        d.mkdir(parents=True, exist_ok=True)
    return d


def plugins_dir() -> Path:
    """第三方插件目录（用户可丢 .py 进去扩展任意一轴）。"""
    d = _PROJECT_ROOT / "plugins"
    return d
