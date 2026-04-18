"""
多设备ADB控制器 - 统一的多模拟器操作接口
提供简单易用的API，支持多模拟器并发操作
"""

import threading
from typing import Dict, Optional, List, Tuple, Any
from concurrent.futures import ThreadPoolExecutor, as_completed

from .adb_manager import ADBManager, get_adb_manager
from .device_controller import DeviceController
from .app_controller import AppController
from .exceptions import ADBError, DeviceNotFoundError


class MultiDeviceADB:
    """
    多设备ADB控制器
    
    提供统一的接口来管理多个模拟器设备，支持：
    - 并发操作多个设备
    - 线程安全的设备管理
    - 简化的API接口
    - 自动设备发现和管理
    """
    
    def __init__(self, adb_path: str = None):
        """
        初始化多设备ADB控制器
        
        Args:
            adb_path: ADB可执行文件路径
        """
        # 获取ADB管理器
        self.adb_manager = get_adb_manager(adb_path) if adb_path else get_adb_manager()
        
        # 设备控制器缓存 {device_id: (device_controller, app_controller)}
        self._device_controllers: Dict[str, Tuple[DeviceController, AppController]] = {}
        self._controllers_lock = threading.RLock()
        
        # 线程池用于并发操作
        self._executor = ThreadPoolExecutor(max_workers=10, thread_name_prefix="MultiADB")
        
        self._log("MultiDeviceADB initialized")
    
    def _log(self, message: str, level: str = "INFO", device_id: str = None):
        """记录日志"""
        self.adb_manager._log(message, level, device_id)
    
    def _get_controllers(self, device_id: str) -> Tuple[DeviceController, AppController]:
        """
        获取设备的控制器实例
        
        Args:
            device_id: 设备ID
            
        Returns:
            (DeviceController, AppController) 元组
        """
        with self._controllers_lock:
            if device_id not in self._device_controllers:
                # 创建控制器实例
                device_ctrl = DeviceController(self.adb_manager, device_id)
                app_ctrl = AppController(self.adb_manager, device_id)
                self._device_controllers[device_id] = (device_ctrl, app_ctrl)
                self._log(f"Created controllers for device: {device_id}")
            
            return self._device_controllers[device_id]
    
    # ==================== 设备管理 ====================
    
    def get_devices(self, online_only: bool = True) -> List[str]:
        """
        获取设备列表
        
        Args:
            online_only: 是否只返回在线设备
            
        Returns:
            设备ID列表
        """
        devices = self.adb_manager.get_devices(refresh=True)
        
        if online_only:
            return [device_id for device_id, info in devices.items() 
                   if info.get('status') == 'device']
        else:
            return list(devices.keys())
    
    def is_device_online(self, device_id: str) -> bool:
        """检查设备是否在线"""
        return self.adb_manager.is_device_online(device_id)
    
    def wait_for_device(self, device_id: str, timeout: int = 60) -> bool:
        """等待设备上线"""
        return self.adb_manager.wait_for_device(device_id, timeout)
    
    def connect_device(self, host: str, port: int = 5555) -> bool:
        """连接网络设备"""
        return self.adb_manager.connect_device(host, port)
    
    # ==================== 点击和滑动操作 ====================
    
    def tap(self, device_id: str, x: int, y: int, duration: Optional[int] = None) -> bool:
        """
        点击设备屏幕
        
        Args:
            device_id: 设备ID
            x, y: 坐标
            duration: 点击持续时间(毫秒)
            
        Returns:
            操作是否成功
        """
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.tap(x, y, duration)
        except Exception as e:
            self._log(f"Tap error: {e}", "ERROR", device_id)
            return False
    
    def swipe(self, device_id: str, start_x: int, start_y: int, 
              end_x: int, end_y: int, duration: int = 500) -> bool:
        """
        滑动操作
        
        Args:
            device_id: 设备ID
            start_x, start_y: 起始坐标
            end_x, end_y: 结束坐标
            duration: 滑动时间(毫秒)
            
        Returns:
            操作是否成功
        """
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.swipe(start_x, start_y, end_x, end_y, duration)
        except Exception as e:
            self._log(f"Swipe error: {e}", "ERROR", device_id)
            return False
    
    def swipe_up(self, device_id: str, **kwargs) -> bool:
        """向上滑动"""
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.swipe_up(**kwargs)
        except Exception as e:
            self._log(f"Swipe up error: {e}", "ERROR", device_id)
            return False
    
    def swipe_down(self, device_id: str, **kwargs) -> bool:
        """向下滑动"""
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.swipe_down(**kwargs)
        except Exception as e:
            self._log(f"Swipe down error: {e}", "ERROR", device_id)
            return False
    
    def long_press(self, device_id: str, x: int, y: int, duration: int = 1000) -> bool:
        """长按"""
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.long_press(x, y, duration)
        except Exception as e:
            self._log(f"Long press error: {e}", "ERROR", device_id)
            return False
    
    # ==================== 按键操作 ====================
    
    def press_back(self, device_id: str) -> bool:
        """按返回键"""
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.press_back()
        except Exception as e:
            self._log(f"Press back error: {e}", "ERROR", device_id)
            return False
    
    def press_home(self, device_id: str) -> bool:
        """按Home键"""
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.press_home()
        except Exception as e:
            self._log(f"Press home error: {e}", "ERROR", device_id)
            return False
    
    def input_text(self, device_id: str, text: str, clear_first: bool = False) -> bool:
        """输入文本"""
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.input_text(text, clear_first)
        except Exception as e:
            self._log(f"Input text error: {e}", "ERROR", device_id)
            return False
    
    # ==================== 应用控制 ====================
    
    def start_app(self, device_id: str, package_name: str, activity_name: str = None) -> bool:
        """
        启动应用
        
        Args:
            device_id: 设备ID
            package_name: 应用包名
            activity_name: Activity名称
            
        Returns:
            启动是否成功
        """
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.start_app(package_name, activity_name)
        except Exception as e:
            self._log(f"Start app error: {e}", "ERROR", device_id)
            return False
    
    def start_app_monkey(self, device_id: str, package_name: str, event_count: int = 1) -> bool:
        """
        使用monkey命令启动应用
        
        Args:
            device_id: 设备ID
            package_name: 应用包名
            event_count: 事件数量
            
        Returns:
            启动是否成功
        """
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.start_app_monkey(package_name, event_count)
        except Exception as e:
            self._log(f"Start app monkey error: {e}", "ERROR", device_id)
            return False
    
    def stop_app(self, device_id: str, package_name: str, force: bool = True) -> bool:
        """
        关闭应用
        
        Args:
            device_id: 设备ID
            package_name: 应用包名
            force: 是否强制关闭
            
        Returns:
            关闭是否成功
        """
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.stop_app(package_name, force)
        except Exception as e:
            self._log(f"Stop app error: {e}", "ERROR", device_id)
            return False
    
    def is_app_running(self, device_id: str, package_name: str) -> bool:
        """检查应用是否运行"""
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.is_app_running(package_name)
        except Exception as e:
            self._log(f"Check app running error: {e}", "ERROR", device_id)
            return False
    
    # ==================== 阴阳师专用方法 ====================
    
    def start_onmyoji(self, device_id: str, method: str = "activity", retry_count: int = 3) -> bool:
        """
        启动阴阳师
        
        Args:
            device_id: 设备ID
            method: 启动方法
            retry_count: 重试次数
            
        Returns:
            启动是否成功
        """
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.start_onmyoji(method, retry_count)
        except Exception as e:
            self._log(f"Start Onmyoji error: {e}", "ERROR", device_id)
            return False
    
    def close_onmyoji(self, device_id: str) -> bool:
        """关闭阴阳师"""
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.close_onmyoji()
        except Exception as e:
            self._log(f"Close Onmyoji error: {e}", "ERROR", device_id)
            return False
    
    def is_onmyoji_running(self, device_id: str) -> bool:
        """检查阴阳师是否运行"""
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.is_onmyoji_running()
        except Exception as e:
            self._log(f"Check Onmyoji running error: {e}", "ERROR", device_id)
            return False
    
    def restart_onmyoji(self, device_id: str) -> bool:
        """重启阴阳师"""
        try:
            _, app_ctrl = self._get_controllers(device_id)
            return app_ctrl.restart_onmyoji()
        except Exception as e:
            self._log(f"Restart Onmyoji error: {e}", "ERROR", device_id)
            return False
    
    # ==================== 批量操作 ====================
    
    def batch_operation(self, device_ids: List[str], operation_func, *args, **kwargs) -> Dict[str, Any]:
        """
        批量执行操作
        
        Args:
            device_ids: 设备ID列表
            operation_func: 操作函数
            *args, **kwargs: 操作参数
            
        Returns:
            {device_id: result} 结果字典
        """
        results = {}
        
        # 创建并发任务
        future_to_device = {}
        for device_id in device_ids:
            if self.is_device_online(device_id):
                future = self._executor.submit(operation_func, device_id, *args, **kwargs)
                future_to_device[future] = device_id
            else:
                results[device_id] = {'error': 'Device offline'}
        
        # 收集结果
        for future in as_completed(future_to_device):
            device_id = future_to_device[future]
            try:
                result = future.result()
                results[device_id] = {'success': result}
            except Exception as e:
                results[device_id] = {'error': str(e)}
                self._log(f"Batch operation failed: {e}", "ERROR", device_id)
        
        return results
    
    def batch_tap(self, device_ids: List[str], x: int, y: int, **kwargs) -> Dict[str, Any]:
        """批量点击"""
        return self.batch_operation(device_ids, self.tap, x, y, **kwargs)
    
    def batch_start_onmyoji(self, device_ids: List[str], **kwargs) -> Dict[str, Any]:
        """批量启动阴阳师"""
        return self.batch_operation(device_ids, self.start_onmyoji, **kwargs)
    
    def batch_close_onmyoji(self, device_ids: List[str]) -> Dict[str, Any]:
        """批量关闭阴阳师"""
        return self.batch_operation(device_ids, self.close_onmyoji)
    
    # ==================== 便捷方法 ====================
    
    def get_online_devices(self) -> List[str]:
        """获取所有在线设备"""
        return self.get_devices(online_only=True)
    
    def get_device_info(self, device_id: str) -> Optional[Dict[str, Any]]:
        """获取设备信息"""
        return self.adb_manager.get_device_info(device_id)
    
    def get_screen_size(self, device_id: str) -> Optional[Tuple[int, int]]:
        """获取屏幕分辨率"""
        try:
            device_ctrl, _ = self._get_controllers(device_id)
            return device_ctrl.get_screen_size()
        except Exception as e:
            self._log(f"Get screen size error: {e}", "ERROR", device_id)
            return None
    
    def cleanup(self):
        """清理资源"""
        self._log("Cleaning up MultiDeviceADB...")
        self._executor.shutdown(wait=True)
        
        with self._controllers_lock:
            self._device_controllers.clear()
        
        if hasattr(self.adb_manager, 'cleanup'):
            self.adb_manager.cleanup()


# 全局多设备ADB控制器实例
_multi_device_adb: Optional[MultiDeviceADB] = None
_multi_adb_lock = threading.Lock()


def get_multi_device_adb(adb_path: str = None) -> MultiDeviceADB:
    """
    获取全局多设备ADB控制器实例
    
    Args:
        adb_path: ADB路径（仅首次创建时有效）
        
    Returns:
        MultiDeviceADB实例
    """
    global _multi_device_adb
    
    with _multi_adb_lock:
        if _multi_device_adb is None:
            _multi_device_adb = MultiDeviceADB(adb_path)
        return _multi_device_adb


def set_multi_adb_path(adb_path: str):
    """设置ADB路径并重新初始化多设备控制器"""
    global _multi_device_adb
    with _multi_adb_lock:
        if _multi_device_adb:
            _multi_device_adb.cleanup()
        _multi_device_adb = MultiDeviceADB(adb_path)