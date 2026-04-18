import os
import subprocess
import time
from ctypes import windll
import sys

import numpy
import numpy as np
import cv2
import locale

from PIL import Image
import win32gui, win32ui, win32con

from module.base.logger_manager import logger
from module.base.method.decorator import timeit_decorator

# Windows平台下隐藏控制台窗口
if sys.platform == 'win32':
    CREATE_NO_WINDOW = 0x08000000
else:
    CREATE_NO_WINDOW = 0

# 尝试从配置兼容层导入
try:
    from module.base.config_compat import load_variables_from_txt, get_config_value
except ImportError:
    # 如果失败，尝试从utils导入
    try:
        from module.base.utils import load_variables_from_txt
        def get_config_value(key, default=None):
            variables = load_variables_from_txt()
            return variables.get(key, default)
    except ImportError:
        # 如果都失败，使用本地定义
        pass

encoding = locale.getpreferredencoding()


def load_variables_from_txt():
    """
    从指定的 txt 文件中读取变量并赋值给程序中的对应变量。

    参数:
        file_path (str): txt 文件的路径。

    返回:
        dict: 包含从文件中读取的变量名和它们对应值的字典。
    """
    variables = {}

    # 读取 txt 文件
    try:
        with open('C:/data/config/setting.txt', 'r', encoding='utf-8') as file:
            lines = file.readlines()
    except Exception as e:
        # print(f"无法读取配置文件: {e}")
        return variables

    # 解析文件中的变量
    for line_num, line in enumerate(lines, 1):
        line = line.strip()  # 去掉两端的空格和换行符
        if line and not line.startswith("#"):  # 跳过空行和注释
            try:
                # 使用 exec 解析赋值语句并存储到字典中
                exec(line, {}, variables)
            except SyntaxError as e:
                # print(f"配置文件第{line_num}行语法错误: {line}")
                # print(f"错误详情: {e}")
                pass
                # 尝试简单的键值对解析作为备选方案
                if '=' in line:
                    key, value = line.split('=', 1)
                    key = key.strip()
                    value = value.strip().strip("'").strip('"')
                    if value.startswith("r'") or value.startswith('r"'):
                        value = value[2:].strip("'").strip('"')
                    variables[key] = value

    return variables


variables = load_variables_from_txt()
port = variables.get('port')

# 全局线程本地存储实例 - 这是关键修复！
import threading
_thread_local_data = threading.local()

# 用于避免重复日志输出的缓存
_last_logged_device_id = None

def get_current_adb_device():
    """获取当前线程的ADB设备ID，优先从线程本地存储获取"""
    global _last_logged_device_id
    
    try:
        # 优先使用线程本地存储的设备ID
        if hasattr(_thread_local_data, 'current_adb_device'):
            device_id = _thread_local_data.current_adb_device
            if device_id:
                # 只在第一次或设备ID变化时输出日志
                if _last_logged_device_id != device_id:
                    logger.debug(f"从线程本地存储获取设备ID: {device_id}")
                    _last_logged_device_id = device_id
                return device_id
    except Exception as e:
        logger.debug(f"获取线程本地设备ID失败: {e}")
    
    # 检查当前线程是否为监控或后台线程，这些线程不应该有设备上下文
    try:
        import threading
        thread_name = threading.current_thread().name
        
        # 如果是监控、缓存清理等后台线程，返回默认值而不输出警告
        if any(x in thread_name.lower() for x in ['monitor', 'cleanup', 'background', 'timer', 'queue']):
            return "default"
        
        # 尝试从线程名称中推断设备ID（仅对执行线程）
        if "Device-" in thread_name or "DeviceTaskExecutor" in thread_name:
            device_part = thread_name.split("Device-")[1] if "Device-" in thread_name else thread_name
            if ":" in device_part:
                device_id = device_part.split()[0]  # 取第一部分，避免包含其他信息
                logger.debug(f"从线程名称解析到设备ID: {device_id}")
                return device_id
        
        # 对于其他未知线程，只在首次遇到时记录警告
        warning_key = f"unknown_thread_{thread_name}"
        if _last_logged_device_id != warning_key:
            logger.warning(f"线程 {thread_name} 无设备上下文，使用默认值")
            _last_logged_device_id = warning_key
            
    except Exception as e:
        logger.debug(f"线程名称解析失败: {e}")
    
    return "default"


