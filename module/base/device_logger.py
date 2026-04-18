"""
设备感知的日志记录器（向后兼容包装器）
实际日志输出由 unified_logger 统一处理
"""
import threading
from module.base.unified_logger import (
    get_unified_logger,
    set_thread_context,
    log_context,
)

# 线程本地存储（向后兼容）
_thread_local = threading.local()

# 获取统一日志实例
_unified_logger = get_unified_logger()


class DeviceLogger:
    """设备/账户日志记录器（包装器）

    保持原有接口不变，内部使用 unified_logger 输出
    """

    def __init__(self, device_id, account_id=None, task_id=None):
        self.device_id = device_id
        # 处理账户ID
        if account_id is not None:
            self.account_id = account_id
        elif task_id is not None:
            self.account_id = task_id
        else:
            self.account_id = None

    def info(self, message):
        """记录信息级别日志"""
        with log_context(device_id=self.device_id, account_id=self.account_id):
            _unified_logger.info(message)

    def error(self, message):
        """记录错误级别日志"""
        with log_context(device_id=self.device_id, account_id=self.account_id):
            _unified_logger.error(message)

    def warning(self, message):
        """记录警告级别日志"""
        with log_context(device_id=self.device_id, account_id=self.account_id):
            _unified_logger.warning(message)

    def debug(self, message):
        """记录调试级别日志"""
        with log_context(device_id=self.device_id, account_id=self.account_id):
            _unified_logger.debug(message)

    def flush(self):
        """刷新缓冲区（已废弃，无操作）"""
        pass


def get_device_logger(account_id=None, task_id=None):
    """获取设备日志记录器（向后兼容）

    Args:
        account_id: 账户ID（优先使用）
        task_id: 任务ID（兼容旧代码）

    Returns:
        DeviceLogger: 设备日志记录器
    """
    try:
        # 尝试获取当前设备ID
        try:
            from module.base.method.adb import get_current_adb_device
            device_id = get_current_adb_device()
            if not device_id:
                device_id = "unknown"
        except:
            device_id = "unknown"

        # 处理账户ID
        if account_id is not None:
            actual_account_id = account_id
        elif task_id is not None:
            actual_account_id = task_id
        else:
            actual_account_id = None

        # 创建缓存键
        if actual_account_id is not None:
            cache_key = f"account_{actual_account_id}"
        else:
            cache_key = device_id

        # 使用线程本地缓存
        if not hasattr(_thread_local, 'loggers'):
            _thread_local.loggers = {}

        if cache_key not in _thread_local.loggers:
            _thread_local.loggers[cache_key] = DeviceLogger(
                device_id, account_id=actual_account_id
            )

        return _thread_local.loggers[cache_key]

    except Exception as e:
        print(f"获取设备日志记录器失败: {e}")
        # 返回默认记录器
        if account_id is not None:
            fallback_account_id = account_id
        elif task_id is not None:
            fallback_account_id = task_id
        else:
            fallback_account_id = None
        return DeviceLogger("unknown", account_id=fallback_account_id)


def log_device_info(message, level="INFO", account_id=None, task_id=None):
    """便捷函数：记录设备日志信息（向后兼容）"""
    logger = get_device_logger(account_id=account_id, task_id=task_id)
    if level == "INFO":
        logger.info(message)
    elif level == "ERROR":
        logger.error(message)
    elif level == "WARNING":
        logger.warning(message)
    elif level == "DEBUG":
        logger.debug(message)
