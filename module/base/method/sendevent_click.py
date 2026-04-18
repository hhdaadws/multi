"""
使用sendevent命令替代input tap
sendevent是更底层的命令，可能绕过MuMu的同步机制
"""

import subprocess
import time
import sys
from module.base.method.adb import get_adb_path, get_current_adb_device

# Windows下防止黑框闪现的标志
if sys.platform == 'win32':
    CREATE_NO_WINDOW = 0x08000000
else:
    CREATE_NO_WINDOW = 0

def get_touch_device(device_id):
    """获取触摸设备路径"""
    adb_path = get_adb_path()
    cmd = f'"{adb_path}" -s {device_id} shell getevent -p | grep -B 5 "ABS_MT_POSITION" | grep "add device" | head -1'
    kwargs = {}
    if sys.platform == 'win32':
        kwargs['creationflags'] = CREATE_NO_WINDOW
    
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, **kwargs)
    
    # 通常是 /dev/input/event2 或类似路径
    if "event" in result.stdout:
        import re
        match = re.search(r'/dev/input/event\d+', result.stdout)
        if match:
            return match.group()
    
    # 默认值
    return "/dev/input/event2"

def sendevent_tap(x, y):
    """使用sendevent发送点击事件"""
    device_id = get_current_adb_device()
    adb_path = get_adb_path()
    
    # 获取触摸设备
    touch_device = get_touch_device(device_id)
    
    print(f"[SENDEVENT] 设备{device_id} 点击({x},{y}) 使用{touch_device}")
    
    # sendevent命令序列（这是Android触摸事件的标准序列）
    commands = [
        f'sendevent {touch_device} 3 57 0',          # ABS_MT_TRACKING_ID
        f'sendevent {touch_device} 3 53 {x}',        # ABS_MT_POSITION_X
        f'sendevent {touch_device} 3 54 {y}',        # ABS_MT_POSITION_Y
        f'sendevent {touch_device} 3 48 5',          # ABS_MT_TOUCH_MAJOR
        f'sendevent {touch_device} 3 58 50',         # ABS_MT_PRESSURE
        f'sendevent {touch_device} 0 0 0',           # SYN_REPORT
        f'sendevent {touch_device} 3 57 -1',         # ABS_MT_TRACKING_ID (release)
        f'sendevent {touch_device} 0 0 0',           # SYN_REPORT
    ]
    
    # 组合成一个shell命令
    shell_cmd = " && ".join(commands)
    full_cmd = f'"{adb_path}" -s {device_id} shell "{shell_cmd}"'
    
    kwargs = {}
    if sys.platform == 'win32':
        kwargs['creationflags'] = CREATE_NO_WINDOW
    
    subprocess.run(full_cmd, shell=True, **kwargs)
    return True

def patch_with_sendevent():
    """用sendevent替换tap函数"""
    import module.base.method.adb as adb_module
    
    print("[SENDEVENT] 应用sendevent补丁...")
    adb_module._original_tap_se = adb_module.tap
    adb_module.tap = sendevent_tap
    print("[SENDEVENT] 补丁应用完成")