def set_current_adb_device(device_id: str):
    """设置当前线程的ADB设备ID"""
    try:
        import threading
        thread_name = threading.current_thread().name
        _thread_local_data.current_adb_device = device_id
        logger.info(f"✅ 设置线程本地设备ID: {device_id} (线程: {thread_name})")
        
        # 立即验证设置是否成功
        if hasattr(_thread_local_data, 'current_adb_device'):
            stored_id = _thread_local_data.current_adb_device
            if stored_id == device_id:
                logger.debug(f"验证成功: 线程本地存储中的设备ID为 {stored_id}")
            else:
                logger.error(f"验证失败: 预期 {device_id}, 实际 {stored_id}")
        else:
            logger.error("验证失败: 线程本地存储中没有current_adb_device属性")
    except Exception as e:
        logger.error(f"设置线程本地设备ID失败: {e}")
        import traceback
        logger.error(f"错误详情: {traceback.format_exc()}")


def log_adb_command(command, success=True):
    """记录ADB命令到对应模拟器的日志 - 已禁用"""
    pass  # Multi-emulator logging removed

def get_adb_path():
    """获取ADB路径 - 优先从GUI配置读取，其次从setting.txt读取"""
    # 优先尝试从GUI配置读取
    config_path = 'C:/data/config/multi_emulator_config.json'
    try:
        import json
        import os
        if os.path.exists(config_path):
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
                adb_path_from_gui = config.get('general', {}).get('adb_path', '')
                if adb_path_from_gui and os.path.exists(adb_path_from_gui):
                    return adb_path_from_gui
    except Exception:
        pass
    
    # 从setting.txt读取作为备选
    variables = load_variables_from_txt()
    return variables.get('adb_path', 'adb')

variables = load_variables_from_txt()
adb_path = get_adb_path()
window_name = variables.get('window_name')


