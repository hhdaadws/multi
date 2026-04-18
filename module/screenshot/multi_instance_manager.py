#!/usr/bin/env python3
"""
多实例截图管理器 - 支持多线程和多模拟器并发
"""

import threading
from typing import Dict, Optional
from .screenshot_manager_simple import SimpleScreenshotManager
from .nemu_ipc_wrapper import NemuIpcWrapper


class MultiInstanceScreenshotManager:
    """多实例截图管理器 - 线程安全"""
    
    def __init__(self):
        self._instances: Dict[str, SimpleScreenshotManager] = {}
        self._nemu_instances: Dict[str, NemuIpcWrapper] = {}
        self._lock = threading.RLock()  # 递归锁，防止死锁
    
    def get_manager(self, emulator_id: str, config_override: Optional[dict] = None) -> SimpleScreenshotManager:
        """
        获取特定模拟器的截图管理器实例
        
        Args:
            emulator_id: 模拟器唯一标识
            config_override: 配置覆盖（可选）
            
        Returns:
            SimpleScreenshotManager: 该模拟器专用的截图管理器
        """
        with self._lock:
            if emulator_id not in self._instances:
                # 为每个模拟器创建独立的截图管理器
                config_path = f"C:/data/config/screenshot_config_{emulator_id}.json"
                manager = SimpleScreenshotManager(config_path)
                
                # 应用配置覆盖
                if config_override:
                    manager.config.update(config_override)
                
                self._instances[emulator_id] = manager
                print(f"[MULTI] 为模拟器 {emulator_id} 创建截图管理器")
            
            return self._instances[emulator_id]
    
    def get_nemu_wrapper(self, emulator_id: str, instance_id: int = None) -> NemuIpcWrapper:
        """
        获取特定模拟器的NemuIPC包装器
        
        Args:
            emulator_id: 模拟器唯一标识
            instance_id: MuMu实例ID（可选）
            
        Returns:
            NemuIpcWrapper: 该模拟器专用的NemuIPC包装器
        """
        with self._lock:
            if emulator_id not in self._nemu_instances:
                wrapper = NemuIpcWrapper()
                # 如果指定了实例ID，设置到包装器中
                if instance_id is not None:
                    wrapper.instance_id = instance_id
                
                self._nemu_instances[emulator_id] = wrapper
                print(f"[MULTI] 为模拟器 {emulator_id} 创建NemuIPC包装器 (实例ID: {instance_id})")
            
            return self._nemu_instances[emulator_id]
    
    def screenshot(self, emulator_id: str, window_name: str = None, 
                  adb_port: str = None, instance_id: int = None, use_cache: bool = True):
        """
        为指定模拟器进行截图
        
        Args:
            emulator_id: 模拟器唯一标识
            window_name: 窗口名称
            adb_port: ADB端口（用于ADB截图）
            instance_id: MuMu实例ID（用于NemuIPC截图）
            use_cache: 是否使用缓存
            
        Returns:
            numpy.ndarray: 截图图像
        """
        # 准备配置覆盖
        config_override = {}
        if adb_port:
            # 从ADB端口推导ADB路径和设备
            config_override['adb_device'] = adb_port
        
        # 获取该模拟器的专用管理器
        manager = self.get_manager(emulator_id, config_override)
        
        # 如果需要使用NemuIPC，确保有专用的包装器
        if hasattr(manager, 'benchmark_results') and \
           manager.benchmark_results.get('nemu', -1) > 0:
            # 获取专用的NemuIPC包装器
            nemu_wrapper = self.get_nemu_wrapper(emulator_id, instance_id)
            # 临时替换全局包装器（线程安全的方式）
            original_global = None
            try:
                from .nemu_ipc_wrapper import _nemu_ipc_wrapper
                original_global = _nemu_ipc_wrapper
                # 在当前线程中使用专用包装器
                import module.screenshot.nemu_ipc_wrapper as wrapper_module
                wrapper_module._nemu_ipc_wrapper = nemu_wrapper
                
                # 执行截图
                result = manager.screenshot(window_name=window_name, use_cache=use_cache)
                
            finally:
                # 恢复全局包装器
                if original_global is not None:
                    wrapper_module._nemu_ipc_wrapper = original_global
            
            return result
        else:
            # 直接使用管理器截图（ADB方式）
            return manager.screenshot(window_name=window_name, use_cache=use_cache)
    
    def cleanup_emulator(self, emulator_id: str):
        """
        清理指定模拟器的资源
        
        Args:
            emulator_id: 模拟器唯一标识
        """
        with self._lock:
            # 清理截图管理器
            if emulator_id in self._instances:
                del self._instances[emulator_id]
                print(f"[MULTI] 清理模拟器 {emulator_id} 的截图管理器")
            
            # 清理NemuIPC包装器
            if emulator_id in self._nemu_instances:
                wrapper = self._nemu_instances[emulator_id]
                wrapper.disconnect()
                del self._nemu_instances[emulator_id]
                print(f"[MULTI] 清理模拟器 {emulator_id} 的NemuIPC包装器")
    
    def cleanup_all(self):
        """清理所有实例"""
        with self._lock:
            # 清理所有NemuIPC连接
            for wrapper in self._nemu_instances.values():
                wrapper.disconnect()
            
            self._instances.clear()
            self._nemu_instances.clear()
            print("[MULTI] 清理所有多实例截图管理器")
    
    def get_statistics(self) -> dict:
        """获取所有实例的统计信息"""
        with self._lock:
            stats = {
                "active_instances": len(self._instances),
                "nemu_instances": len(self._nemu_instances),
                "emulator_ids": list(self._instances.keys())
            }
            
            # 获取每个实例的统计
            for emu_id, manager in self._instances.items():
                stats[f"emulator_{emu_id}"] = manager.get_statistics()
            
            return stats


# 全局多实例管理器
_multi_instance_manager = None
_manager_lock = threading.Lock()


def get_multi_instance_manager() -> MultiInstanceScreenshotManager:
    """获取全局多实例截图管理器（线程安全）"""
    global _multi_instance_manager
    with _manager_lock:
        if _multi_instance_manager is None:
            _multi_instance_manager = MultiInstanceScreenshotManager()
            print("[MULTI] 创建全局多实例截图管理器")
        return _multi_instance_manager