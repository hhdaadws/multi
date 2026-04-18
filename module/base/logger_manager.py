# logger_manager.py
"""
日志管理器（向后兼容包装器）
实际日志输出由 unified_logger 统一处理
"""
import logging
import threading

# 导入统一日志模块
from module.base.unified_logger import (
    get_unified_logger,
    get_log_queue,
    shutdown_unified_logger,
    SafeFileHandler,
    QueueHandler,
    set_thread_context,
    clear_thread_context,
    log_context,
)

# ============== 向后兼容导出 ==============

# 获取统一日志实例
logger = get_unified_logger()

# 获取日志队列（用于GUI）
log_queue = get_log_queue()

# 关闭状态标志（向后兼容）
_is_shutting_down = False


def shutdown_logger():
    """安全关闭日志系统（向后兼容）"""
    global _is_shutting_down
    _is_shutting_down = True
    shutdown_unified_logger()


def get_logger():
    """获取logger实例（向后兼容）"""
    return get_unified_logger()