def screenshot(force_new: bool = False, device_id: str = None):
    """
    主截图函数：集成全局缓存，优先使用IPC截图，失败时降级到ADB截图
    
    Args:
        force_new: 是否强制获取新截图，跳过缓存
    
    Returns:
        np.ndarray: 截图图像数据
    """
    
    # 获取当前设备ID（优先使用传入的device_id，否则从线程本地存储获取）
    current_device = device_id or get_current_adb_device()
    
    # 首先尝试从全局缓存获取
    if not force_new:
        try:
            from module.base.global_cache_manager import get_global_cache_manager
            cache_manager = get_global_cache_manager()
            cached_screenshot = cache_manager.get_screenshot(current_device, force_new=False)
            if cached_screenshot is not None:
                # logger.debug(f"📷 使用缓存截图 - 设备: {current_device}")
                return cached_screenshot
        except Exception as e:
            logger.warning(f"全局缓存获取截图失败，使用直接截图: {e}")
    
    # 从GUI配置中获取当前设备对应的窗口名
    target_window = window_name  # 默认使用传入的窗口名
    config_path = 'C:/data/config/multi_emulator_config.json'
    try:
        import json
        if os.path.exists(config_path):
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
                emulators = config.get('emulators', [])
                for emu in emulators:
                    # 匹配设备端口
                    if current_device in str(emu.get('adb_port', '')):
                        target_window = emu.get('window_name', window_name)
                        break
    except:
        pass
    
    # 如果还是没有找到，使用默认窗口名
    if not target_window:
        target_window = window_name or "MuMu模拟器12"
    
    logger.info(f"设备 {current_device} 使用窗口 {target_window} 进行截图")
    
    # 检查截图方式（从GUI配置读取）
    variables = load_variables_from_txt()
    
    # 优先从GUI配置读取截图方式
    screenshot_method = 'ADB'  # 默认使用ADB
    config_path = 'C:/data/config/multi_emulator_config.json'
    try:
        import json
        if os.path.exists(config_path):
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
                screenshot_method = config.get('general', {}).get('screenshot_method', 'ADB')
    except:
        pass
    
    # 如果GUI配置中选择了IPC，或者settings.txt中启用了IPC
    use_ipc_screenshot = (screenshot_method == 'IPC' or 
                         variables.get('use_ipc_screenshot', 'False').lower() == 'true')
    
    # 方法1: 优先使用IPC截图（如果启用）
    new_screenshot = None
    if use_ipc_screenshot:
        try:
            # 获取IPC DLL路径（从JSON配置读取）
            ipc_dll_path = ''
            config_path = 'C:/data/config/multi_emulator_config.json'
            try:
                import json
                if os.path.exists(config_path):
                    with open(config_path, 'r', encoding='utf-8') as f:
                        config = json.load(f)
                        ipc_dll_path = config.get('general', {}).get('ipc_dll_path', '')
            except:
                pass
            
            # 获取实例ID（从settings.txt读取）
            ipc_instance_id = variables.get('ipc_instance_id', '0')
            
            if ipc_dll_path and os.path.exists(ipc_dll_path):
                # 从GUI配置中获取当前设备的IPC实例ID
                instance_id = 0  # 默认值
                try:
                    if os.path.exists(config_path):
                        with open(config_path, 'r', encoding='utf-8') as f:
                            config = json.load(f)
                            emulators = config.get('emulators', [])
                            for emu in emulators:
                                # 匹配设备端口
                                if current_device in str(emu.get('adb_port', '')):
                                    ipc_id = emu.get('ipc_instance_id', '')
                                    if ipc_id:
                                        try:
                                            instance_id = int(ipc_id)
                                        except:
                                            instance_id = 0
                                    break
                except:
                    # 如果读取失败，使用settings.txt中的值
                    try:
                        instance_id = int(ipc_instance_id)
                    except:
                        instance_id = 0
                
                # 尝试IPC截图
                from module.screenshot.nemu_ipc import NemuClient
                from module.base.ipc_connection_pool import get_ipc_client
                
                # 严格从GUI配置读取nemu_folder，不进行自动推断
                nemu_folder = ''
                try:
                    if os.path.exists(config_path):
                        with open(config_path, 'r', encoding='utf-8') as f:
                            config = json.load(f)
                            nemu_folder = config.get('general', {}).get('nemu_folder', '')
                except:
                    pass
                
                # 如果配置文件没有，从settings.txt读取
                if not nemu_folder:
                    nemu_folder = variables.get('nemu_folder', '')
                
                # 不再进行自动推断，直接使用配置的路径
                if not nemu_folder:
                    raise Exception("MuMu安装路径未配置，请在设置中配置正确的路径")
                
                # 使用连接池获取客户端，避免重复初始化
                client = get_ipc_client(nemu_folder, instance_id, logger)
                if client:
                    # 获取截图 - 使用正确的方法名
                    image = client.screenshot()
                    # 连接池会管理连接，不需要手动断开
                    
                    if isinstance(image, np.ndarray) and len(image.shape) == 3:
                        new_screenshot = image
                        logger.debug(f"IPC截图成功 - 设备: {current_device}, 实例: {instance_id}")
            else:
                logger.debug(f"IPC DLL路径未配置或不存在: {ipc_dll_path}")
                
        except ImportError as e:
            logger.warning(f"IPC模块未找到，使用ADB截图: {e}")
        except Exception as e:
            logger.warning(f"IPC截图失败，使用ADB截图: {e}")
    
    # 方法2: 降级到ADB截图
    if new_screenshot is None:
        adb_image = screenshot1()
        
        if isinstance(adb_image, np.ndarray) and len(adb_image.shape) == 3:
            new_screenshot = adb_image
    
    # 方法3: 最后尝试传统窗口截图
    if new_screenshot is None:
        try:
            legacy_image = screenshot_legacy()
            if isinstance(legacy_image, np.ndarray) and len(legacy_image.shape) == 3:
                new_screenshot = legacy_image
        except Exception as e:
            pass
    
    # 如果成功获取截图，存储到全局缓存
    if new_screenshot is not None:
        try:
            from module.base.global_cache_manager import get_global_cache_manager
            cache_manager = get_global_cache_manager()
            # 手动存储截图到缓存（绕过get_screenshot，直接存储）
            current_time = time.time() * 1000
            from module.base.global_cache_manager import CacheEntry
            cache_manager.screenshot_cache[current_device] = CacheEntry(
                key=f"screenshot_{current_device}",
                value=new_screenshot,
                timestamp=current_time,
                confidence=1.0,
                device_id=current_device
            )
        except Exception as e:
            logger.warning(f"存储截图到全局缓存失败: {e}")
        
        return new_screenshot
    
    return None


