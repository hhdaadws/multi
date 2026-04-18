#!/usr/bin/env python3
"""
NemuIPC截图方法包装器
集成到现有的截图管理系统中
"""

import os
import logging
from typing import Optional
import numpy as np

try:
    from .nemu_ipc import NemuClient, NemuIpcError, NemuIpcIncompatible
    HAS_NEMU_IPC = True
except ImportError as e:
    HAS_NEMU_IPC = False
    NemuClient = None
    NemuIpcError = Exception
    NemuIpcIncompatible = Exception


class SimpleLogger:
    """简单日志记录器，用于NemuIPC"""
    
    def info(self, msg):
        print(f"[INFO] {msg}")
    
    def error(self, msg):
        print(f"[ERROR] {msg}")
    
    def warning(self, msg):
        print(f"[WARNING] {msg}")


class NemuIpcWrapper:
    """NemuIPC包装器"""
    
    def __init__(self):
        self.client = None
        self.logger = SimpleLogger()  # 确保有一个有效的logger
        self.nemu_folder = None
        self.instance_id = 0
        self.initialized = False
        self.device_id = None  # 存储关联的设备ID
        
    def _detect_mumu_folder(self) -> Optional[str]:
        """自动检测MuMu安装目录"""
        possible_paths = [
            "D:\\Program Files\\Netease\\MuMuPlayer-12.0",
            "C:\\Program Files\\Netease\\MuMuPlayer-12.0", 
            "D:\\Program Files (x86)\\Netease\\MuMuPlayer-12.0",
            "C:\\Program Files (x86)\\Netease\\MuMuPlayer-12.0"
        ]
        
        for path in possible_paths:
            if os.path.exists(path):
                # 检查是否存在IPC DLL
                ipc_paths = [
                    os.path.join(path, "shell", "sdk", "external_renderer_ipc.dll"),
                    os.path.join(path, "nx_device", "12.0", "shell", "sdk", "external_renderer_ipc.dll")
                ]
                for ipc_path in ipc_paths:
                    if os.path.exists(ipc_path):
                        print(f"找到MuMu安装目录: {path}")
                        print(f"找到IPC DLL: {ipc_path}")
                        return path
        
        return None
    
    def _detect_instance_id_from_adb(self, adb_path: str) -> int:
        """从ADB路径推测实例ID"""
        try:
            import subprocess
            import sys
            
            # Windows下防止黑框闪现
            kwargs = {}
            if sys.platform == 'win32':
                CREATE_NO_WINDOW = 0x08000000
                kwargs['creationflags'] = CREATE_NO_WINDOW
            
            result = subprocess.run([adb_path, "devices"], capture_output=True, text=True, timeout=5, **kwargs)
            if result.returncode == 0:
                lines = result.stdout.strip().split('\n')
                for line in lines:
                    if 'device' in line and ':' in line:
                        serial = line.split('\t')[0]
                        print(f"找到ADB设备: {serial}")
                        instance_id = NemuClient.serial_to_id(serial)
                        if instance_id is not None:
                            print(f"从ADB设备推测实例ID: {serial} -> {instance_id}")
                            return instance_id
                        else:
                            print(f"无法从串口推测实例ID: {serial}")
        except Exception as e:
            print(f"从ADB推测实例ID失败: {e}")
        
        # 尝试多个实例ID
        print("尝试不同的实例ID...")
        return None  # 返回None表示需要尝试多个ID
    
    def initialize(self, adb_path: Optional[str] = None) -> bool:
        """初始化NemuIPC"""
        if not HAS_NEMU_IPC:
            print("NemuIPC模块不可用")
            return False
            
        if self.initialized:
            # print(f"[NemuIPC] 设备 {self.device_id} 已初始化，使用实例ID {self.instance_id}")
            return True
        
        # 首先尝试从配置文件读取DLL路径
        dll_path = None
        try:
            import json
            config_path = "C:/data/config/multi_emulator_config.json"
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    dll_path = config.get('general', {}).get('ipc_dll_path', '')
                    if dll_path and os.path.exists(dll_path):
                        # 保存实际的DLL路径
                        self.actual_dll_path = dll_path
                        
                        # 不再从DLL路径推断nemu_folder
                        # 必须在配置文件中同时配置nemu_folder
                        nemu_folder_from_config = config.get('general', {}).get('nemu_folder', '')
                        if nemu_folder_from_config:
                            self.nemu_folder = nemu_folder_from_config
                        else:
                            # 如果没有配置nemu_folder，不进行自动推断
                            self.nemu_folder = None
                        
                        print(f"[NemuIPC] 从配置文件读取DLL路径: {dll_path}")
                        print(f"[NemuIPC] 使用MuMu根目录: {self.nemu_folder}")
        except Exception as e:
            print(f"[NemuIPC] 从配置文件读取DLL路径失败: {e}")
        
        # 不再进行自动检测，必须配置nemu_folder
        if not self.nemu_folder:
            print("[NemuIPC] nemu_folder未配置，请在设置中配置MuMu安装路径")
            return False
        
        # 检测实例ID
        detected_id = None
        if adb_path:
            detected_id = self._detect_instance_id_from_adb(adb_path)
        
        # 尝试连接，优先使用预设的实例ID
        instance_ids_to_try = []
        
        # 首先尝试预设的实例ID（如果有）
        if hasattr(self, 'instance_id') and self.instance_id is not None:
            instance_ids_to_try.append(self.instance_id)
            print(f"[NemuIPC] 设备 {self.device_id} 优先尝试预设的实例ID: {self.instance_id}")
        
        # 然后尝试检测到的ID
        if detected_id is not None and detected_id not in instance_ids_to_try:
            instance_ids_to_try.append(detected_id)
        
        # 如果没有预设ID，尝试从设备ID自动检测
        if not instance_ids_to_try and self.device_id and ':' in self.device_id:
            auto_id = NemuClient.serial_to_id(self.device_id) if HAS_NEMU_IPC else None
            if auto_id is not None:
                instance_ids_to_try.append(auto_id)
                print(f"[NemuIPC] 自动检测设备 {self.device_id} 对应实例ID: {auto_id}")
        
        # 最后尝试其他常见ID（但只在没有找到合适ID时）
        if not instance_ids_to_try:
            for id in [0, 1, 2, 3]:
                instance_ids_to_try.append(id)
        
        for instance_id in instance_ids_to_try:
            try:
                print(f"尝试连接实例ID: {instance_id}")
                # 创建客户端
                if self.nemu_folder == "__DIRECT_DLL__" and hasattr(self, 'actual_dll_path'):
                    # 直接使用DLL路径创建客户端
                    self.client = NemuClient(
                        self.nemu_folder, 
                        instance_id, 
                        self.logger,
                        direct_dll_path=self.actual_dll_path
                    )
                else:
                    self.client = NemuClient.get_instance(
                        self.nemu_folder, 
                        instance_id, 
                        self.logger
                    )
                self.client.connect()
                self.instance_id = instance_id
                self.initialized = True
                
                # 缓存成功的映射
                if self.device_id and self.device_id not in _device_instance_mapping:
                    _device_instance_mapping[self.device_id] = instance_id
                    print(f"[NemuIPC] 缓存设备映射: {self.device_id} -> {instance_id}")
                
                print(f"NemuIPC初始化成功 (设备: {self.device_id}, 文件夹: {self.nemu_folder}, 实例: {self.instance_id})")
                return True
                
            except (NemuIpcError, NemuIpcIncompatible) as e:
                print(f"实例ID {instance_id} 连接失败: {e}")
                if self.client:
                    try:
                        NemuClient.release_instance(self.nemu_folder, instance_id)
                    except:
                        pass
                    self.client = None
                continue
            except Exception as e:
                print(f"实例ID {instance_id} 连接异常: {e}")
                if self.client:
                    try:
                        NemuClient.release_instance(self.nemu_folder, instance_id)
                    except:
                        pass
                    self.client = None
                continue
        
        print("所有实例ID都尝试失败")
        return False
    
    def screenshot(self, timeout: float = 0.15) -> Optional[np.ndarray]:
        """使用NemuIPC截图"""
        if not self.initialized:
            return None
            
        try:
            return self.client.screenshot(timeout=timeout)
        except (NemuIpcError, NemuIpcIncompatible) as e:
            print(f"NemuIPC截图失败: {e}")
            return None
        except Exception as e:
            print(f"NemuIPC截图异常: {e}")
            return None
    
    def disconnect(self):
        """断开连接"""
        if self.client:
            try:
                self.client.disconnect()
            except:
                pass
            self.client = None
        self.initialized = False
    
    def __del__(self):
        self.disconnect()


