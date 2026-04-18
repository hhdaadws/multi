"""
使用Win32 API直接点击模拟器窗口
避免ADB命令可能的路由问题
"""

import win32gui
import win32api
import win32con
import ctypes
import time
import threading
from typing import Optional, Tuple
import os

# 全局窗口句柄缓存
_window_handles = {}
_handles_lock = threading.Lock()

def find_window_by_title(title: str) -> Optional[int]:
    """根据窗口标题查找窗口句柄"""
    def enum_callback(hwnd, results):
        if win32gui.IsWindowVisible(hwnd):
            window_text = win32gui.GetWindowText(hwnd)
            if title in window_text:
                results.append((hwnd, window_text))
    
    results = []
    win32gui.EnumWindows(enum_callback, results)
    
    if results:
        # 返回第一个匹配的窗口句柄
        return results[0][0]
    return None

def get_window_handle(device_id: str) -> Optional[int]:
    """根据设备ID获取对应的窗口句柄"""
    with _handles_lock:
        # 如果已缓存，直接返回
        if device_id in _window_handles:
            hwnd = _window_handles[device_id]
            # 验证窗口是否还存在
            if win32gui.IsWindow(hwnd):
                return hwnd
            else:
                del _window_handles[device_id]
        
        # 根据设备ID确定窗口标题
        if "16416" in device_id:
            window_title = "MuMu模拟器12"
        elif "16448" in device_id:
            window_title = "MuMu模拟器12-2"
        else:
            print(f"[WIN32] 未知设备ID: {device_id}")
            return None
        
        # 查找窗口
        hwnd = find_window_by_title(window_title)
        if hwnd:
            _window_handles[device_id] = hwnd
            print(f"[WIN32] 找到窗口: {window_title} (句柄: {hwnd})")
        else:
            print(f"[WIN32] 未找到窗口: {window_title}")
        
        return hwnd

def get_window_rect(hwnd: int) -> Tuple[int, int, int, int]:
    """获取窗口位置和大小"""
    rect = win32gui.GetWindowRect(hwnd)
    return rect  # (left, top, right, bottom)

def get_client_rect(hwnd: int) -> Tuple[int, int, int, int]:
    """获取窗口客户区大小"""
    rect = win32gui.GetClientRect(hwnd)
    return rect  # (left, top, right, bottom)

def client_to_screen(hwnd: int, x: int, y: int) -> Tuple[int, int]:
    """将客户区坐标转换为屏幕坐标"""
    point = win32gui.ClientToScreen(hwnd, (x, y))
    return point

def win32_click(device_id: str, x: float, y: float) -> bool:
    """
    使用Win32 API在指定窗口上点击
    
    Args:
        device_id: 设备ID (如 "127.0.0.1:16416")
        x: 客户区X坐标
        y: 客户区Y坐标
    
    Returns:
        bool: 是否成功
    """
    thread_name = threading.current_thread().name
    process_id = os.getpid()
    
    print(f"\n[WIN32-CLICK] ========================================")
    print(f"[WIN32-CLICK] 进程ID: {process_id}, 线程: {thread_name}")
    print(f"[WIN32-CLICK] 设备ID: {device_id}")
    print(f"[WIN32-CLICK] 目标坐标: ({x:.1f}, {y:.1f})")
    
    # 获取窗口句柄
    hwnd = get_window_handle(device_id)
    if not hwnd:
        print(f"[WIN32-CLICK] 错误: 未找到设备 {device_id} 的窗口")
        print(f"[WIN32-CLICK] ========================================\n")
        return False
    
    # 将坐标转换为整数
    x_int = int(x)
    y_int = int(y)
    
    # 构造lParam (低16位是x，高16位是y)
    lParam = (y_int << 16) | x_int
    
    # 发送鼠标消息到窗口
    try:
        # 激活窗口（可选）
        # win32gui.SetForegroundWindow(hwnd)
        
        # 发送鼠标按下和释放消息
        win32api.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lParam)
        time.sleep(0.05)  # 短暂延迟模拟真实点击
        win32api.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lParam)
        
        print(f"[WIN32-CLICK] 成功: 向窗口 {hwnd} 发送点击 ({x_int}, {y_int})")
        print(f"[WIN32-CLICK] ========================================\n")
        return True
        
    except Exception as e:
        print(f"[WIN32-CLICK] 错误: {e}")
        print(f"[WIN32-CLICK] ========================================\n")
        return False

