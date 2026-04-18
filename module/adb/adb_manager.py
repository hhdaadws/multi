"""
现代化ADB管理器 - 支持多模拟器并发操作
"""

import os
import subprocess
import threading
import time
import locale
import platform
from typing import Dict, Optional, List, Any, Tuple
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError

from .exceptions import ADBError, DeviceNotFoundError, CommandTimeoutError, DeviceOfflineError


def get_no_window_subprocess_args():
    """获取防止Windows闪黑框的subprocess参数
    
    Returns:
        dict: 包含startupinfo和creationflags的字典，可直接传给subprocess
    """
    kwargs = {}
    
    # 只在Windows系统上添加防闪黑框参数
    if platform.system() == 'Windows':
        # 方法1: 使用STARTUPINFO
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
        kwargs['startupinfo'] = startupinfo
        
        # 方法52: 使用CREATE_NO_WINDOW标志（Python 3.7+）
        if hasattr(subprocess, 'CREATE_NO_WINDOW'):
            kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
    
    return kwargs


class ADBManager:
    """
    ADB管理器 - 支持多设备并发操作
    
    Features:
    - 多设备并发支持
    - 线程安全的设备管理
    - 智能重连机制
    - 完整的错误处理
    - 日志集成
    """
    
    def __init__(self, adb_path: str = "adb", default_timeout: int = 30):
        """
        初始化ADB管理器
        
        Args:
            adb_path: ADB可执行文件路径
            default_timeout: 默认命令超时时间(秒)
        """
        self.adb_path = adb_path
        self.default_timeout = default_timeout
        self.encoding = locale.getpreferredencoding()
        
        # 设备管理
        self._devices: Dict[str, Dict[str, Any]] = {}
        self._device_locks: Dict[str, threading.RLock] = {}
        self._global_lock = threading.RLock()
        
        # 线程池用于并发操作
        self._executor = ThreadPoolExecutor(max_workers=10, thread_name_prefix="ADB-Worker")
        
        # 初始化时获取设备列表
        self._refresh_devices()
    
    def _get_device_lock(self, device_id: str) -> threading.RLock:
        """获取设备专用锁"""
        with self._global_lock:
            if device_id not in self._device_locks:
                self._device_locks[device_id] = threading.RLock()
            return self._device_locks[device_id]
    
    def _log(self, message: str, level: str = "INFO", device_id: str = None):
        """写入日志 - 支持设备上下文"""
        try:
            # 尝试使用GUI的日志系统
            from multi_emulator_pyqt import MultiEmulatorMainWindow
            # 这里需要获取主窗口实例，暂时先打印
            print(f"[ADB-{level}] {f'[{device_id}] ' if device_id else ''}{message}")
        except:
            # 回退到简单打印
            print(f"[ADB-{level}] {f'[{device_id}] ' if device_id else ''}{message}")
    
    def _run_command(self, command: List[str], timeout: Optional[int] = None, 
                    capture_output: bool = True) -> Tuple[int, str, str]:
        """
        执行ADB命令
        
        Args:
            command: 命令列表
            timeout: 超时时间
            capture_output: 是否捕获输出
            
        Returns:
            Tuple[returncode, stdout, stderr]
            
        Raises:
            CommandTimeoutError: 命令超时
            ADBError: 其他ADB错误
        """
        if timeout is None:
            timeout = self.default_timeout
        
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE if capture_output else None,
                stderr=subprocess.PIPE if capture_output else None,
                shell=True if os.name == 'nt' else False,
                text=True,
                encoding=self.encoding,
                errors='ignore',
                **get_no_window_subprocess_args()
            )
            
            stdout, stderr = process.communicate(timeout=timeout)
            
            return process.returncode, stdout or "", stderr or ""
            
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise CommandTimeoutError(" ".join(command), timeout)
        except Exception as e:
            raise ADBError(f"Command execution failed: {e}", command=" ".join(command))
    
    def _refresh_devices(self):
        """刷新设备列表"""
        try:
            returncode, stdout, stderr = self._run_command([self.adb_path, "devices", "-l"])
            
            if returncode != 0:
                self._log(f"Failed to get device list: {stderr}", "ERROR")
                return
            
            with self._global_lock:
                # 解析设备列表
                new_devices = {}
                lines = stdout.strip().split('\n')[1:]  # 跳过标题行
                
                for line in lines:
                    if not line.strip():
                        continue
                    
                    parts = line.strip().split()
                    if len(parts) >= 2:
                        device_id = parts[0]
                        status = parts[1]
                        
                        # 解析设备信息
                        info = {'status': status}
                        for part in parts[2:]:
                            if ':' in part:
                                key, value = part.split(':', 1)
                                info[key] = value
                        
                        new_devices[device_id] = info
                
                # 更新设备列表
                old_devices = set(self._devices.keys())
                new_device_ids = set(new_devices.keys())
                
                # 记录设备变化
                added = new_device_ids - old_devices
                removed = old_devices - new_device_ids
                
                if added:
                    self._log(f"New devices detected: {list(added)}")
                if removed:
                    self._log(f"Devices disconnected: {list(removed)}")
                    # 清理已断开设备的锁
                    for device_id in removed:
                        if device_id in self._device_locks:
                            del self._device_locks[device_id]
                
                self._devices = new_devices
                
        except Exception as e:
            self._log(f"Error refreshing devices: {e}", "ERROR")
    
    def get_devices(self, refresh: bool = True) -> Dict[str, Dict[str, Any]]:
        """
        获取设备列表
        
        Args:
            refresh: 是否刷新设备列表
            
        Returns:
            设备字典 {device_id: {status, model, etc.}}
        """
        if refresh:
            self._refresh_devices()
        
        with self._global_lock:
            return self._devices.copy()
    
    def get_device_info(self, device_id: str) -> Optional[Dict[str, Any]]:
        """获取特定设备信息"""
        with self._global_lock:
            return self._devices.get(device_id)
    
    def is_device_online(self, device_id: str) -> bool:
        """检查设备是否在线"""
        device_info = self.get_device_info(device_id)
        return device_info is not None and device_info.get('status') == 'device'
    
    def wait_for_device(self, device_id: str, timeout: int = 60) -> bool:
        """等待设备上线"""
        start_time = time.time()
        self._log(f"Waiting for device {device_id} to come online...", device_id=device_id)
        
        while time.time() - start_time < timeout:
            if self.is_device_online(device_id):
                self._log(f"Device {device_id} is now online", device_id=device_id)
                return True
            time.sleep(1)
            self._refresh_devices()
        
        self._log(f"Timeout waiting for device {device_id}", "WARNING", device_id)
        return False
    
    def execute_command(self, device_id: str, command: List[str], 
                       timeout: Optional[int] = None,
                       check_device: bool = True) -> Tuple[int, str, str]:
        """
        对特定设备执行ADB命令
        
        Args:
            device_id: 目标设备ID
            command: 命令列表（不包含adb和-s device_id部分）
            timeout: 超时时间
            check_device: 是否检查设备状态
            
        Returns:
            Tuple[returncode, stdout, stderr]
        """
        if check_device and not self.is_device_online(device_id):
            raise DeviceNotFoundError(device_id)
        
        # 构建完整命令
        full_command = [self.adb_path, "-s", device_id] + command
        
        # 使用设备锁确保线程安全
        device_lock = self._get_device_lock(device_id)
        with device_lock:
            return self._run_command(full_command, timeout)
    
    def connect_device(self, host: str, port: int = 5555) -> bool:
        """
        连接网络设备
        
        Args:
            host: 主机地址
            port: 端口号
            
        Returns:
            连接是否成功
        """
        device_address = f"{host}:{port}"
        self._log(f"Connecting to {device_address}...")
        
        try:
            returncode, stdout, stderr = self._run_command(
                [self.adb_path, "connect", device_address]
            )
            
            if returncode == 0 and "connected" in stdout.lower():
                self._log(f"Successfully connected to {device_address}")
                self._refresh_devices()
                return True
            else:
                self._log(f"Failed to connect to {device_address}: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Error connecting to {device_address}: {e}", "ERROR")
            return False
    
    def disconnect_device(self, device_id: str) -> bool:
        """断开设备连接"""
        self._log(f"Disconnecting device {device_id}...")
        
        try:
            returncode, stdout, stderr = self._run_command(
                [self.adb_path, "disconnect", device_id]
            )
            
            if returncode == 0:
                self._log(f"Successfully disconnected {device_id}")
                self._refresh_devices()
                return True
            else:
                self._log(f"Failed to disconnect {device_id}: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Error disconnecting {device_id}: {e}", "ERROR")
            return False
    
    def kill_server(self):
        """终止ADB服务器"""
        self._log("Killing ADB server...")
        try:
            self._run_command([self.adb_path, "kill-server"])
            self._log("ADB server killed successfully")
        except Exception as e:
            self._log(f"Error killing ADB server: {e}", "ERROR")
    
    def start_server(self):
        """启动ADB服务器"""
        self._log("Starting ADB server...")
        try:
            self._run_command([self.adb_path, "start-server"])
            self._log("ADB server started successfully")
            self._refresh_devices()
        except Exception as e:
            self._log(f"Error starting ADB server: {e}", "ERROR")
    
    def restart_server(self):
        """重启ADB服务器"""
        self.kill_server()
        time.sleep(1)
        self.start_server()
    
    def cleanup(self):
        """清理资源"""
        self._log("Cleaning up ADB manager...")
        self._executor.shutdown(wait=True)


