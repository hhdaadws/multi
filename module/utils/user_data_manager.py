"""
用户数据管理器 - 管理阴阳师游戏用户数据的备份和恢复
"""

import os
import time
from typing import Optional, Dict, List, Union
from pathlib import Path

from .file_manager import FileManager
from .root_manager import RootManager
from .exceptions import UserDataError, UtilsError


class UserDataManager:
    """
    用户数据管理器 - 专门处理阴阳师游戏用户数据的备份和恢复
    
    功能包括:
    - 用户数据备份和恢复
    - 多用户数据管理
    - 数据完整性验证
    - 自动清理和优化
    """
    
    # 阴阳师游戏数据路径常量
    ONMYOJI_DATA_PATHS = {
        'shared_prefs': '/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs',
        'client_config': 'sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents/clientconfig'
    }
    
    # 本地数据存储路径
    LOCAL_DATA_BASE_PATH = 'C:/data/logindata'
    
    def __init__(self, adb_controller=None, push_device_id: str = None, 
                 pull_device_id: str = None):
        """
        初始化用户数据管理器
        
        Args:
            adb_controller: ADB控制器实例
            push_device_id: Push设备ID
            pull_device_id: Pull设备ID
        """
        self.adb_controller = adb_controller
        self.push_device_id = push_device_id
        self.pull_device_id = pull_device_id
        
        # 初始化子管理器
        self.file_manager = FileManager(adb_controller)
        self.root_manager = RootManager(adb_controller)
        
        # 确保本地数据目录存在
        self._ensure_local_base_directory()
    
    def set_adb_controller(self, adb_controller):
        """设置ADB控制器"""
        self.adb_controller = adb_controller
        self.file_manager.set_adb_controller(adb_controller)
        self.root_manager.set_adb_controller(adb_controller)
    
    def set_device_ids(self, push_device_id: str = None, pull_device_id: str = None):
        """设置设备ID"""
        if push_device_id:
            self.push_device_id = push_device_id
        if pull_device_id:
            self.pull_device_id = pull_device_id
    
    def _log(self, message: str, level: str = "INFO", device_id: str = None):
        """记录日志"""
        if self.adb_controller and hasattr(self.adb_controller, '_log'):
            self.adb_controller._log(message, level, device_id)
        else:
            print(f"[UserDataMgr-{level}] {f'[{device_id}] ' if device_id else ''}{message}")
    
    def _ensure_local_base_directory(self):
        """确保本地基础目录存在"""
        try:
            os.makedirs(self.LOCAL_DATA_BASE_PATH, exist_ok=True)
        except Exception as e:
            raise UserDataError(f"Failed to create local base directory: {e}")
    
    def _get_user_local_path(self, user_id: Union[str, int]) -> str:
        """获取用户本地数据路径"""
        return os.path.join(self.LOCAL_DATA_BASE_PATH, str(user_id))
    
    def _ensure_user_directory(self, user_id: Union[str, int]):
        """确保用户目录存在"""
        user_path = self._get_user_local_path(user_id)
        try:
            os.makedirs(user_path, exist_ok=True)
        except Exception as e:
            raise UserDataError(f"Failed to create user directory: {e}", str(user_id))
    
    # ==================== 数据备份功能 ====================
    
    def backup_user_data(self, user_id: Union[str, int], 
                        source_device_id: str = None) -> bool:
        """
        备份用户数据从设备到本地
        
        Args:
            user_id: 用户ID
            source_device_id: 源设备ID，如果为None则使用pull_device_id
            
        Returns:
            bool: 备份是否成功
            
        Raises:
            UserDataError: 备份失败时
        """
        try:
            device_id = source_device_id or self.pull_device_id
            if not device_id:
                raise UserDataError("No source device specified", str(user_id), "backup")
            
            self._log(f"Starting user data backup for user: {user_id}", "INFO", device_id)
            
            # 确保设备有Root权限
            if not self.root_manager.ensure_root_access(device_id, auto_enable=True):
                raise UserDataError("Root access required for backup", str(user_id), "backup")
            
            # 确保本地用户目录存在
            self._ensure_user_directory(user_id)
            
            # 清空本地用户目录
            user_local_path = self._get_user_local_path(user_id)
            if not self.file_manager.delete_local_folder_contents(user_local_path):
                self._log("Warning: Failed to clean local user directory", "WARNING")
            
            # 等待清理完成
            time.sleep(1)
            
            # 备份shared_prefs数据
            shared_prefs_success = self._backup_shared_prefs(user_id, device_id)
            
            # 备份client config数据
            client_config_success = self._backup_client_config(user_id, device_id)
            
            # 检查备份结果
            if shared_prefs_success and client_config_success:
                self._log(f"User data backup completed successfully for user: {user_id}", 
                         "SUCCESS", device_id)
                return True
            else:
                error_msg = f"Backup partially failed - shared_prefs: {shared_prefs_success}, client_config: {client_config_success}"
                self._log(error_msg, "ERROR", device_id)
                raise UserDataError(error_msg, str(user_id), "backup")
                
        except Exception as e:
            if isinstance(e, UserDataError):
                raise
            raise UserDataError(f"Backup operation failed: {e}", str(user_id), "backup")
    
    def _backup_shared_prefs(self, user_id: Union[str, int], device_id: str) -> bool:
        """备份shared_prefs数据"""
        try:
            remote_path = self.ONMYOJI_DATA_PATHS['shared_prefs']
            local_path = os.path.join(self._get_user_local_path(user_id), 'shared_prefs')
            
            self._log(f"Backing up shared_prefs: {remote_path}", "DEBUG", device_id)
            
            return self.file_manager.pull_folder(remote_path, local_path, device_id)
            
        except Exception as e:
            self._log(f"Failed to backup shared_prefs: {e}", "ERROR", device_id)
            return False
    
    def _backup_client_config(self, user_id: Union[str, int], device_id: str) -> bool:
        """备份client config数据"""
        try:
            remote_path = self.ONMYOJI_DATA_PATHS['client_config']
            local_path = os.path.join(self._get_user_local_path(user_id), 'clientconfig')
            
            self._log(f"Backing up clientconfig: {remote_path}", "DEBUG", device_id)
            
            return self.file_manager.pull_folder(remote_path, local_path, device_id)
            
        except Exception as e:
            self._log(f"Failed to backup clientconfig: {e}", "ERROR", device_id)
            return False
    
    # ==================== 数据恢复功能 ====================
    
    def restore_user_data(self, user_id: Union[str, int], 
                         target_device_id: str = None) -> bool:
        """
        恢复用户数据从本地到设备
        
        Args:
            user_id: 用户ID
            target_device_id: 目标设备ID，如果为None则使用push_device_id
            
        Returns:
            bool: 恢复是否成功
            
        Raises:
            UserDataError: 恢复失败时
        """
        try:
            device_id = target_device_id or self.push_device_id
            if not device_id:
                raise UserDataError("No target device specified", str(user_id), "restore")
            
            self._log(f"Starting user data restore for user: {user_id}", "INFO", device_id)
            
            # 验证本地数据存在
            if not self.verify_user_data_exists(user_id):
                raise UserDataError(f"User data not found locally", str(user_id), "restore")
            
            # 确保设备有Root权限
            if not self.root_manager.ensure_root_access(device_id, auto_enable=True):
                raise UserDataError("Root access required for restore", str(user_id), "restore")
            
            # 清理设备上的旧数据
            if not self._clean_device_data(device_id):
                self._log("Warning: Failed to clean device data", "WARNING", device_id)
            
            # 等待清理完成
            time.sleep(1)
            
            # 恢复shared_prefs数据
            shared_prefs_success = self._restore_shared_prefs(user_id, device_id)
            
            # 恢复client config数据
            client_config_success = self._restore_client_config(user_id, device_id)
            
            # 检查恢复结果
            if shared_prefs_success and client_config_success:
                self._log(f"User data restore completed successfully for user: {user_id}", 
                         "SUCCESS", device_id)
                return True
            else:
                error_msg = f"Restore partially failed - shared_prefs: {shared_prefs_success}, client_config: {client_config_success}"
                self._log(error_msg, "ERROR", device_id)
                raise UserDataError(error_msg, str(user_id), "restore")
                
        except Exception as e:
            if isinstance(e, UserDataError):
                raise
            raise UserDataError(f"Restore operation failed: {e}", str(user_id), "restore")
    
    def _restore_shared_prefs(self, user_id: Union[str, int], device_id: str) -> bool:
        """恢复shared_prefs数据"""
        try:
            local_path = os.path.join(self._get_user_local_path(user_id), 'shared_prefs')
            remote_path = self.ONMYOJI_DATA_PATHS['shared_prefs']
            
            if not os.path.exists(local_path):
                self._log(f"Local shared_prefs not found: {local_path}", "WARNING", device_id)
                return False
            
            self._log(f"Restoring shared_prefs: {local_path}", "DEBUG", device_id)
            
            return self.file_manager.push_folder(local_path, remote_path, device_id)
            
        except Exception as e:
            self._log(f"Failed to restore shared_prefs: {e}", "ERROR", device_id)
            return False
    
    def _restore_client_config(self, user_id: Union[str, int], device_id: str) -> bool:
        """恢复client config数据"""
        try:
            local_path = os.path.join(self._get_user_local_path(user_id), 'clientconfig')
            remote_path = self.ONMYOJI_DATA_PATHS['client_config']
            
            if not os.path.exists(local_path):
                self._log(f"Local clientconfig not found: {local_path}", "WARNING", device_id)
                return False
            
            self._log(f"Restoring clientconfig: {local_path}", "DEBUG", device_id)
            
            return self.file_manager.push_folder(local_path, remote_path, device_id)
            
        except Exception as e:
            self._log(f"Failed to restore clientconfig: {e}", "ERROR", device_id)
            return False
    
    # ==================== 数据清理功能 ====================
    
    def _clean_device_data(self, device_id: str) -> bool:
        """清理设备上的游戏数据"""
        try:
            self._log("Cleaning device game data...", "INFO", device_id)
            
            # 删除shared_prefs文件夹
            shared_prefs_success = self.root_manager.delete_system_folder(
                device_id, self.ONMYOJI_DATA_PATHS['shared_prefs'], recursive=True
            )
            
            # 注意：原代码中clientconfig目录不删除，这里保持一致
            # 如果需要删除clientconfig，可以取消注释下面的代码
            # client_config_success = self.root_manager.delete_system_folder(
            #     device_id, self.ONMYOJI_DATA_PATHS['client_config'], recursive=True
            # )
            
            if shared_prefs_success:
                self._log("Device data cleaned successfully", "SUCCESS", device_id)
                return True
            else:
                self._log("Failed to clean some device data", "WARNING", device_id)
                return False
                
        except Exception as e:
            self._log(f"Clean device data failed: {e}", "ERROR", device_id)
            return False
    
    def clean_user_local_data(self, user_id: Union[str, int]) -> bool:
        """
        清理用户本地数据
        
        Args:
            user_id: 用户ID
            
        Returns:
            bool: 清理是否成功
        """
        try:
            user_path = self._get_user_local_path(user_id)
            
            if not os.path.exists(user_path):
                self._log(f"User local data directory not found: {user_path}", "INFO")
                return True
            
            self._log(f"Cleaning user local data for user: {user_id}", "INFO")
            
            success = self.file_manager.delete_local_folder_contents(user_path)
            
            if success:
                self._log(f"User local data cleaned successfully", "SUCCESS")
            else:
                self._log(f"Failed to clean user local data", "ERROR")
            
            return success
            
        except Exception as e:
            self._log(f"Clean user local data failed: {e}", "ERROR")
            raise UserDataError(f"Failed to clean local data: {e}", str(user_id), "clean")
    
    # ==================== 数据验证功能 ====================
    
    def verify_user_data_exists(self, user_id: Union[str, int]) -> bool:
        """
        验证用户数据是否存在
        
        Args:
            user_id: 用户ID
            
        Returns:
            bool: 用户数据是否存在
        """
        try:
            user_path = self._get_user_local_path(user_id)
            
            # 检查用户目录是否存在
            if not os.path.exists(user_path):
                return False
            
            # 检查关键数据文件夹是否存在
            shared_prefs_path = os.path.join(user_path, 'shared_prefs')
            client_config_path = os.path.join(user_path, 'clientconfig')
            
            # 至少要有shared_prefs数据
            if not os.path.exists(shared_prefs_path):
                return False
            
            # 检查shared_prefs是否为空
            if not os.listdir(shared_prefs_path):
                return False
            
            return True
            
        except Exception as e:
            self._log(f"Verify user data failed: {e}", "ERROR")
            return False
    
    def get_user_data_info(self, user_id: Union[str, int]) -> Dict:
        """
        获取用户数据信息
        
        Args:
            user_id: 用户ID
            
        Returns:
            Dict: 用户数据信息
        """
        try:
            user_path = self._get_user_local_path(user_id)
            
            info = {
                'user_id': str(user_id),
                'local_path': user_path,
                'exists': False,
                'shared_prefs': {'exists': False, 'files': 0, 'size': 0},
                'clientconfig': {'exists': False, 'files': 0, 'size': 0},
                'total_size': 0,
                'last_modified': None
            }
            
            if not os.path.exists(user_path):
                return info
            
            info['exists'] = True
            
            # 检查shared_prefs
            shared_prefs_path = os.path.join(user_path, 'shared_prefs')
            if os.path.exists(shared_prefs_path):
                info['shared_prefs']['exists'] = True
                files = list(Path(shared_prefs_path).rglob('*'))
                info['shared_prefs']['files'] = len([f for f in files if f.is_file()])
                info['shared_prefs']['size'] = sum(f.stat().st_size for f in files if f.is_file())
            
            # 检查clientconfig
            client_config_path = os.path.join(user_path, 'clientconfig')
            if os.path.exists(client_config_path):
                info['clientconfig']['exists'] = True
                files = list(Path(client_config_path).rglob('*'))
                info['clientconfig']['files'] = len([f for f in files if f.is_file()])
                info['clientconfig']['size'] = sum(f.stat().st_size for f in files if f.is_file())
            
            # 计算总大小
            info['total_size'] = info['shared_prefs']['size'] + info['clientconfig']['size']
            
            # 获取最后修改时间
            try:
                info['last_modified'] = os.path.getmtime(user_path)
            except:
                pass
            
            return info
            
        except Exception as e:
            self._log(f"Get user data info failed: {e}", "ERROR")
            return {'user_id': str(user_id), 'error': str(e)}
    
    def list_all_users(self) -> List[str]:
        """
        列出所有本地用户数据
        
        Returns:
            List[str]: 用户ID列表
        """
        try:
            if not os.path.exists(self.LOCAL_DATA_BASE_PATH):
                return []
            
            users = []
            for item in os.listdir(self.LOCAL_DATA_BASE_PATH):
                item_path = os.path.join(self.LOCAL_DATA_BASE_PATH, item)
                if os.path.isdir(item_path):
                    # 验证是否为有效的用户数据目录
                    if self.verify_user_data_exists(item):
                        users.append(item)
            
            return sorted(users)
            
        except Exception as e:
            self._log(f"List all users failed: {e}", "ERROR")
            return []
    
    # ==================== 高级功能 ====================
    
    def copy_user_data(self, source_user_id: Union[str, int], 
                      target_user_id: Union[str, int]) -> bool:
        """
        复制用户数据到另一个用户
        
        Args:
            source_user_id: 源用户ID
            target_user_id: 目标用户ID
            
        Returns:
            bool: 复制是否成功
        """
        try:
            if not self.verify_user_data_exists(source_user_id):
                raise UserDataError(f"Source user data not found", str(source_user_id), "copy")
            
            source_path = self._get_user_local_path(source_user_id)
            target_path = self._get_user_local_path(target_user_id)
            
            self._log(f"Copying user data: {source_user_id} -> {target_user_id}", "INFO")
            
            success = self.file_manager.copy_local_folder(source_path, target_path)
            
            if success:
                self._log(f"User data copied successfully", "SUCCESS")
            else:
                self._log(f"Failed to copy user data", "ERROR")
            
            return success
            
        except Exception as e:
            if isinstance(e, UserDataError):
                raise
            raise UserDataError(f"Copy user data failed: {e}", str(source_user_id), "copy")
    
    def backup_all_device_users(self, device_id: str = None) -> Dict[str, bool]:
        """
        备份设备上的所有用户数据（这是一个演示功能，实际使用时需要根据具体需求调整）
        
        Args:
            device_id: 设备ID
            
        Returns:
            Dict[str, bool]: 各用户的备份结果
        """
        # 注意：这个功能需要知道设备上有哪些用户，实际实现可能需要不同的策略
        self._log("Backup all device users is a placeholder function", "WARNING")
        return {}
    
    def get_storage_usage(self) -> Dict:
        """
        获取存储使用情况
        
        Returns:
            Dict: 存储使用信息
        """
        try:
            if not os.path.exists(self.LOCAL_DATA_BASE_PATH):
                return {'total_size': 0, 'user_count': 0, 'users': {}}
            
            total_size = 0
            users_info = {}
            
            for user_id in self.list_all_users():
                user_info = self.get_user_data_info(user_id)
                users_info[user_id] = user_info
                total_size += user_info.get('total_size', 0)
            
            return {
                'total_size': total_size,
                'user_count': len(users_info),
                'users': users_info,
                'base_path': self.LOCAL_DATA_BASE_PATH
            }
            
        except Exception as e:
            self._log(f"Get storage usage failed: {e}", "ERROR")
            return {'error': str(e)}