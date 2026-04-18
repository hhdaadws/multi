"""
设备隔离的ADB操作模块
确保每个操作都在正确的设备上执行，防止设备混乱
"""

import subprocess
import locale
import threading
import time
from typing import Optional
from module.base.logger_manager import logger

# 全局设备锁，确保不同设备的操作不会冲突
_device_locks = {}
_device_locks_lock = threading.Lock()

def get_device_lock(device_id: str) -> threading.Lock:
    """获取设备专用锁"""
    with _device_locks_lock:
        if device_id not in _device_locks:
            _device_locks[device_id] = threading.Lock()
        return _device_locks[device_id]

def safe_adb_command(device_id: str, command: str, description: str = "") -> tuple:
    """安全的ADB命令执行，确保设备隔离"""
    
    # 使用设备专用锁
    device_lock = get_device_lock(device_id)
    thread_name = threading.current_thread().name
    
    with device_lock:
        try:
            # 获取系统编码
            encoding = locale.getpreferredencoding()
            
            # 构建完整的ADB命令
            from module.base.method.adb import get_adb_path
            adb_path = get_adb_path()
            full_command = f'"{adb_path}" -s {device_id} {command}'
            
            
            # 执行命令（Windows下防止黑框闪现）
            import sys
            kwargs = {}
            if sys.platform == 'win32':
                CREATE_NO_WINDOW = 0x08000000
                kwargs['creationflags'] = CREATE_NO_WINDOW
            
            process = subprocess.Popen(
                full_command, 
                shell=True, 
                stdout=subprocess.PIPE, 
                stderr=subprocess.PIPE,
                **kwargs
            )
            stdout, stderr = process.communicate()
            
            # 解码输出
            stderr_decoded = stderr.decode(encoding, errors='ignore')
            
            # 检查错误
            if process.returncode != 0 and stderr_decoded.strip():
                logger.warning(f"[设备{device_id}] ADB命令执行警告: {stderr_decoded}")
            
            return stdout, stderr_decoded
            
        except Exception as e:
            logger.error(f"[设备{device_id}] ADB命令执行异常: {e}")
            return None, str(e)

def isolated_tap(device_id: str, x: float, y: float) -> bool:
    """设备隔离的点击操作"""
    command = f"shell input tap {x} {y}"
    stdout, stderr = safe_adb_command(device_id, command, f"点击({x:.1f}, {y:.1f})")
    
    success = stdout is not None
    return success

def isolated_swipe(device_id: str, x1: float, y1: float, x2: float, y2: float, duration: int = 300) -> bool:
    """设备隔离的滑动操作"""
    command = f"shell input swipe {x1} {y1} {x2} {y2} {duration}"
    stdout, stderr = safe_adb_command(device_id, command, f"滑动({x1:.1f},{y1:.1f})->({x2:.1f},{y2:.1f})")
    
    success = stdout is not None
    return success

def isolated_swipe_up(device_id: str) -> bool:
    """设备隔离的上滑操作"""
    # 使用设备特定的随机坐标避免同步
    from module.base.utils import generate_device_aware_point
    
    # 生成设备特定的起始和结束坐标
    start_x, start_y = generate_device_aware_point(380, 580, 420, 620, device_id)
    end_x, end_y = generate_device_aware_point(380, 180, 420, 220, device_id)
    
    return isolated_swipe(device_id, start_x, start_y, end_x, end_y, 300)

def isolated_swipe_down(device_id: str) -> bool:
    """设备隔离的下滑操作"""
    # 使用设备特定的随机坐标避免同步
    from module.base.utils import generate_device_aware_point
    
    # 生成设备特定的起始和结束坐标
    start_x, start_y = generate_device_aware_point(380, 180, 420, 220, device_id)
    end_x, end_y = generate_device_aware_point(380, 580, 420, 620, device_id)
    
    return isolated_swipe(device_id, start_x, start_y, end_x, end_y, 300)

def patch_adb_with_isolation():
    """用设备隔离版本替换原始ADB函数"""
    
    import module.base.method.adb as adb_module
    from module.base.method.adb import get_current_adb_device
    
    # 备份原始函数
    adb_module._original_tap = getattr(adb_module, 'tap', None)
    adb_module._original_swipe_up = getattr(adb_module, 'swipe_up', None)  
    adb_module._original_swipe_down = getattr(adb_module, 'swipe_down', None)
    
    def patched_tap(x, y):
        """补丁tap函数使用设备隔离"""
        device_id = get_current_adb_device()
        return isolated_tap(device_id, x, y)
    
    def patched_swipe_up():
        """补丁swipe_up函数使用设备隔离"""
        device_id = get_current_adb_device()
        return isolated_swipe_up(device_id)
    
    def patched_swipe_down():
        """补丁swipe_down函数使用设备隔离"""
        device_id = get_current_adb_device()
        return isolated_swipe_down(device_id)
    
    # 应用补丁
    adb_module.tap = patched_tap
    adb_module.swipe_up = patched_swipe_up
    adb_module.swipe_down = patched_swipe_down

def create_isolated_screenshot(device_id: str) -> Optional[bytes]:
    """设备隔离的截图操作"""
    command = "shell screencap -p"
    stdout, stderr = safe_adb_command(device_id, command, "截图")
    
    if stdout:
        return stdout
    else:
        return None

# 自动应用补丁
if __name__ != "__main__":
    patch_adb_with_isolation()