def screenshot_legacy():
    """传统的窗口截图方式（保留作为备用）"""
    logger.debug("screenshot_legacy()函数开始")
    try:
        logger.debug(f"开始查找窗口 '{window_name}'")
        parent_hwnd = win32gui.FindWindow(None, window_name)
        logger.debug(f"parent_hwnd={parent_hwnd}")
        
        if parent_hwnd == 0:
            # print(f"警告: 未找到窗口 '{window_name}'")
            # 尝试使用备用的ADB截图方法
            logger.debug("未找到窗口，使用备用ADB截图")
            return screenshot1(force_new=force_new, device_id=current_device)

        hWnd = win32gui.FindWindowEx(parent_hwnd, None, None, 'MuMuPlayer')
        logger.debug(f"hWnd={hWnd}")
        
        if hWnd == 0:
            # print(f"警告: 未找到MuMuPlayer子窗口")
            # 尝试使用备用的ADB截图方法
            logger.debug("未找到MuMuPlayer子窗口，使用备用ADB截图")
            return screenshot1(force_new=force_new, device_id=current_device)

        # 获取窗口大小
        logger.debug("开始获取窗口大小")
        left, top, right, bot = win32gui.GetWindowRect(hWnd)
        width = right - left
        height = bot - top
        logger.debug(f"窗口大小 width={width}, height={height}")

        # 返回句柄窗口的设备环境
        logger.debug("开始获取设备环境")
        hWndDC = win32gui.GetWindowDC(hWnd)

        # 创建设备描述表
        logger.debug("创建设备描述表")
        mfcDC = win32ui.CreateDCFromHandle(hWndDC)

        # 创建内存设备描述表
        logger.debug("创建内存设备描述表")
        saveDC = mfcDC.CreateCompatibleDC()

        # 创建位图对象保存图片
        logger.debug("创建位图对象")
        saveBitMap = win32ui.CreateBitmap()
        saveBitMap.CreateCompatibleBitmap(mfcDC, width, height)

        # 将截图保存到saveBitMap
        logger.debug("开始BitBlt操作")
        saveDC.SelectObject(saveBitMap)
        saveDC.BitBlt((0, 0), (width, height), mfcDC, (0, 0), win32con.SRCCOPY)
        logger.debug("BitBlt操作完成")

        # 获取位图信息
        logger.debug("获取位图信息")
        bmpinfo = saveBitMap.GetInfo()
        bmpstr = saveBitMap.GetBitmapBits(True)

        # 将位图转换为 NumPy 数组
        logger.debug("转换为NumPy数组")
        img = np.frombuffer(bmpstr, dtype='uint8')
        img.shape = (height, width, 4)  # 假设位图是32位图像（4通道）

        # 释放资源
        logger.debug("释放资源")
        win32gui.DeleteObject(saveBitMap.GetHandle())
        saveDC.DeleteDC()
        mfcDC.DeleteDC()
        win32gui.ReleaseDC(hWnd, hWndDC)

        # 转换为3通道BGR格式（OpenCV标准格式）
        # Windows截图是BGRA格式，需要转换为BGR
        logger.debug("转换为BGR格式")
        img_bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        
        # 检查图像是否全黑
        logger.debug("检查图像是否全黑")
        if np.max(img_bgr) == 0:
            # print(f"警告: 截图全黑，窗口可能被遮挡或最小化")
            # print(f"窗口句柄: parent_hwnd={parent_hwnd}, hWnd={hWnd}")
            # print(f"窗口位置: left={left}, top={top}, right={right}, bot={bot}")
            # 尝试使用备用的ADB截图方法
            logger.debug("截图全黑，使用备用ADB截图")
            return screenshot1()
        
        logger.debug("screenshot()函数完成")
        return img_bgr
    
    except Exception as e:
        # print(f"截图失败: {e}")
        # print("尝试使用备用的ADB截图方法")
        logger.debug(f"screenshot()异常: {e}")
        logger.debug(f"使用备用ADB截图，设备: {current_device}")
        return screenshot1(force_new=force_new, device_id=current_device)


