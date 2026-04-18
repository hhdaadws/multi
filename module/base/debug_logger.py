#!/usr/bin/env python3
"""
分级调试日志系统（向后兼容包装器）
实际日志输出由 unified_logger 统一处理
"""

import time
from enum import Enum
from typing import Optional, Any, Dict, List
from functools import wraps

from module.base.unified_logger import (
    get_unified_logger,
    set_thread_context,
    log_context,
)


class DebugLevel(Enum):
    """调试级别"""
    NONE = 0      # 不输出debug信息
    BASIC = 1     # 基础debug信息
    DETAILED = 2  # 详细debug信息
    VERBOSE = 3   # 详尽debug信息
    TRACE = 4     # 跟踪级debug信息


class DebugLogger:
    """分级调试日志器"""

    def __init__(self, name: str = "DebugLogger", level: DebugLevel = DebugLevel.BASIC):
        self.name = name
        self.level = level
        self._logger = get_unified_logger()
        self.start_time = time.time()
        self.step_counter = 0
        self.context_stack: List[str] = []

    def set_level(self, level: DebugLevel):
        """设置调试级别"""
        self.level = level

    def get_timestamp(self) -> str:
        """获取时间戳"""
        elapsed = time.time() - self.start_time
        return f"[+{elapsed:.3f}s]"

    def get_context(self) -> str:
        """获取上下文信息"""
        if self.context_stack:
            return f"[{' -> '.join(self.context_stack)}]"
        return ""

    def _log(self, level_name: str, message: str):
        """统一日志输出"""
        with log_context(debug_level=level_name):
            self._logger.debug(message)

    def basic(self, message: str, **kwargs):
        """基础级别debug"""
        if self.level.value >= DebugLevel.BASIC.value:
            context = self.get_context()
            timestamp = self.get_timestamp()
            self._log("BASIC", f"{timestamp}{context} {message}")
            if kwargs:
                self._log("BASIC", f"{timestamp}   参数: {kwargs}")

    def detailed(self, message: str, data: Any = None, **kwargs):
        """详细级别debug"""
        if self.level.value >= DebugLevel.DETAILED.value:
            context = self.get_context()
            timestamp = self.get_timestamp()
            self._log("DETAIL", f"{timestamp}{context} {message}")
            if data is not None:
                self._log("DETAIL", f"{timestamp}   数据: {data}")
            if kwargs:
                self._log("DETAIL", f"{timestamp}   参数: {kwargs}")

    def verbose(self, message: str, data: Any = None, stack_trace: bool = False, **kwargs):
        """详尽级别debug"""
        if self.level.value >= DebugLevel.VERBOSE.value:
            context = self.get_context()
            timestamp = self.get_timestamp()
            self._log("VERBOSE", f"{timestamp}{context} {message}")
            if data is not None:
                self._log("VERBOSE", f"{timestamp}   数据: {data}")
            if kwargs:
                self._log("VERBOSE", f"{timestamp}   参数: {kwargs}")
            if stack_trace:
                import traceback
                self._log("VERBOSE", f"{timestamp}   调用栈: {traceback.format_stack()}")

    def trace(self, message: str, variables: Dict = None, **kwargs):
        """跟踪级别debug"""
        if self.level.value >= DebugLevel.TRACE.value:
            context = self.get_context()
            timestamp = self.get_timestamp()
            self.step_counter += 1
            self._log("TRACE", f"{timestamp}[步骤{self.step_counter}]{context} {message}")
            if variables:
                for var_name, var_value in variables.items():
                    self._log("TRACE", f"{timestamp}   {var_name} = {var_value}")
            if kwargs:
                self._log("TRACE", f"{timestamp}   参数: {kwargs}")

    def enter_context(self, context_name: str):
        """进入上下文"""
        self.context_stack.append(context_name)
        if self.level.value >= DebugLevel.DETAILED.value:
            timestamp = self.get_timestamp()
            self._log("CONTEXT", f"{timestamp} 进入: {context_name}")

    def exit_context(self):
        """退出上下文"""
        if self.context_stack:
            context_name = self.context_stack.pop()
            if self.level.value >= DebugLevel.DETAILED.value:
                timestamp = self.get_timestamp()
                self._log("CONTEXT", f"{timestamp} 退出: {context_name}")

    def measure_time(self, message: str = ""):
        """时间测量装饰器"""
        def decorator(func):
            @wraps(func)
            def wrapper(*args, **kwargs):
                if self.level.value >= DebugLevel.DETAILED.value:
                    func_name = func.__name__
                    start_time = time.time()
                    timestamp = self.get_timestamp()
                    self._log("TIMER", f"{timestamp} 开始执行: {func_name} {message}")

                try:
                    result = func(*args, **kwargs)
                    if self.level.value >= DebugLevel.DETAILED.value:
                        elapsed = time.time() - start_time
                        timestamp = self.get_timestamp()
                        self._log("TIMER", f"{timestamp} 完成执行: {func_name} (耗时: {elapsed:.3f}s)")
                    return result
                except Exception as e:
                    if self.level.value >= DebugLevel.BASIC.value:
                        elapsed = time.time() - start_time
                        timestamp = self.get_timestamp()
                        with log_context(debug_level="TIMER"):
                            self._logger.error(f"{timestamp} 执行异常: {func_name} (耗时: {elapsed:.3f}s) - {e}")
                    raise
            return wrapper
        return decorator

    def log_state_transition(self, from_state: str, to_state: str, reason: str = ""):
        """记录状态转换"""
        if self.level.value >= DebugLevel.BASIC.value:
            timestamp = self.get_timestamp()
            context = self.get_context()
            self._log("STATE", f"{timestamp}{context} {from_state} -> {to_state}")
            if reason and self.level.value >= DebugLevel.DETAILED.value:
                self._log("STATE", f"{timestamp}   原因: {reason}")

    def log_adb_command(self, device_id: str, command: str, success: bool, output: str = "", error: str = ""):
        """记录ADB命令执行"""
        if self.level.value >= DebugLevel.DETAILED.value:
            timestamp = self.get_timestamp()
            status = "成功" if success else "失败"
            self._log("ADB", f"{timestamp} [{device_id}] {command} - {status}")

            if self.level.value >= DebugLevel.VERBOSE.value:
                if output:
                    self._log("ADB", f"{timestamp}   输出: {output}")
                if error:
                    self._log("ADB", f"{timestamp}   错误: {error}")

    def log_screenshot_info(self, device_id: str, success: bool, size: Optional[tuple] = None, save_path: str = ""):
        """记录截图信息"""
        if self.level.value >= DebugLevel.DETAILED.value:
            timestamp = self.get_timestamp()
            status = "成功" if success else "失败"
            self._log("SCREENSHOT", f"{timestamp} [{device_id}] 截图{status}")

            if success and self.level.value >= DebugLevel.VERBOSE.value:
                if size:
                    self._log("SCREENSHOT", f"{timestamp}   尺寸: {size[0]}x{size[1]}")
                if save_path:
                    self._log("SCREENSHOT", f"{timestamp}   保存路径: {save_path}")

    def log_ocr_result(self, device_id: str, text: str, confidence: float = 0.0, region: Optional[tuple] = None):
        """记录OCR结果"""
        if self.level.value >= DebugLevel.DETAILED.value:
            timestamp = self.get_timestamp()
            self._log("OCR", f"{timestamp} [{device_id}] 识别文本: '{text}'")

            if self.level.value >= DebugLevel.VERBOSE.value:
                if confidence > 0:
                    self._log("OCR", f"{timestamp}   置信度: {confidence:.2f}")
                if region:
                    self._log("OCR", f"{timestamp}   区域: {region}")


# 全局debug实例
debug_logger = DebugLogger("FangkaDebug", DebugLevel.DETAILED)


def set_debug_level(level: DebugLevel):
    """设置全局debug级别"""
    debug_logger.set_level(level)


def get_debug_logger(name: str = None) -> DebugLogger:
    """获取debug logger"""
    if name:
        return DebugLogger(name, debug_logger.level)
    return debug_logger