def win32_swipe(device_id: str, x1: float, y1: float, x2: float, y2: float, duration: int = 500) -> bool:
    """
    使用Win32 API在指定窗口上滑动
    
    Args:
        device_id: 设备ID
        x1, y1: 起始坐标
        x2, y2: 结束坐标
        duration: 滑动时长(毫秒)
    
    Returns:
        bool: 是否成功
    """
    thread_name = threading.current_thread().name
    process_id = os.getpid()
    
    print(f"\n[WIN32-SWIPE] ========================================")
    print(f"[WIN32-SWIPE] 进程ID: {process_id}, 线程: {thread_name}")
    print(f"[WIN32-SWIPE] 设备ID: {device_id}")
    print(f"[WIN32-SWIPE] 滑动: ({x1:.1f}, {y1:.1f}) -> ({x2:.1f}, {y2:.1f})")
    
    # 获取窗口句柄
    hwnd = get_window_handle(device_id)
    if not hwnd:
        print(f"[WIN32-SWIPE] 错误: 未找到设备 {device_id} 的窗口")
        print(f"[WIN32-SWIPE] ========================================\n")
        return False
    
    try:
        # 计算滑动步数
        steps = max(int(duration / 10), 10)  # 至少10步
        
        # 起始点按下
        lParam_start = (int(y1) << 16) | int(x1)
        win32api.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lParam_start)
        
        # 滑动过程
        for i in range(1, steps):
            progress = i / steps
            x = int(x1 + (x2 - x1) * progress)
            y = int(y1 + (y2 - y1) * progress)
            lParam = (y << 16) | x
            win32api.PostMessage(hwnd, win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, lParam)
            time.sleep(duration / steps / 1000)
        
        # 结束点释放
        lParam_end = (int(y2) << 16) | int(x2)
        win32api.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lParam_end)
        
        print(f"[WIN32-SWIPE] 成功: 完成滑动")
        print(f"[WIN32-SWIPE] ========================================\n")
        return True
        
    except Exception as e:
        print(f"[WIN32-SWIPE] 错误: {e}")
        print(f"[WIN32-SWIPE] ========================================\n")
        return False

def win32_swipe_up(device_id: str) -> bool:
    """向上滑动"""
    return win32_swipe(device_id, 400, 600, 400, 200, 500)

def win32_swipe_down(device_id: str) -> bool:
    """向下滑动"""
    return win32_swipe(device_id, 400, 200, 400, 600, 500)

# 创建兼容的接口函数
def patch_adb_with_win32():
    """用Win32版本替换ADB函数"""
    import module.base.method.adb as adb_module
    from module.base.method.adb import get_current_adb_device
    
    print("[WIN32] 开始应用Win32点击补丁...")
    
    # 备份原始函数
    if not hasattr(adb_module, '_original_tap_backup'):
        adb_module._original_tap_backup = getattr(adb_module, 'tap', None)
        adb_module._original_swipe_up_backup = getattr(adb_module, 'swipe_up', None)
        adb_module._original_swipe_down_backup = getattr(adb_module, 'swipe_down', None)
    
    def patched_tap(x, y):
        """使用Win32 API点击"""
        device_id = get_current_adb_device()
        return win32_click(device_id, x, y)
    
    def patched_swipe_up():
        """使用Win32 API向上滑动"""
        device_id = get_current_adb_device()
        return win32_swipe_up(device_id)
    
    def patched_swipe_down():
        """使用Win32 API向下滑动"""
        device_id = get_current_adb_device()
        return win32_swipe_down(device_id)
    
    # 应用补丁
    adb_module.tap = patched_tap
    adb_module.swipe_up = patched_swipe_up
    adb_module.swipe_down = patched_swipe_down
    
    print("[WIN32] Win32点击补丁已应用")
    print("  - tap函数已替换为Win32版本")
    print("  - swipe_up函数已替换为Win32版本")
    print("  - swipe_down函数已替换为Win32版本")

if __name__ == "__main__":
    # 测试代码
    print("测试Win32点击...")
    
    # 测试设备1
    if win32_click("127.0.0.1:16416", 400, 300):
        print("设备1点击成功")
    
    time.sleep(1)
    
    # 测试设备2
    if win32_click("127.0.0.1:16448", 400, 300):
        print("设备2点击成功")
    
    # 测试滑动
    print("\n测试Win32滑动...")
    win32_swipe_up("127.0.0.1:16416")
    time.sleep(1)
    win32_swipe_down("127.0.0.1:16448")