@timeit_decorator
def screenshot1(force_new: bool = False, device_id: str = None):
    """
    使用 adb exec-out screencap -p 命令获取截图，并返回图像数据。
    支持多设备缓存，大幅提升截图效率。

    Args:
        force_new: 是否强制获取新截图，忽略缓存
        device_id: 指定的设备ID，如果不提供则使用当前线程的设备
    
    Returns:
        image (numpy.ndarray): 截图的图像数据。
    """
    logger.debug(f"screenshot1()函数开始，device_id={device_id}")
    current_device = device_id or get_current_adb_device()
    logger.debug(f"current_device={current_device}")
    
    def _take_screenshot():
        """内部截图函数"""
        current_adb_path = get_adb_path()
        cmd = f'"{current_adb_path}" -s {current_device} exec-out screencap -p'
        
        # 仅在DEBUG模式记录ADB命令
        if logger.isEnabledFor(10):  # DEBUG level = 10
            log_adb_command(f"screenshot: {current_device}", success=True)
        
        process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        stdout, stderr = process.communicate()
        
        # 检查是否有错误输出
        stderr_decoded = stderr.decode(encoding, errors='ignore')
        if stderr_decoded:
            logger.error(f'ADB截图错误信息: {stderr_decoded.strip()}')
            return None

        # 检查输出数据大小
        if len(stdout) < 100:  # PNG文件至少应该有100字节
            logger.error(f"ADB截图数据太小，可能失败。数据: {stdout[:50]}")
            return None

        # 处理截图数据
        screenshot_bytes = stdout
        
        # 将字节数据转换为 NumPy 数组
        try:
            # 首先尝试直接解码原始数据
            buffer = np.frombuffer(screenshot_bytes, np.uint8)
            
            image = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
            if image is not None:
                return image
            
            # 如果直接解码失败，尝试处理换行符
            screenshot_bytes_processed = stdout.replace(b'\r\r\n', b'\n')
            
            buffer_processed = np.frombuffer(screenshot_bytes_processed, np.uint8)
            image = cv2.imdecode(buffer_processed, cv2.IMREAD_COLOR)
            return image
            
        except Exception as e:
            logger.error(f"截图数据处理失败: {e}")
            return None
    
    # 使用全局缓存系统获取截图，支持多设备
    from module.base.global_cache_manager import get_cached_screenshot
    return get_cached_screenshot(current_device, force_new)


