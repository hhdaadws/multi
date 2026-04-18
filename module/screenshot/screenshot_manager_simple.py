"""
简化版截图管理器 - 处理依赖缺失的情况
"""

import time
import os
import json
import subprocess
import tempfile
import platform
from typing import Optional, Dict, Any
from collections import OrderedDict
from datetime import datetime


def get_no_window_subprocess_args():
    """获取防止Windows闪黑框的subprocess参数
    
    Returns:
        dict: 包含startupinfo和creationflags的字典，可直接传给subprocess
    """
    kwargs = {}
    
    # 只在Windows系统上添加防闪黑框参数
    if platform.system() == 'Windows':
        # 方法51: 使用STARTUPINFO
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
        kwargs['startupinfo'] = startupinfo
        
        # 方法52: 使用CREATE_NO_WINDOW标志（Python 3.7+）
        if hasattr(subprocess, 'CREATE_NO_WINDOW'):
            kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
    
    return kwargs

# 尝试导入可选依赖
try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False
    print("警告: numpy未安装，部分功能不可用")

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False
    print("警告: opencv-python未安装，部分功能不可用")

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    print("警告: PIL未安装，部分功能不可用")

try:
    import win32gui
    HAS_WIN32GUI = True
except ImportError:
    HAS_WIN32GUI = False
    print("警告: win32gui未安装，窗口查找功能不可用")

try:
    import ctypes
    HAS_CTYPES = True
except ImportError:
    HAS_CTYPES = False
    print("警告: ctypes不可用，Nemu截图不可用")

try:
    from .nemu_ipc_wrapper import get_nemu_ipc_wrapper
    HAS_NEMU_IPC = True
except ImportError:
    HAS_NEMU_IPC = False
    print("警告: NemuIPC不可用，将使用传统方法")


