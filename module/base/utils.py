import os
import shutil
import subprocess
from time import sleep
import platform

import numpy as np
from scipy.stats import truncnorm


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





# 尝试从配置兼容层导入
try:
    from module.base.config_compat import load_variables_from_txt, get_config_value
except ImportError:
    # 如果失败，使用本地定义
    def load_variables_from_txt():
        """
        从指定的 txt 文件中读取变量并赋值给程序中的对应变量。

        参数:
            file_path (str): txt 文件的路径。

        返回:
            dict: 包含从文件中读取的变量名和它们对应值的字典。
        """
        variables = {}
        
        # 使用固定的API地址
        variables['base_url'] = '122.51.151.73:8000'

        try:
            # 读取 txt 文件
            with open('C:/data/config/setting.txt', 'r', encoding='utf-8') as file:
                lines = file.readlines()

            # 解析文件中的变量
            for line in lines:
                line = line.strip()  # 去掉两端的空格和换行符
                if line and not line.startswith("#"):  # 跳过空行和注释
                    # 跳过base_url的设置，使用固定的IP
                    if 'base_url' in line:
                        continue
                    # 使用 exec 解析赋值语句并存储到字典中
                    exec(line, {}, variables)
        except FileNotFoundError:
            # 如果文件不存在，返回默认值
            print("settings.txt not found, using defaults")
            pass
        except Exception as e:
            print(f"Error reading settings.txt: {e}")
            pass

        return variables

