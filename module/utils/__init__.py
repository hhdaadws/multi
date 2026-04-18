"""
现代化工具模块 - 提供配置管理、文件操作、坐标生成等实用功能

主要功能:
- 配置文件管理
- 随机坐标生成 
- 文件传输操作
- 用户数据管理
- 系统工具函数

Usage:
    from module.utils import ConfigLoader, CoordinateGenerator, FileManager
    
    # 配置管理
    config = ConfigLoader()
    variables = config.load_from_file('C:/data/config/setting.txt')
    
    # 坐标生成
    coord_gen = CoordinateGenerator()
    x, y = coord_gen.generate_normal_point(100, 100, 200, 200)
    
    # 文件管理
    file_mgr = FileManager(adb_controller)
    success = file_mgr.push_folder(local_path, remote_path, device_id)
"""

# 核心类
from .coordinate_generator import CoordinateGenerator
from .file_manager import FileManager
from .user_data_manager import UserDataManager
from .adb_connection_manager import ADBConnectionManager
from .root_manager import RootManager

# 异常类
from .exceptions import (
    UtilsError,
    ConfigLoadError,
    FileTransferError,
    UserDataError,
    ADBConnectionError,
    RootOperationError
)

__version__ = "1.0.0"
__author__ = "Utils Module Team"

# 主要暴露的接口
__all__ = [
    # ===== 核心工具类 =====
    'CoordinateGenerator',      # 坐标生成器
    'FileManager',              # 文件管理器
    'UserDataManager',          # 用户数据管理器
    'ADBConnectionManager',     # ADB连接管理器
    'RootManager',              # Root权限管理器
    
    # ===== 异常类 =====
    'UtilsError',               # 基础异常
    'ConfigLoadError',          # 配置加载异常
    'FileTransferError',        # 文件传输异常
    'UserDataError',            # 用户数据异常
    'ADBConnectionError',       # ADB连接异常
    'RootOperationError'        # Root操作异常
]

# 便捷函数，提供兼容旧代码的接口
def generate_normal_point(x1: int, y1: int, x2: int, y2: int):
    """便捷的随机坐标生成函数"""
    coord_gen = CoordinateGenerator()
    return coord_gen.generate_normal_point(x1, y1, x2, y2)

def get_file_manager(adb_controller=None):
    """获取文件管理器实例"""
    return FileManager(adb_controller)

def get_user_data_manager(adb_controller=None, push_device_id=None, pull_device_id=None):
    """获取用户数据管理器实例"""
    return UserDataManager(adb_controller, push_device_id, pull_device_id)

def get_adb_connection_manager(adb_controller=None, push_device_id=None, pull_device_id=None):
    """获取ADB连接管理器实例"""
    return ADBConnectionManager(adb_controller, push_device_id, pull_device_id)

def get_root_manager(adb_controller=None):
    """获取Root管理器实例"""
    return RootManager(adb_controller)