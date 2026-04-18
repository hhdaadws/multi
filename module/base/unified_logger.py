"""
统一日志模块
将所有日志输出整合到单一文件，支持上下文标识（设备、账号）
"""
import logging
import os
import threading
import queue
import atexit
from datetime import datetime


# 全局状态
_unified_logger_instance = None
_instance_lock = threading.Lock()
_is_shutting_down = False

# 线程本地上下文存储
_thread_context = threading.local()


class SafeFileHandler(logging.FileHandler):
    """线程安全的文件处理器，直接操作流以完全控制错误处理"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._lock = threading.RLock()
        self._closed = False

    def emit(self, record):
        """直接写入流，绕过 StreamHandler.emit() 以避免其内部吞掉异常"""
        global _is_shutting_down

        if _is_shutting_down or self._closed:
            return

        with self._lock:
            try:
                if self._closed or _is_shutting_down:
                    return

                self._ensure_stream()
                msg = self.format(record)
                self.stream.write(msg + self.terminator)
                self.stream.flush()

            except (ValueError, OSError):
                # 流已关闭，尝试重新打开并重试一次
                try:
                    self.stream = self._open()
                    self.stream.write(msg + self.terminator)
                    self.stream.flush()
                except Exception:
                    self._closed = True
            except Exception:
                self._closed = True

    def _ensure_stream(self):
        """确保流可用，已关闭则重新打开"""
        if not self.stream or (hasattr(self.stream, 'closed') and self.stream.closed):
            self.stream = self._open()

    def handleError(self, record):
        """覆盖为空操作，防止标准库输出 '--- Logging error ---' 到 stderr"""
        pass

    def close(self):
        """安全地关闭文件处理器"""
        with self._lock:
            if not self._closed:
                self._closed = True
                try:
                    if self.stream and not getattr(self.stream, 'closed', True):
                        self.stream.flush()
                        self.stream.close()
                except Exception:
                    pass
                try:
                    logging.Handler.close(self)
                except Exception:
                    pass


class QueueHandler(logging.Handler):
    """将日志消息放入队列的处理器（用于GUI显示）"""

    def __init__(self, log_queue):
        super().__init__()
        self.log_queue = log_queue

    def emit(self, record):
        try:
            msg = self.format(record)
            self.log_queue.put(msg)
        except:
            pass


class ContextFormatter(logging.Formatter):
    """带上下文的日志格式化器"""

    def format(self, record):
        # 获取线程上下文
        context_parts = []

        # 设备上下文
        device_id = getattr(_thread_context, 'device_id', None)
        if device_id:
            # 提取端口号
            port = device_id.split(':')[-1] if ':' in str(device_id) else device_id
            context_parts.append(f"[D:{port}]")

        # 账号上下文
        account_id = getattr(_thread_context, 'account_id', None)
        if account_id is not None:
            context_parts.append(f"[A:{account_id}]")

        # 调试级别上下文
        debug_level = getattr(_thread_context, 'debug_level', None)
        if debug_level:
            context_parts.append(f"[DBG:{debug_level}]")

        # 构建上下文字符串
        context_str = ''.join(context_parts)
        if context_str:
            context_str += ' '

        # 添加上下文到消息
        original_msg = record.msg
        record.msg = f"{context_str}{original_msg}"

        result = super().format(record)

        # 恢复原始消息
        record.msg = original_msg

        return result


class UnifiedLogger:
    """统一日志管理器（单例）"""

    def __init__(self):
        self._logger = logging.getLogger('UnifiedLogger')
        self._logger.setLevel(logging.DEBUG)
        self._logger.handlers.clear()  # 清除可能存在的旧处理器

        self._log_queue = queue.Queue()
        self._file_handler = None

        self._setup_handlers()

        # 注册退出清理
        atexit.register(self.shutdown)

    def _setup_handlers(self):
        """设置日志处理器"""
        # 创建 log 目录
        if not os.path.exists('log'):
            os.makedirs('log')

        # 创建日志文件名
        log_filename = datetime.now().strftime('log/%Y-%m-%d_%H-%M-%S.txt')

        # 创建格式化器
        formatter = ContextFormatter('[%(asctime)s] [%(levelname)s] %(message)s',
                                     datefmt='%Y-%m-%d %H:%M:%S')

        # 文件处理器
        try:
            self._file_handler = SafeFileHandler(log_filename, encoding='utf-8')
            self._file_handler.setLevel(logging.DEBUG)
            self._file_handler.setFormatter(formatter)
            self._logger.addHandler(self._file_handler)
        except Exception as e:
            print(f"Warning: Could not create log file handler: {e}")
            self._file_handler = None

        # 队列处理器（用于GUI）
        queue_handler = QueueHandler(self._log_queue)
        queue_handler.setLevel(logging.DEBUG)
        queue_handler.setFormatter(formatter)
        self._logger.addHandler(queue_handler)

    @property
    def log_queue(self):
        """获取日志队列（用于GUI）"""
        return self._log_queue

    def debug(self, msg, *args, **kwargs):
        self._logger.debug(msg, *args, **kwargs)

    def info(self, msg, *args, **kwargs):
        self._logger.info(msg, *args, **kwargs)

    def warning(self, msg, *args, **kwargs):
        self._logger.warning(msg, *args, **kwargs)

    def error(self, msg, *args, **kwargs):
        self._logger.error(msg, *args, **kwargs)

    def critical(self, msg, *args, **kwargs):
        self._logger.critical(msg, *args, **kwargs)

    def exception(self, msg, *args, **kwargs):
        self._logger.exception(msg, *args, **kwargs)

    def setLevel(self, level):
        self._logger.setLevel(level)

    def addHandler(self, handler):
        self._logger.addHandler(handler)

    def removeHandler(self, handler):
        self._logger.removeHandler(handler)

    @property
    def handlers(self):
        return self._logger.handlers

    def isEnabledFor(self, level):
        """检查是否启用了指定的日志级别"""
        return self._logger.isEnabledFor(level)

    def shutdown(self):
        """安全关闭日志系统"""
        global _is_shutting_down
        _is_shutting_down = True

        if self._file_handler:
            try:
                self._logger.removeHandler(self._file_handler)
                self._file_handler.close()  # close() 内部获取锁，线程安全
            except Exception:
                pass
            finally:
                self._file_handler = None

        # 清空队列
        try:
            while not self._log_queue.empty():
                self._log_queue.get_nowait()
        except Exception:
            pass


# ============== 上下文管理 ==============

def set_thread_context(device_id=None, account_id=None, debug_level=None):
    """设置当前线程的日志上下文"""
    if device_id is not None:
        _thread_context.device_id = device_id
    if account_id is not None:
        _thread_context.account_id = account_id
    if debug_level is not None:
        _thread_context.debug_level = debug_level


def clear_thread_context():
    """清除当前线程的日志上下文"""
    if hasattr(_thread_context, 'device_id'):
        delattr(_thread_context, 'device_id')
    if hasattr(_thread_context, 'account_id'):
        delattr(_thread_context, 'account_id')
    if hasattr(_thread_context, 'debug_level'):
        delattr(_thread_context, 'debug_level')


def get_thread_context():
    """获取当前线程的日志上下文"""
    return {
        'device_id': getattr(_thread_context, 'device_id', None),
        'account_id': getattr(_thread_context, 'account_id', None),
        'debug_level': getattr(_thread_context, 'debug_level', None),
    }


class log_context:
    """上下文管理器：临时设置日志上下文"""

    def __init__(self, device_id=None, account_id=None, debug_level=None):
        self.device_id = device_id
        self.account_id = account_id
        self.debug_level = debug_level
        self.old_context = None

    def __enter__(self):
        self.old_context = get_thread_context()
        set_thread_context(
            device_id=self.device_id,
            account_id=self.account_id,
            debug_level=self.debug_level
        )
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        # 恢复旧上下文
        clear_thread_context()
        if self.old_context:
            set_thread_context(**{k: v for k, v in self.old_context.items() if v is not None})
        return False


# ============== 全局访问函数 ==============

def get_unified_logger():
    """获取统一日志实例（单例）"""
    global _unified_logger_instance

    if _unified_logger_instance is None:
        with _instance_lock:
            if _unified_logger_instance is None:
                _unified_logger_instance = UnifiedLogger()

    return _unified_logger_instance


def get_log_queue():
    """获取日志队列（用于GUI）"""
    return get_unified_logger().log_queue


def shutdown_unified_logger():
    """关闭统一日志系统"""
    global _unified_logger_instance
    if _unified_logger_instance:
        _unified_logger_instance.shutdown()


# ============== 向后兼容导出 ==============

# 这些导出允许直接 from unified_logger import logger, log_queue
logger = None  # 延迟初始化，避免模块导入时创建
log_queue = None


def _ensure_initialized():
    """确保 logger 和 log_queue 已初始化"""
    global logger, log_queue
    if logger is None:
        logger = get_unified_logger()
        log_queue = get_log_queue()


# 模块加载时初始化
_ensure_initialized()
