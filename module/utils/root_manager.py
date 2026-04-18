"""
Root管理器 - 处理设备Root权限操作
"""

import time
from typing import Optional, Dict, List
from .exceptions import RootOperationError, UtilsError


class RootManager:
    """
    Root管理器 - 处理ADB设备的Root权限操作
    
    功能包括:
    - Root权限获取和管理
    - Shell命令执行
    - 系统级文件操作
    - Root状态检查和监控
    """
    
    def __init__(self, adb_controller=None):
        """
        初始化Root管理器
        
        Args:
            adb_controller: ADB控制器实例
        """
        self.adb_controller = adb_controller
        
        # Root状态缓存
        self._root_status = {}  # {device_id: {'is_root': bool, 'last_check': timestamp}}
        
        # Root配置
        self.root_config = {
            'root_timeout': 15,  # Root命令超时时间（秒）
            'shell_timeout': 30,  # Shell命令超时时间（秒）
            'retry_count': 2,     # 重试次数
            'retry_delay': 1      # 重试间隔（秒）
        }
    
    def set_adb_controller(self, adb_controller):
        """设置ADB控制器"""
        self.adb_controller = adb_controller
    
    def _log(self, message: str, level: str = "INFO", device_id: str = None):
        """记录日志"""
        if self.adb_controller and hasattr(self.adb_controller, '_log'):
            self.adb_controller._log(message, level, device_id)
        else:
            print(f"[RootMgr-{level}] {f'[{device_id}] ' if device_id else ''}{message}")
    
    def enable_root(self, device_id: str, retry: bool = True) -> bool:
        """
        启用设备Root权限
        
        Args:
            device_id: 设备ID
            retry: 是否自动重试
            
        Returns:
            bool: Root是否成功启用
            
        Raises:
            RootOperationError: Root操作失败时
        """
        try:
            if not self.adb_controller:
                raise RootOperationError("ADB controller not available", device_id)
            
            self._log(f"Enabling root for device: {device_id}", "INFO", device_id)
            
            retry_count = self.root_config['retry_count'] if retry else 1
            
            for attempt in range(retry_count):
                try:
                    # 执行adb root命令
                    command = ["root"]
                    returncode, stdout, stderr = self.adb_controller.execute_command(
                        device_id, command, timeout=self.root_config['root_timeout']
                    )
                    
                    if returncode == 0:
                        self._log(f"Root command executed successfully: {stdout.strip()}", 
                                "SUCCESS", device_id)
                        
                        # 等待一段时间让root生效
                        time.sleep(2)
                        
                        # 验证root状态
                        if self.check_root_status(device_id):
                            self._root_status[device_id] = {
                                'is_root': True, 
                                'last_check': time.time()
                            }
                            self._log(f"Root successfully enabled", "SUCCESS", device_id)
                            return True
                        else:
                            self._log(f"Root command succeeded but root not available", 
                                    "WARNING", device_id)
                    else:
                        self._log(f"Root command failed: {stderr.strip()}", "ERROR", device_id)
                    
                except Exception as e:
                    self._log(f"Root attempt {attempt + 1} failed: {e}", "WARNING", device_id)
                
                # 如果不是最后一次尝试，等待后重试
                if attempt < retry_count - 1:
                    self._log(f"Retrying root in {self.root_config['retry_delay']} seconds...", 
                            "INFO", device_id)
                    time.sleep(self.root_config['retry_delay'])
            
            # 所有尝试都失败了
            self._root_status[device_id] = {'is_root': False, 'last_check': time.time()}
            error_msg = f"Failed to enable root after {retry_count} attempts"
            self._log(error_msg, "ERROR", device_id)
            raise RootOperationError(error_msg, device_id, "adb root")
            
        except Exception as e:
            if isinstance(e, RootOperationError):
                raise
            raise RootOperationError(f"Root operation failed: {e}", device_id, "adb root")
    
    def check_root_status(self, device_id: str) -> bool:
        """
        检查设备Root状态
        
        Args:
            device_id: 设备ID
            
        Returns:
            bool: 是否具有Root权限
        """
        try:
            if not self.adb_controller:
                return False
            
            self._log(f"Checking root status", "DEBUG", device_id)
            
            # 使用whoami命令检查当前用户
            command = ["shell", "whoami"]
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout=10
            )
            
            if returncode == 0:
                user = stdout.strip()
                is_root = (user == "root")
                
                # 更新状态缓存
                self._root_status[device_id] = {
                    'is_root': is_root, 
                    'last_check': time.time()
                }
                
                self._log(f"Current user: {user} (root: {is_root})", "DEBUG", device_id)
                return is_root
            else:
                self._log(f"Failed to check user status: {stderr}", "WARNING", device_id)
                return False
                
        except Exception as e:
            self._log(f"Root status check failed: {e}", "ERROR", device_id)
            return False
    
    def ensure_root_access(self, device_id: str, auto_enable: bool = True) -> bool:
        """
        确保设备具有Root权限
        
        Args:
            device_id: 设备ID
            auto_enable: 如果没有Root权限是否自动启用
            
        Returns:
            bool: 是否具有Root权限
        """
        try:
            # 首先检查当前状态
            if self.check_root_status(device_id):
                return True
            
            if auto_enable:
                self._log("Root access not available, attempting to enable...", "INFO", device_id)
                return self.enable_root(device_id, retry=True)
            else:
                self._log("Root access not available", "WARNING", device_id)
                return False
                
        except Exception as e:
            self._log(f"Ensure root access failed: {e}", "ERROR", device_id)
            return False
    
    def execute_shell_command(self, device_id: str, shell_command: str, 
                             require_root: bool = False, timeout: int = None) -> tuple:
        """
        执行Shell命令
        
        Args:
            device_id: 设备ID
            shell_command: Shell命令
            require_root: 是否需要Root权限
            timeout: 命令超时时间
            
        Returns:
            tuple: (returncode, stdout, stderr)
            
        Raises:
            RootOperationError: 当需要Root权限但不可用时
        """
        try:
            if not self.adb_controller:
                raise RootOperationError("ADB controller not available", device_id)
            
            # 检查Root权限要求
            if require_root:
                if not self.ensure_root_access(device_id, auto_enable=True):
                    raise RootOperationError(
                        "Root access required but not available", 
                        device_id, shell_command
                    )
            
            self._log(f"Executing shell command: {shell_command}", "DEBUG", device_id)
            
            # 构建ADB命令
            command = ["shell", shell_command]
            
            # 使用配置的超时时间或指定的超时时间
            if timeout is None:
                timeout = self.root_config['shell_timeout']
            
            # 执行命令
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout=timeout
            )
            
            self._log(f"Shell command completed with return code: {returncode}", 
                     "DEBUG", device_id)
            
            return returncode, stdout, stderr
            
        except Exception as e:
            if isinstance(e, RootOperationError):
                raise
            raise RootOperationError(f"Shell command execution failed: {e}", 
                                   device_id, shell_command)
    
    def delete_system_folder(self, device_id: str, folder_path: str, 
                           recursive: bool = True) -> bool:
        """
        删除系统文件夹（需要Root权限）
        
        Args:
            device_id: 设备ID
            folder_path: 文件夹路径
            recursive: 是否递归删除
            
        Returns:
            bool: 删除是否成功
        """
        try:
            self._log(f"Deleting system folder: {folder_path}", "INFO", device_id)
            
            # 构建删除命令
            if recursive:
                shell_command = f"rm -rf '{folder_path}'"
            else:
                shell_command = f"rm -f '{folder_path}'"
            
            # 执行命令（需要Root权限）
            returncode, stdout, stderr = self.execute_shell_command(
                device_id, shell_command, require_root=True
            )
            
            if returncode == 0:
                self._log(f"Successfully deleted folder: {folder_path}", "SUCCESS", device_id)
                return True
            else:
                self._log(f"Failed to delete folder {folder_path}: {stderr}", 
                         "ERROR", device_id)
                return False
                
        except Exception as e:
            self._log(f"Delete system folder failed: {e}", "ERROR", device_id)
            return False
    
    def create_system_folder(self, device_id: str, folder_path: str, 
                           parents: bool = True) -> bool:
        """
        创建系统文件夹（需要Root权限）
        
        Args:
            device_id: 设备ID
            folder_path: 文件夹路径
            parents: 是否创建父目录
            
        Returns:
            bool: 创建是否成功
        """
        try:
            self._log(f"Creating system folder: {folder_path}", "INFO", device_id)
            
            # 构建创建命令
            if parents:
                shell_command = f"mkdir -p '{folder_path}'"
            else:
                shell_command = f"mkdir '{folder_path}'"
            
            # 执行命令（需要Root权限）
            returncode, stdout, stderr = self.execute_shell_command(
                device_id, shell_command, require_root=True
            )
            
            if returncode == 0:
                self._log(f"Successfully created folder: {folder_path}", "SUCCESS", device_id)
                return True
            else:
                self._log(f"Failed to create folder {folder_path}: {stderr}", 
                         "ERROR", device_id)
                return False
                
        except Exception as e:
            self._log(f"Create system folder failed: {e}", "ERROR", device_id)
            return False
    
    def set_file_permissions(self, device_id: str, file_path: str, 
                           permissions: str) -> bool:
        """
        设置文件权限（需要Root权限）
        
        Args:
            device_id: 设备ID
            file_path: 文件路径
            permissions: 权限字符串（如 "755", "644"）
            
        Returns:
            bool: 设置是否成功
        """
        try:
            self._log(f"Setting permissions {permissions} for: {file_path}", 
                     "INFO", device_id)
            
            # 构建chmod命令
            shell_command = f"chmod {permissions} '{file_path}'"
            
            # 执行命令（需要Root权限）
            returncode, stdout, stderr = self.execute_shell_command(
                device_id, shell_command, require_root=True
            )
            
            if returncode == 0:
                self._log(f"Successfully set permissions for: {file_path}", 
                         "SUCCESS", device_id)
                return True
            else:
                self._log(f"Failed to set permissions for {file_path}: {stderr}", 
                         "ERROR", device_id)
                return False
                
        except Exception as e:
            self._log(f"Set file permissions failed: {e}", "ERROR", device_id)
            return False
    
    def copy_system_file(self, device_id: str, source_path: str, 
                        dest_path: str) -> bool:
        """
        复制系统文件（需要Root权限）
        
        Args:
            device_id: 设备ID
            source_path: 源文件路径
            dest_path: 目标文件路径
            
        Returns:
            bool: 复制是否成功
        """
        try:
            self._log(f"Copying system file: {source_path} -> {dest_path}", 
                     "INFO", device_id)
            
            # 构建cp命令
            shell_command = f"cp -f '{source_path}' '{dest_path}'"
            
            # 执行命令（需要Root权限）
            returncode, stdout, stderr = self.execute_shell_command(
                device_id, shell_command, require_root=True
            )
            
            if returncode == 0:
                self._log(f"Successfully copied file to: {dest_path}", "SUCCESS", device_id)
                return True
            else:
                self._log(f"Failed to copy file: {stderr}", "ERROR", device_id)
                return False
                
        except Exception as e:
            self._log(f"Copy system file failed: {e}", "ERROR", device_id)
            return False
    
    def list_system_directory(self, device_id: str, dir_path: str, 
                             detailed: bool = True) -> Optional[str]:
        """
        列出系统目录内容（可能需要Root权限）
        
        Args:
            device_id: 设备ID
            dir_path: 目录路径
            detailed: 是否显示详细信息
            
        Returns:
            Optional[str]: 目录列表内容，失败时返回None
        """
        try:
            self._log(f"Listing system directory: {dir_path}", "DEBUG", device_id)
            
            # 构建ls命令
            if detailed:
                shell_command = f"ls -la '{dir_path}'"
            else:
                shell_command = f"ls '{dir_path}'"
            
            # 执行命令（可能需要Root权限）
            returncode, stdout, stderr = self.execute_shell_command(
                device_id, shell_command, require_root=False
            )
            
            if returncode == 0:
                return stdout
            else:
                # 如果普通权限失败，尝试使用Root权限
                self._log(f"Normal ls failed, trying with root: {stderr}", "DEBUG", device_id)
                
                returncode, stdout, stderr = self.execute_shell_command(
                    device_id, shell_command, require_root=True
                )
                
                if returncode == 0:
                    return stdout
                else:
                    self._log(f"Failed to list directory: {stderr}", "ERROR", device_id)
                    return None
                    
        except Exception as e:
            self._log(f"List system directory failed: {e}", "ERROR", device_id)
            return None
    
    def get_root_status_info(self, device_id: str = None) -> Dict:
        """
        获取Root状态信息
        
        Args:
            device_id: 设备ID，如果为None则返回所有设备信息
            
        Returns:
            Dict: Root状态信息
        """
        if device_id:
            # 返回特定设备的状态
            if device_id in self._root_status:
                status = self._root_status[device_id].copy()
                status['device_id'] = device_id
                # 检查状态是否过期（超过5分钟）
                if time.time() - status['last_check'] > 300:
                    status['status_expired'] = True
                return status
            else:
                return {
                    'device_id': device_id,
                    'is_root': None,
                    'last_check': None,
                    'status_expired': True
                }
        else:
            # 返回所有设备的状态
            return self._root_status.copy()
    
    def clear_root_status_cache(self, device_id: str = None):
        """
        清除Root状态缓存
        
        Args:
            device_id: 设备ID，如果为None则清除所有缓存
        """
        if device_id:
            if device_id in self._root_status:
                del self._root_status[device_id]
                self._log(f"Cleared root status cache for device", "DEBUG", device_id)
        else:
            self._root_status.clear()
            self._log("Cleared all root status caches", "DEBUG")