def swipe_down():
    """
    使用 adb shell input swipe 命令模拟从上往下的滑动。

    Returns:
        bool: 操作是否成功。
    """
    import os
    # 定义起始和结束坐标，可以根据实际屏幕分辨率进行调整
    start_x = 299  # 起始点 x 坐标
    start_y = 430  # 起始点 y 坐标
    end_x = 299  # 终点 x 坐标
    end_y = 213  # 终点 y 坐标

    duration = 500  # 滑动持续时间，单位毫秒

    # 构建 adb 命令
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    cmd = f'"{current_adb_path}" -s {current_device} shell input swipe {start_x} {start_y} {end_x} {end_y} {duration}'
    
    process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    stdout, stderr = process.communicate()

    # 检查是否有错误输出
    stderr_decoded = stderr.decode(encoding, errors='ignore')
    if stderr_decoded:
        logger.error(f'错误: {stderr_decoded.strip()}')
        return False

    return True
def swipe_down_high():
    """
    使用 adb shell input swipe 命令模拟从上往下的滑动。

    Returns:
        bool: 操作是否成功。
    """
    import os
    # 定义起始和结束坐标，可以根据实际屏幕分辨率进行调整
    start_x = 299  # 起始点 x 坐标
    start_y = 430  # 起始点 y 坐标
    end_x = 299  # 终点 x 坐标
    end_y = 200  # 终点 y 坐标

    duration = 500  # 滑动持续时间，单位毫秒

    # 构建 adb 命令
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    cmd = f'"{current_adb_path}" -s {current_device} shell input swipe {start_x} {start_y} {end_x} {end_y} {duration}'
    
    process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    stdout, stderr = process.communicate()

    # 检查是否有错误输出
    stderr_decoded = stderr.decode(encoding, errors='ignore')
    if stderr_decoded:
        logger.error(f'错误: {stderr_decoded.strip()}')
        return False

    return True

def swipe_up():
    """
    使用 adb shell input swipe 命令模拟从上往下的滑动。

    Returns:
        bool: 操作是否成功。
    """
    import os
    # 定义起始和结束坐标，可以根据实际屏幕分辨率进行调整
    start_x = 299  # 起始点 x 坐标
    start_y = 213  # 起始点 y 坐标
    end_x = 299  # 终点 x 坐标
    end_y = 430  # 终点 y 坐标
    duration = 500  # 滑动持续时间，单位毫秒

    # 构建 adb 命令
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    cmd = f'"{current_adb_path}" -s {current_device} shell input swipe {start_x} {start_y} {end_x} {end_y} {duration}'
    
    process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    stdout, stderr = process.communicate()

    # 检查是否有错误输出
    stderr_decoded = stderr.decode(encoding, errors='ignore')
    if stderr_decoded:
        logger.error(f'错误: {stderr_decoded.strip()}')
        return False

    return True


def swipe_up_quarter():
    """
    使用 adb shell input swipe 命令模拟上拉1/4距离的滑动。
    
    Returns:
        bool: 操作是否成功。
    """
    import os
    # 定义起始和结束坐标，上拉1/4距离
    start_x = 299  # 起始点 x 坐标
    start_y = 360  # 起始点 y 坐标（比swipe_down的终点213高一些）
    end_x = 299  # 终点 x 坐标
    end_y = 430  # 终点 y 坐标（和swipe_down的起点相同）
    duration = 200  # 滑动持续时间较短，单位毫秒

    # 构建 adb 命令
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    cmd = f'"{current_adb_path}" -s {current_device} shell input swipe {start_x} {start_y} {end_x} {end_y} {duration}'
    
    process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    stdout, stderr = process.communicate()

    # 检查是否有错误输出
    stderr_decoded = stderr.decode(encoding, errors='ignore')
    if stderr_decoded:
        logger.error(f'错误: {stderr_decoded.strip()}')
        return False

    return True


