"""
ADB连接管理器 - 管理多设备ADB连接，支持push和pull设备的连接
"""

import time
from typing import Optional, Dict, List, Tuple
from .exceptions import ADBConnectionError, UtilsError


class ADBConnectionManager:
    """
    ADB连接管理器
    
    专门用于管理两个特定设备的连接：
    - push_device: 用于推送数据的设备
    - pull_device: 用于拉取数据的设备
    
    提供自动重连、连接状态监控等功能
    """
    
    def __init__(self, adb_controller=None, push_device_id: str = None, 
                 pull_device_id: str = None):
        """
        初始化ADB连接管理器
        
        Args:
            adb_controller: ADB控制器实例
            push_device_id: Push设备ID (格式: host:port)
            pull_device_id: Pull设备ID (格式: host:port)
        """
        self.adb_controller = adb_controller
        self.push_device_id = push_device_id
        self.pull_device_id = pull_device_id
        
        # 连接状态缓存
        self._connection_status = {
            'push': False,
            'pull': False,
            'last_check': {}
        }
        
        # 连接配置
        self.connection_config = {
            'retry_count': 3,
            'retry_delay': 2,  # 秒
            'health_check_interval': 30,  # 秒
            'connection_timeout': 10  # 秒
        }
        
    def set_adb_controller(self, adb_controller):
        """设置ADB控制器"""
        self.adb_controller = adb_controller
    
    def set_device_ids(self, push_device_id: str = None, pull_device_id: str = None):
        """
        设置设备ID
        
        Args:
            push_device_id: Push设备ID
            pull_device_id: Pull设备ID
        """
        if push_device_id:
            self.push_device_id = push_device_id
        if pull_device_id:
            self.pull_device_id = pull_device_id
        
        # 重置连接状态
        self._connection_status = {
            'push': False,
            'pull': False,
            'last_check': {}
        }
    
    def _log(self, message: str, level: str = "INFO", device_type: str = None):
        """记录日志"""
        if self.adb_controller and hasattr(self.adb_controller, '_log'):
            device_id = None
            if device_type == 'push':
                device_id = self.push_device_id
            elif device_type == 'pull':
                device_id = self.pull_device_id
            self.adb_controller._log(message, level, device_id)
        else:
            prefix = f"[{device_type}] " if device_type else ""
            print(f"[ADBConnMgr-{level}] {prefix}{message}")
    
    def _parse_device_address(self, device_id: str) -> Tuple[str, int]:
        """
        解析设备地址
        
        Args:
            device_id: 设备ID (格式: host:port)
            
        Returns:
            Tuple[str, int]: (host, port)
            
        Raises:
            ADBConnectionError: 地址格式无效时
        """
        try:
            if ':' not in device_id:
                raise ADBConnectionError(f"Invalid device ID format: {device_id}")
            
            host, port_str = device_id.split(':', 1)
            port = int(port_str)
            
            if not host or port <= 0:
                raise ADBConnectionError(f"Invalid host or port: {host}:{port}")
            
            return host, port
            
        except ValueError as e:
            raise ADBConnectionError(f"Failed to parse device address {device_id}: {e}")
    
    def connect_device(self, device_type: str, retry: bool = True) -> bool:
        """
        连接指定类型的设备
        
        Args:
            device_type: 设备类型 ('push' 或 'pull')
            retry: 是否自动重试
            
        Returns:
            bool: 连接是否成功
            
        Raises:
            ADBConnectionError: 连接失败时
        """
        try:
            if not self.adb_controller:
                raise ADBConnectionError("ADB controller not available")
            
            # 获取设备ID
            device_id = None
            if device_type == 'push':
                device_id = self.push_device_id
            elif device_type == 'pull':
                device_id = self.pull_device_id
            else:
                raise ADBConnectionError(f"Invalid device type: {device_type}")
            
            if not device_id:
                raise ADBConnectionError(f"{device_type} device ID not set")
            
            # 解析设备地址
            host, port = self._parse_device_address(device_id)
            
            self._log(f"Connecting to {device_type} device: {device_id}", "INFO", device_type)
            
            # 尝试连接
            retry_count = self.connection_config['retry_count'] if retry else 1
            
            for attempt in range(retry_count):
                try:
                    # 使用ADB控制器连接设备
                    success = self.adb_controller.connect_device(host, port)
                    
                    if success:
                        # 验证连接
                        time.sleep(1)  # 等待连接稳定
                        if self.adb_controller.is_device_online(device_id):
                            self._connection_status[device_type] = True
                            self._connection_status['last_check'][device_type] = time.time()
                            
                            self._log(f"Successfully connected to {device_type} device", 
                                    "SUCCESS", device_type)
                            return True
                        else:
                            self._log(f"Device {device_type} connected but not online", 
                                    "WARNING", device_type)
                    
                except Exception as e:
                    self._log(f"Connection attempt {attempt + 1} failed: {e}", 
                            "WARNING", device_type)
                
                # 如果不是最后一次尝试，等待后重试
                if attempt < retry_count - 1:
                    self._log(f"Retrying connection in {self.connection_config['retry_delay']} seconds...", 
                            "INFO", device_type)
                    time.sleep(self.connection_config['retry_delay'])
            
            # 所有尝试都失败了
            self._connection_status[device_type] = False
            error_msg = f"Failed to connect to {device_type} device after {retry_count} attempts"
            self._log(error_msg, "ERROR", device_type)
            raise ADBConnectionError(error_msg, device_id)
            
        except Exception as e:
            if isinstance(e, ADBConnectionError):
                raise
            raise ADBConnectionError(f"Connection operation failed: {e}", device_id)
    
    def connect_push_device(self, retry: bool = True) -> bool:
        """
        连接Push设备
        
        Args:
            retry: 是否自动重试
            
        Returns:
            bool: 连接是否成功
        """
        return self.connect_device('push', retry)
    
    def connect_pull_device(self, retry: bool = True) -> bool:
        """
        连接Pull设备
        
        Args:
            retry: 是否自动重试
            
        Returns:
            bool: 连接是否成功
        """
        return self.connect_device('pull', retry)
    
    def connect_all_devices(self, retry: bool = True) -> Dict[str, bool]:
        """
        连接所有设备
        
        Args:
            retry: 是否自动重试
            
        Returns:
            Dict[str, bool]: 各设备的连接结果
        """
        results = {}
        
        self._log("Connecting to all devices...", "INFO")
        
        # 连接Push设备
        try:
            if self.push_device_id:
                results['push'] = self.connect_push_device(retry)
            else:
                self._log("Push device ID not set, skipping", "WARNING")
                results['push'] = False
        except Exception as e:
            self._log(f"Failed to connect push device: {e}", "ERROR")
            results['push'] = False
        
        # 连接Pull设备
        try:
            if self.pull_device_id:
                results['pull'] = self.connect_pull_device(retry)
            else:
                self._log("Pull device ID not set, skipping", "WARNING")
                results['pull'] = False
        except Exception as e:
            self._log(f"Failed to connect pull device: {e}", "ERROR")
            results['pull'] = False
        
        # 统计结果
        success_count = sum(1 for success in results.values() if success)
        total_count = len([k for k, v in {'push': self.push_device_id, 'pull': self.pull_device_id}.items() if v])
        
        self._log(f"Device connection completed: {success_count}/{total_count} successful", 
                 "SUCCESS" if success_count == total_count else "WARNING")
        
        return results
    
    def check_device_status(self, device_type: str) -> bool:
        """
        检查设备连接状态
        
        Args:
            device_type: 设备类型 ('push' 或 'pull')
            
        Returns:
            bool: 设备是否在线
        """
        try:
            if not self.adb_controller:
                return False
            
            device_id = None
            if device_type == 'push':
                device_id = self.push_device_id
            elif device_type == 'pull':
                device_id = self.pull_device_id
            
            if not device_id:
                return False
            
            # 检查设备是否在线
            is_online = self.adb_controller.is_device_online(device_id)
            
            # 更新状态缓存
            self._connection_status[device_type] = is_online
            self._connection_status['last_check'][device_type] = time.time()
            
            return is_online
            
        except Exception as e:
            self._log(f"Status check failed for {device_type} device: {e}", "ERROR", device_type)
            return False
    
    def get_connection_status(self) -> Dict[str, Dict]:
        """
        获取所有设备的连接状态
        
        Returns:
            Dict: 连接状态信息
        """
        status = {
            'push': {
                'device_id': self.push_device_id,
                'connected': self.check_device_status('push') if self.push_device_id else False,
                'last_check': self._connection_status['last_check'].get('push')
            },
            'pull': {
                'device_id': self.pull_device_id,
                'connected': self.check_device_status('pull') if self.pull_device_id else False,
                'last_check': self._connection_status['last_check'].get('pull')
            }
        }
        
        return status
    
    def ensure_device_connected(self, device_type: str, auto_connect: bool = True) -> bool:
        """
        确保设备已连接，如果未连接则自动连接
        
        Args:
            device_type: 设备类型 ('push' 或 'pull')
            auto_connect: 如果未连接是否自动连接
            
        Returns:
            bool: 设备是否已连接
        """
        try:
            # 首先检查当前状态
            is_connected = self.check_device_status(device_type)
            
            if is_connected:
                return True
            
            if auto_connect:
                self._log(f"{device_type} device not connected, attempting to connect...", 
                         "INFO", device_type)
                return self.connect_device(device_type, retry=True)
            else:
                self._log(f"{device_type} device not connected", "WARNING", device_type)
                return False
                
        except Exception as e:
            self._log(f"Ensure connection failed for {device_type} device: {e}", 
                     "ERROR", device_type)
            return False
    
    def disconnect_device(self, device_type: str) -> bool:
        """
        断开设备连接
        
        Args:
            device_type: 设备类型 ('push' 或 'pull')
            
        Returns:
            bool: 断开是否成功
        """
        try:
            if not self.adb_controller:
                return False
            
            device_id = None
            if device_type == 'push':
                device_id = self.push_device_id
            elif device_type == 'pull':
                device_id = self.pull_device_id
            
            if not device_id:
                return True  # 没有设备ID，认为断开成功
            
            self._log(f"Disconnecting {device_type} device: {device_id}", "INFO", device_type)
            
            success = self.adb_controller.disconnect_device(device_id)
            
            if success:
                self._connection_status[device_type] = False
                self._log(f"Successfully disconnected {device_type} device", 
                         "SUCCESS", device_type)
            else:
                self._log(f"Failed to disconnect {device_type} device", "ERROR", device_type)
            
            return success
            
        except Exception as e:
            self._log(f"Disconnect operation failed for {device_type} device: {e}", 
                     "ERROR", device_type)
            return False
    
    def disconnect_all_devices(self) -> Dict[str, bool]:
        """
        断开所有设备连接
        
        Returns:
            Dict[str, bool]: 各设备的断开结果
        """
        results = {}
        
        self._log("Disconnecting all devices...", "INFO")
        
        if self.push_device_id:
            results['push'] = self.disconnect_device('push')
        
        if self.pull_device_id:
            results['pull'] = self.disconnect_device('pull')
        
        return results
    
    def get_push_device_id(self) -> Optional[str]:
        """获取Push设备ID"""
        return self.push_device_id
    
    def get_pull_device_id(self) -> Optional[str]:
        """获取Pull设备ID"""
        return self.pull_device_id
    
    def is_push_device_connected(self) -> bool:
        """检查Push设备是否已连接"""
        return self.check_device_status('push')
    
    def is_pull_device_connected(self) -> bool:
        """检查Pull设备是否已连接"""
        return self.check_device_status('pull')
    
    def health_check(self) -> Dict[str, bool]:
        """
        执行健康检查，验证所有设备的连接状态
        
        Returns:
            Dict[str, bool]: 健康检查结果
        """
        self._log("Performing health check...", "INFO")
        
        results = {}
        
        if self.push_device_id:
            results['push'] = self.check_device_status('push')
            if not results['push']:
                self._log("Push device health check failed", "WARNING", 'push')
        
        if self.pull_device_id:
            results['pull'] = self.check_device_status('pull')
            if not results['pull']:
                self._log("Pull device health check failed", "WARNING", 'pull')
        
        healthy_count = sum(1 for is_healthy in results.values() if is_healthy)
        total_count = len(results)
        
        self._log(f"Health check completed: {healthy_count}/{total_count} devices healthy", 
                 "SUCCESS" if healthy_count == total_count else "WARNING")
        
        return results