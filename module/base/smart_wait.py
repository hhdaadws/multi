"""
智能等待模块 - 减少不必要的sleep调用
"""
import time
from typing import Callable, Optional, Any


class SmartWaiter:
    """智能等待器，基于条件而非固定时间等待"""
    
    @staticmethod
    def wait_for_condition(
        condition_func: Callable[[], bool], 
        max_wait: float = 3.0, 
        check_interval: float = 0.1,
        timeout_msg: str = "等待超时"
    ) -> bool:
        """
        等待直到条件满足或超时
        
        Args:
            condition_func: 条件检查函数，返回True表示条件满足
            max_wait: 最大等待时间（秒）
            check_interval: 检查间隔（秒）
            timeout_msg: 超时消息
            
        Returns:
            True: 条件满足
            False: 超时
        """
        start_time = time.time()
        
        while time.time() - start_time < max_wait:
            try:
                if condition_func():
                    return True
            except Exception as e:
                print(f"条件检查出错: {e}")
                
            time.sleep(check_interval)
        
        print(f"{timeout_msg}: {max_wait}秒")
        return False
    
    @staticmethod
    def wait_for_template(template, screenshot_func, queue, max_wait: float = 3.0) -> bool:
        """
        等待特定模板出现
        
        Args:
            template: 模板对象
            screenshot_func: 截图函数
            queue: 队列对象
            max_wait: 最大等待时间
            
        Returns:
            True: 模板出现
            False: 超时
        """
        def check_template():
            try:
                img = screenshot_func()
                if img is not None:
                    return template.appeear_on(img, queue)
                return False
            except Exception:
                return False
        
        return SmartWaiter.wait_for_condition(
            check_template, 
            max_wait, 
            0.2,  # 模板检测用较长间隔
            f"等待模板出现超时"
        )
    
    @staticmethod 
    def wait_for_disappear(template, screenshot_func, queue, max_wait: float = 3.0) -> bool:
        """
        等待特定模板消失
        
        Args:
            template: 模板对象
            screenshot_func: 截图函数
            queue: 队列对象
            max_wait: 最大等待时间
            
        Returns:
            True: 模板消失
            False: 超时
        """
        def check_disappear():
            try:
                img = screenshot_func()
                if img is not None:
                    return not template.appeear_on(img, queue)
                return True  # 如果截图失败，认为已消失
            except Exception:
                return True
        
        return SmartWaiter.wait_for_condition(
            check_disappear,
            max_wait,
            0.2,
            f"等待模板消失超时"
        )
    
    @staticmethod
    def adaptive_sleep(base_time: float = 1.0, condition_func: Optional[Callable[[], bool]] = None) -> None:
        """
        自适应睡眠，如果条件提前满足则提前返回
        
        Args:
            base_time: 基础等待时间
            condition_func: 提前结束条件函数
        """
        if condition_func is None:
            time.sleep(base_time)
            return
        
        start_time = time.time()
        check_interval = min(0.1, base_time / 10)  # 检查间隔为基础时间的1/10
        
        while time.time() - start_time < base_time:
            try:
                if condition_func():
                    return  # 条件满足，提前返回
            except Exception:
                pass
            
            time.sleep(check_interval)


# 便捷函数
def smart_wait(condition_func: Callable[[], bool], max_wait: float = 3.0) -> bool:
    """智能等待的便捷函数"""
    return SmartWaiter.wait_for_condition(condition_func, max_wait)


def quick_wait_template(template, screenshot_func, queue, max_wait: float = 3.0) -> bool:
    """等待模板出现的便捷函数"""
    return SmartWaiter.wait_for_template(template, screenshot_func, queue, max_wait)