def screenshot_area(area=None, device_id=None):
    # 如果指定了device_id，临时设置当前设备
    if device_id:
        set_current_adb_device(device_id)
        # 验证设备ID是否正确设置
        actual_device = get_current_adb_device()
        logger.info(f"🎯 截图设备调试 - 传入设备: {device_id}, 实际使用: {actual_device}")
    
    # 强制获取新截图，跳过缓存以避免跨设备污染，直接传入device_id
    image = screenshot(force_new=True, device_id=device_id)
    
    # 检查截图是否成功
    if image is None:
        logger.error("screenshot_area: 截图失败，返回None")
        return None
    
    # 如果指定了 area，则裁剪图像
    if area is not None:
        x1, y1, x2, y2 = area
        # 确保坐标在图像范围内
        height, width = image.shape[:2]
        x1 = max(0, min(x1, width - 1))
        x2 = max(0, min(x2, width - 1))
        y1 = max(0, min(y1, height - 1))
        y2 = max(0, min(y2, height - 1))
        # 裁剪图像
        image = image[y1:y2, x1:x2]

    return image


@timeit_decorator
def tap(x, y):
    import os
    # 获取系统默认编码
    encoding = locale.getpreferredencoding()

    # 构建命令
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    
    # 仅在DEBUG模式记录tap命令
    if logger.isEnabledFor(10):  # DEBUG level = 10
        log_adb_command(f"tap: {x},{y} on {current_device}")

    # 强制使用连接池优化
    try:
        from module.base.method.adb_connection_pool import optimize_adb_click
        optimize_adb_click(x, y, current_device, current_adb_path)
        return
    except Exception as e:
        logger.debug(f"[ADB连接池] 点击失败，降级到传统模式: {e}")
    
    # 降级到原始方式
    cmd = f'"{current_adb_path}" -s {current_device} shell input tap {x} {y}'
    
    # 执行命令
    process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    stdout, stderr = process.communicate()

    # 解码输出
    stderr_decoded = stderr.decode(encoding, errors='ignore')

    # 检查错误输出
    if stderr_decoded:
        logger.error(f'错误: {stderr_decoded.strip()}')


@timeit_decorator
def start_yys():
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    
    # 使用连接池模式
    try:
        from module.base.method.adb_connection_pool import optimize_monkey_start
        optimize_monkey_start('com.netease.onmyoji.wyzymnqsd_cps', current_device, current_adb_path)
        logger.info(f"[设备{current_device}] 启动应用")
    except Exception as e:
        logger.warning(f"[ADB连接池] 启动应用失败，降级到传统模式: {e}")
        # 降级到原始方式
        cmd = f'"{current_adb_path}" -s {current_device} shell monkey -p com.netease.onmyoji.wyzymnqsd_cps -v 1'
        process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        stdout, stderr = process.communicate()
    
    if not check_yys_running():
        start_yys()
def start_yys_jian_rong():
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    
    # 使用连接池模式
    try:
        from module.base.method.adb_connection_pool import optimize_start_app
        optimize_start_app('com.netease.onmyoji.wyzymnqsd_cps', 'com.netease.onmyoji.Launcher', 
                          current_device, current_adb_path)
        logger.info(f"[设备{current_device}] 应用已成功启动")
    except Exception as e:
        logger.warning(f"[ADB连接池] 启动应用失败，降级到传统模式: {e}")
        # 降级到原始方式
        cmd = f'"{current_adb_path}" -s {current_device} shell am start -n com.netease.onmyoji.wyzymnqsd_cps/com.netease.onmyoji.Launcher'
        process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        stdout, stderr = process.communicate()
        logger.info(f"[设备{current_device}] 应用已启动")


@timeit_decorator
def start_yys1():
    # 获取系统默认编码
    encoding = locale.getpreferredencoding()

    # 构建命令

    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    cmd = f'"{current_adb_path}" -s {current_device} shell monkey -p com.netease.onmyoji.wyzymnqsd_cps -v 1'

    # 执行命令
    process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    stdout, stderr = process.communicate()

    # 解码输出
    stderr_decoded = stderr.decode(encoding, errors='ignore')

    # 检查错误输出
    if stderr_decoded:
        logger.error(f'错误: {stderr_decoded.strip()}')
