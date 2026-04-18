"""
Modern ADB Module - 现代化ADB模块
支持多模拟器并发、智能设备管理、完整的操作功能

主要功能:
- 多设备并发支持  
- 完整的点击、滑动操作
- 应用生命周期管理
- 线程安全的设备管理
- 日志集成

Usage:
    # 简单使用方式
    from module.adb import get_multi_device_adb
    
    adb = get_multi_device_adb()
    devices = adb.get_devices()
    
    # 对第一个设备进行操作
    if devices:
        device_id = devices[0]
        adb.tap(device_id, 100, 200)
        adb.start_onmyoji(device_id)
"""

# 核心类
from .adb_manager import ADBManager, get_adb_manager, set_adb_path
from .device_controller import DeviceController
from .app_controller import AppController
from .multi_device_adb import MultiDeviceADB, get_multi_device_adb, set_multi_adb_path

# 异常类
from .exceptions import (
    ADBError, 
    DeviceNotFoundError, 
    CommandTimeoutError,
    DeviceOfflineError,
    AppNotFoundError
)

__version__ = "1.0.0"
__author__ = "ADB Module Team"

# 主要暴露的接口
__all__ = [
    # ===== 推荐使用的高级接口 =====
    'get_multi_device_adb',  # 获取多设备ADB控制器（推荐）
    'MultiDeviceADB',        # 多设备ADB控制器类
    
    # ===== 底层接口（高级用户） =====
    'ADBManager',            # ADB管理器
    'get_adb_manager',       # 获取ADB管理器
    'DeviceController',      # 设备控制器
    'AppController',         # 应用控制器
    
    # ===== 配置函数 =====
    'set_adb_path',          # 设置ADB路径
    'set_multi_adb_path',    # 设置多设备ADB路径
    
    # ===== 异常类 =====
    'ADBError',              # ADB基础异常
    'DeviceNotFoundError',   # 设备未找到
    'CommandTimeoutError',   # 命令超时
    'DeviceOfflineError',    # 设备离线
    'AppNotFoundError'       # 应用未找到
]

# 便捷函数，提供兼容旧代码的接口
def tap(device_id: str, x: int, y: int, duration=None):
    """便捷的点击函数"""
    adb = get_multi_device_adb()
    return adb.tap(device_id, x, y, duration)

def swipe(device_id: str, start_x: int, start_y: int, end_x: int, end_y: int, duration: int = 500):
    """便捷的滑动函数"""
    adb = get_multi_device_adb()
    return adb.swipe(device_id, start_x, start_y, end_x, end_y, duration)

def start_onmyoji(device_id: str):
    """便捷的启动阴阳师函数"""
    adb = get_multi_device_adb()
    return adb.start_onmyoji(device_id)

def close_onmyoji(device_id: str):
    """便捷的关闭阴阳师函数"""
    adb = get_multi_device_adb()
    return adb.close_onmyoji(device_id)