# 全局ADB管理器实例
_adb_manager: Optional[ADBManager] = None
_manager_lock = threading.Lock()


def get_adb_manager(adb_path: str = None, **kwargs) -> ADBManager:
    """
    获取全局ADB管理器实例
    
    Args:
        adb_path: ADB路径（仅首次创建时有效）
        **kwargs: 其他初始化参数
    """
    global _adb_manager
    
    with _manager_lock:
        if _adb_manager is None:
            # 如果没有提供adb_path，尝试从配置文件读取
            if adb_path is None:
                try:
                    # 尝试读取配置
                    config_path = "C:/data/config/multi_emulator_config.json"
                    if os.path.exists(config_path):
                        import json
                        with open(config_path, 'r', encoding='utf-8') as f:
                            config = json.load(f)
                            adb_path = config.get('general', {}).get('adb_path', 'adb')
                    else:
                        adb_path = 'adb'
                except:
                    adb_path = 'adb'
            
            _adb_manager = ADBManager(adb_path=adb_path, **kwargs)
        
        return _adb_manager


def set_adb_path(adb_path: str):
    """设置ADB路径并重新初始化管理器"""
    global _adb_manager
    with _manager_lock:
        if _adb_manager:
            _adb_manager.cleanup()
        _adb_manager = ADBManager(adb_path=adb_path)