class SimpleScreenshotManager:
    """简化版截图管理器"""
    
    def __init__(self, config_path: str = "C:/data/config/screenshot_config.json"):
        self.config_path = config_path
        self.config = self._load_config()
        self.cache = OrderedDict()
        self.max_cache_size = 50
        self.benchmark_results = {}
        
    def _load_config(self) -> dict:
        """加载配置"""
        default_config = {
            "method": "auto",
            "adb_path": "adb",
            "adb_device": None
        }
        
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    loaded_config = json.load(f)
                    # 清理adb_path中的引号
                    if 'adb_path' in loaded_config:
                        adb_path = loaded_config['adb_path']
                        # 移除r'...'格式
                        if adb_path.startswith("r'") and adb_path.endswith("'"):
                            adb_path = adb_path[2:-1]
                        elif adb_path.startswith("'") and adb_path.endswith("'"):
                            adb_path = adb_path[1:-1]
                        elif adb_path.startswith('"') and adb_path.endswith('"'):
                            adb_path = adb_path[1:-1]
                        loaded_config['adb_path'] = adb_path
                    default_config.update(loaded_config)
            except Exception as e:
                print(f"加载配置失败: {e}")
        
        # 尝试从通用设置中获取ADB路径
        general_config_path = "C:/data/config/multi_emulator_config.json"
        if os.path.exists(general_config_path):
            try:
                with open(general_config_path, 'r', encoding='utf-8') as f:
                    general_config = json.load(f)
                    if 'general' in general_config and 'adb_path' in general_config['general']:
                        adb_path = general_config['general']['adb_path']
                        # 清理路径
                        if adb_path.startswith("r'") and adb_path.endswith("'"):
                            adb_path = adb_path[2:-1]
                        elif adb_path.startswith("'") and adb_path.endswith("'"):
                            adb_path = adb_path[1:-1]
                        elif adb_path.startswith('"') and adb_path.endswith('"'):
                            adb_path = adb_path[1:-1]
                        if adb_path and os.path.exists(adb_path):
                            default_config['adb_path'] = adb_path
                            print(f"使用ADB路径: {adb_path}")
            except Exception as e:
                print(f"加载通用配置失败: {e}")
        
        return default_config
    
    def benchmark_methods(self, window_name: Optional[str] = None, 
                         iterations: int = 3,
                         save_screenshots: bool = True) -> Dict[str, float]:
        """
        基准测试所有截图方式
        
        Args:
            window_name: 窗口名称
            iterations: 测试次数
            save_screenshots: 是否保存测试截图
        """
        print("开始截图方式基准测试...")
        results = {}
        screenshots = {}
        
        # 创建截图保存目录
        if save_screenshots:
            screenshot_dir = "C:/data/benchmark_screenshots/"
            os.makedirs(screenshot_dir, exist_ok=True)
            print(f"截图将保存到: {screenshot_dir}")
        
        # 测试ADB
        print("\n测试ADB截图...")
        adb_times = []
        adb_screenshot = None
        for i in range(iterations):
            start = time.time()
            try:
                img = self._test_adb(return_image=True)
                if img is not None:
                    adb_times.append((time.time() - start) * 1000)
                    print(f"  ADB测试 {i+1}/{iterations}: {adb_times[-1]:.1f}ms")
                    if adb_screenshot is None:
                        adb_screenshot = img
                else:
                    print(f"  ADB测试 {i+1}/{iterations}: 失败")
            except Exception as e:
                print(f"  ADB测试失败: {e}")
        
        if adb_times:
            results["adb"] = sum(adb_times) / len(adb_times)
            print(f"ADB平均耗时: {results['adb']:.1f}ms")
            if save_screenshots and adb_screenshot is not None:
                self._save_screenshot(adb_screenshot, f"{screenshot_dir}adb_test.png")
                screenshots["adb"] = adb_screenshot
        else:
            results["adb"] = -1
            print("ADB截图不可用")
        
        # Win32截图已删除，跳过
        results["win32"] = -1
        print("Win32截图已禁用")
        
        # 测试NemuIPC
        if HAS_NEMU_IPC:
            print("\n测试NemuIPC截图...")
            nemu_times = []
            nemu_screenshot = None
            
            # 初始化NemuIPC
            nemu_wrapper = get_nemu_ipc_wrapper()
            adb_path = self.config.get("adb_path", "adb")
            if nemu_wrapper.initialize(adb_path):
                for i in range(iterations):
                    start = time.time()
                    try:
                        img = nemu_wrapper.screenshot(timeout=0.2)
                        if img is not None:
                            nemu_times.append((time.time() - start) * 1000)
                            print(f"  NemuIPC测试 {i+1}/{iterations}: {nemu_times[-1]:.1f}ms")
                            if nemu_screenshot is None:
                                nemu_screenshot = img
                        else:
                            print(f"  NemuIPC测试 {i+1}/{iterations}: 失败")
                    except Exception as e:
                        print(f"  NemuIPC测试失败: {e}")
            else:
                print("  NemuIPC初始化失败")
            
            if nemu_times:
                results["nemu"] = sum(nemu_times) / len(nemu_times)
                print(f"NemuIPC平均耗时: {results['nemu']:.1f}ms")
                if save_screenshots and nemu_screenshot is not None:
                    self._save_screenshot(nemu_screenshot, f"{screenshot_dir}nemu_ipc_test.png")
                    screenshots["nemu"] = nemu_screenshot
            else:
                results["nemu"] = -1
                print("NemuIPC截图不可用")
        else:
            results["nemu"] = -1
            print("NemuIPC模块不可用")
        
        # 找出最快的方法
        valid_results = {k: v for k, v in results.items() if v > 0}
        if valid_results:
            fastest = min(valid_results, key=valid_results.get)
            print(f"\n[OK] 最快的截图方式: {fastest.upper()} ({results[fastest]:.1f}ms)")
            self.config["optimal_method"] = fastest
        else:
            print("\n[ERROR] 没有可用的截图方式")
        
        # 保存结果
        self.benchmark_results = results
        self._save_benchmark_results()
        
        print(f"\n基准测试完成，结果: {results}")
        if save_screenshots:
            print(f"测试截图已保存到: {screenshot_dir}")
        
        return results
    
    def _test_adb(self, return_image: bool = False):
        """测试ADB截图"""
        try:
            # 检查ADB是否可用
            adb_path = self.config.get("adb_path", "adb")
            print(f"ADB路径: {adb_path}")
            
            # 检查文件是否存在
            if not os.path.exists(adb_path):
                print(f"ADB文件不存在: {adb_path}")
                # 尝试常见路径
                common_paths = [
                    "D:\\Program Files\\Netease\\MuMuPlayer-12.0\\nx_main\\adb.exe",
                    "D:\\Program Files\\Netease\\MuMuPlayer-12.0\\shell\\adb.exe",
                    "C:\\Program Files\\Netease\\MuMuPlayer-12.0\\nx_main\\adb.exe",
                    "C:\\Program Files\\Netease\\MuMuPlayer-12.0\\shell\\adb.exe",
                ]
                for path in common_paths:
                    if os.path.exists(path):
                        print(f"找到ADB: {path}")
                        adb_path = path
                        self.config['adb_path'] = path
                        break
                else:
                    return False
            
            result = subprocess.run([adb_path, "devices"], 
                                  capture_output=True, 
                                  text=True,
                                  timeout=5,
                                  **get_no_window_subprocess_args())
            
            print(f"ADB devices输出: {result.stdout}")
            
            if result.returncode != 0:
                print(f"ADB命令执行失败: {result.stderr}")
                return False
            
            # 检查是否有设备连接
            lines = result.stdout.strip().split('\n')
            if len(lines) <= 1 or 'device' not in result.stdout:
                print("没有ADB设备连接")
                print("请确保模拟器已启动并连接")
                # 尝试连接MuMu默认端口
                print("尝试连接MuMu模拟器默认端口...")
                for port in [16384, 16416, 16448, 7555]:
                    connect_result = subprocess.run(
                        [adb_path, "connect", f"127.0.0.1:{port}"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                        **get_no_window_subprocess_args()
                    )
                    print(f"连接127.0.0.1:{port}: {connect_result.stdout.strip()}")
                    if "connected" in connect_result.stdout.lower():
                        break
                
                # 再次检查设备
                result = subprocess.run([adb_path, "devices"], 
                                      capture_output=True, 
                                      text=True,
                                      timeout=5,
                                      **get_no_window_subprocess_args())
                if 'device' not in result.stdout:
                    return False
            
            # 优化的ADB截图方法
            temp_file = tempfile.mktemp(suffix='.png')
            device_path = "/sdcard/screenshot.png"
            
            device_opt = []
            if self.config.get("adb_device"):
                device_opt = ["-s", self.config["adb_device"]]
            
            # 方法1: 尝试直接输出到stdout（更快）
            try:
                result = subprocess.run([adb_path] + device_opt + ["exec-out", "screencap", "-p"],
                                      capture_output=True,
                                      timeout=3,
                                      **get_no_window_subprocess_args())
                if result.returncode == 0 and result.stdout:
                    with open(temp_file, 'wb') as f:
                        f.write(result.stdout)
                    print("使用exec-out方式截图成功")
                else:
                    raise Exception("exec-out方式失败")
            except:
                # 方法2: 传统的文件方式（更兼容）
                print("使用传统文件方式截图...")
                result = subprocess.run([adb_path] + device_opt + ["shell", "screencap", "-p", device_path],
                                      capture_output=True,
                                      timeout=5,
                                      **get_no_window_subprocess_args())
                
                if result.returncode != 0:
                    print("ADB截图命令失败")
                    return False
                
                # 拉取文件
                result = subprocess.run([adb_path] + device_opt + ["pull", device_path, temp_file],
                                      capture_output=True,
                                      timeout=5,
                                      **get_no_window_subprocess_args())
                
                # 清理设备上的文件
                subprocess.run([adb_path] + device_opt + ["shell", "rm", device_path],
                             capture_output=True,
                             timeout=1,
                             **get_no_window_subprocess_args())
            
            if os.path.exists(temp_file):
                if return_image:
                    # 读取图像并返回
                    if HAS_CV2:
                        img = cv2.imread(temp_file)
                        os.remove(temp_file)
                        return img
                    else:
                        from PIL import Image
                        img = Image.open(temp_file)
                        os.remove(temp_file)
                        return img
                else:
                    os.remove(temp_file)
                    return True
            
            return None if return_image else False
            
        except subprocess.TimeoutExpired:
            print("ADB命令超时")
            return False
        except FileNotFoundError:
            print(f"找不到ADB程序: {self.config.get('adb_path', 'adb')}")
            return False
        except Exception as e:
            print(f"ADB测试异常: {e}")
            return False
    
    
    def _test_nemu(self, window_name: Optional[str] = None, return_image: bool = False):
        """测试Nemu截图"""
        if not HAS_CTYPES:
            return None if return_image else False
        
        try:
            # 从配置中获取ADB路径，推导nemu-api.dll路径
            adb_path = self.config.get("adb_path", "adb")
            dll_paths = []
            
            # 如果有ADB路径，尝试在同级目录的x86文件夹中查找
            if adb_path and adb_path != "adb" and os.path.exists(adb_path):
                adb_dir = os.path.dirname(adb_path)
                # 同级目录的x86文件夹
                dll_paths.append(os.path.join(adb_dir, "x86", "nemu-api.dll"))
                # 同级目录
                dll_paths.append(os.path.join(adb_dir, "nemu-api.dll"))
                # 上级目录的shell文件夹
                dll_paths.append(os.path.join(os.path.dirname(adb_dir), "shell", "nemu-api.dll"))
                print(f"基于ADB路径 {adb_path} 查找nemu-api.dll:")
                for path in dll_paths[:3]:
                    print(f"  尝试: {path}")
            
            # 添加通用路径
            dll_paths.extend([
                "C:/Program Files/Netease/MuMuPlayer-12.0/shell/nemu-api.dll",
                "C:/Program Files/Netease/MuMuPlayer-12.0/nx_main/x86/nemu-api.dll",
                "C:/Program Files (x86)/Netease/MuMuPlayer-12.0/shell/nemu-api.dll",
                "C:/Program Files (x86)/Netease/MuMuPlayer-12.0/nx_main/x86/nemu-api.dll",
                "D:/Program Files/Netease/MuMuPlayer-12.0/shell/nemu-api.dll",
                "D:/Program Files/Netease/MuMuPlayer-12.0/nx_main/x86/nemu-api.dll",
                "./nemu-api.dll"
            ])
            
            dll = None
            for path in dll_paths:
                if os.path.exists(path):
                    try:
                        dll = ctypes.CDLL(path)
                        print(f"加载nemu-api.dll成功: {path}")
                        break
                    except Exception as e:
                        print(f"加载{path}失败: {e}")
            
            if not dll:
                print("未找到nemu-api.dll")
                return None if return_image else False
            
            # 尝试列出DLL中的函数
            try:
                print("尝试枚举DLL导出函数...")
                # 使用ctypes获取GetProcAddress
                kernel32 = ctypes.windll.kernel32
                
                # 尝试一些可能的函数名
                possible_functions = [
                    "nemu_capture_display",
                    "nemu_capture_screen", 
                    "nemu_screenshot",
                    "capture_display",
                    "capture_screen",
                    "screenshot",
                    "CaptureDisplay",
                    "CaptureScreen",
                    "Screenshot",
                    "nemu_get_screenshot",
                    "get_screenshot"
                ]
                
                found_functions = []
                for func_name in possible_functions:
                    try:
                        func = getattr(dll, func_name)
                        if func:
                            found_functions.append(func_name)
                            print(f"  找到函数: {func_name}")
                    except AttributeError:
                        continue
                
                if found_functions:
                    print(f"可用函数: {found_functions}")
                else:
                    print("未找到任何已知的截图函数")
                    return None if return_image else False
                    
            except Exception as e:
                print(f"函数枚举失败: {e}")
            
            # 获取窗口句柄
            if not HAS_WIN32GUI:
                print("需要win32gui来获取窗口句柄")
                return None if return_image else False
            
            hwnd = 0
            if window_name:
                hwnd = win32gui.FindWindow(None, window_name)
                if hwnd:
                    print(f"找到指定窗口: {window_name}")
            
            if not hwnd:
                # 尝试查找MuMu窗口
                for name in ["MuMu模拟器12", "MuMu Player 12", "MuMu模拟器"]:
                    hwnd = win32gui.FindWindow(None, name)
                    if hwnd:
                        print(f"找到窗口: {name}")
                        break
            
            if not hwnd:
                print("未找到MuMu模拟器窗口")
                return None if return_image else False
            
            # 选择可用的截图函数
            capture_func = None
            if found_functions:
                # 优先选择包含"capture"和"display"的函数
                for func_name in found_functions:
                    if "capture" in func_name.lower() and "display" in func_name.lower():
                        capture_func = getattr(dll, func_name)
                        print(f"使用函数: {func_name}")
                        break
                
                # 如果没找到，使用第一个可用的函数
                if not capture_func:
                    func_name = found_functions[0]
                    capture_func = getattr(dll, func_name)
                    print(f"使用函数: {func_name}")
            
            if not capture_func:
                print("没有可用的截图函数")
                return None if return_image else False
            
            # 尝试设置函数签名（可能因API不同而失败）
            try:
                capture_func.argtypes = [
                    ctypes.c_int,  # handle
                    ctypes.c_uint,  # display_id  
                    ctypes.c_int,  # width
                    ctypes.c_int,  # height
                    ctypes.POINTER(ctypes.c_ubyte),  # buffer
                    ctypes.c_int  # buffer_size
                ]
                capture_func.restype = ctypes.c_int
                print("函数签名设置成功")
            except Exception as e:
                print(f"设置函数签名失败: {e}")
            
            # 截图
            width, height = 960, 540
            buffer_size = width * height * 4  # RGBA
            buffer = (ctypes.c_ubyte * buffer_size)()
            
            try:
                result = capture_func(hwnd, 0, width, height, buffer, buffer_size)
                print(f"截图函数调用结果: {result}")
            except Exception as e:
                print(f"截图函数调用失败: {e}")
                # 尝试简化的参数调用
                try:
                    print("尝试简化参数调用...")
                    result = capture_func(hwnd, buffer, buffer_size)
                    print(f"简化调用结果: {result}")
                except Exception as e2:
                    print(f"简化调用也失败: {e2}")
                    return None if return_image else False
            
            if result == 0:
                if return_image:
                    if HAS_CV2 and HAS_NUMPY:
                        import numpy as np
                        # 转换为numpy数组
                        image = np.frombuffer(buffer, dtype=np.uint8)
                        image = image.reshape((height, width, 4))
                        # RGBA转BGR
                        image = cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
                        return image
                    elif HAS_PIL:
                        # 使用PIL
                        img_data = bytes(buffer)
                        img = Image.frombytes('RGBA', (width, height), img_data)
                        return img
                    else:
                        print("需要安装PIL或opencv-python来处理图像")
                        return None
                else:
                    return True
            else:
                print(f"nemu_capture_display返回错误: {result}")
                return None if return_image else False
                
        except Exception as e:
            print(f"Nemu测试异常: {e}")
            return None if return_image else False
    
    def _save_screenshot(self, image, filepath: str):
        """保存截图"""
        try:
            if HAS_CV2 and HAS_NUMPY:
                import numpy as np
                if isinstance(image, np.ndarray):
                    cv2.imwrite(filepath, image)
                    print(f"截图已保存: {filepath}")
                    return
            
            if hasattr(image, 'save'):
                # PIL Image
                image.save(filepath)
                print(f"截图已保存: {filepath}")
                return
            
            print(f"无法保存截图，未知的图像类型: {type(image)}")
        except Exception as e:
            print(f"保存截图失败: {e}")
    
    def _save_benchmark_results(self):
        """保存基准测试结果"""
        try:
            self.config["benchmark_results"] = self.benchmark_results
            os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
            print(f"基准测试结果已保存到: {self.config_path}")
        except Exception as e:
            print(f"保存基准测试结果失败: {e}")
    
    def get_statistics(self) -> Dict[str, Any]:
        """获取统计信息"""
        return {
            "cache_size": len(self.cache),
            "performance": {},
            "benchmark_results": self.benchmark_results,
            "optimal_method": "adb",
            "config": self.config
        }
    
    def clear_cache(self):
        """清空缓存"""
        self.cache.clear()
        print("缓存已清空")
    
    def screenshot(self, window_name: str = None, use_cache: bool = True):
        """
        智能截图方法
        
        Args:
            window_name: 窗口名称
            use_cache: 是否使用缓存
            
        Returns:
            numpy.ndarray: 截图图像，BGR格式
        """
        # 根据基准测试结果选择最优方法
        if hasattr(self, 'benchmark_results') and self.benchmark_results:
            # 找到可用且最快的方法
            available_methods = {k: v for k, v in self.benchmark_results.items() if v > 0}
            if available_methods:
                optimal_method = min(available_methods, key=available_methods.get)
            else:
                optimal_method = "adb"  # 默认
        else:
            optimal_method = "adb"  # 默认
        
        print(f"使用截图方法: {optimal_method}")
        
        if optimal_method == "adb":
            return self._test_adb(return_image=True)
        elif optimal_method == "nemu":
            if HAS_NEMU_IPC:
                nemu_wrapper = get_nemu_ipc_wrapper()
                adb_path = self.config.get("adb_path", "adb")
                if nemu_wrapper.initialize(adb_path):
                    return nemu_wrapper.screenshot()
            # 降级到ADB
            return self._test_adb(return_image=True)
        else:
            # 默认使用ADB
            return self._test_adb(return_image=True)


# 使用简化版管理器
def get_screenshot_manager():
    """获取截图管理器（简化版）"""
    return SimpleScreenshotManager()