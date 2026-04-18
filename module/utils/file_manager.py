"""
文件管理器 - 处理ADB文件传输和本地文件操作
"""

import os
import shutil
import time
from typing import Optional, Dict, Any, List
from pathlib import Path

from .exceptions import FileTransferError, UtilsError


class FileManager:
    """
    文件管理器 - 提供ADB文件传输和本地文件操作功能
    
    功能包括:
    - ADB push/pull 文件夹操作
    - 本地文件/文件夹管理
    - 文件完整性验证
    - 批量文件操作
    """
    
    def __init__(self, adb_controller=None):
        """
        初始化文件管理器
        
        Args:
            adb_controller: ADB控制器实例，用于文件传输操作
        """
        self.adb_controller = adb_controller
        
    def set_adb_controller(self, adb_controller):
        """设置ADB控制器"""
        self.adb_controller = adb_controller
    
    def _log(self, message: str, level: str = "INFO", device_id: str = None):
        """记录日志"""
        if self.adb_controller and hasattr(self.adb_controller, '_log'):
            self.adb_controller._log(message, level, device_id)
        else:
            print(f"[FileManager-{level}] {f'[{device_id}] ' if device_id else ''}{message}")
    
    # ==================== ADB 文件传输 ====================
    
    def push_folder(self, local_path: str, remote_path: str, device_id: str, 
                   timeout: int = 60) -> bool:
        """
        推送本地文件夹到设备
        
        Args:
            local_path: 本地文件夹路径
            remote_path: 设备上的目标路径
            device_id: 设备ID
            timeout: 超时时间（秒）
            
        Returns:
            bool: 操作是否成功
            
        Raises:
            FileTransferError: 文件传输失败时
        """
        try:
            if not self.adb_controller:
                raise FileTransferError("ADB controller not available", local_path, remote_path)
            
            # 验证本地路径
            if not os.path.exists(local_path):
                raise FileTransferError(f"Local path does not exist", local_path, remote_path)
            
            self._log(f"Pushing folder: {local_path} -> {remote_path}", "INFO", device_id)
            
            # 使用ADB控制器执行push命令
            command = ["push", local_path, remote_path]
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout
            )
            
            if returncode == 0:
                self._log(f"Successfully pushed folder: {remote_path}", "SUCCESS", device_id)
                return True
            else:
                error_msg = f"Push failed with return code {returncode}: {stderr}"
                self._log(error_msg, "ERROR", device_id)
                raise FileTransferError(error_msg, local_path, remote_path)
                
        except Exception as e:
            if isinstance(e, FileTransferError):
                raise
            raise FileTransferError(f"Push operation failed: {e}", local_path, remote_path)
    
    def pull_folder(self, remote_path: str, local_path: str, device_id: str,
                   timeout: int = 60) -> bool:
        """
        从设备拉取文件夹到本地
        
        Args:
            remote_path: 设备上的文件夹路径
            local_path: 本地目标路径
            device_id: 设备ID
            timeout: 超时时间（秒）
            
        Returns:
            bool: 操作是否成功
            
        Raises:
            FileTransferError: 文件传输失败时
        """
        try:
            if not self.adb_controller:
                raise FileTransferError("ADB controller not available", remote_path, local_path)
            
            # 确保本地目标目录存在
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            
            self._log(f"Pulling folder: {remote_path} -> {local_path}", "INFO", device_id)
            
            # 使用ADB控制器执行pull命令
            command = ["pull", remote_path, local_path]
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout
            )
            
            if returncode == 0:
                self._log(f"Successfully pulled folder: {remote_path}", "SUCCESS", device_id)
                return True
            else:
                error_msg = f"Pull failed with return code {returncode}: {stderr}"
                self._log(error_msg, "ERROR", device_id)
                raise FileTransferError(error_msg, remote_path, local_path)
                
        except Exception as e:
            if isinstance(e, FileTransferError):
                raise
            raise FileTransferError(f"Pull operation failed: {e}", remote_path, local_path)
    
    def push_file(self, local_file: str, remote_file: str, device_id: str,
                 timeout: int = 30) -> bool:
        """
        推送单个文件到设备
        
        Args:
            local_file: 本地文件路径
            remote_file: 设备上的目标文件路径
            device_id: 设备ID
            timeout: 超时时间（秒）
            
        Returns:
            bool: 操作是否成功
        """
        try:
            if not os.path.isfile(local_file):
                raise FileTransferError(f"Local file does not exist", local_file, remote_file)
            
            self._log(f"Pushing file: {local_file} -> {remote_file}", "INFO", device_id)
            
            command = ["push", local_file, remote_file]
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout
            )
            
            if returncode == 0:
                self._log(f"Successfully pushed file: {remote_file}", "SUCCESS", device_id)
                return True
            else:
                error_msg = f"File push failed: {stderr}"
                self._log(error_msg, "ERROR", device_id)
                raise FileTransferError(error_msg, local_file, remote_file)
                
        except Exception as e:
            if isinstance(e, FileTransferError):
                raise
            raise FileTransferError(f"File push operation failed: {e}", local_file, remote_file)
    
    def pull_file(self, remote_file: str, local_file: str, device_id: str,
                 timeout: int = 30) -> bool:
        """
        从设备拉取单个文件
        
        Args:
            remote_file: 设备上的文件路径
            local_file: 本地目标文件路径
            device_id: 设备ID
            timeout: 超时时间（秒）
            
        Returns:
            bool: 操作是否成功
        """
        try:
            # 确保本地目标目录存在
            os.makedirs(os.path.dirname(local_file), exist_ok=True)
            
            self._log(f"Pulling file: {remote_file} -> {local_file}", "INFO", device_id)
            
            command = ["pull", remote_file, local_file]
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout
            )
            
            if returncode == 0:
                self._log(f"Successfully pulled file: {remote_file}", "SUCCESS", device_id)
                return True
            else:
                error_msg = f"File pull failed: {stderr}"
                self._log(error_msg, "ERROR", device_id)
                raise FileTransferError(error_msg, remote_file, local_file)
                
        except Exception as e:
            if isinstance(e, FileTransferError):
                raise
            raise FileTransferError(f"File pull operation failed: {e}", remote_file, local_file)
    
    # ==================== 设备文件操作 ====================
    
    def delete_remote_file(self, remote_path: str, device_id: str, 
                          recursive: bool = False) -> bool:
        """
        删除设备上的文件或文件夹
        
        Args:
            remote_path: 设备上的文件/文件夹路径
            device_id: 设备ID
            recursive: 是否递归删除文件夹
            
        Returns:
            bool: 操作是否成功
        """
        try:
            if not self.adb_controller:
                raise UtilsError("ADB controller not available")
            
            self._log(f"Deleting remote path: {remote_path}", "INFO", device_id)
            
            # 构建删除命令
            if recursive:
                command = ["shell", "rm", "-rf", remote_path]
            else:
                command = ["shell", "rm", "-f", remote_path]
            
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout=30
            )
            
            if returncode == 0:
                self._log(f"Successfully deleted: {remote_path}", "SUCCESS", device_id)
                return True
            else:
                error_msg = f"Delete failed: {stderr}"
                self._log(error_msg, "ERROR", device_id)
                return False
                
        except Exception as e:
            self._log(f"Delete operation failed: {e}", "ERROR", device_id)
            return False
    
    def create_remote_directory(self, remote_path: str, device_id: str,
                              parents: bool = True) -> bool:
        """
        在设备上创建目录
        
        Args:
            remote_path: 设备上的目录路径
            device_id: 设备ID
            parents: 是否创建父目录
            
        Returns:
            bool: 操作是否成功
        """
        try:
            if not self.adb_controller:
                raise UtilsError("ADB controller not available")
            
            self._log(f"Creating remote directory: {remote_path}", "INFO", device_id)
            
            # 构建创建目录命令
            if parents:
                command = ["shell", "mkdir", "-p", remote_path]
            else:
                command = ["shell", "mkdir", remote_path]
            
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout=10
            )
            
            if returncode == 0:
                self._log(f"Successfully created directory: {remote_path}", "SUCCESS", device_id)
                return True
            else:
                error_msg = f"Create directory failed: {stderr}"
                self._log(error_msg, "ERROR", device_id)
                return False
                
        except Exception as e:
            self._log(f"Create directory operation failed: {e}", "ERROR", device_id)
            return False
    
    def check_remote_path_exists(self, remote_path: str, device_id: str) -> bool:
        """
        检查设备上的路径是否存在
        
        Args:
            remote_path: 设备上的路径
            device_id: 设备ID
            
        Returns:
            bool: 路径是否存在
        """
        try:
            if not self.adb_controller:
                return False
            
            # 使用ls命令检查路径是否存在
            command = ["shell", "ls", "-la", remote_path]
            returncode, stdout, stderr = self.adb_controller.execute_command(
                device_id, command, timeout=10
            )
            
            return returncode == 0 and "No such file or directory" not in stderr
            
        except Exception as e:
            self._log(f"Check remote path failed: {e}", "ERROR", device_id)
            return False
    
    # ==================== 本地文件操作 ====================
    
    def delete_local_folder_contents(self, folder_path: str) -> bool:
        """
        删除本地文件夹内的所有内容
        
        Args:
            folder_path: 文件夹路径
            
        Returns:
            bool: 操作是否成功
        """
        try:
            if not os.path.exists(folder_path):
                self._log(f"Folder does not exist: {folder_path}", "WARNING")
                return True
            
            self._log(f"Deleting contents of folder: {folder_path}", "INFO")
            
            # 遍历文件夹中的所有文件和子文件夹
            deleted_count = 0
            error_count = 0
            
            for filename in os.listdir(folder_path):
                file_path = os.path.join(folder_path, filename)
                try:
                    # 如果是文件或符号链接，则删除
                    if os.path.isfile(file_path) or os.path.islink(file_path):
                        os.remove(file_path)
                        deleted_count += 1
                        self._log(f"Deleted file: {file_path}", "DEBUG")
                    # 如果是文件夹，则递归删除
                    elif os.path.isdir(file_path):
                        shutil.rmtree(file_path)
                        deleted_count += 1
                        self._log(f"Deleted folder: {file_path}", "DEBUG")
                except Exception as e:
                    error_count += 1
                    self._log(f"Failed to delete {file_path}: {e}", "ERROR")
            
            self._log(f"Folder cleanup completed: {deleted_count} items deleted, {error_count} errors", 
                     "SUCCESS" if error_count == 0 else "WARNING")
            return error_count == 0
            
        except Exception as e:
            self._log(f"Failed to delete folder contents: {e}", "ERROR")
            return False
    
    def ensure_local_directory(self, directory_path: str) -> bool:
        """
        确保本地目录存在，如果不存在则创建
        
        Args:
            directory_path: 目录路径
            
        Returns:
            bool: 操作是否成功
        """
        try:
            os.makedirs(directory_path, exist_ok=True)
            return True
        except Exception as e:
            self._log(f"Failed to create directory {directory_path}: {e}", "ERROR")
            return False
    
    def copy_local_folder(self, source_path: str, dest_path: str) -> bool:
        """
        复制本地文件夹
        
        Args:
            source_path: 源文件夹路径
            dest_path: 目标文件夹路径
            
        Returns:
            bool: 操作是否成功
        """
        try:
            if not os.path.exists(source_path):
                raise UtilsError(f"Source folder does not exist: {source_path}")
            
            self._log(f"Copying folder: {source_path} -> {dest_path}", "INFO")
            
            # 如果目标存在，先删除
            if os.path.exists(dest_path):
                shutil.rmtree(dest_path)
            
            # 复制文件夹
            shutil.copytree(source_path, dest_path)
            
            self._log(f"Successfully copied folder: {dest_path}", "SUCCESS")
            return True
            
        except Exception as e:
            self._log(f"Failed to copy folder: {e}", "ERROR")
            return False
    
    # ==================== 批量操作 ====================
    
    def batch_push_folders(self, folder_mappings: List[Dict[str, str]], 
                          device_id: str) -> Dict[str, bool]:
        """
        批量推送文件夹
        
        Args:
            folder_mappings: 文件夹映射列表，每个元素包含 'local' 和 'remote' 键
            device_id: 设备ID
            
        Returns:
            Dict[str, bool]: 每个操作的结果
        """
        results = {}
        
        for mapping in folder_mappings:
            local_path = mapping.get('local')
            remote_path = mapping.get('remote')
            
            if not local_path or not remote_path:
                results[f"{local_path}->{remote_path}"] = False
                continue
            
            try:
                success = self.push_folder(local_path, remote_path, device_id)
                results[f"{local_path}->{remote_path}"] = success
            except Exception as e:
                self._log(f"Batch push failed for {local_path}: {e}", "ERROR", device_id)
                results[f"{local_path}->{remote_path}"] = False
        
        success_count = sum(1 for success in results.values() if success)
        total_count = len(results)
        
        self._log(f"Batch push completed: {success_count}/{total_count} successful", 
                 "SUCCESS" if success_count == total_count else "WARNING", device_id)
        
        return results
    
    def batch_pull_folders(self, folder_mappings: List[Dict[str, str]], 
                          device_id: str) -> Dict[str, bool]:
        """
        批量拉取文件夹
        
        Args:
            folder_mappings: 文件夹映射列表，每个元素包含 'remote' 和 'local' 键
            device_id: 设备ID
            
        Returns:
            Dict[str, bool]: 每个操作的结果
        """
        results = {}
        
        for mapping in folder_mappings:
            remote_path = mapping.get('remote')
            local_path = mapping.get('local')
            
            if not remote_path or not local_path:
                results[f"{remote_path}->{local_path}"] = False
                continue
            
            try:
                success = self.pull_folder(remote_path, local_path, device_id)
                results[f"{remote_path}->{local_path}"] = success
            except Exception as e:
                self._log(f"Batch pull failed for {remote_path}: {e}", "ERROR", device_id)
                results[f"{remote_path}->{local_path}"] = False
        
        success_count = sum(1 for success in results.values() if success)
        total_count = len(results)
        
        self._log(f"Batch pull completed: {success_count}/{total_count} successful", 
                 "SUCCESS" if success_count == total_count else "WARNING", device_id)
        
        return results
    
    # ==================== 文件验证 ====================
    
    def verify_file_integrity(self, file_path: str) -> bool:
        """
        验证本地文件完整性
        
        Args:
            file_path: 文件路径
            
        Returns:
            bool: 文件是否完整
        """
        try:
            if not os.path.exists(file_path):
                return False
            
            # 检查文件大小是否大于0
            if os.path.getsize(file_path) == 0:
                return False
            
            # 检查文件是否可读
            with open(file_path, 'rb') as f:
                f.read(1)  # 尝试读取第一个字节
            
            return True
            
        except Exception as e:
            self._log(f"File integrity check failed for {file_path}: {e}", "ERROR")
            return False