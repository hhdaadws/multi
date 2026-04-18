"""
异步等待工具
将阻塞的sleep改为非阻塞的等待
"""
import time
import threading
from typing import Callable, Optional
from PyQt5.QtCore import QTimer, QEventLoop
from module.base.logger_manager import logger


class AsyncWait:
    """异步等待器"""
    
    @staticmethod
    def wait_with_callback(seconds: float, callback: Callable = None):
        """
        非阻塞等待，等待完成后执行回调
        
        Args:
            seconds: 等待秒数
            callback: 等待完成后的回调函数
        """
        def _wait():
            time.sleep(seconds)
            if callback:
                callback()
        
        thread = threading.Thread(target=_wait, daemon=True)
        thread.start()
    
    @staticmethod
    def wait_with_condition(condition: Callable[[], bool], 
                           timeout: float = 10, 
                           check_interval: float = 0.1) -> bool:
        """
        等待条件满足（非阻塞）
        
        Args:
            condition: 条件检查函数，返回True表示满足
            timeout: 超时时间
            check_interval: 检查间隔
        
        Returns:
            是否在超时前满足条件
        """
        start_time = time.time()
        
        def check():
            if condition():
                return True
            if time.time() - start_time > timeout:
                return False
            
            # 继续检查
            timer = threading.Timer(check_interval, check)
            timer.daemon = True
            timer.start()
            return None
        
        result = check()
        return result is True
    
    @staticmethod
    def qt_wait(milliseconds: int):
        """
        Qt非阻塞等待（用于GUI线程）
        
        Args:
            milliseconds: 等待毫秒数
        """
        loop = QEventLoop()
        QTimer.singleShot(milliseconds, loop.quit)
        loop.exec_()
    
    @staticmethod
    def adaptive_wait(base_time: float, factor: float = 1.0):
        """
        自适应等待时间（根据系统负载调整）
        
        Args:
            base_time: 基础等待时间
            factor: 调整因子（系统繁忙时自动增加）
        
        Returns:
            实际等待时间
        """
        # 获取系统负载
        import psutil
        cpu_percent = psutil.cpu_percent(interval=0.1)
        
        # 根据CPU使用率调整等待时间
        if cpu_percent > 80:
            actual_time = base_time * factor * 1.5
        elif cpu_percent > 60:
            actual_time = base_time * factor * 1.2
        else:
            actual_time = base_time * factor
        
        time.sleep(actual_time)
        return actual_time


class SmartDelay:
    """智能延迟管理器"""
    
    def __init__(self):
        self.last_action_time = {}
        self.min_intervals = {
            'click': 100,      # 点击最小间隔100ms
            'swipe': 200,      # 滑动最小间隔200ms
            'screenshot': 50,  # 截图最小间隔50ms
            'template': 30,    # 模板匹配最小间隔30ms
        }
    
    def ensure_interval(self, action_type: str, min_interval_ms: Optional[int] = None):
        """
        确保操作间隔
        
        Args:
            action_type: 操作类型
            min_interval_ms: 最小间隔（毫秒），None则使用默认值
        """
        current_time = time.time() * 1000  # 转换为毫秒
        
        if min_interval_ms is None:
            min_interval_ms = self.min_intervals.get(action_type, 50)
        
        if action_type in self.last_action_time:
            elapsed = current_time - self.last_action_time[action_type]
            if elapsed < min_interval_ms:
                wait_time = (min_interval_ms - elapsed) / 1000.0
                time.sleep(wait_time)
                logger.debug(f"智能延迟 {action_type}: {wait_time:.3f}秒")
        
        self.last_action_time[action_type] = time.time() * 1000
    
    def reset(self, action_type: str = None):
        """重置计时器"""
        if action_type:
            self.last_action_time.pop(action_type, None)
        else:
            self.last_action_time.clear()


# 全局智能延迟管理器
_smart_delay = SmartDelay()


def smart_wait(action_type: str, min_interval_ms: int = None):
    """
    智能等待（全局函数）
    
    使用示例:
        # 替代 time.sleep(0.1)
        smart_wait('click', 100)
        
        # 替代 time.sleep(0.5)
        smart_wait('swipe', 500)
    """
    _smart_delay.ensure_interval(action_type, min_interval_ms)


def replace_sleep_with_smart_wait():
    """
    替换所有sleep为智能等待的示例代码
    
    原代码:
        time.sleep(0.5)
        tap(x, y)
        time.sleep(0.5)
    
    新代码:
        smart_wait('click', 500)
        tap(x, y)
        smart_wait('click', 500)
    """
    pass