def check_yys_running():
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    
    # 使用连接池的检查函数
    try:
        from module.base.method.adb_connection_pool import optimize_check_app_running
        result = optimize_check_app_running('com.netease.onmyoji.wyzymnqsd_cps', current_device, current_adb_path)
        if result:
            logger.debug('阴阳师正在运行')
        else:
            logger.debug(f'[设备{current_device}] 应用未运行')
        return result
    except Exception as e:
        logger.debug(f"[ADB连接池] 检查应用失败，降级到传统模式: {e}")
        # 降级到原始方式
        encoding = locale.getpreferredencoding()
        cmd = f'"{current_adb_path}" -s {current_device} shell pidof com.netease.onmyoji.wyzymnqsd_cps'
        process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        stdout, stderr = process.communicate()
        stdout_decoded = stdout.decode(encoding, errors='ignore')
        return len(stdout_decoded.strip()) > 0

@timeit_decorator
def close_yys():
    current_adb_path = get_adb_path()
    current_device = get_current_adb_device()
    
    # 使用连接池模式
    try:
        from module.base.method.adb_connection_pool import optimize_stop_app
        optimize_stop_app('com.netease.onmyoji.wyzymnqsd_cps', current_device, current_adb_path)
        logger.info(f"[设备{current_device}] 应用已停止")
    except Exception as e:
        logger.warning(f"[ADB连接池] 停止应用失败，降级到传统模式: {e}")
        # 降级到原始方式
        cmd = f'"{current_adb_path}" -s {current_device} shell am force-stop com.netease.onmyoji.wyzymnqsd_cps'
        process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        stdout, stderr = process.communicate()
    if check_yys_running():
        close_yys()
def start_mumu_emulator():
    try:
        # 使用Popen执行命令
        process = subprocess.Popen(
            [r'D:/Program Files/Netease/MuMuPlayer-12.0/shell/MuMuManager.exe', 'api', '-v', str(id), 'launch_player'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式获取输出
            creationflags=CREATE_NO_WINDOW  # 隐藏控制台窗口
        )

        # 获取标准输出和错误输出
        stdout, stderr = process.communicate()

        # 检查是否有错误输出
        if process.returncode == 0:
            print("模拟器成功启动")
            print("标准输出:", stdout)
        else:
            print(f"启动模拟器时发生错误，返回码: {process.returncode}")
            print("错误输出:", stderr)

    except FileNotFoundError:
        print("未找到MuMuManager.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")


def shutdown_mumu_emulator():
    try:
        # 使用Popen执行命令
        process = subprocess.Popen(
            [r'D:/Program Files/Netease/MuMuPlayer-12.0/shell/MuMuManager.exe', 'api', '-v', str(id),
             'shutdown_player'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式获取输出
            creationflags=CREATE_NO_WINDOW  # 隐藏控制台窗口
        )

        # 获取标准输出和错误输出
        stdout, stderr = process.communicate()

        # 检查是否有错误输出
        if process.returncode == 0:
            print("模拟器成功关闭")
            print("标准输出:", stdout)
        else:
            print(f"关闭模拟器时发生错误，返回码: {process.returncode}")
            print("错误输出:", stderr)

    except FileNotFoundError:
        print("未找到MuMuManager.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")


def state_mumu_emulator():
    try:
        # 使用Popen执行命令
        process = subprocess.Popen(
            [r'D:/Program Files/Netease/MuMuPlayer-12.0/shell/MuMuManager.exe', 'api', '-v', str(id),
             'player_state'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式获取输出
            creationflags=CREATE_NO_WINDOW  # 隐藏控制台窗口
        )

        # 获取标准输出和错误输出
        stdout, stderr = process.communicate()

        # 检查是否有错误输出
        if process.returncode == 0:
            print("模拟器状态查询成功")
            print("模拟器状态:", stdout)
            if 'start_finished' in stdout:
                print("启动成功")
                return True
        else:
            print(f"查询模拟器状态时发生错误，返回码: {process.returncode}")
            print("错误输出:", stderr)

    except FileNotFoundError:
        print("未找到MuMuManager.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")

