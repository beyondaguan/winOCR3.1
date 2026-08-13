# -*- coding: utf-8 -*-
"""全局热键服务（keyboard 库封装）。

不是插件轴，而是一个普通服务：Windows 上实现方式单一，
为它建一整套插件机制属于过度设计。真要换实现（pynput），改这一个文件即可。

相比 2.0 的改进：
  - 注册表与回调映射不再是模块级全局字典，改为实例状态；
  - 注册失败（缺库 / 权限不足 / 热键被占用）逐条降级，不会一个失败全盘不注册；
  - 记录实际注册成功的热键，UI 可以如实展示「哪几个生效了」。
"""
from __future__ import annotations

from typing import Callable, Dict, List

from ..core.event_bus import EventBus, Events

# 动作名 → 配置字段名
ACTIONS = {
    "snap_extract": "截图识别",
    "extract": "剪贴板提取",
    "translate": "翻译",
    "switch_engine": "切换引擎",
    "quit": "退出程序",
}


class HotkeyService:
    def __init__(self, config, bus: EventBus = None) -> None:
        self.config = config                 # HotkeyConfig
        self.bus = bus
        self.registered: Dict[str, str] = {}  # 动作 → 实际生效的组合键
        self.errors: List[str] = []
        self._handlers: Dict[str, Callable] = {}

    @staticmethod
    def backend_available() -> bool:
        try:
            import keyboard  # noqa: F401
            return True
        except Exception:
            return False

    def register(self, handlers: Dict[str, Callable]) -> bool:
        """注册热键。handlers 的键取自 ACTIONS。返回是否至少成功一个。

        退出热键（quit）是「全局闸门」：无论 enabled 开关如何、其余热键是否停用，
        它都始终注册——这是程序的最后逃生口，不能被普通开关关掉（对应需求
        「Ctrl+Shift+Q → 全局闸门，永久存在」）。其余热键照常受 enabled 控制。
        """
        self._handlers = handlers
        self.registered.clear()
        self.errors.clear()

        try:
            import keyboard
        except Exception:
            self.errors.append("未安装 keyboard 库，全局热键不可用（窗口内快捷键仍可用）")
            return False

        # 先无条件注册退出闸门，让它脱离 enabled 的开关。
        quit_handler = handlers.get("quit")
        if quit_handler and getattr(self.config, "quit", ""):
            try:
                keyboard.add_hotkey(self.config.quit, self._wrap("quit", quit_handler))
                self.registered["quit"] = self.config.quit
            except Exception as e:      # 单个失败不影响其余
                self.errors.append(f"{ACTIONS['quit']} ({self.config.quit}): {e}")

        if not getattr(self.config, "enabled", True):
            self.errors.append("其余全局热键已在设置中关闭")
            return bool(self.registered)

        for action, handler in handlers.items():
            if action == "quit":        # 已先行注册，跳过
                continue
            combo = getattr(self.config, action, "")
            if not combo:
                continue
            try:
                keyboard.add_hotkey(combo, self._wrap(action, handler))
                self.registered[action] = combo
            except Exception as e:      # 单个失败不影响其余
                self.errors.append(f"{ACTIONS.get(action, action)} ({combo}): {e}")
        return bool(self.registered)

    def _wrap(self, action: str, handler: Callable) -> Callable:
        def _fire():
            if self.bus is not None:
                self.bus.publish(Events.HOTKEY, action)
            try:
                handler()
            except Exception as e:
                print(f"[热键 {action}] 回调异常: {e}")
        return _fire

    def unregister_all(self) -> None:
        try:
            import keyboard
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.registered.clear()

    def reload(self) -> bool:
        """配置变更后重新注册。"""
        self.unregister_all()
        return self.register(self._handlers)

    def summary(self) -> str:
        if self.registered:
            return " | ".join(f"{ACTIONS.get(a, a)}: {k}"
                              for a, k in self.registered.items())
        return self.errors[0] if self.errors else "未注册"