variables = load_variables_from_txt()
# 为了兼容性，提供默认值
push_id = variables.get('push_id', '127.0.0.1:16416')
pull_id = variables.get('pull_id', '')
adb_path = variables.get('adb_path', 'adb')
def connect_adb():
    try:
        process = subprocess.Popen(
            [adb_path, 'connect', push_id],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取输出和错误信息
        stdout, stderr = process.communicate()
        if process.returncode == 0:
            print("输出:", stdout)
        else:
            print("错误信息:", stderr)
        process = subprocess.Popen(
            [adb_path, 'connect', pull_id],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )
        process.communicate()
    except subprocess.CalledProcessError as e:
        print(f"Failed to connect: {e}")
    except IndexError as e:
        print(e)


def generate_normal_point(x1, y1, x2, y2, device_id=None):
    """
    在指定的矩形范围内生成一个符合正态分布的点。
    自动使用当前设备ID以避免跨设备坐标共享问题。
    
    参数：
    - x1, y1: 左上角坐标
    - x2, y2: 右下角坐标
    - device_id: 设备ID，如果为None则自动获取当前设备ID

    返回：
    - (x, y): 生成的点的坐标
    """
    import random
    import time
    
    # 如果没有提供device_id，自动获取当前设备ID
    if device_id is None:
        try:
            from module.base.method.adb import get_current_adb_device
            device_id = get_current_adb_device()
        except:
            device_id = "default"
    
    # 为每个设备生成特定的随机种子，避免跨设备影响
    if device_id:
        # 使用设备ID和当前时间生成设备特定的种子
        device_seed = hash(device_id) % (2**31) + int(time.time() * 1000) % 10000
        # 创建设备特定的随机状态
        device_random = random.Random(device_seed)
        np_random = np.random.RandomState(device_seed)
    else:
        # 使用全局随机状态
        device_random = random
        np_random = np.random
    
    # 确保坐标顺序正确
    x_min, x_max = min(x1, x2), max(x1, x2)
    y_min, y_max = min(y1, y2), max(y1, y2)

    # 计算均值（矩形中心）
    mu_x = (x_min + x_max) / 2
    mu_y = (y_min + y_max) / 2

    # 计算标准差（矩形宽度和高度的六分之一）
    sigma_x = (x_max - x_min) / 6
    sigma_y = (y_max - y_min) / 6

    # 防止标准差为零
    if sigma_x == 0:
        sigma_x = 1e-6
    if sigma_y == 0:
        sigma_y = 1e-6

    # 定义截断范围（标准化后）
    a_x, b_x = (x_min - mu_x) / sigma_x, (x_max - mu_x) / sigma_x
    a_y, b_y = (y_min - mu_y) / sigma_y, (y_max - mu_y) / sigma_y

    # 从截断正态分布中生成随机数（使用设备特定的随机状态）
    try:
        # 使用scipy的truncnorm（需要全局numpy随机状态）
        if device_id:
            # 临时设置numpy随机状态
            old_state = np.random.get_state()
            np.random.set_state(np_random.get_state())
        
        x = truncnorm.rvs(a=a_x, b=b_x, loc=mu_x, scale=sigma_x)
        y = truncnorm.rvs(a=a_y, b=b_y, loc=mu_y, scale=sigma_y)
        
        if device_id:
            # 恢复numpy随机状态
            np.random.set_state(old_state)
            
    except:
        # 如果scipy不可用，使用简单的正态分布
        x = device_random.gauss(mu_x, sigma_x)
        y = device_random.gauss(mu_y, sigma_y)
        
        # 确保结果在边界内
        x = max(x_min, min(x_max, x))
        y = max(y_min, min(y_max, y))

    return x, y


def generate_device_aware_point(x1, y1, x2, y2):
    """
    为当前设备生成正态分布点（自动获取设备ID）
    
    这个函数是为了保持向后兼容性而提供的。
    建议新代码直接使用 generate_normal_point(x1, y1, x2, y2, device_id)
    """
    try:
        from module.base.method.adb import get_current_adb_device
        device_id = get_current_adb_device()
        return generate_normal_point(x1, y1, x2, y2, device_id)
    except:
        return generate_normal_point(x1, y1, x2, y2, None)


def adb_push_folder(local_path, remote_path, device_id=None):
    """
    推送文件夹到设备
    
    Args:
        local_path: 本地路径
        remote_path: 远程路径
        device_id: 设备ID，如果None则使用默认push_id
    """
    try:
        # 确定使用的设备ID
        target_device = device_id if device_id else push_id
        
        # 使用 adb push 推送文件夹到设备
        process = subprocess.Popen(
            [adb_path, '-s', target_device, 'push', local_path, remote_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取输出和错误信息
        stdout, stderr = process.communicate()
        print(local_path, remote_path)
        if process.returncode == 0:
            print(f"成功从设备拉取文件夹: {remote_path}")
            print("输出:", stdout)
        else:
            print(f"拉取文件夹时发生错误，返回码: {process.returncode}")
            print("错误信息:", stderr)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")


def adb_pull_folder(remote_path, local_path, device_id=None):
    """
    从设备拉取文件夹
    
    Args:
        remote_path: 远程路径
        local_path: 本地路径
        device_id: 设备ID，如果None则使用默认pull_id
    """
    try:
        # 确定使用的设备ID
        target_device = device_id if device_id else pull_id
        
        # 使用 adb pull 拉取设备上的文件夹
        process = subprocess.Popen(
            [adb_path, '-s', target_device, 'pull', remote_path, local_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取输出和错误信息
        stdout, stderr = process.communicate()

        if process.returncode == 0:
            print(f"成功从设备拉取文件夹: {remote_path}")
            print("输出:", stdout)
        else:
            print(f"拉取文件夹时发生错误，返回码: {process.returncode}")
            print("错误信息:", stderr)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
def adb_pull_folder_id(remote_path, local_path):
    try:
        # 使用 adb pull 拉取设备上的文件夹
        process = subprocess.Popen(
            [adb_path, '-s', push_id, 'pull', remote_path, local_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取输出和错误信息
        stdout, stderr = process.communicate()

        if process.returncode == 0:
            print(f"成功从设备拉取文件夹: {remote_path}")
            print("输出:", stdout)
        else:
            print(f"拉取文件夹时发生错误，返回码: {process.returncode}")
            print("错误信息:", stderr)
        
        # 确保进程完全终止
        process.wait()
        # 显式删除进程对象，帮助释放资源
        del process

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
def adb_pull_folder_id_port(remote_path, local_path,port):
    try:
        # 使用 adb pull 拉取设备上的文件夹
        process = subprocess.Popen(
            [adb_path, '-s', port, 'pull', remote_path, local_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取输出和错误信息
        stdout, stderr = process.communicate()

        if process.returncode == 0:
            print(f"成功从设备拉取文件夹: {remote_path}")
            print("输出:", stdout)
        else:
            print(f"拉取文件夹时发生错误，返回码: {process.returncode}")
            print("错误信息:", stderr)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
def adb_pull_client_folder_id(remote_path, local_path):
    try:
        # 使用 adb pull 拉取设备上的文件夹
        process = subprocess.Popen(
            [adb_path, '-s', push_id, 'pull', remote_path, local_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )
        print(process.args)
        # 获取输出和错误信息
        stdout, stderr = process.communicate()

        if process.returncode == 0:
            print(f"成功从设备拉取文件夹: {remote_path}")
            print("输出:", stdout)
        else:
            print(f"拉取文件夹时发生错误，返回码: {process.returncode}")
            print("错误信息:", stderr)
        
        # 确保进程完全终止
        process.wait()
        # 显式删除进程对象，帮助释放资源
        del process

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
def adb_pull_client_folder_id_port(remote_path, local_path,port):
    try:
        # 使用 adb pull 拉取设备上的文件夹
        process = subprocess.Popen(
            [adb_path, '-s', port, 'pull', remote_path, local_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )
        print(process.args)
        # 获取输出和错误信息
        stdout, stderr = process.communicate()

        if process.returncode == 0:
            print(f"成功从设备拉取文件夹: {remote_path}")
            print("输出:", stdout)
        else:
            print(f"拉取文件夹时发生错误，返回码: {process.returncode}")
            print("错误信息:", stderr)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")

def adb_delete_folder(device_id=None):
    """
    删除设备上的用户数据文件夹
    
    Args:
        device_id: 设备ID，如果None则使用默认push_id
    """
    try:
        # 确定使用的设备ID
        target_device = device_id if device_id else push_id
        
        # 第一步：执行 adb root 命令
        root_process = subprocess.Popen(
            [adb_path, '-s', target_device, 'root'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb root 的输出和错误信息
        stdout_root, stderr_root = root_process.communicate()

        if root_process.returncode == 0:
            print("adb root 执行成功")
            print("输出:", stdout_root)
        else:
            print(f"adb root 执行失败，返回码: {root_process.returncode}")
            print("错误信息:", stderr_root)
            return

        # 第二步：执行 adb shell 命令
        shell_process = subprocess.Popen(
            [adb_path, '-s', target_device, 'shell'],
            stdin=subprocess.PIPE,  # 标准输入，用于交互式 shell
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb shell 的输出和错误信息
        stdout_shell, stderr_shell = shell_process.communicate()

        if shell_process.returncode == 0:
            print("adb shell 执行成功")
            print("输出:", stdout_shell)
        else:
            print(f"adb shell 执行失败，返回码: {shell_process.returncode}")
            print("错误信息:", stderr_shell)
        # 使用 adb shell rm -r 删除设备上的文件夹
        process = subprocess.Popen(
            [adb_path, '-s', target_device, 'shell', 'rm', '-r',
             '/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取输出和错误信息
        stdout, stderr = process.communicate()

        if process.returncode == 0:
            print(f"成功删除设备上的文件夹")
            print("输出:", stdout)
        else:
            print(f"删除文件夹时发生错误，返回码: {process.returncode}")
            print("错误信息:", stderr)
        # clientconfig 目录不再删除，保留客户端配置
    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")


# 拉取用户文件
def pull_userdata():
    try:
        # 第一步：执行 adb root 命令
        root_process = subprocess.Popen(
            [adb_path, '-s', pull_id, 'root'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb root 的输出和错误信息
        stdout_root, stderr_root = root_process.communicate()

        if root_process.returncode == 0:
            print("adb root 执行成功")
            print("输出:", stdout_root)
        else:
            print(f"adb root 执行失败，返回码: {root_process.returncode}")
            print("错误信息:", stderr_root)
            return

        # 第二步：执行 adb shell 命令
        shell_process = subprocess.Popen(
            [adb_path, '-s', pull_id, 'shell'],
            stdin=subprocess.PIPE,  # 标准输入，用于交互式 shell
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb shell 的输出和错误信息
        stdout_shell, stderr_shell = shell_process.communicate()

        if shell_process.returncode == 0:
            print("adb shell 执行成功")
            print("输出:", stdout_shell)
        else:
            print(f"adb shell 执行失败，返回码: {shell_process.returncode}")
            print("错误信息:", stderr_shell)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
    adb_pull_folder('/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs',
                    'C:/data/logindata/user/')
    adb_pull_client_folder_id(
        'sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents/clientconfig', 'C:/data/logindata/user/')


def push_userdata(id, device_id=None):
    """
    推送用户数据到设备
    
    Args:
        id: 用户ID
        device_id: 设备ID，如果None则使用默认push_id
    """
    try:
        # 确定使用的设备ID
        target_device = device_id if device_id else push_id
        
        adb_delete_folder(target_device)
        # 第一步：执行 adb root 命令
        root_process = subprocess.Popen(
            [adb_path, '-s', target_device, 'root'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb root 的输出和错误信息
        stdout_root, stderr_root = root_process.communicate()

        if root_process.returncode == 0:
            print("adb root 执行成功")
            print("输出:", stdout_root)
        else:
            print(f"adb root 执行失败，返回码: {root_process.returncode}")
            print("错误信息:", stderr_root)
            return

        # 第二步：执行 adb shell 命令
        shell_process = subprocess.Popen(
            [adb_path, '-s', target_device, 'shell'],
            stdin=subprocess.PIPE,  # 标准输入，用于交互式 shell
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb shell 的输出和错误信息
        stdout_shell, stderr_shell = shell_process.communicate()

        if shell_process.returncode == 0:
            print("adb shell 执行成功")
            print("输出:", stdout_shell)
        else:
            print(f"adb shell 执行失败，返回码: {shell_process.returncode}")
            print("错误信息:", stderr_shell)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
    path = 'C:/data/logindata/' + str(id) + '/shared_prefs'
    path_client = 'C:/data/logindata/' + str(id) + '/clientconfig'
    adb_push_folder(path, '/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs', target_device)
    adb_push_folder(path_client,'sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents', target_device)

def pull():
    connect_adb()
    pull_userdata()
def delete_all_files_in_folder(folder_path):
    # 确保文件夹存在
    if not os.path.exists(folder_path):
        print(f"文件夹 {folder_path} 不存在。")
        return

    # 遍历文件夹中的所有文件和子文件夹
    for filename in os.listdir(folder_path):
        file_path = os.path.join(folder_path, filename)
        try:
            # 如果是文件，则删除
            if os.path.isfile(file_path) or os.path.islink(file_path):
                os.remove(file_path)
                print(f"已删除文件: {file_path}")
            # 如果是文件夹，则递归删除
            elif os.path.isdir(file_path):
                shutil.rmtree(file_path)
                print(f"已删除文件夹: {file_path}")
        except Exception as e:
            print(f"无法删除 {file_path}。原因: {e}")
def pull_userdata_id_port(id,port):
    try:
        # 第一步：执行 adb root 命令
        root_process = subprocess.Popen(
            [adb_path, '-s', port, 'root'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb root 的输出和错误信息
        stdout_root, stderr_root = root_process.communicate()

        if root_process.returncode == 0:
            print("adb root 执行成功")
            print("输出:", stdout_root)
        else:
            print(f"adb root 执行失败，返回码: {root_process.returncode}")
            print("错误信息:", stderr_root)
            return

        # 第二步：执行 adb shell 命令
        shell_process = subprocess.Popen(
            [adb_path, '-s', port, 'shell'],
            stdin=subprocess.PIPE,  # 标准输入，用于交互式 shell
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb shell 的输出和错误信息
        stdout_shell, stderr_shell = shell_process.communicate()

        if shell_process.returncode == 0:
            print("adb shell 执行成功")
            print("输出:", stdout_shell)
        else:
            print(f"adb shell 执行失败，返回码: {shell_process.returncode}")
            print("错误信息:", stderr_shell)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
    path = 'C:/data/logindata/' + str(id)
    
    # 确保目录存在
    if not os.path.exists(path):
        os.makedirs(path, exist_ok=True)
        print(f"创建目录: {path}")
    else:
        delete_all_files_in_folder(path)
    
    sleep(1)
    print("抓取prefs------------------------------------------------------------")
    adb_pull_folder_id_port('/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs',path,port)
    adb_pull_client_folder_id_port('sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents/clientconfig', path,port)
    # 添加短暂延迟，确保文件句柄释放
    sleep(0.5)
def adb_delete_folder_by_port(port):
    """
    按指定端口删除设备上的用户数据文件夹
    
    Args:
        port: 设备端口 (例如 "127.0.0.1:16448")
    """
    return adb_delete_folder(device_id=port)


def pull_userdata_id(id):
    try:
        # 第一步：执行 adb root 命令
        root_process = subprocess.Popen(
            [adb_path, '-s', push_id, 'root'],
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb root 的输出和错误信息
        stdout_root, stderr_root = root_process.communicate()

        if root_process.returncode == 0:
            print("adb root 执行成功")
            print("输出:", stdout_root)
        else:
            print(f"adb root 执行失败，返回码: {root_process.returncode}")
            print("错误信息:", stderr_root)
            return

        # 第二步：执行 adb shell 命令
        shell_process = subprocess.Popen(
            [adb_path, '-s', push_id, 'shell'],
            stdin=subprocess.PIPE,  # 标准输入，用于交互式 shell
            stdout=subprocess.PIPE,  # 捕获标准输出
            stderr=subprocess.PIPE,  # 捕获标准错误
            text=True,  # 以文本模式捕获输出
            encoding='utf-8',
            **get_no_window_subprocess_args()
        )

        # 获取 adb shell 的输出和错误信息
        stdout_shell, stderr_shell = shell_process.communicate()

        if shell_process.returncode == 0:
            print("adb shell 执行成功")
            print("输出:", stdout_shell)
        else:
            print(f"adb shell 执行失败，返回码: {shell_process.returncode}")
            print("错误信息:", stderr_shell)

    except FileNotFoundError:
        print("未找到 adb.exe，请检查路径")
    except Exception as e:
        print(f"执行命令时出现错误: {e}")
    path = 'C:/data/logindata/' + str(id)
    delete_all_files_in_folder(path)
    sleep(1)
    print("抓取prefs------------------------------------------------------------")
    adb_pull_folder_id('/data/user/0/com.netease.onmyoji.wyzymnqsd_cps/shared_prefs',path)
    adb_pull_client_folder_id('sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents/clientconfig', path)
    # 添加短暂延迟，确保文件句柄释放
    sleep(0.5)
# adb_pull_client_folder_id('sdcard/Android/data/com.netease.onmyoji.wyzymnqsd_cps/files/netease/onmyoji/Documents/clientconfig', 'C:/data/logindata/' + str(1))
# connect_adb()
# push_userdata(1)
# adb_delete_folder()
# pull_userdata_id(1)