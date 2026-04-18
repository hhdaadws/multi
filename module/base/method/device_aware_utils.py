"""
设备感知的工具函数
用于多设备环境下的用户数据管理
"""

import os
import subprocess
import sys
from module.base.logger_manager import logger
from module.base.method.adb import get_adb_path, get_current_adb_device


def adb_delete_folder_device():
    """
    设备感知版本的删除文件夹函数
    使用当前线程的设备ID删除用户数据
    """
    try:
        current_adb_path = get_adb_path()
        current_device = get_current_adb_device()

        # 验证设备ID有效性
        if current_device == "default":
            logger.error("[设备上下文错误] 设备ID为'default'，无法执行ADB清理操作。请确保在调用前设置了正确的设备上下文。")
            return False

        logger.info(f"[设备 {current_device}] 开始清理用户数据")
        
        # 第一步：执行 adb root 命令
        kwargs = {}
        if sys.platform == 'win32':
            CREATE_NO_WINDOW = 0x08000000
            kwargs['creationflags'] = CREATE_NO_WINDOW
        
        root_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'root'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        
        stdout_root, stderr_root = root_process.communicate()
        
        if root_process.returncode != 0:
            logger.warning(f"[设备 {current_device}] adb root 执行失败: {stderr_root}")
            return False
        
        # 第二步：执行删除命令
        shell_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'shell'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        
        # 发送删除命令
        commands = [
            "rm -rf /data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs",
            "exit"
        ]
        stdout_shell, stderr_shell = shell_process.communicate(input='\n'.join(commands))
        
        logger.info(f"[设备 {current_device}] 用户数据已清理")
        return True
        
    except Exception as e:
        logger.error(f"[设备 {get_current_adb_device()}] 清理用户数据失败: {e}")
        return False


def push_userdata_device(user_id):
    """
    设备感知版本的推送用户数据函数
    使用当前线程的设备ID推送数据

    Args:
        user_id: 用户ID
    """
    try:
        current_adb_path = get_adb_path()
        current_device = get_current_adb_device()

        # 验证设备ID有效性
        if current_device == "default":
            logger.error(f"[设备上下文错误] 设备ID为'default'，无法推送用户 {user_id} 数据。请确保在调用前设置了正确的设备上下文。")
            return False

        logger.info(f"[设备 {current_device}] 开始推送用户 {user_id} 数据")
        
        # 先清理旧数据
        adb_delete_folder_device()
        
        # 执行 adb root
        kwargs = {}
        if sys.platform == 'win32':
            CREATE_NO_WINDOW = 0x08000000
            kwargs['creationflags'] = CREATE_NO_WINDOW
        
        root_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'root'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        
        stdout_root, stderr_root = root_process.communicate()
        
        if root_process.returncode != 0:
            logger.warning(f"[设备 {current_device}] adb root 执行失败: {stderr_root}")
            return False
        
        # 设置权限
        shell_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'shell'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        
        commands = [
            "chmod 777 /data/user/0/com.netease.onmyoji.wyzymnqsd_cps",
            "chmod 777 /data/data/com.netease.onmyoji.wyzymnqsd_cps",
            "exit"
        ]
        shell_process.communicate(input='\n'.join(commands))
        
        # 推送文件
        import os
        root = os.environ.get('LOGIN_DATA_ROOT', r'C:/data/logindata')
        path = os.path.join(root, str(user_id), 'shared_prefs')
        path_client = os.path.join(root, str(user_id), 'clientconfig')
        
        # 推送 shared_prefs
        if os.path.exists(path):
            push_process = subprocess.Popen(
                [current_adb_path, '-s', current_device, 'push', path, 
                 '/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                **kwargs
            )
            stdout, stderr = push_process.communicate()
            if push_process.returncode == 0:
                logger.info(f"[设备 {current_device}] 推送 shared_prefs 成功")
            else:
                logger.error(f"[设备 {current_device}] 推送 shared_prefs 失败: {stderr}")
        else:
            logger.warning(f"[设备 {current_device}] shared_prefs 路径不存在: {path}")
        
        # 推送 clientconfig
        if os.path.exists(path_client):
            push_process = subprocess.Popen(
                [current_adb_path, '-s', current_device, 'push', path_client,
                 'sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                **kwargs
            )
            stdout, stderr = push_process.communicate()
            if push_process.returncode == 0:
                logger.info(f"[设备 {current_device}] 推送 clientconfig 成功")
            else:
                logger.error(f"[设备 {current_device}] 推送 clientconfig 失败: {stderr}")
        else:
            logger.warning(f"[设备 {current_device}] clientconfig 路径不存在: {path_client}")
        
        logger.info(f"[设备 {current_device}] 用户 {user_id} 数据推送完成")
        return True
        
    except Exception as e:
        logger.error(f"[设备 {get_current_adb_device()}] 推送用户 {user_id} 数据失败: {e}")
        return False


def pull_userdata_device(user_id):
    """
    设备感知版本的拉取用户数据函数
    使用当前线程的设备ID拉取数据

    Args:
        user_id: 用户ID
    """
    try:
        current_adb_path = get_adb_path()
        current_device = get_current_adb_device()

        # 验证设备ID有效性
        if current_device == "default":
            logger.error(f"[设备上下文错误] 设备ID为'default'，无法拉取用户 {user_id} 数据。请确保在调用前设置了正确的设备上下文。")
            return False

        logger.info(f"[设备 {current_device}] 开始拉取用户 {user_id} 数据")
        
        # 执行 adb root
        kwargs = {}
        if sys.platform == 'win32':
            CREATE_NO_WINDOW = 0x08000000
            kwargs['creationflags'] = CREATE_NO_WINDOW
        
        root_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'root'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        
        stdout_root, stderr_root = root_process.communicate()
        
        if root_process.returncode != 0:
            logger.warning(f"[设备 {current_device}] adb root 执行失败: {stderr_root}")
            return False
        
        # 设置权限
        shell_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'shell'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        
        commands = [
            "chmod -R 777 /data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs",
            "chmod -R 777 /data/data/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs",
            "chmod -R 777 /sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents/clientconfig",
            "exit"
        ]
        shell_process.communicate(input='\n'.join(commands))
        
        # 创建本地目录
        path = f'C:/data/logindata/{user_id}'
        if not os.path.exists(path):
            os.makedirs(path)
        
        # 拉取 shared_prefs
        pull_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'pull',
             '/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs', path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        stdout, stderr = pull_process.communicate()
        if pull_process.returncode == 0:
            logger.info(f"[设备 {current_device}] 拉取 shared_prefs 成功")
        else:
            logger.error(f"[设备 {current_device}] 拉取 shared_prefs 失败: {stderr}")
        
        # 拉取 clientconfig
        pull_process = subprocess.Popen(
            [current_adb_path, '-s', current_device, 'pull',
             'sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents/clientconfig',
             path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **kwargs
        )
        stdout, stderr = pull_process.communicate()
        if pull_process.returncode == 0:
            logger.info(f"[设备 {current_device}] 拉取 clientconfig 成功")
        else:
            logger.error(f"[设备 {current_device}] 拉取 clientconfig 失败: {stderr}")
        
        logger.info(f"[设备 {current_device}] 用户 {user_id} 数据拉取完成")
        return True
        
    except Exception as e:
        logger.error(f"[设备 {get_current_adb_device()}] 拉取用户 {user_id} 数据失败: {e}")
        return False