# 改为每个设备独立的实例
_device_wrappers = {}

# 缓存设备到实例ID的映射
_device_instance_mapping = {}


def get_device_instance_mapping():
    """获取当前的设备到实例ID映射"""
    global _device_instance_mapping
    return _device_instance_mapping.copy()


def clear_device_instance_cache():
    """清除设备到实例ID的缓存映射"""
    global _device_instance_mapping, _device_wrappers
    _device_instance_mapping.clear()
    _device_wrappers.clear()
    print("[NemuIPC] 已清除设备实例映射缓存")


def get_nemu_ipc_wrapper(device_id: str = None) -> NemuIpcWrapper:
    """获取设备专用的NemuIPC包装器实例"""
    global _device_wrappers, _device_instance_mapping
    
    # 如果没有提供device_id，尝试获取当前设备
    if device_id is None:
        try:
            from module.base.method.adb import get_current_adb_device
            device_id = get_current_adb_device()
        except:
            device_id = "default"
    
    # 为每个设备创建独立的wrapper
    if device_id not in _device_wrappers:
        wrapper = NemuIpcWrapper()
        wrapper.device_id = device_id  # 设置设备ID
        
        # 检查缓存的映射
        if device_id in _device_instance_mapping:
            wrapper.instance_id = _device_instance_mapping[device_id]
            print(f"[NemuIPC] 使用缓存的实例ID映射: {device_id} -> {wrapper.instance_id}")
        else:
            # 首先尝试从配置文件读取instance ID
            config_instance_id = None
            try:
                import json
                config_path = "C:/data/config/multi_emulator_config.json"
                if os.path.exists(config_path):
                    with open(config_path, 'r', encoding='utf-8') as f:
                        config = json.load(f)
                        emulators = config.get('emulators', [])
                        
                        # 查找匹配的模拟器配置
                        for emulator in emulators:
                            adb_port = emulator.get('adb_port', '')
                            # 匹配设备ID（如127.0.0.1:16448）
                            if adb_port == device_id or adb_port.endswith(device_id.split(':')[-1]):
                                ipc_instance_id = emulator.get('ipc_instance_id', '')
                                if ipc_instance_id:
                                    config_instance_id = int(ipc_instance_id)
                                    wrapper.instance_id = config_instance_id
                                    _device_instance_mapping[device_id] = config_instance_id
                                    print(f"[NemuIPC] 从配置文件读取设备 {device_id} 的实例ID: {config_instance_id}")
                                    break
            except Exception as e:
                print(f"[NemuIPC] 从配置文件读取实例ID失败: {e}")
            
            # 如果配置文件没有，再尝试自动检测
            if config_instance_id is None:
                # 使用NemuClient.serial_to_id自动获取实例ID
                try:
                    if HAS_NEMU_IPC and device_id and ':' in device_id:
                        auto_instance_id = NemuClient.serial_to_id(device_id)
                        if auto_instance_id is not None:
                            wrapper.instance_id = auto_instance_id
                            _device_instance_mapping[device_id] = auto_instance_id
                            print(f"[NemuIPC] 自动检测到设备 {device_id} 对应实例ID: {auto_instance_id}")
                        else:
                            # 无法自动检测，使用默认值
                            wrapper.instance_id = None  # 让initialize方法去尝试多个ID
                            print(f"[NemuIPC] 无法自动检测设备 {device_id} 的实例ID，将在初始化时尝试多个ID")
                    else:
                        wrapper.instance_id = None
                except Exception as e:
                    print(f"[NemuIPC] 自动检测实例ID失败: {e}")
                    wrapper.instance_id = None
        
        _device_wrappers[device_id] = wrapper
    
    return _device_wrappers[device_id]