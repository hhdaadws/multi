import sys
import json
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import threading
import queue
import time
import multiprocessing
import requests
from collections import deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError

# 设置UTF-8编码，解决中文和emoji输出问题
import io

if hasattr(sys.stdout, 'buffer') and sys.stdout.buffer:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'buffer') and sys.stderr.buffer:
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# 设置multiprocessing启动方法（Windows需要）
try:
    multiprocessing.set_start_method('spawn', force=True)
except RuntimeError:
    # 如果已经设置过了，忽略错误
    pass

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTabWidget, QTableWidget, QTableWidgetItem, QPushButton,
    QLabel, QLineEdit, QComboBox, QCheckBox, QSpinBox, QDoubleSpinBox,
    QTextEdit, QPlainTextEdit, QGroupBox, QGridLayout, QSplitter,
    QHeaderView, QMessageBox, QDialog, QDialogButtonBox,
    QFormLayout, QScrollArea, QFrame, QFileDialog, QRadioButton,
    QSystemTrayIcon, QMenu, QAction, QListWidget, QListWidgetItem
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer, QSettings, QMutex, QWaitCondition, QMetaObject, Q_ARG, \
    pyqtSlot, QDateTime
from PyQt5.QtGui import QColor, QFont, QIcon, QImage, QPixmap, QBrush

# 导入日志模块
try:
    from module.base.logger_manager import logger
except ImportError:
    import logging

    logger = logging.getLogger(__name__)
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('[%(asctime)s] [%(levelname)8s] %(message)s'))
    logger.addHandler(handler)


# ============== 测试模拟器线程类 ==============

class TestEmulatorThread(QThread):
    """测试模拟器连接的线程"""
    log_signal = pyqtSignal(str, str)  # message, level
    result_signal = pyqtSignal(list)  # results

    def __init__(self, emulators, adb_path, parent=None):
        super().__init__(parent)
        self.emulators = emulators
        self.adb_path = adb_path

    def run(self):
        """在后台线程执行测试"""
        results = []

        try:
            # 获取ADB管理器
            if self.adb_path != 'adb':
                from module.adb import set_multi_adb_path
                set_multi_adb_path(self.adb_path)

            from module.adb import get_multi_device_adb
            multi_adb = get_multi_device_adb(self.adb_path)

            for emu in self.emulators:
                adb_port = emu.get('adb_port', '')
                name = emu.get('name', f"模拟器{emu['id']}")

                self.log_signal.emit(f"测试连接: {name} ({adb_port})", "INFO")

                # 解析ADB端口地址
                if ':' in adb_port:
                    host, port = adb_port.split(':', 1)
                    try:
                        port = int(port)
                    except ValueError:
                        self.log_signal.emit(f"无效的端口格式: {adb_port}", "ERROR")
                        results.append({
                            'name': name,
                            'port': adb_port,
                            'success': False,
                            'error': '无效的端口格式'
                        })
                        continue
                else:
                    host = '127.0.0.1'
                    try:
                        port = int(adb_port)
                    except ValueError:
                        self.log_signal.emit(f"无效的端口号: {adb_port}", "ERROR")
                        results.append({
                            'name': name,
                            'port': adb_port,
                            'success': False,
                            'error': '无效的端口号'
                        })
                        continue

                # 实际测试ADB连接
                try:
                    device_id = f"{host}:{port}"
                    connect_success = multi_adb.connect_device(host, port)

                    if connect_success:
                        time.sleep(0.5)  # 减少等待时间
                        is_online = multi_adb.is_device_online(device_id)

                        if is_online:
                            device_info = multi_adb.get_device_info(device_id)
                            if device_info and device_info.get('status') == 'device':
                                success = True
                                error_msg = None
                                self.log_signal.emit(f"连接成功: {name} ({adb_port})", "SUCCESS")
                            else:
                                success = False
                                error_msg = f"设备状态异常: {device_info.get('status') if device_info else 'unknown'}"
                                self.log_signal.emit(f"连接失败: {name} - {error_msg}", "ERROR")
                        else:
                            success = False
                            error_msg = "设备离线"
                            self.log_signal.emit(f"连接失败: {name} - 设备离线", "ERROR")
                    else:
                        success = False
                        error_msg = "连接失败"
                        self.log_signal.emit(f"连接失败: {name} - 无法建立连接", "ERROR")

                except Exception as e:
                    success = False
                    error_msg = str(e)
                    self.log_signal.emit(f"连接测试异常: {name} - {e}", "ERROR")

                results.append({
                    'name': name,
                    'port': adb_port,
                    'success': success,
                    'error': error_msg if not success else None
                })

        except Exception as e:
            self.log_signal.emit(f"ADB测试初始化失败: {e}", "ERROR")

        # 发送结果信号
        self.result_signal.emit(results)


# 导入ADB模块
try:
    from module.adb import get_multi_device_adb, get_adb_manager

    ADB_AVAILABLE = True
except ImportError:
    ADB_AVAILABLE = False
    print("警告: ADB模块未找到，测试连接功能将受限")

# 导入调度器模块
try:
    from module.scheduler.multi_device_scheduler import MultiDeviceScheduler

    SCHEDULER_AVAILABLE = True
except ImportError:
    SCHEDULER_AVAILABLE = False
    print("警告: 多进程调度器模块未找到，任务调度功能将受限")

# 导入寄养和放卡任务模块
try:
    from module.jiyang.jiyang import run as jiyang_run, run_fangka_task
    from module.tasks.fangka_task import FangkaTaskExecutor

    JIYANG_AVAILABLE = True
except ImportError as e:
    JIYANG_AVAILABLE = False
    print(f"警告: 寄养/放卡任务模块未找到: {e}，任务执行功能将受限")

# 导入任务对象
try:
    from module.base.task import task

    TASK_AVAILABLE = True
except ImportError as e:
    TASK_AVAILABLE = False
    print(f"警告: 任务基类模块未找到: {e}")

# 导入全局缓存管理器
try:
    from module.base.global_cache_manager import get_global_cache_manager

    CACHE_AVAILABLE = True
except ImportError as e:
    CACHE_AVAILABLE = False
    print(f"警告: 全局缓存管理器未找到: {e}")

# 导入扫码任务处理器
try:
    from module.jiyang.external_scan_handler import ExternalScanHandler

    SCAN_HANDLER_AVAILABLE = True
except ImportError as e:
    SCAN_HANDLER_AVAILABLE = False
    print(f"[WARNING] 扫码任务处理器导入失败: {e}")
except Exception as e:
    SCAN_HANDLER_AVAILABLE = False
    print(f"[WARNING] ⚠️ 扫码任务处理器模块不可用，跳过扫码任务")
    print(f"[DEBUG] 其他错误: {e}")


# ============== 登录验证相关函数 ==============

def load_variables_from_txt():
    """从配置文件加载变量"""
    variables = {}

    # 使用固定的API地址
    variables['base_url'] = '122.51.151.73:8000'

    # 然后从 setting.txt 读取其他配置
    try:
        with open('C:/data/config/setting.txt', 'r', encoding='utf-8') as file:
            lines = file.readlines()
        for line in lines:
            line = line.strip()
            if line and not line.startswith("#"):
                # 跳过base_url的设置，使用固定的IP
                if 'base_url' in line:
                    continue
                exec(line, {}, variables)
    except Exception as e:
        print(f"加载配置文件失败: {e}")

    return variables


def get_admin_code():
    """获取admin_code"""
    try:
        with open('C:/data/config/admin_code.txt', 'r', encoding='utf-8') as f:
            admin_code = f.read().strip()
            if admin_code:
                return admin_code
            else:
                print("读取admin_code失败: 文件为空")
                return None
    except FileNotFoundError:
        print("admin_code.txt 文件不存在，请先登录")
        return None
    except Exception as e:
        print(f"读取admin_code失败: {e}")
        return None


def get_api_urls(admin_code=None):
    """获取API URLs"""
    if admin_code is None:
        admin_code = get_admin_code()
    if admin_code is None:
        admin_code = ""

    variables = load_variables_from_txt()
    current_base = variables.get('base_url', '122.51.151.73:8000')
    if not current_base.startswith('http'):
        current_base = f"http://{current_base}"
    return {
        'login': f"{current_base}/api/admin-api/login/",
        'tasks_next': f"{current_base}/api/tasks/{admin_code}/next/",
        'task_update': f"{current_base}/api/tasks/{admin_code}/{{task_id}}/update/",
    }


def verify_login():
    """验证登录状态"""
    admin_code = get_admin_code()
    if not admin_code:
        return False

    try:
        api_urls = get_api_urls(admin_code)
        # 尝试获取任务来验证登录状态
        resp = requests.get(api_urls['tasks_next'], timeout=5)
        return resp.status_code == 200
    except:
        return False


def admin_login(username, password, mode="cloud"):
    """管理员登录 (支持本地和云端模式)
    
    Args:
        username: 用户名
        password: 密码
        mode: 登录模式，"local" 或 "cloud"
    """
    try:
        api_urls = get_api_urls()
        login_url = api_urls['login']

        data = {
            "username": username,
            "password": password,
            "mode": mode  # 使用传入的模式
        }

        print(f"正在尝试登录: {login_url}")
        resp = requests.post(login_url, json=data, timeout=10)

        print(f"登录响应状态码: {resp.status_code}")

        try:
            response_data = resp.json()
        except json.JSONDecodeError as e:
            return False, f"服务器响应格式错误: {str(e)}"

        if resp.status_code == 200 and response_data.get('success'):
            print("✅ 登录成功")

            data = response_data.get('data', {})
            admin_code = data.get('admin_code', '')
            token = data.get('token', '')

            # 创建配置目录
            os.makedirs('C:/data/config', exist_ok=True)

            # 保存用户凭证
            with open('C:/data/config/log.txt', 'w') as f:
                f.write(f"{username}\n{password}\n")

            # 保存admin_code
            with open('C:/data/config/admin_code.txt', 'w') as f:
                f.write(admin_code)

            # 保存token
            with open('C:/data/config/token.txt', 'w') as f:
                f.write(token)

            # 保存登录模式
            with open('C:/data/config/login_mode.txt', 'w') as f:
                f.write('cloud')

            return True, None
        else:
            error_msg = response_data.get('message', response_data.get('error', '登录失败'))
            print(f"❌ 登录失败: {error_msg}")
            return False, error_msg

    except requests.exceptions.RequestException as e:
        error_msg = f"登录网络错误: {str(e)}"
        print(f"❌ {error_msg}")
        return False, error_msg
    except Exception as e:
        error_msg = f"登录过程出错: {str(e)}"
        print(f"❌ {error_msg}")
        return False, error_msg


# ============== 登录窗口 ==============

class LoginDialog(QDialog):
    """登录对话框"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("阴阳师寄养系统 - 登录")
        self.setFixedSize(400, 300)
        self.setModal(True)

        self.init_ui()
        self.load_saved_credentials()

    def init_ui(self):
        layout = QVBoxLayout(self)

        # 标题
        title = QLabel("阴阳师寄养系统")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 20px; font-weight: bold; margin: 20px;")
        layout.addWidget(title)

        # 登录模式选择
        mode_group = QGroupBox("登录模式")
        mode_layout = QHBoxLayout()

        self.local_radio = QRadioButton("本地登录")
        self.cloud_radio = QRadioButton("云端登录")
        self.cloud_radio.setChecked(True)  # 默认云端登录

        mode_layout.addWidget(self.local_radio)
        mode_layout.addWidget(self.cloud_radio)
        mode_group.setLayout(mode_layout)
        layout.addWidget(mode_group)

        # 模式说明
        self.mode_info = QLabel("云端登录：支持多模拟器，可使用云端任务")
        self.mode_info.setAlignment(Qt.AlignCenter)
        self.mode_info.setStyleSheet("font-size: 12px; color: #666; margin: 10px;")
        layout.addWidget(self.mode_info)

        # 更新说明文字
        self.local_radio.toggled.connect(self.update_mode_info)
        self.cloud_radio.toggled.connect(self.update_mode_info)

        # 表单
        form_layout = QFormLayout()

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("请输入用户名")
        form_layout.addRow("用户名:", self.username_input)

        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("请输入密码")
        self.password_input.setEchoMode(QLineEdit.Password)
        form_layout.addRow("密码:", self.password_input)

        self.remember_checkbox = QCheckBox("记住密码")
        form_layout.addRow("", self.remember_checkbox)

        layout.addLayout(form_layout)

        # 按钮
        button_layout = QHBoxLayout()

        self.login_button = QPushButton("登录")
        self.login_button.clicked.connect(self.login)
        button_layout.addWidget(self.login_button)

        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        button_layout.addWidget(cancel_button)

        layout.addLayout(button_layout)

        # 回车键绑定
        self.username_input.returnPressed.connect(self.login)
        self.password_input.returnPressed.connect(self.login)

    def update_mode_info(self):
        """更新登录模式说明"""
        if self.local_radio.isChecked():
            self.mode_info.setText("本地登录：仅支持单个模拟器，无法使用云端任务")
            self.mode_info.setStyleSheet("font-size: 12px; color: #ff6600; margin: 10px;")
        else:
            self.mode_info.setText("云端登录：支持多模拟器，可使用云端任务")
            self.mode_info.setStyleSheet("font-size: 12px; color: #666; margin: 10px;")

    def load_saved_credentials(self):
        """加载保存的凭证"""
        try:
            with open('C:/data/config/log.txt', 'r') as f:
                lines = f.readlines()
                if len(lines) >= 2:
                    self.username_input.setText(lines[0].strip())
                    self.password_input.setText(lines[1].strip())
                    self.remember_checkbox.setChecked(True)
        except:
            pass

    def login(self):
        """执行登录"""
        username = self.username_input.text().strip()
        password = self.password_input.text().strip()

        if not username or not password:
            QMessageBox.warning(self, "警告", "请输入用户名和密码")
            return

        # 本地模式检查模拟器配置数量
        is_local_mode = self.local_radio.isChecked()
        if is_local_mode:
            # 检查配置的模拟器数量
            config_manager = ConfigManager()
            config = config_manager.load_config()
            enabled_emulators = [e for e in config.get('emulators', []) if e.get('enabled', True)]

            if len(enabled_emulators) > 1:
                reply = QMessageBox.question(
                    self,
                    "本地模式限制",
                    f"本地登录模式仅支持单个模拟器。\n当前已启用 {len(enabled_emulators)} 个模拟器。\n\n是否自动禁用多余的模拟器？",
                    QMessageBox.Yes | QMessageBox.No
                )

                if reply == QMessageBox.Yes:
                    # 只保留第一个启用的模拟器
                    for i, emulator in enumerate(config['emulators']):
                        if i > 0:
                            emulator['enabled'] = False
                    config_manager.save_config(config)
                    QMessageBox.information(self, "提示", "已自动调整为单模拟器配置")
                else:
                    return

        self.login_button.setEnabled(False)
        self.login_button.setText("登录中...")

        # 根据选择的模式执行登录
        login_mode = "local" if is_local_mode else "cloud"
        success, error_msg = admin_login(username, password, login_mode)

        self.login_button.setEnabled(True)
        self.login_button.setText("登录")

        if success:
            # 保存登录模式到配置
            config_manager = ConfigManager()
            config = config_manager.load_config()
            if 'auth' not in config:
                config['auth'] = {}
            config['auth']['login_mode'] = 'local' if is_local_mode else 'cloud'
            config_manager.save_config(config)

            mode_text = "本地" if is_local_mode else "云端"
            QMessageBox.information(self, "成功", f"{mode_text}登录成功！")
            self.accept()
        else:
            QMessageBox.critical(self, "登录失败", f"登录失败:\n{error_msg}")


class ConfigManager:
    """配置管理器"""

    DEFAULT_CONFIG = {
        "general": {
            "adb_path": "",
            "email_notification": "False",
            "notification_email": "2933739405@qq.com",
            "notify_failure": "True",
            "ipc_dll_path": "",
            "nemu_folder": "",
            "screenshot_method": "ADB",
            "login_data_root": "C:/data/logindata",
            "ipc_instance_id": "0"
        },
        "game": {
            "startyys_type": "am_start",  # am_start/monkey/activity
            "cross_server_swipe_count": 10,  # 跨区快速下拉次数
            "local_server_swipe_count": 5,  # 同区快速下拉次数
            "launch_method": "am_start"  # 游戏启动方式
        },
        "delays": {
            "success": 362,
            "no_target": 60,
            "kicked": 60,
            "time_limit": 30,
            "invalid": 10080,
            "error": 60,
            "tuiliao": 120,
            "swipe": 0.8,
            "swipe_cross": 0.8,
            "swipe_local": 1.2,
            "swipe_fast": 0.3
        },
        "emulators": [
            {
                "id": 1,
                "name": "扫码专用",
                "type": "scan",
                "adb_port": "127.0.0.1:16384",
                "window_name": "MuMu模拟器12",
                "enabled": True,
                "priority": 1
            },
            {
                "id": 2,
                "name": "寄养/放卡1",
                "type": "jiyang",
                "adb_port": "127.0.0.1:16416",
                "window_name": "MuMu模拟器12-1",
                "enabled": True,
                "priority": 2
            },
            {
                "id": 3,
                "name": "寄养/放卡2",
                "type": "jiyang",
                "adb_port": "127.0.0.1:16448",
                "window_name": "MuMu模拟器12-2",
                "enabled": True,
                "priority": 3
            }
        ],
        "task_allocation": {
            "scan_emulator_id": 1,
            "jiyang_emulator_ids": [2, 3],
            "auto_balance": True,
            "priority_mode": "time",
            "max_queue_size": 100
        },
        "cloud": {
            "enabled": True,
            "api_url": "http://122.51.151.73:8000",
            "fetch_interval": 30,
            "max_retry": 3,
            "timeout": 10
        },
        "logging": {
            "level": "INFO",
            "max_lines": 10000,
            "auto_save": True,
            "save_path": "logs/"
        }
    }

    def __init__(self, config_path="C:/data/config/multi_emulator_config.json"):
        self.config_path = config_path
        self.config = self.load_config()
        self.migrate_old_settings()

    def load_config(self) -> dict:
        """加载配置文件"""
        try:
            if os.path.exists(self.config_path):
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    loaded_config = json.load(f)
                    return self._merge_configs(self.DEFAULT_CONFIG, loaded_config)
            else:
                os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
                self.save_config(self.DEFAULT_CONFIG)
                return self.DEFAULT_CONFIG.copy()
        except Exception as e:
            print(f"加载配置失败: {e}")
            return self.DEFAULT_CONFIG.copy()

    def migrate_old_settings(self):
        """迁移旧的settings.txt配置"""
        old_settings_path = "C:/data/config/setting.txt"
        if os.path.exists(old_settings_path) and not os.path.exists(self.config_path + ".migrated"):
            try:
                with open(old_settings_path, 'r', encoding='utf-8') as f:
                    lines = f.readlines()

                for line in lines:
                    line = line.strip()
                    if '=' in line:
                        key, value = line.split('=', 1)
                        key = key.strip()
                        value = value.strip().strip("'\"")

                        # 映射旧配置到新配置
                        if key == 'base_url':
                            self.config['general']['base_url'] = value
                        elif key == 'adb_path':
                            self.config['general']['adb_path'] = value
                        elif key == 'email_notification':
                            self.config['general']['email_notification'] = value
                        elif key == 'notification_email':
                            self.config['general']['notification_email'] = value
                        elif key == 'notify_failure':
                            self.config['general']['notify_failure'] = value
                        elif key.startswith('delay_'):
                            delay_key = key.replace('delay_', '')
                            try:
                                self.config['delays'][delay_key] = float(value)
                            except:
                                pass

                self.save_config()

                # 创建迁移标记文件
                with open(self.config_path + ".migrated", 'w') as f:
                    f.write(datetime.now().isoformat())

                print("成功迁移旧配置")
            except Exception as e:
                print(f"迁移旧配置失败: {e}")

    def _merge_configs(self, default: dict, loaded: dict) -> dict:
        """合并默认配置和加载的配置"""
        result = default.copy()
        for key, value in loaded.items():
            if key in result:
                if isinstance(value, dict) and isinstance(result[key], dict):
                    result[key] = self._merge_configs(result[key], value)
                else:
                    result[key] = value
            else:
                result[key] = value
        return result

    def save_config(self, config=None):
        """保存配置文件"""
        if config:
            self.config = config
        try:
            os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
            return True
        except Exception as e:
            print(f"保存配置失败: {e}")
            return False

    def get(self, path: str, default=None):
        """获取配置值"""
        keys = path.split('.')
        value = self.config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return value

    def set(self, path: str, value):
        """设置配置值"""
        keys = path.split('.')
        target = self.config
        for key in keys[:-1]:
            if key not in target:
                target[key] = {}
            target = target[key]
        target[keys[-1]] = value


class LogManager:
    """日志管理器（简化版：用于查看统一日志文件）"""

    def __init__(self):
        self.log_dir = "log"  # 使用统一日志目录
        os.makedirs(self.log_dir, exist_ok=True)

    def get_log_files(self):
        """获取所有日志文件列表"""
        try:
            if not os.path.exists(self.log_dir):
                return []

            files = []
            for filename in os.listdir(self.log_dir):
                if filename.endswith('.txt') or filename.endswith('.log'):
                    filepath = os.path.join(self.log_dir, filename)
                    stat = os.stat(filepath)
                    files.append({
                        'name': filename,
                        'path': filepath,
                        'size': stat.st_size,
                        'modified': datetime.fromtimestamp(stat.st_mtime)
                    })

            # 按修改时间排序
            files.sort(key=lambda x: x['modified'], reverse=True)
            return files
        except Exception as e:
            print(f"获取日志文件列表失败: {e}")
            return []


class LogThread(QThread):
    """日志处理线程（从统一日志队列读取）"""
    log_signal = pyqtSignal(str, str, str, dict)  # timestamp, level, message, context

    def __init__(self, log_queue):
        super().__init__()
        self.log_queue = log_queue
        self.running = True

    def run(self):
        import re
        # 日志格式解析正则: [时间] [级别] [上下文] 消息
        log_pattern = re.compile(
            r'\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s*\[(\w+)\]\s*(.*)'
        )

        while self.running:
            try:
                log_data = self.log_queue.get(timeout=0.1)

                # 处理字符串格式的日志（来自统一日志的 QueueHandler）
                if isinstance(log_data, str):
                    match = log_pattern.match(log_data)
                    if match:
                        timestamp = match.group(1)
                        level = match.group(2)
                        message = match.group(3)
                    else:
                        # 无法解析，使用原始消息
                        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        level = "INFO"
                        message = log_data
                    self.log_signal.emit(timestamp, level, message, {})

                # 向后兼容：处理元组格式的日志
                elif isinstance(log_data, tuple) and len(log_data) >= 3:
                    if len(log_data) == 3:
                        timestamp, level, message = log_data
                        context = {}
                    else:
                        timestamp, level, message, context = log_data
                    self.log_signal.emit(timestamp, level, message, context)
            except:
                continue

    def stop(self):
        self.running = False


class TaskWorkerThread(QThread):
    """任务处理工作线程"""
    status_update = pyqtSignal(int, str, dict)  # emulator_id, status, data
    task_complete = pyqtSignal(int, bool, str)  # task_id, success, message

    def __init__(self, emulator_id, emulator_config, task_queue):
        super().__init__()
        self.emulator_id = emulator_id
        self.emulator_config = emulator_config
        self.task_queue = task_queue
        self.running = False

    def run(self):
        self.running = True
        while self.running:
            try:
                task = self.task_queue.get(timeout=1)
                if task:
                    self.process_task(task)
            except:
                continue

    def process_task(self, task):
        """处理任务"""
        self.status_update.emit(self.emulator_id, "processing", {"task": task})

        # TODO: 实际的任务处理逻辑
        time.sleep(2)  # 模拟处理

        success = True  # 模拟结果
        message = f"任务 {task.get('id', 'unknown')} 处理完成"

        self.task_complete.emit(task.get('id', 0), success, message)
        self.status_update.emit(self.emulator_id, "idle", {})

    def stop(self):
        self.running = False


class DeviceTaskExecutor(QThread):
    """设备任务执行器 - 基于gui_pyqt_advanced.py的成熟执行逻辑"""
    status_update = pyqtSignal(str, str)  # device_id, status
    task_completed = pyqtSignal(str, object, int)  # device_id, task_data, result

    # 类级别变量：记录每个任务ID的连续失败次数（内存中跟踪）
    _failure_counts: Dict[int, int] = {}

    # 任务执行超时时间（分钟）
    TASK_TIMEOUT_MINUTES = 20

    def __init__(self, device_id, device_config):
        super().__init__()
        self.device_id = device_id
        self.device_config = device_config
        self.running = True
        self.paused = False
        self.mutex = QMutex()
        self.pause_condition = QWaitCondition()
        self.task_queue = deque()
        self.queue_lock = threading.Lock()
        self.current_task = None  # 当前正在执行的任务
        self.is_executing = False  # 是否正在执行任务
        self._task_start_time = None  # 任务开始时间（用于超时检测）

    def add_task(self, task_data):
        """添加任务到设备队列"""
        with self.queue_lock:
            self.task_queue.append(task_data)

    def has_tasks(self):
        """检查是否有待执行任务（包括正在执行的）"""
        with self.queue_lock:
            return len(self.task_queue) > 0 or self.is_executing

    def get_task_count(self):
        """获取总任务数量（队列中 + 执行中）"""
        with self.queue_lock:
            queue_count = len(self.task_queue)
            executing_count = 1 if self.is_executing else 0
            return queue_count + executing_count

    def pause_execution(self):
        """暂停执行"""
        self.mutex.lock()
        self.paused = True
        self.mutex.unlock()

    def resume_execution(self):
        """恢复执行"""
        self.mutex.lock()
        self.paused = False
        self.pause_condition.wakeAll()
        self.mutex.unlock()

    def stop_execution(self):
        """停止执行"""
        self.running = False
        self.resume_execution()
    
    def get_status_info(self):
        """获取设备的详细状态信息"""
        with self.queue_lock:
            queue_count = len(self.task_queue)
            is_busy = self.is_executing
            current_task_info = None
            
            if self.current_task and is_busy:
                user_data = self.current_task.get('user_data', {})
                details = user_data.get('details', {})
                detail_id = details.get('id')
                task_type = self.current_task.get('type', 'unknown')
                task_name = details.get('name', f'用户{detail_id}')
                current_task_info = {
                    'detail_id': detail_id,
                    'task_type': task_type,
                    'task_name': task_name
                }
            
            return {
                'queue_count': queue_count,
                'is_executing': is_busy,
                'total_count': queue_count + (1 if is_busy else 0),
                'current_task': current_task_info
            }

    def run(self):
        """主执行循环"""
        from module.base.logger_manager import logger
        from module.base.cloud_api_client import create_cloud_api_client

        # 首先设置设备上下文，确保缓存隔离正确
        self._set_device_context()

        logger.info(f"🚀 设备 {self.device_id} 执行器已启动")

        # 创建API客户端
        api_client = create_cloud_api_client()
        if not api_client:
            logger.error(f"❌ 设备 {self.device_id}: 无法创建API客户端")
            return

        while self.running:
            # 检查是否暂停
            self.mutex.lock()
            while self.paused and self.running:
                self.pause_condition.wait(self.mutex)
            self.mutex.unlock()

            if not self.running:
                break

            # 获取任务
            task_data = None
            with self.queue_lock:
                if self.task_queue:
                    task_data = self.task_queue.popleft()
                    if task_data:
                        self.current_task = task_data
                        self.is_executing = True

            if task_data:
                try:
                    self._process_task(task_data, api_client)
                finally:
                    # 任务执行完成后，清理执行状态
                    with self.queue_lock:
                        self.current_task = None
                        self.is_executing = False
            else:
                # 无任务时短暂休眠
                time.sleep(1)

        logger.info(f"🏁 设备 {self.device_id} 执行器已停止")

    def _process_task(self, task_data, api_client):
        """处理单个任务 - 使用成熟的执行逻辑"""
        from module.base.logger_manager import logger
        from datetime import datetime, timedelta

        try:
            # 新API数据结构：type字段表示任务类型，user_data包含用户数据
            task_type = task_data.get("type")  # 'foster' 或 'card'
            user_data = task_data.get('user_data', {})
            details = user_data.get('details', {})
            detail_id = details.get('id')
            user_id = details.get('user_id')  # 获取user_id
            user_name = details.get('name', f'用户{detail_id}')

            logger.info(f"📱 设备 {self.device_id} 开始处理任务: detail_id={detail_id}, user_id={user_id}, 用户={user_name}, 类型={task_type}")
            self.status_update.emit(self.device_id, f"执行{task_type}任务 用户={user_name}")

            # 直接使用user_data作为本地任务数据
            local_task_data = user_data

            if not local_task_data:
                logger.error(f"设备 {self.device_id}: 无法获取任务数据")
                return

            # 创建任务实例
            task_instance = self._convert_new_task_format(local_task_data)
            if not task_instance:
                logger.error(f"设备 {self.device_id}: 创建任务实例失败")
                return

            # 设置设备上下文和任务设备属性
            self._set_device_context()
            task_instance.device = self.device_id  # 传递设备ID给任务实例

            logger.info(f"✅ 设备 {self.device_id}: 开始执行任务 - 用户: {task_instance.name}, 类型: {task_type}")

            # 使用processor执行任务
            from module.base.method.processor import execute

            # 使用超时控制执行任务
            self._task_start_time = datetime.now()
            timeout_seconds = self.TASK_TIMEOUT_MINUTES * 60

            try:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(execute, task_instance, True, task_type)
                    try:
                        result = future.result(timeout=timeout_seconds)
                    except FutureTimeoutError:
                        # 任务超时
                        logger.error(f"⏰ 设备 {self.device_id}: 任务 detail_id={detail_id} 执行超时({self.TASK_TIMEOUT_MINUTES}分钟)")

                        # 保存超时截图
                        self._save_failure_screenshot(detail_id, "timeout", task_instance, f"执行超时{self.TASK_TIMEOUT_MINUTES}分钟")

                        # 关闭游戏释放模拟器
                        try:
                            from module.base.method.adb import close_yys
                            close_yys()
                            logger.info(f"设备 {self.device_id}: 已关闭游戏释放模拟器")
                        except Exception as close_err:
                            logger.warning(f"设备 {self.device_id}: 关闭游戏失败: {close_err}")

                        # 设置结果为超时错误码
                        result = 7000  # 超时错误码
            finally:
                self._task_start_time = None

            # 解析返回值：可能是 int 或 (int, img) tuple
            img = None
            if isinstance(result, tuple):
                result_code = result[0]
                img = result[1] if len(result) > 1 else None
                logger.info(f"设备 {self.device_id}: 收到 tuple 返回值，result_code={result_code}, 有图片={img is not None}")
            else:
                result_code = result

            logger.info(f"设备 {self.device_id}: 任务 detail_id={detail_id} 执行完成: 结果={result_code}")

            # 对于已寄养状态(20)，需要进行OCR识别并更新task_instance的时间
            if result_code == 20 and img is not None:
                try:
                    from module.ocr.ocr import v4timeocr, add_delay
                    import re

                    time_str = v4timeocr(img)
                    logger.info(f"设备 {self.device_id}: OCR识别剩余时间: {time_str}")

                    # 判断是否为时间格式
                    pattern = r'^([01]\d|2[0-3]):([0-5]\d):([0-5]\d)$'
                    if time_str and re.match(pattern, time_str):
                        next_time = add_delay(time_str)
                        task_instance.target_time = next_time
                        logger.info(f"设备 {self.device_id}: 已寄养，OCR计算下次执行时间: {next_time}")
                    else:
                        # OCR失败，使用默认延迟30分钟
                        from datetime import timedelta
                        task_instance.target_time = datetime.now() + timedelta(minutes=30)
                        logger.warning(f"设备 {self.device_id}: OCR识别失败，使用默认30分钟延迟")
                except Exception as ocr_err:
                    logger.error(f"设备 {self.device_id}: OCR处理失败: {ocr_err}")
                    from datetime import timedelta
                    task_instance.target_time = datetime.now() + timedelta(minutes=30)

            # 向服务器推送状态码与下一次执行时间（使用解析后的 result_code）
            self._update_task_time_to_server(api_client, detail_id, user_id, task_type, result_code, task_instance)

            # 发送任务完成信号
            self.task_completed.emit(self.device_id, task_data, result_code)

            # 更新状态 - 按照gui_pyqt_advanced.py的逻辑，只有result==0才是真正成功
            if result_code == 0:
                self.status_update.emit(self.device_id, f"任务成功 ID={detail_id}")
                logger.info(f"✅ 设备 {self.device_id}: 任务 {detail_id} 执行成功")
            elif result_code == 20:
                self.status_update.emit(self.device_id, f"已寄养 ID={detail_id}")
                logger.info(f"✅ 设备 {self.device_id}: 任务 {detail_id} 已在寄养中")
            else:
                self.status_update.emit(self.device_id, f"任务失败 ID={detail_id}, 错误码={result_code}")
                logger.warning(f"⚠️ 设备 {self.device_id}: 任务 {detail_id} 执行失败，错误码: {result_code}")

                # 失败截图已经由 jiyang.py 的 save_failure_screenshot_before_close 保存
                # 不需要重复保存，避免保存关闭游戏后的黑屏
                # user_id = task_instance.id if task_instance and hasattr(task_instance, 'id') else task_id
                # self._save_failure_screenshot(user_id, result, task_instance)

        except Exception as e:
            logger.error(f"❌ 设备 {self.device_id}: 处理任务 {task_data.get('id')} 时发生异常: {e}")
            self.status_update.emit(self.device_id, f"任务异常: {str(e)}")

            # 异常情况也保存截图
            if 'detail_id' in locals():
                self._save_failure_screenshot(detail_id, "exception",
                                              task_instance if 'task_instance' in locals() else None, str(e))

    def _save_failure_screenshot(self, task_id, error_code, task_instance=None, error_msg=""):
        """保存失败任务的截图
        
        Args:
            task_id: 任务ID
            error_code: 错误码或"exception"
            task_instance: 任务实例对象，用于获取用户名等信息
            error_msg: 额外的错误信息
        """
        try:
            import os
            from datetime import datetime
            from module.base.method.adb import screenshot
            from module.base.logger_manager import logger

            # 创建失败截图目录
            fail_dir = r"C:\data\fail"
            if not os.path.exists(fail_dir):
                os.makedirs(fail_dir)

            # 获取当前截图
            image = screenshot()
            if image is None:
                logger.warning(f"无法获取截图，跳过保存失败截图")
                return

            # 构建文件名: ID_用户名_错误原因_时间戳.png
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

            # 获取用户名
            user_name = ""
            if task_instance and hasattr(task_instance, 'name'):
                user_name = task_instance.name

            # 构建错误原因描述（使用英文避免编码问题）
            if error_code == "exception":
                error_desc = f"exception_{error_msg[:30]}" if error_msg else "exception"
            elif error_code == "timeout" or error_code == 7000:
                error_desc = "timeout"
            elif error_code == 20:
                error_desc = "fostered"
            elif error_code == 1:
                error_desc = "no_target"
            elif error_code == 2:
                error_desc = "kicked"
            elif error_code == 2000:
                error_desc = "invalid_account"
            elif error_code == 3000:
                error_desc = "stuck"
            elif error_code == 4:
                error_desc = "guild_left"
            else:
                error_desc = f"code_{error_code}"

            # 清理文件名中的非法字符
            error_desc = error_desc.replace(':', '_').replace('/', '_').replace('\\', '_').replace('*', '_').replace(
                '?', '_').replace('"', '_').replace('<', '_').replace('>', '_').replace('|', '_')

            # 构建最终文件名
            if user_name:
                filename = f"{task_id}_{user_name}_{error_desc}_{timestamp}.png"
            else:
                filename = f"{task_id}_{error_desc}_{timestamp}.png"

            filepath = os.path.join(fail_dir, filename)

            # 保存图片
            import cv2
            cv2.imwrite(filepath, image)

            logger.info(f"📸 已保存失败截图: {filename}")

        except Exception as e:
            logger.error(f"保存失败截图时出错: {e}")

    def _set_device_context(self):
        """设置设备上下文 - 模拟器切换"""
        from module.base.method.adb import set_current_adb_device
        set_current_adb_device(self.device_id)

    def _convert_new_task_format(self, local_task_data):
        """转换任务格式 - 复制gui_pyqt_advanced.py的逻辑"""
        try:
            from module.base.task import task

            # 提取必需的参数
            details = local_task_data.get('details', {})
            time_info = local_task_data.get('time', {})
            expiration_info = local_task_data.get('Expirationtime', {})
            card_time_info = local_task_data.get('card_time', {})

            # 创建任务实例，传入所有必需的参数
            task_instance = task(
                server=local_task_data.get('server', ''),
                id=details.get('id', 0),
                year=time_info.get('year', 2025),
                month=time_info.get('month', 1),
                day=time_info.get('day', 1),
                hour=time_info.get('hour', 0),
                minute=time_info.get('minute', 0),
                name=details.get('name', ''),
                kuaqu=details.get('kuaqu', '否'),
                mode=details.get('mode', '勾玉优先'),
                targetid=details.get('targetid', ''),
                expiration_year=expiration_info.get('year', 2025),
                expiration_month=expiration_info.get('month', 12),
                expiration_day=expiration_info.get('day', 31),
                system=local_task_data.get('system', '安卓'),
                fangka_type=details.get('fangka_type', '无'),
                fangka_order=details.get('fangka_order', '从低到高'),
                fangka_min=details.get('fangka_min', 1),
                fangka_max=details.get('fangka_max', 6),
                friend_request=details.get('friend_request', '否'),
                lunchbox=details.get('lunchbox', '是'),
                foster_count=details.get('foster_count', 5),
                fostered_count=details.get('fostered_count', 0),
                card_year=card_time_info.get('year', 2025),
                card_month=card_time_info.get('month', 1),
                card_day=card_time_info.get('day', 1),
                card_hour=card_time_info.get('hour', 0),
                card_minute=card_time_info.get('minute', 0),
                skip_periods=local_task_data.get('skip_periods', []),
                custom_priority=local_task_data.get('custom_priority', None)  # 传递自定义优先级配置
            )

            return task_instance

        except Exception as e:
            from module.base.logger_manager import logger
            logger.error(f"转换任务格式失败: {e}")
            import traceback
            logger.error(f"详细错误: {traceback.format_exc()}")
            return None

    def _update_task_time_to_server(self, api_client, detail_id, user_id, task_type, result, task_instance):
        """更新任务时间到服务器 - 使用统一的ErrorCodeManager"""
        try:
            from datetime import datetime, timedelta
            from module.base.utils import load_variables_from_txt
            from module.base.logger_manager import logger
            from module.base.error_codes import get_error_code_manager, ErrorCode

            # 获取错误码管理器
            error_manager = get_error_code_manager()

            # 加载设置
            config = load_variables_from_txt()
            skip_after_3_failures = config.get('skip_after_3_failures', 'False').lower() == 'true'

            # 根据API任务类型更新相应的时间 - 完全按照gui_pyqt_advanced.py的逻辑
            if task_type == "foster":
                if result == 0:
                    # 寄养成功，重置失败计数
                    if detail_id in DeviceTaskExecutor._failure_counts:
                        del DeviceTaskExecutor._failure_counts[detail_id]

                    # 寄养成功，设置下次执行时间（6小时）
                    next_time = datetime.now() + timedelta(minutes=360)
                    current_fostered_count = getattr(task_instance, 'fostered_count', 0) + 1

                    # 获取寄养的目标类型
                    from module.jiyang.jiyang import last_jiyang_target
                    reward = f"寄养{last_jiyang_target or '目标'}"
                    completion_time = datetime.now().isoformat()

                    api_client.update_task_time(detail_id, "foster", user_id=user_id,
                                                next_time=next_time,
                                                fostered_count=current_fostered_count,
                                                reward=reward,
                                                completion_time=completion_time,
                                                is_success=True,
                                                error_message="")
                    logger.info(
                        f"📅 设备 {self.device_id}: 寄养任务成功({reward})，下次执行时间已更新到6小时后，寄养次数: {current_fostered_count}")
                elif result == 20:
                    # 已寄养状态，使用processor.py中通过OCR识别计算的时间
                    # task_instance对象已经被processor.py更新过了
                    # 额外增加1分钟延时
                    next_time = task_instance.target_time
                    if isinstance(next_time, str):
                        next_time = datetime.fromisoformat(next_time) + timedelta(minutes=0.1)
                        next_time = next_time.isoformat()
                    else:
                        next_time = next_time + timedelta(minutes=1)
                    logger.info(f"📅 设备 {self.device_id}: 已寄养状态，使用OCR识别的时间并额外增加0.1分钟: {next_time}")
                    # 计算剩余寄养时间
                    if isinstance(next_time, datetime):
                        remaining_time = next_time - datetime.now()
                        remaining_minutes = int(remaining_time.total_seconds() / 60)
                        reward = f"剩余寄养时间{remaining_minutes}分钟"
                    else:
                        reward = "已在寄养中"

                    api_client.update_task_time(detail_id, "foster", user_id=user_id,
                                                next_time=next_time,
                                                reward=reward,
                                                is_success=True,
                                                error_message="")
                else:
                    # 寄养失败，增加失败计数
                    DeviceTaskExecutor._failure_counts[detail_id] = DeviceTaskExecutor._failure_counts.get(detail_id, 0) + 1
                    current_failure_count = DeviceTaskExecutor._failure_counts[detail_id]
                    logger.info(f"设备 {self.device_id}: 任务 {detail_id} 连续失败次数: {current_failure_count}")

                    # 使用 ErrorCodeManager 获取延迟时间
                    delay_minutes = error_manager.get_delay_minutes(result, is_cloud_mode=True)

                    # 检查是否启用连续失败3次跳过一天
                    if skip_after_3_failures and current_failure_count >= 3:
                        delay_minutes = 1440  # 24小时
                        logger.warning(f"⏭️ 设备 {self.device_id}: 任务 {detail_id} 连续失败{current_failure_count}次，跳过一天")
                        # 重置失败计数
                        DeviceTaskExecutor._failure_counts[detail_id] = 0

                    next_time = datetime.now() + timedelta(minutes=delay_minutes)

                    # 使用 ErrorCodeManager 获取错误消息和是否无效
                    error_message = error_manager.get_error_message(result)
                    is_invalid = error_manager.is_invalid(result)

                    api_client.update_task_time(detail_id, "foster", user_id=user_id,
                                                next_time=next_time,
                                                is_invalid=is_invalid,
                                                is_success=False,
                                                error_message=error_message,
                                                reward="")

                    # 特殊日志提示
                    if result == ErrorCode.GUILD_LEFT:
                        logger.info(f"⚠️ 设备 {self.device_id}: 检测到退寮，6小时后重试")
                    elif result == ErrorCode.TIMEOUT:
                        logger.info(f"⏰ 设备 {self.device_id}: 任务超时，{delay_minutes}分钟后重试")
                    else:
                        logger.info(
                            f"📅 设备 {self.device_id}: 寄养任务失败(错误码: {result})，{delay_minutes}分钟后重试")
            elif task_type == "card":
                if result == 0:
                    # 放卡成功，根据激活时长设置下次时间
                    try:
                        from module.jiyang.jiyang import last_fangka_activated_hours, last_fangka_type
                        if last_fangka_activated_hours:
                            next_card_time = datetime.now() + timedelta(hours=last_fangka_activated_hours)
                            reward = f"激活{last_fangka_type or '结界卡'} {last_fangka_activated_hours}小时"
                            completion_time = datetime.now().isoformat()
                            
                            api_client.update_task_time(detail_id, "card", user_id=user_id, 
                                                        next_card_time=next_card_time,
                                                        reward=reward,
                                                        completion_time=completion_time,
                                                        is_success=True,
                                                        error_message="")
                            logger.info(f"✅ 设备 {self.device_id}: 放卡任务成功({reward})")
                        else:
                            api_client.update_task_time(detail_id, "card", user_id=user_id,
                                                        reward="放卡成功",
                                                        completion_time=datetime.now().isoformat(),
                                                        is_success=True,
                                                        error_message="")
                            logger.info(f"✅ 设备 {self.device_id}: 放卡任务成功，使用默认时间")
                    except Exception as e:
                        logger.error(f"设备 {self.device_id}: 获取激活时间失败: {e}")
                        api_client.update_task_time(detail_id, "card", user_id=user_id,
                                                    reward="放卡成功",
                                                    completion_time=datetime.now().isoformat(),
                                                    is_success=True,
                                                    error_message="")
                        logger.info(f"✅ 设备 {self.device_id}: 放卡任务成功，使用默认时间")
                else:
                    # 放卡失败，使用 ErrorCodeManager 获取延迟和错误消息
                    delay_minutes = error_manager.get_delay_minutes(result, is_cloud_mode=True)
                    error_message = error_manager.get_error_message(result)
                    is_invalid = error_manager.is_invalid(result)

                    next_card_time = datetime.now() + timedelta(minutes=delay_minutes)
                    api_client.update_task_time(detail_id, "card", user_id=user_id,
                                                next_card_time=next_card_time,
                                                is_invalid=is_invalid,
                                                is_success=False,
                                                error_message=error_message,
                                                reward="")

                    # 特殊日志提示
                    if result == ErrorCode.TREASURE_PAVILION:
                        logger.error(f"❌ 设备 {self.device_id}: 放卡任务检测到藏宝阁，24小时后重试")
                    elif result == ErrorCode.TIMEOUT:
                        logger.info(f"⏰ 设备 {self.device_id}: 放卡任务超时，{delay_minutes}分钟后重试")
                    else:
                        logger.info(f"📅 设备 {self.device_id}: 放卡任务失败({error_message})，{delay_minutes}分钟后重试")

        except Exception as e:
            from module.base.logger_manager import logger
            logger.error(f"设备 {self.device_id}: 更新任务时间失败: {e}")

    def _calculate_retry_time(self, result):
        """根据错误码计算重试时间 - 复制gui_pyqt_advanced.py的逻辑"""
        from datetime import datetime, timedelta
        from module.base.utils import load_variables_from_txt

        try:
            config = load_variables_from_txt()
            if result == 1:
                delay = int(config.get('delay_no_target', '60'))
            elif result == 2:
                delay = int(config.get('delay_kicked', '60'))
            elif result == 2000:
                delay = int(config.get('delay_invalid', '10080'))
            elif result == 3000:
                delay = int(config.get('delay_error', '60'))
            elif result == 4:
                delay = int(config.get('delay_tuiliao', '120'))
            else:
                delay = int(config.get('delay_error', '60'))

            return datetime.now() + timedelta(minutes=delay)
        except:
            return datetime.now() + timedelta(minutes=60)


class ScanTaskExecutor(QThread):
    """扫码任务执行器 - 处理扫码任务"""

    status_update = pyqtSignal(str)  # 状态更新信号
    log_message = pyqtSignal(str, str)  # 日志消息信号 (message, level)

    def __init__(self, device_id: str, admin_code: str = None, group_key: str = None):
        super().__init__()
        self.device_id = device_id
        self.admin_code = admin_code or get_admin_code()
        self.group_key = group_key  # 分组标识
        self.base_url = self._get_base_url()
        self.scan_handler = None
        self.running = False
        self.paused = False

    def _get_base_url(self):
        """获取基础URL"""
        variables = load_variables_from_txt()
        base_url = variables.get('base_url', '122.51.151.73:8000')
        if not base_url.startswith('http'):
            base_url = f"http://{base_url}"
        return base_url

    def run(self):
        """执行扫码任务循环"""
        if not SCAN_HANDLER_AVAILABLE:
            self.log_message.emit("扫码任务处理器模块不可用", "ERROR")
            return

        if not self.admin_code:
            self.log_message.emit("未获取到admin_code，无法启动扫码任务", "ERROR")
            return

        # 设置当前设备为活动设备
        try:
            from module.base.method.adb import set_current_adb_device
            set_current_adb_device(self.device_id)
        except:
            pass

        self.running = True
        self.status_update.emit(f"扫码任务执行器启动 (设备: {self.device_id})")
        self.log_message.emit(f"扫码任务执行器启动，设备: {self.device_id}", "INFO")

        # 创建扫码处理器，传入分组信息
        self.scan_handler = ExternalScanHandler(
            admin_code=self.admin_code,
            base_url=self.base_url,
            group_key=self.group_key  # 传递分组标识
        )

        while self.running:
            if self.paused:
                time.sleep(1)
                continue

            try:
                # 使用ExternalScanHandler的方法获取任务（包含group_key和详细日志）
                self.log_message.emit("正在获取扫码任务...", "INFO")
                task = self.scan_handler._get_next_scan_task()
                
                if task:
                    task_id = task.get('id')
                    user_info = task.get('user_info', {})
                    username = user_info.get('username', 'unknown')
                    self.status_update.emit(f"获取到扫码任务: {task_id} (用户: {username})")
                    self.log_message.emit(f"开始处理扫码任务 {task_id} (用户: {username})", "INFO")
                    
                    # 处理扫码任务
                    success = self.scan_handler._process_scan_task(task)
                    
                    if success:
                        self.log_message.emit(f"扫码任务 {task_id} 处理成功", "SUCCESS")
                    else:
                        self.log_message.emit(f"扫码任务 {task_id} 处理失败", "ERROR")
                else:
                    self.log_message.emit("暂无扫码任务，20秒后重新检测...", "DEBUG")
                    time.sleep(20)

            except requests.RequestException as e:
                self.log_message.emit(f"网络请求失败: {e}", "ERROR")
                time.sleep(10)
            except Exception as e:
                self.log_message.emit(f"扫码任务执行出错: {e}", "ERROR")
                import traceback
                traceback.print_exc()
                time.sleep(10)

        self.status_update.emit("扫码任务执行器已停止")
        self.log_message.emit("扫码任务执行器已停止", "INFO")

    def pause(self):
        """暂停执行"""
        self.paused = True
        self.status_update.emit("扫码任务执行器已暂停")

    def resume(self):
        """恢复执行"""
        self.paused = False
        self.status_update.emit("扫码任务执行器已恢复")

    def stop(self):
        """停止执行"""
        self.running = False
        if self.scan_handler:
            self.scan_handler.stop()
        self.wait()


class CloudTaskExecutor(QThread):
    """云端任务执行器 - 批量获取寄养和放卡任务"""

    status_update = pyqtSignal(str)  # 状态更新信号
    task_update = pyqtSignal(object)  # 任务更新信号

    def __init__(self, parent=None):
        super().__init__(parent)
        self.running = False
        self.paused = False
        
        # 保存父窗口引用，用于访问emulator_status和update_single_device_status
        self.parent_window = parent
        
        # UI更新批处理机制
        self.pending_status_updates = {}  # device_id -> status_dict
        self.status_update_lock = threading.Lock()
        self.last_batch_update_time = 0
        self.batch_update_interval = 0.5  # 500ms批处理间隔

        # 批量配置参数
        self.batch_size = 25  # 增加批量大小以确保所有设备都能分配到任务
        self.fetch_interval = 60  # 秒
        
        # 分组配置
        self.selected_group = None  # 选中的分组标识
        self.selected_group_name = None  # 选中的分组名称

        # 设备管理 - 使用DeviceTaskExecutor架构
        self.available_devices = []
        self.device_executors = {}  # device_id -> DeviceTaskExecutor实例
        self.device_status = {}  # device_id -> {'busy': bool, 'current_task': task_data}

        # 任务队列
        self.task_queue = []
        self.queue_lock = threading.Lock()

        # 去重管理
        self.executing_detail_ids = {}  # 正在执行的detail_id -> 开始时间
        self.completed_detail_ids = {}  # 执行完成的detail_id -> {'complete_time': 时间戳, 'skip_count': 跳过次数}
        self.last_fetch_time = None

        # 执行期间的去重时间窗口（4分钟）
        self.execution_window_seconds = 4 * 60
        
        # 执行完成后的特殊处理时间窗口（10分钟）
        self.post_complete_window_seconds = 10 * 60

        # 线程控制
        self.mutex = QMutex()
        self.pause_condition = QWaitCondition()

        # 共享的TaskManager实例
        self.task_manager = None

    def _queue_status_update(self, device_id, status_dict):
        """将状态更新加入待处理队列"""
        with self.status_update_lock:
            self.pending_status_updates[device_id] = status_dict
    
    def _process_batch_status_updates(self):
        """批量处理UI状态更新"""
        import time
        current_time = time.time()
        
        # 检查是否到达批处理时间间隔
        if current_time - self.last_batch_update_time < self.batch_update_interval:
            return
        
        with self.status_update_lock:
            if not self.pending_status_updates:
                return
            
            # 复制待处理的更新
            updates_to_process = self.pending_status_updates.copy()
            self.pending_status_updates.clear()
        
        # 批量更新UI
        if self.parent_window:
            for device_id, status_dict in updates_to_process.items():
                self.parent_window.emulator_status[device_id] = status_dict
                self.parent_window.update_single_device_status(device_id, status_dict)
        
        self.last_batch_update_time = current_time

    def set_batch_config(self, batch_size=25, fetch_interval=60):
        """设置批量配置"""
        self.batch_size = batch_size
        self.fetch_interval = fetch_interval
    
    def set_selected_group(self, group_key, group_name=None):
        """设置选中的分组
        
        Args:
            group_key (str): 分组标识，如 'group_d5ca2dc1'，None表示不使用分组
            group_name (str): 分组名称，用于显示
        """
        self.selected_group = group_key
        self.selected_group_name = group_name or "全部任务"
        
        if group_key:
            logger.info(f"📁 已设置任务分组: {self.selected_group_name} ({group_key})")
            self.status_update.emit(f"已选择分组: {self.selected_group_name}")
        else:
            logger.info("📋 未设置分组，将获取全部任务")
            self.status_update.emit("将获取全部任务（不使用分组）")

    def set_device_configs(self, device_configs):
        """设置可用设备配置列表并创建DeviceTaskExecutor实例"""
        from module.base.logger_manager import logger

        self.device_configs = {}  # device_id -> config
        self.available_devices = []

        # 清理已有的executor
        for executor in self.device_executors.values():
            executor.stop_execution()
            executor.wait()
        self.device_executors.clear()

        # 初始化设备状态、配置映射和executor
        for device_config in device_configs:
            device_id = device_config['device_id']
            config = device_config['config']

            self.available_devices.append(device_id)
            self.device_configs[device_id] = config
            self.device_status[device_id] = {
                'busy': False,
                'current_task': None
            }

            # 创建DeviceTaskExecutor
            executor = DeviceTaskExecutor(device_id, config)
            executor.status_update.connect(self._on_device_status_update)
            executor.task_completed.connect(self._on_task_completed)  # 连接任务完成信号
            self.device_executors[device_id] = executor
            logger.info(f"✅ 为设备 {device_id} 创建DeviceTaskExecutor")

        logger.info(f"🚀 已创建 {len(self.device_executors)} 个设备执行器")

    def start_execution(self):
        """开始执行"""
        from module.base.logger_manager import logger

        self.running = True

        # 启动所有设备执行器
        for device_id, executor in self.device_executors.items():
            if not executor.isRunning():
                executor.start()
                logger.info(f"🚀 启动设备 {device_id} 执行器")

        # 启动主调度线程
        self.start()

    def stop_execution(self):
        """停止执行"""
        from module.base.logger_manager import logger

        self.running = False
        self.resume_execution()

        # 停止所有设备执行器
        for device_id, executor in self.device_executors.items():
            executor.stop_execution()
            logger.info(f"🛑 停止设备 {device_id} 执行器")

        # 等待所有执行器结束
        for executor in self.device_executors.values():
            executor.wait()

        logger.info("🏁 所有设备执行器已停止")

    def pause_execution(self):
        """暂停执行"""
        self.paused = True

    def resume_execution(self):
        """恢复执行"""
        self.paused = False
        self.pause_condition.wakeAll()

    def run(self):
        """主执行循环"""
        try:
            from datetime import datetime, timedelta
            from module.base.cloud_api_client import create_cloud_api_client
            from module.base.logger_manager import logger, _is_shutting_down

            logger.info("🚀 云端批量模式：任务执行线程已启动")

            # 创建API客户端
            api_client = create_cloud_api_client()
            if not api_client:
                logger.error("❌ 云端模式：无法创建API客户端")
                self.status_update.emit("❌ API客户端创建失败")
                return

            cycle_count = 0

            while self.running:
                cycle_count += 1

                # 检查是否暂停
                self.mutex.lock()
                while self.paused and self.running:
                    self.pause_condition.wait(self.mutex)
                self.mutex.unlock()

                if not self.running:
                    break

                try:
                    # 处理批量UI更新
                    self._process_batch_status_updates()
                    
                    # 检查是否需要获取新批次
                    should_fetch = self._should_fetch_new_batch()
                    if should_fetch:
                        logger.info(f"🚀 调用 _execute_batch_cycle 方法...")
                        self._execute_batch_cycle(api_client, cycle_count)
                        logger.info(f"✅ _execute_batch_cycle 方法执行完成")
                    else:
                        remaining_time = self._get_remaining_wait_time()
                        logger.info(f"⏱️ 距离下次批量获取还有 {remaining_time} 秒")
                        self.status_update.emit(f"⏳ 等待中... ({remaining_time}秒)")

                except Exception as e:
                    import traceback
                    # 检查是否正在关闭，如果是则不记录日志
                    if not _is_shutting_down:
                        try:
                            logger.error(f"❌ 云端模式：任务处理异常 - {str(e)}")
                            logger.error(f"❌ 异常堆栈: {traceback.format_exc()}")
                        except:
                            pass
                    self.status_update.emit("❌ 任务处理异常")

                # 检查是否正在关闭
                if _is_shutting_down:
                    break

                # 短暂等待后继续下一个循环
                self._wait_with_interruption(5)

            logger.info("🏁 云端批量模式：任务执行线程已结束")

        except Exception as e:
            logger.error(f"云端执行器异常: {e}")
            self.status_update.emit(f"❌ 执行器异常: {e}")

    def _should_fetch_new_batch(self):
        """判断是否应该获取新批次"""
        if not self.last_fetch_time:
            return True

        from datetime import datetime
        elapsed = (datetime.now() - self.last_fetch_time).total_seconds()
        return elapsed >= self.fetch_interval

    def _get_remaining_wait_time(self):
        """获取剩余等待时间"""
        if not self.last_fetch_time:
            return 0

        from datetime import datetime
        elapsed = (datetime.now() - self.last_fetch_time).total_seconds()
        return max(0, int(self.fetch_interval - elapsed))

    def _execute_batch_cycle(self, api_client, cycle_count):
        """执行批量周期"""
        from module.base.logger_manager import logger
        from datetime import datetime
        import time

        try:
            logger.info(f"🎯 进入 _execute_batch_cycle 方法，周期: {cycle_count}")
            
            # 定期清理completed_detail_ids中超过30分钟的记录，防止内存泄漏
            current_time = time.time()
            expired_ids = []
            for detail_id, info in self.completed_detail_ids.items():
                if current_time - info['complete_time'] > 1800:  # 30分钟 = 1800秒
                    expired_ids.append(detail_id)
            
            if expired_ids:
                for detail_id in expired_ids:
                    del self.completed_detail_ids[detail_id]
                logger.info(f"🧹 清理了 {len(expired_ids)} 个过期的已完成任务记录")
            
            # 清理executing_detail_ids中超过30分钟的记录（可能是异常终止的任务）
            stale_executing_ids = []
            for detail_id, start_time in self.executing_detail_ids.items():
                if current_time - start_time > 1800:  # 30分钟 = 1800秒
                    stale_executing_ids.append(detail_id)
            
            if stale_executing_ids:
                for detail_id in stale_executing_ids:
                    del self.executing_detail_ids[detail_id]
                logger.warning(f"🧹 清理了 {len(stale_executing_ids)} 个超时的执行中任务记录（可能异常终止）")

            # 使用新API直接获取用户任务，不再需要统计接口
            logger.info("📥 开始获取用户任务...")
            logger.info(f"🌐 API客户端状态: {api_client is not None}")

            try:
                # 显示分组信息
                if self.selected_group:
                    logger.info(f"📁 使用分组: {self.selected_group_name} ({self.selected_group})")
                    self.status_update.emit(f"📁 使用分组: {self.selected_group_name}")
                
                logger.info(f"🚀 正在调用 get_users_tasks 方法... (batch_size={self.batch_size}, group={self.selected_group})")
                # 使用新的API获取用户任务（支持分组）
                batch_tasks = api_client.get_users_tasks(
                    limit=self.batch_size, 
                    task_type='all',
                    group=self.selected_group  # 传递分组参数
                )

                if batch_tasks:
                    # 统计任务类型
                    foster_count = sum(1 for u in batch_tasks if u.get('type') == 'foster')
                    card_count = sum(1 for u in batch_tasks if u.get('type') == 'card')
                    total_count = len(batch_tasks)
                    
                    logger.info(f"📊 获取到 {total_count} 个用户任务: 寄养={foster_count}, 放卡={card_count}")
                    self.status_update.emit(f"📊 获取到 {total_count} 个任务 (寄养:{foster_count} 放卡:{card_count})")
                else:
                    logger.info("暂无任务可执行")
                    self.status_update.emit("等待新任务...")
                    self.last_fetch_time = datetime.now()
                    return

                logger.info(f"批量获取到 {len(batch_tasks)} 个任务")

                # 调试模式下才输出详细信息
                if logger.isEnabledFor(10):  # DEBUG level
                    for i, task_data in enumerate(batch_tasks[:1]):  # 只打印第1个任务
                        user_data = task_data.get('user_data', {})
                        details = user_data.get('details', {})
                        logger.debug(
                            f"任务示例 - 类型: {task_data.get('type')}, 用户: {details.get('name')}, ID: {details.get('id')}")

            except Exception as e:
                logger.error(f"❌ 批量获取任务时发生异常: {e}")
                batch_tasks = []

            if not batch_tasks:
                logger.warning("⚠️ 批量获取任务失败，等待重试...")
                self.status_update.emit("⚠️ 获取任务失败")
                self.last_fetch_time = datetime.now()
                return

            # 3. 去重处理
            filtered_tasks = self._deduplicate_tasks(batch_tasks)
            if len(batch_tasks) != len(filtered_tasks):
                logger.info(f"获取 {len(batch_tasks)} 个任务，去重后 {len(filtered_tasks)} 个")
            else:
                logger.info(f"获取 {len(filtered_tasks)} 个任务")

            # 4. 将任务添加到队列中等待分配
            self._add_tasks_to_queue(filtered_tasks, api_client)
            self.last_fetch_time = datetime.now()

            # 5. 分配任务给空闲设备
            self._allocate_tasks_to_devices()

        except Exception as e:
            import traceback
            logger.error(f"❌ _execute_batch_cycle 发生异常: {e}")
            logger.error(f"❌ 异常堆栈: {traceback.format_exc()}")
            self.status_update.emit("❌ 批量执行异常")

    def _deduplicate_tasks(self, batch_tasks):
        """任务去重处理 - 新逻辑：执行中去重，执行完成后10分钟内特殊处理"""
        from module.base.logger_manager import logger
        import time

        filtered_tasks = []
        queue_duplicate_count = 0
        executing_duplicate_count = 0
        completed_skip_count = 0  # 10分钟内第一次跳过
        missing_detail_id_count = 0

        # 用于记录详细的去重信息
        queue_duplicates = []
        executing_duplicates = []
        completed_skips = []  # 10分钟内跳过的任务

        # 获取当前队列中的detail_id
        existing_detail_ids = set()

        # 检查队列中的任务detail_id
        with self.queue_lock:
            for queued_task in self.task_queue:
                # 新数据结构: task_data['user_data']['details']['id']
                user_data = queued_task.get('user_data', {})
                details = user_data.get('details', {})
                detail_id = details.get('id')
                if detail_id is not None:
                    existing_detail_ids.add(detail_id)

        # 输出队列状态到GUI
        if existing_detail_ids:
            self.status_update.emit(
                f"📋 当前队列包含 {len(existing_detail_ids)} 个任务: {sorted(list(existing_detail_ids))}")

        for task_data in batch_tasks:
            # 新数据结构直接访问user_data
            user_data = task_data.get('user_data', {})
            details = user_data.get('details', {})
            detail_id = details.get('id')
            
            # 获取任务类型
            task_type = task_data.get('type', 'unknown')

            # 获取任务名称用于显示
            task_name = details.get('name', f'用户{detail_id}')

            if detail_id is None:
                missing_detail_id_count += 1
                logger.warning(f"任务 ({task_name}) 缺少detail_id，跳过")
                self.status_update.emit(f"⚠️ 跳过任务 ({task_name}): 缺少detail_id")
                continue

            # 1. 检查是否已经在队列中
            if detail_id in existing_detail_ids:
                queue_duplicate_count += 1
                queue_duplicates.append(f"ID:{detail_id}({task_name})")
                logger.debug(f"跳过队列中重复任务: detail_id={detail_id}, type={task_type}")
                continue

            # 2. 检查是否正在执行中
            if detail_id in self.executing_detail_ids:
                executing_duplicate_count += 1
                execute_time = self.executing_detail_ids[detail_id]
                elapsed_seconds = time.time() - execute_time
                elapsed_minutes = elapsed_seconds / 60
                
                executing_duplicates.append(f"ID:{detail_id}({task_name},执行中{elapsed_minutes:.1f}分钟)")
                logger.debug(f"跳过执行中的任务: detail_id={detail_id}, 已执行{elapsed_seconds:.0f}秒")
                continue

            # 3. 检查是否在完成后的10分钟特殊处理期内
            if detail_id in self.completed_detail_ids:
                completed_info = self.completed_detail_ids[detail_id]
                complete_time = completed_info['complete_time']
                skip_count = completed_info.get('skip_count', 0)
                
                elapsed_seconds = time.time() - complete_time
                elapsed_minutes = elapsed_seconds / 60
                remaining_seconds = self.post_complete_window_seconds - elapsed_seconds
                remaining_minutes = remaining_seconds / 60
                
                if remaining_seconds > 0:
                    # 还在10分钟窗口内
                    if skip_count == 0:
                        # 第一次获取，跳过
                        completed_skip_count += 1
                        self.completed_detail_ids[detail_id]['skip_count'] = 1
                        completed_skips.append(f"ID:{detail_id}({task_name},完成{elapsed_minutes:.1f}分钟,第1次跳过)")
                        logger.info(f"任务在10分钟内第一次出现，跳过: detail_id={detail_id}")
                        continue
                    else:
                        # 第二次或更多次获取，执行
                        logger.info(f"任务在10分钟内第{skip_count + 1}次出现，允许执行: detail_id={detail_id}")
                        self.status_update.emit(f"🔄 10分钟内再次执行: ID:{detail_id} ({task_name})")
                else:
                    # 10分钟窗口已过，清理记录
                    del self.completed_detail_ids[detail_id]
                    logger.info(f"任务完成超过10分钟，恢复正常处理: detail_id={detail_id}")

            # 通过所有去重检查，添加到结果
            filtered_tasks.append(task_data)
            self.status_update.emit(f"✅ 任务通过去重检查: ID:{detail_id} ({task_name})")

        # 输出详细的去重统计到GUI
        total_skipped = queue_duplicate_count + executing_duplicate_count + completed_skip_count
        original_count = len(batch_tasks)
        final_count = len(filtered_tasks)

        self.status_update.emit(f"🔍 任务去重完成: 原始{original_count}个 → 过滤后{final_count}个")

        if total_skipped > 0:
            # 输出总体统计
            self.status_update.emit(
                f"🚫 共跳过 {total_skipped} 个任务: 队列中({queue_duplicate_count}) + 执行中({executing_duplicate_count}) + 10分钟内首次({completed_skip_count})")

            # 输出详细的跳过任务信息
            if queue_duplicates:
                self.status_update.emit(f"📋 队列重复: {', '.join(queue_duplicates)}")

            if executing_duplicates:
                self.status_update.emit(f"⚡ 执行中: {', '.join(executing_duplicates)}")

            if completed_skips:
                self.status_update.emit(f"⏳ 10分钟内跳过: {', '.join(completed_skips)}")

        if missing_detail_id_count > 0:
            self.status_update.emit(f"⚠️ 跳过 {missing_detail_id_count} 个缺少detail_id的任务")

        # 输出执行窗口状态和剩余去重时间
        if self.executing_detail_ids:
            executing_info = []
            remaining_info = []
            current_time = time.time()

            for detail_id, start_time in self.executing_detail_ids.items():
                elapsed_seconds = current_time - start_time
                elapsed_minutes = elapsed_seconds / 60

                # 计算剩余去重时间（4分钟窗口 - 已执行时间）
                remaining_seconds = self.execution_window_seconds - elapsed_seconds
                remaining_minutes = remaining_seconds / 60

                executing_info.append(f"ID:{detail_id}(已执行{elapsed_minutes:.1f}min)")

                if remaining_seconds > 0:
                    remaining_info.append(f"ID:{detail_id}({remaining_minutes:.1f}min后解除)")
                else:
                    remaining_info.append(f"ID:{detail_id}(可立即解除)")

            self.status_update.emit(f"🔄 执行窗口状态: {', '.join(executing_info)}")
            self.status_update.emit(f"⏰ 去重解除时间: {', '.join(remaining_info)}")

        return filtered_tasks

    def _add_tasks_to_queue(self, tasks, api_client):
        """将任务添加到队列中"""
        with self.queue_lock:
            for task_data in tasks:
                task_data['api_client'] = api_client  # 保存API客户端引用
                self.task_queue.append(task_data)

    def _allocate_tasks_to_devices(self):
        """分配任务给设备执行器 - 使用DeviceTaskExecutor架构，分配后立即移除并标记执行"""
        from module.base.logger_manager import logger
        import time

        with self.queue_lock:
            if not self.task_queue:
                logger.info("📭 任务队列为空，无需分配")
                return

            # 清理过期的执行标记（超过4分钟）
            self._cleanup_expired_executing_tasks()

            # 统计设备执行器状态
            idle_devices = []
            busy_devices = []
            device_task_counts = {}  # 记录每个设备的任务数
            device_status_details = {}  # 记录详细状态

            for device_id, executor in self.device_executors.items():
                task_count = executor.get_task_count()
                status_info = executor.get_status_info()
                device_task_counts[device_id] = task_count
                device_status_details[device_id] = status_info
                
                if task_count > 0:
                    busy_devices.append(device_id)
                else:
                    idle_devices.append(device_id)
            
            # 添加详细的日志，帮助调试
            if device_task_counts:
                logger.debug(f"📊 设备任务数详情: {device_task_counts}")
                
                # 记录执行中的任务详情
                for device_id, status in device_status_details.items():
                    if status['is_executing'] and status['current_task']:
                        task_info = status['current_task']
                        logger.debug(f"🔄 设备 {device_id} 正在执行: ID:{task_info['detail_id']} ({task_info['task_name']}) [{task_info['task_type']}]")

            # 输出设备状态到GUI
            self.status_update.emit(f"📱 设备状态: 空闲({len(idle_devices)}) 忙碌({len(busy_devices)})")
            if idle_devices:
                device_names = [self._get_device_display_name(device_id) for device_id in idle_devices]
                self.status_update.emit(f"💡 空闲设备: {', '.join(device_names)}")
            if busy_devices:
                device_names = [self._get_device_display_name(device_id) for device_id in busy_devices]
                self.status_update.emit(f"🔄 忙碌设备: {', '.join(device_names)}")

            self.status_update.emit(f"📦 等待分配任务: {len(self.task_queue)} 个")
            self.status_update.emit(f"🏃 执行中任务: {len(self.executing_detail_ids)} 个")

            # 显示执行中任务的剩余去重时间
            if self.executing_detail_ids:
                current_time = time.time()
                executing_time_info = []
                for detail_id, start_time in self.executing_detail_ids.items():
                    elapsed_seconds = current_time - start_time
                    remaining_seconds = self.execution_window_seconds - elapsed_seconds
                    remaining_minutes = remaining_seconds / 60

                    if remaining_seconds > 0:
                        executing_time_info.append(f"ID:{detail_id}({remaining_minutes:.1f}min后解除)")
                    else:
                        executing_time_info.append(f"ID:{detail_id}(可解除)")

                self.status_update.emit(f"⏱️ 去重解除倒计时: {', '.join(executing_time_info)}")

            logger.debug(
                f"设备状态: 空闲={len(idle_devices)}, 忙碌={len(busy_devices)}, 队列={len(self.task_queue)}, 执行中={len(self.executing_detail_ids)}")

            # 为设备分配任务 - 简单策略：每个设备最多1个任务，谁空闲给谁
            allocated_count = 0
            tasks_to_remove = []
            
            # 只给完全空闲的设备分配任务（没有任何任务在队列中）
            if idle_devices and self.task_queue:
                logger.info(f"📊 简单分配策略: {len(self.task_queue)}个任务, {len(idle_devices)}个空闲设备")
                
                for device_id in idle_devices:
                    if not self.task_queue:
                        break
                    
                    # 每个空闲设备只分配1个任务
                    task_data = self.task_queue.pop(0)
                    tasks_to_remove.append(task_data)

                    # 标记任务为执行中 - 使用新的数据结构
                    user_data = task_data.get('user_data', {})
                    details = user_data.get('details', {})
                    detail_id = details.get('id')
                    task_type = task_data.get('type', 'unknown')
                    task_name = details.get('name', f'用户{detail_id}')

                    if detail_id is not None:
                        self.executing_detail_ids[detail_id] = time.time()

                    # 分配给设备执行器
                    executor = self.device_executors[device_id]
                    executor.add_task(task_data)

                    # 【新增】立即更新设备状态显示
                    from datetime import datetime
                    # 转换任务类型为中文
                    task_type_cn = '寄养' if task_type == 'foster' else '放卡' if task_type == 'card' else task_type
                    task_display = f"ID{detail_id}-{task_name} {task_type_cn}"
                    
                    # 使用批处理队列更新状态
                    if self.parent_window:
                        self._queue_status_update(device_id, {
                            'status': '执行中',
                            'current_task': task_display,
                            'last_update': datetime.now()
                        })

                    device_name = self._get_device_display_name(device_id)
                    self.status_update.emit(f"🎯 分配任务: ID:{detail_id} ({task_name}) [{task_type}] → {device_name}")
                    logger.info(f"🎯 分配任务 detail_id={detail_id}, type={task_type} 给空闲设备 {device_id}")
                    allocated_count += 1

            # 【动态负载均衡】不再一次性分配所有任务
            # 剩余任务将在设备完成当前任务后动态分配
            remaining_tasks = len(self.task_queue)
            if remaining_tasks > 0:
                logger.info(f"📋 任务队列中还有 {remaining_tasks} 个任务等待动态分配")
                self.status_update.emit(f"📋 队列中还有 {remaining_tasks} 个任务等待动态分配")

            if allocated_count > 0:
                self.status_update.emit(f"✅ 初始分配完成: 分配 {allocated_count} 个任务")
                logger.info(f"✅ 初始分配 {allocated_count} 个任务")

                # 打印各设备任务数量到GUI和日志
                device_load_info = []
                for device_id, executor in self.device_executors.items():
                    status_info = executor.get_status_info()
                    device_name = self._get_device_display_name(device_id)
                    
                    # 显示更详细的状态信息
                    if status_info['is_executing']:
                        if status_info['queue_count'] > 0:
                            device_load_info.append(f"{device_name}(执行中+队列{status_info['queue_count']})")
                        else:
                            device_load_info.append(f"{device_name}(执行中)")
                    elif status_info['queue_count'] > 0:
                        device_load_info.append(f"{device_name}(队列{status_info['queue_count']})")
                    else:
                        device_load_info.append(f"{device_name}(空闲)")
                    
                    if status_info['total_count'] > 0:
                        logger.debug(f"📱 设备 {device_id}: 总计{status_info['total_count']}个任务 (执行中={status_info['is_executing']}, 队列={status_info['queue_count']})")

                self.status_update.emit(f"📊 设备负载: {', '.join(device_load_info)}")
            else:
                self.status_update.emit("💤 所有设备忙碌，等待空闲设备...")
                logger.info("⚠️ 所有设备忙碌，任务将在设备空闲时分配")

    def _try_allocate_single_task_to_device(self, device_id):
        """尝试为指定设备分配一个新任务（简单策略：空闲才分配）"""
        from module.base.logger_manager import logger
        import time

        # 检查设备是否存在且执行器正在运行
        if device_id not in self.device_executors:
            logger.warning(f"设备 {device_id} 执行器不存在")
            return

        executor = self.device_executors[device_id]

        # 检查设备是否真的空闲（没有任何任务，包括执行中的）
        task_count = executor.get_task_count()
        if task_count > 0:
            status_info = executor.get_status_info()
            if status_info['is_executing']:
                logger.debug(f"设备 {device_id} 正在执行任务，不分配新任务")
            else:
                logger.debug(f"设备 {device_id} 还有 {task_count} 个任务在队列，不分配新任务")
            return

        with self.queue_lock:
            if not self.task_queue:
                logger.debug(f"任务队列为空，无法为设备 {device_id} 分配新任务")
                return

            # 设备空闲，分配1个任务
            task_data = self.task_queue.pop(0)

            # 标记任务为执行中 - 使用新的数据结构
            user_data = task_data.get('user_data', {})
            details = user_data.get('details', {})
            detail_id = details.get('id')
            task_type = task_data.get('type', 'unknown')
            task_name = details.get('name', f'用户{detail_id}')

            if detail_id is not None:
                self.executing_detail_ids[detail_id] = time.time()
                logger.debug(f"🏷️ 标记任务执行中: detail_id={detail_id}")

            # 分配任务给设备
            executor.add_task(task_data)

            # 【新增】立即更新设备状态显示
            from datetime import datetime
            # 转换任务类型为中文
            task_type_cn = '寄养' if task_type == 'foster' else '放卡' if task_type == 'card' else task_type
            task_display = f"ID{detail_id}-{task_name} {task_type_cn}"
            
            # 使用批处理队列更新状态
            if self.parent_window:
                self._queue_status_update(device_id, {
                    'status': '执行中',
                    'current_task': task_display,
                    'last_update': datetime.now()
                })

            device_name = self._get_device_display_name(device_id)
            self.status_update.emit(f"🔄 动态分配: ID:{detail_id} ({task_name}) [{task_type}] → {device_name}")
            logger.info(f"🔄 动态分配任务 detail_id={detail_id}, type={task_type} 给空闲设备 {device_id}")

            # 更新队列状态
            remaining_tasks = len(self.task_queue)
            if remaining_tasks > 0:
                self.status_update.emit(f"📋 队列剩余 {remaining_tasks} 个任务")
            else:
                self.status_update.emit(f"✅ 所有任务已分配完毕")

    def _allocate_task_to_specific_device(self, device_id):
        """为特定设备分配任务（内部方法，假设已在锁内）"""
        from module.base.logger_manager import logger
        import time
        
        if not self.task_queue:
            return
            
        if device_id not in self.device_executors:
            return
            
        executor = self.device_executors[device_id]
        # 检查设备是否真的空闲（包括执行状态）
        if executor.get_task_count() > 0:
            return
            
        # 从队列取出一个任务
        task_data = self.task_queue.pop(0)
        
        # 标记任务为执行中
        user_data = task_data.get('user_data', {})
        details = user_data.get('details', {})
        detail_id = details.get('id')
        task_type = task_data.get('type', 'unknown')
        task_name = details.get('name', f'用户{detail_id}')
        
        if detail_id is not None:
            self.executing_detail_ids[detail_id] = time.time()
        
        # 分配任务给设备
        executor.add_task(task_data)
        
        # 【新增】立即更新设备状态显示
        from datetime import datetime
        # 转换任务类型为中文
        task_type_cn = '寄养' if task_type == 'foster' else '放卡' if task_type == 'card' else task_type
        task_display = f"ID{detail_id}-{task_name} {task_type_cn}"
        
        # 使用批处理队列更新状态
        if self.parent_window:
            self._queue_status_update(device_id, {
                'status': '执行中',
                'current_task': task_display,
                'last_update': datetime.now()
            })
        
        device_name = self._get_device_display_name(device_id)
        self.status_update.emit(f"⚖️ 均衡分配: ID:{detail_id} ({task_name}) [{task_type}] → {device_name}")
        logger.info(f"⚖️ 均衡分配任务 detail_id={detail_id} 给更空闲的设备 {device_id}")
    
    def _try_allocate_to_other_idle_devices(self):
        """尝试为其他空闲设备分配任务"""
        from module.base.logger_manager import logger
        
        if not self.task_queue:
            return
            
        # 找出所有完全空闲的设备
        idle_devices = []
        for device_id, executor in self.device_executors.items():
            if executor.get_task_count() == 0:
                idle_devices.append(device_id)
        
        if idle_devices:
            logger.debug(f"发现 {len(idle_devices)} 个完全空闲的设备，尝试分配任务")
            for device_id in idle_devices:
                if not self.task_queue:
                    break
                self._allocate_task_to_specific_device(device_id)

    def _get_device_display_name(self, device_id):
        """获取设备显示名称"""
        try:
            # 从设备配置中查找对应的名称
            for device_config in self.device_configs:
                if device_config.get('device_id') == device_id:
                    config = device_config.get('config', {})
                    name = config.get('name', device_id)
                    return f"{name}({device_id.split(':')[-1]})"

            # 如果找不到，返回简化的设备ID
            if ':' in device_id:
                port = device_id.split(':')[-1]
                return f"设备{port}"
            return device_id
        except:
            return device_id

    def _cleanup_expired_executing_tasks(self):
        """清理过期的完成标记（超过10分钟）"""
        import time
        from module.base.logger_manager import logger

        current_time = time.time()
        expired_completed_ids = []

        # 清理过期的完成标记（超过10分钟）
        for detail_id, completed_info in list(self.completed_detail_ids.items()):
            complete_time = completed_info['complete_time']
            if current_time - complete_time > self.post_complete_window_seconds:
                elapsed_minutes = (current_time - complete_time) / 60
                expired_completed_ids.append((detail_id, elapsed_minutes))

        # 执行清理
        if expired_completed_ids:
            expired_info = []
            for detail_id, elapsed_minutes in expired_completed_ids:
                expired_info.append(f"ID:{detail_id}(完成{elapsed_minutes:.1f}min)")
                del self.completed_detail_ids[detail_id]
                logger.debug(f"🗑️ 清理10分钟前完成的任务记录: detail_id={detail_id}")

            self.status_update.emit(f"🧹 清理完成记录: {', '.join(expired_info)}")
            logger.info(f"🧹 清理了 {len(expired_completed_ids)} 个超过10分钟的完成记录")

    def _on_task_completed(self, device_id, task_data, result):
        """任务完成回调 - 更新任务状态"""
        from module.base.logger_manager import logger
        import time

        try:
            # 使用新的数据结构获取detail_id
            user_data = task_data.get('user_data', {})
            details = user_data.get('details', {})
            detail_id = details.get('id')
            task_type = task_data.get('type', 'unknown')
            task_name = details.get('name', f'用户{detail_id}')

            # 从执行中移除，添加到完成记录
            if detail_id is not None and detail_id in self.executing_detail_ids:
                execute_start_time = self.executing_detail_ids[detail_id]
                execution_duration = time.time() - execute_start_time
                current_time = time.time()

                # 清理执行标记
                del self.executing_detail_ids[detail_id]
                
                # 添加到完成记录（10分钟内特殊处理）
                self.completed_detail_ids[detail_id] = {
                    'complete_time': current_time,
                    'skip_count': 0  # 初始化跳过次数
                }

                device_name = self._get_device_display_name(device_id)

                # 根据结果类型输出不同的消息
                if result == 0:  # 成功
                    self.status_update.emit(
                        f"✅ 任务完成: ID:{detail_id} ({task_name}) [{task_type}] - {device_name} - 耗时{execution_duration / 60:.1f}分钟")
                elif result == 20:  # 已寄养状态
                    self.status_update.emit(
                        f"ℹ️ 任务跳过: ID:{detail_id} ({task_name}) [{task_type}] - {device_name} - 已寄养状态")
                else:  # 其他错误
                    self.status_update.emit(
                        f"❌ 任务失败: ID:{detail_id} ({task_name}) [{task_type}] - {device_name} - 错误码{result}")

                logger.debug(f"🔄 任务完成，添加到10分钟特殊处理期: detail_id={detail_id}, type={task_type}")

            logger.info(f"📱 设备 {device_id} 完成任务: detail_id={detail_id}, 结果={result}")

            # 【新增】动态负载均衡：设备空闲后立即分配新任务
            logger.info(f"🔄 设备 {device_id} 空闲，尝试分配新任务...")
            self._try_allocate_single_task_to_device(device_id)

        except Exception as e:
            # 异常时也要尝试清理executing_detail_ids
            try:
                if detail_id is not None and detail_id in self.executing_detail_ids:
                    del self.executing_detail_ids[detail_id]
                    logger.warning(f"异常处理：清理了执行中任务 detail_id={detail_id}")
            except:
                pass
            
            self.status_update.emit(f"❌ 处理任务完成回调失败: {e}")
            logger.error(f"处理任务完成回调失败: {e}")

    def _on_device_status_update(self, device_id, status):
        """处理设备状态更新 - 与DeviceTaskExecutor配合使用"""
        from module.base.logger_manager import logger

        try:
            # 更新状态显示
            self.status_update.emit(f"📱 {device_id}: {status}")
            logger.debug(f"设备 {device_id} 状态更新: {status}")
        except Exception as e:
            logger.error(f"处理设备状态更新失败: {e}")

    # 注意：以下方法已被DeviceTaskExecutor的成熟执行逻辑替代
    # DeviceTaskExecutor包含从gui_pyqt_advanced.py复制的完整任务处理逻辑

    def _wait_with_interruption(self, seconds):
        """可中断的等待"""
        for i in range(int(seconds * 10)):  # 每100ms检查一次
            if not self.running:
                break
            self.mutex.lock()
            if self.paused:
                self.pause_condition.wait(self.mutex)
            self.mutex.unlock()
            if not self.running:
                break
            time.sleep(0.1)

    def clear_processed_ids(self):
        """清空已处理的detail_id集合"""
        with self.queue_lock:
            self.completed_detail_ids.clear()
            self.executing_detail_ids.clear()
            from module.base.logger_manager import logger
            logger.info("🧹 已清空所有去重标记（完成记录和执行中）")


class EmulatorDialog(QDialog):
    """模拟器配置对话框"""

    def __init__(self, parent=None, config=None, emulator_data=None):
        super().__init__(parent)
        # 修复对话框显示问题
        self.setWindowFlags(Qt.Dialog | Qt.WindowTitleHint | Qt.WindowSystemMenuHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.config = config
        self.emulator_data = emulator_data or self._create_new_emulator()
        self.init_ui()
        # 删除processEvents，避免事件重入

    def _create_new_emulator(self):
        """创建新模拟器数据"""
        emulators = self.config.get('emulators', []) if self.config else []
        max_id = max([e['id'] for e in emulators], default=0)
        return {
            'id': max_id + 1,
            'name': f'模拟器{max_id + 1}',
            'type': 'jiyang',
            'adb_port': '',
            'window_name': '',
            'enabled': True,
            'priority': max_id + 1
        }

    def init_ui(self):
        """初始化界面"""
        self.setWindowTitle("模拟器配置")
        self.setModal(True)
        self.setMinimumSize(450, 400)
        self.resize(450, 400)

        layout = QFormLayout()

        # ID (只读)
        self.id_label = QLabel(str(self.emulator_data['id']))
        layout.addRow("ID:", self.id_label)

        # 名称
        self.name_edit = QLineEdit(self.emulator_data.get('name', ''))
        layout.addRow("名称:", self.name_edit)

        # 类型
        self.type_combo = QComboBox()
        self.type_combo.addItems(['scan', 'jiyang'])
        self.type_combo.setCurrentText(self.emulator_data.get('type', 'jiyang'))
        layout.addRow("类型:", self.type_combo)

        # ADB端口 - 只需要填端口号
        adb_port = self.emulator_data.get('adb_port', '')
        if adb_port.startswith('127.0.0.1:'):
            port_only = adb_port.replace('127.0.0.1:', '')
        else:
            port_only = adb_port
        self.adb_edit = QLineEdit(port_only)
        self.adb_edit.setPlaceholderText("例如: 16384")
        layout.addRow("ADB端口:", self.adb_edit)

        # 窗口名称
        self.window_edit = QLineEdit(self.emulator_data.get('window_name', ''))
        layout.addRow("窗口名称:", self.window_edit)

        # IPC Instance ID
        ipc_layout = QHBoxLayout()
        self.ipc_instance_edit = QLineEdit(self.emulator_data.get('ipc_instance_id', ''))
        self.ipc_instance_edit.setPlaceholderText("例如: 0, 1, 2...")
        ipc_layout.addWidget(self.ipc_instance_edit)

        # 自动检测按钮
        self.auto_detect_btn = QPushButton("自动检测")
        self.auto_detect_btn.clicked.connect(self.auto_detect_instance_id)
        ipc_layout.addWidget(self.auto_detect_btn)

        # 测试按钮
        self.test_ipc_btn = QPushButton("测试截图")
        self.test_ipc_btn.clicked.connect(self.test_ipc_screenshot)
        ipc_layout.addWidget(self.test_ipc_btn)

        layout.addRow("IPC Instance ID:", ipc_layout)

        # 启用状态
        self.enabled_check = QCheckBox()
        self.enabled_check.setChecked(self.emulator_data.get('enabled', True))
        layout.addRow("启用:", self.enabled_check)

        # 优先级
        self.priority_spin = QSpinBox()
        self.priority_spin.setRange(1, 100)
        self.priority_spin.setValue(self.emulator_data.get('priority', 1))
        layout.addRow("优先级:", self.priority_spin)

        # 按钮
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel,
            Qt.Horizontal, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        main_layout = QVBoxLayout()
        main_layout.addLayout(layout)
        main_layout.addWidget(buttons)

        self.setLayout(main_layout)

    def get_data(self):
        """获取配置数据"""
        # 自动补全ADB端口格式
        port_text = self.adb_edit.text().strip()
        if port_text and not port_text.startswith('127.0.0.1:'):
            adb_port = f'127.0.0.1:{port_text}'
        else:
            adb_port = port_text

        return {
            'id': int(self.id_label.text()),
            'name': self.name_edit.text(),
            'type': self.type_combo.currentText(),
            'adb_port': adb_port,
            'window_name': self.window_edit.text(),
            'ipc_instance_id': self.ipc_instance_edit.text().strip(),
            'enabled': self.enabled_check.isChecked(),
            'priority': self.priority_spin.value()
        }

    def auto_detect_instance_id(self):
        """自动检测IPC instance ID"""
        try:
            # 获取ADB端口
            port_text = self.adb_edit.text().strip()
            if not port_text:
                QMessageBox.warning(self, "提示", "请先填写ADB端口")
                return

            # 转换为端口号
            if ':' in port_text:
                port = int(port_text.split(':')[-1])
            else:
                port = int(port_text)

            # 常见的端口到实例ID映射
            # MuMu模拟器的端口分配规则：基础端口16384，每个实例增加32
            port_to_instance = {
                16384: 0,  # 第一个模拟器 (MuMu模拟器12)
                16416: 1,  # 第二个模拟器 (MuMu模拟器12-1)
                16448: 2,  # 第三个模拟器 (MuMu模拟器12-2)
                16480: 3,  # 第四个模拟器 (MuMu模拟器12-3)
                16512: 4,  # 第五个模拟器
                16544: 5,  # 第六个模拟器
            }

            # 注意：实际的实例ID可能需要根据启动顺序调整
            # 如果自动检测不准确，请手动输入正确的ID

            if port in port_to_instance:
                instance_id = port_to_instance[port]
                self.ipc_instance_edit.setText(str(instance_id))
                QMessageBox.information(self, "成功", f"检测到Instance ID: {instance_id}")
            else:
                # 尝试计算
                base_port = 16384
                if port >= base_port:
                    instance_id = (port - base_port) // 32
                    self.ipc_instance_edit.setText(str(instance_id))
                    QMessageBox.information(self, "成功", f"推测Instance ID: {instance_id}\n请使用测试功能验证")
                else:
                    QMessageBox.warning(self, "提示", "无法自动检测，请手动输入Instance ID")

        except ValueError:
            QMessageBox.warning(self, "错误", "ADB端口格式错误")
        except Exception as e:
            QMessageBox.warning(self, "错误", f"自动检测失败: {str(e)}")

    def test_ipc_screenshot(self):
        """测试IPC截图功能"""
        try:
            instance_id = self.ipc_instance_edit.text().strip()
            if not instance_id:
                QMessageBox.warning(self, "提示", "请先填写Instance ID")
                return

            instance_id = int(instance_id)

            # 从全局配置获取DLL路径
            # 需要从父窗口获取配置
            main_window = self.parent()
            if hasattr(main_window, 'config'):
                dll_path = main_window.config.get('general.ipc_dll_path', '').strip()
            else:
                dll_path = ''

            # 如果没有配置DLL路径，尝试自动查找
            if not dll_path:
                # 尝试一些常见路径
                possible_paths = [
                    "D:\\Program Files\\Netease\\MuMuPlayer-12.0\\shell\\sdk\\external_renderer_ipc.dll",
                    "C:\\Program Files\\Netease\\MuMuPlayer-12.0\\shell\\sdk\\external_renderer_ipc.dll",
                    "D:\\MuMuPlayer-12.0\\shell\\sdk\\external_renderer_ipc.dll",
                    "C:\\MuMuPlayer-12.0\\shell\\sdk\\external_renderer_ipc.dll",
                ]

                for path in possible_paths:
                    if os.path.exists(path):
                        dll_path = path
                        break
                else:
                    # 让用户选择DLL文件
                    from PyQt5.QtWidgets import QFileDialog
                    dll_path, _ = QFileDialog.getOpenFileName(
                        self,
                        "请选择external_renderer_ipc.dll文件",
                        "C:\\",
                        "DLL文件 (*.dll)"
                    )
                    if not dll_path:
                        return
                    # 保存选择的路径
                    self.ipc_dll_edit.setText(dll_path)

            # 验证DLL文件存在
            if not os.path.exists(dll_path):
                QMessageBox.warning(self, "错误", f"DLL文件不存在: {dll_path}")
                return

            # 直接使用DLL路径创建IPC客户端
            from module.screenshot.nemu_ipc import NemuClient

            # 创建一个简单的logger
            class SimpleLogger:
                def info(self, msg): print(f"[INFO] {msg}")

                def error(self, msg): print(f"[ERROR] {msg}")

                def warning(self, msg): print(f"[WARNING] {msg}")

                def debug(self, msg): pass

            # 严格使用配置文件中的nemu_folder路径，不进行自动纠错
            nemu_folder = self.config.get("general.nemu_folder", "").strip()

            if not nemu_folder:
                print(f"[ERROR] nemu_folder未配置")
                raise Exception("MuMu安装路径未配置，请在设置中配置正确的路径")

            print(f"[DEBUG] 使用配置的nemu_folder: {nemu_folder}")

            # 不检查路径是否存在，直接使用配置的路径
            # 让NemuClient自己处理路径不存在的情况

            # 创建客户端
            logger = SimpleLogger()

            try:
                client = NemuClient(nemu_folder=nemu_folder, instance_id=instance_id, logger=logger)
                # 如果NemuClient有dll_path属性，直接设置
                if hasattr(client, 'dll_path'):
                    client.dll_path = dll_path

                # 连接
                try:
                    client.connect()
                    print(f"[DEBUG] 连接成功")
                except Exception as connect_error:
                    print(f"[DEBUG] 连接失败: {connect_error}")
                    error_msg = f"无法连接到实例 {instance_id}\n错误: {str(connect_error)}"
                    QMessageBox.warning(self, "错误", error_msg)
                    return
            except Exception as e:
                QMessageBox.warning(self, "错误", f"连接失败: {str(e)}")
                import traceback
                traceback.print_exc()
                return

            # 截图
            img = client.screenshot()
            if img is None:
                QMessageBox.warning(self, "错误", "截图失败")
                client.disconnect()
                return

            # 显示截图
            import cv2
            import numpy as np

            # 转换为QPixmap显示
            height, width = img.shape[:2]

            # 缩放到合适大小
            max_size = 600
            if width > max_size or height > max_size:
                scale = max_size / max(width, height)
                new_width = int(width * scale)
                new_height = int(height * scale)
                img = cv2.resize(img, (new_width, new_height))

            # BGR转RGB
            img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).copy()

            # 转换为QImage - 使用copy确保数据被正确复制
            height, width, channel = img_rgb.shape
            bytes_per_line = img_rgb.strides[0]
            q_image = QImage(img_rgb.data, width, height, bytes_per_line, QImage.Format_RGB888)

            # 创建显示窗口
            dialog = QDialog(self)
            dialog.setWindowTitle(f"IPC截图测试 - 实例 {instance_id}")
            dialog.setModal(True)

            layout = QVBoxLayout()

            # 图片标签
            label = QLabel()
            label.setPixmap(QPixmap.fromImage(q_image.copy()))
            layout.addWidget(label)

            # 信息标签
            info_label = QLabel(f"实例ID: {instance_id}\n分辨率: {width}x{height}")
            layout.addWidget(info_label)

            # 关闭按钮
            close_btn = QPushButton("关闭")
            close_btn.clicked.connect(dialog.close)
            layout.addWidget(close_btn)

            dialog.setLayout(layout)

            # 删除processEvents，避免卡死
            # 先显示对话框再清理
            dialog.exec_()

            # 清理
            client.disconnect()

        except ValueError:
            # 删除processEvents，避免卡死
            QMessageBox.warning(self, "错误", "Instance ID必须是数字")
        except Exception as e:
            # 删除processEvents，避免卡死
            QMessageBox.warning(self, "错误", f"测试失败: {str(e)}")


class GroupSelectionDialog(QDialog):
    """分组选择对话框"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.selected_group = None
        self.selected_group_name = None
        self.groups = []
        self.init_ui()
        self.load_groups()
    
    def init_ui(self):
        """初始化界面"""
        self.setWindowTitle("选择任务分组")
        self.setModal(True)
        self.resize(500, 400)
        
        layout = QVBoxLayout()
        
        # 说明文字
        info_label = QLabel("请选择要执行的任务分组：")
        info_label.setStyleSheet("font-weight: bold; margin-bottom: 10px;")
        layout.addWidget(info_label)
        
        # 分组列表
        self.group_list = QListWidget()
        self.group_list.setAlternatingRowColors(True)
        self.group_list.itemDoubleClicked.connect(self.accept)
        
        # 添加"全部任务"选项
        all_item = QListWidgetItem("📋 全部任务（不使用分组过滤）")
        all_item.setData(Qt.UserRole, None)
        all_item.setData(Qt.UserRole + 1, "全部任务")
        self.group_list.addItem(all_item)
        
        # 添加分隔线
        separator_item = QListWidgetItem("─" * 50)
        separator_item.setFlags(Qt.NoItemFlags)
        self.group_list.addItem(separator_item)
        
        layout.addWidget(self.group_list)
        
        # 选中分组信息显示
        self.info_text = QTextEdit()
        self.info_text.setReadOnly(True)
        self.info_text.setMaximumHeight(80)
        self.info_text.setPlaceholderText("选择分组后显示详细信息...")
        layout.addWidget(self.info_text)
        
        # 按钮
        button_layout = QHBoxLayout()
        self.refresh_button = QPushButton("刷新列表")
        self.ok_button = QPushButton("确定")
        self.cancel_button = QPushButton("取消")
        
        self.refresh_button.clicked.connect(self.load_groups)
        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        
        button_layout.addWidget(self.refresh_button)
        button_layout.addStretch()
        button_layout.addWidget(self.ok_button)
        button_layout.addWidget(self.cancel_button)
        
        layout.addLayout(button_layout)
        
        self.setLayout(layout)
        
        # 连接选择变化事件
        self.group_list.currentItemChanged.connect(self.on_selection_changed)
    
    def load_groups(self):
        """加载分组列表"""
        try:
            # 清空现有项（保留前两项）
            while self.group_list.count() > 2:
                self.group_list.takeItem(2)
            
            # 创建API客户端并获取分组
            from module.base.cloud_api_client import create_cloud_api_client
            api_client = create_cloud_api_client()
            
            if not api_client:
                QMessageBox.warning(self, "警告", "无法创建API客户端，请检查配置")
                return
            
            groups = api_client.get_groups()
            self.groups = groups
            
            if not groups:
                no_group_item = QListWidgetItem("（没有找到任何分组）")
                no_group_item.setFlags(Qt.NoItemFlags)
                self.group_list.addItem(no_group_item)
                return
            
            # 添加分组项
            for group in groups:
                # 构建显示文本
                item_text = f"📁 {group['name']}"
                if group.get('is_active'):
                    item_text += " ✅"
                
                # 添加用户数信息
                user_count = group.get('user_count', 0)
                id_min = group.get('detail_id_min', 0)
                id_max = group.get('detail_id_max', 0)
                item_text += f"\n    ID范围: {id_min}-{id_max} | 用户数: {user_count}"
                
                item = QListWidgetItem(item_text)
                item.setData(Qt.UserRole, group['group_key'])
                item.setData(Qt.UserRole + 1, group['name'])
                
                # 活跃分组用绿色显示
                if group.get('is_active'):
                    item.setForeground(QBrush(QColor(0, 128, 0)))
                
                self.group_list.addItem(item)
            
            self.info_text.setText(f"成功加载 {len(groups)} 个分组")
            
        except Exception as e:
            QMessageBox.critical(self, "错误", f"加载分组失败: {str(e)}")
            self.info_text.setText(f"加载失败: {str(e)}")
    
    def on_selection_changed(self, current, previous):
        """选择变化时更新信息显示"""
        if not current:
            return
        
        group_key = current.data(Qt.UserRole)
        if group_key is None:
            self.info_text.setText("将获取所有任务，不使用分组过滤")
        else:
            # 查找对应的分组信息
            for group in self.groups:
                if group['group_key'] == group_key:
                    info = f"分组名称: {group['name']}\n"
                    info += f"分组标识: {group['group_key']}\n"
                    info += f"ID范围: {group['detail_id_min']} - {group['detail_id_max']}\n"
                    info += f"用户数量: {group['user_count']}"
                    if group.get('is_active'):
                        info += " (活跃)"
                    self.info_text.setText(info)
                    break
    
    def get_selected_group(self):
        """获取选中的分组标识"""
        current_item = self.group_list.currentItem()
        if current_item:
            self.selected_group = current_item.data(Qt.UserRole)
            self.selected_group_name = current_item.data(Qt.UserRole + 1)
            return self.selected_group
        return None
    
    def get_selected_group_name(self):
        """获取选中的分组名称"""
        return self.selected_group_name


class CloudConfigDialog(QDialog):
    """云端批量配置对话框"""

    def __init__(self, parent=None, config=None):
        super().__init__(parent)
        self.config = config
        self.init_ui()
        self.load_config()

    def init_ui(self):
        """初始化界面"""
        self.setWindowTitle("云端批量配置")
        self.setModal(True)
        self.resize(400, 200)

        layout = QFormLayout()

        # 批量大小
        self.batch_size_spin = QSpinBox()
        self.batch_size_spin.setMinimum(1)
        self.batch_size_spin.setMaximum(50)
        self.batch_size_spin.setValue(25)  # 增加默认值以确保所有设备都能分配到任务
        layout.addRow("批量大小:", self.batch_size_spin)

        # 获取间隔
        self.fetch_interval_spin = QSpinBox()
        self.fetch_interval_spin.setMinimum(10)
        self.fetch_interval_spin.setMaximum(3600)  # 最大1小时
        self.fetch_interval_spin.setSuffix(" 秒")
        self.fetch_interval_spin.setValue(60)
        layout.addRow("获取间隔:", self.fetch_interval_spin)

        # 说明文字
        info_label = QLabel("说明：\n批量大小：每次从云端获取的任务数量\n获取间隔：两次批量获取之间的等待时间")
        info_label.setStyleSheet("color: #666; font-size: 12px;")
        info_label.setWordWrap(True)
        layout.addRow(info_label)

        # 按钮
        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept_config)
        button_box.rejected.connect(self.reject)
        layout.addRow(button_box)

        self.setLayout(layout)

    def load_config(self):
        """加载配置"""
        if self.config:
            batch_size = 25  # 硬编码为25，不从配置读取
            fetch_interval = self.config.get('cloud.fetch_interval', 60)

            self.batch_size_spin.setValue(batch_size)
            self.fetch_interval_spin.setValue(fetch_interval)

    def accept_config(self):
        """接受配置"""
        if self.config:
            # batch_size 硬编码为25，不保存用户设置
            # self.config.set('cloud.batch_size', self.batch_size_spin.value())
            self.config.set('cloud.fetch_interval', self.fetch_interval_spin.value())
            self.config.save_config()

        self.accept()


class MultiEmulatorMainWindow(QMainWindow):
    """主窗口"""

    def __init__(self):
        super().__init__()

        # 初始化性能优化模块
        try:
            from init_optimizations import init_all_optimizations
            init_all_optimizations()
        except Exception as e:
            logger.warning(f"性能优化模块初始化失败: {e}")

        # 强制每次都需要登录
        self.show_login_dialog()

        self.config = ConfigManager()
        try:
            import os as _os
            _os.environ["LOGIN_DATA_ROOT"] = str(self.config.get('general.login_data_root', 'C:/data/logindata'))
        except Exception:
            pass

        # 初始化邮件通知器
        self.email_notifier = None
        self._init_email_notifier()

        # 检查登录模式和模拟器数量
        self.check_login_mode_and_emulators()

        # 设置云端批量配置默认值
        self._init_cloud_config_defaults()

        self.log_queue = queue.Queue()
        self.task_queue = queue.Queue()
        self.worker_threads = {}
        self.emulator_status = {}
        self.log_manager = LogManager()

        # 初始化调度器
        self.scheduler = None
        self.scheduler_running = False

        # 云端执行器
        self.cloud_executor = None

        self.init_ui()
        self.load_data()

        # 初始化系统托盘
        self.init_system_tray()

        # 根据登录模式调整界面
        self.adjust_ui_for_login_mode()

        # 启动日志线程
        self.log_thread = LogThread(self.log_queue)
        self.log_thread.log_signal.connect(self.append_log)
        self.log_thread.start()

        # 使用优化的事件驱动更新器替代定时器
        try:
            from gui_event_optimizer import optimize_gui_updates
            self.event_updater, self.smart_timer = optimize_gui_updates(self)
            logger.info("[GUI优化] 使用事件驱动更新器")
        except Exception as e:
            logger.warning(f"[GUI优化] 事件驱动更新器加载失败，降级到定时器: {e}")
            # 降级到传统定时器
            self.status_timer = QTimer()
            self.status_timer.timeout.connect(self.on_status_timer)
            self.status_timer.start(1000)

        # 初始化时更新任务队列显示
        QTimer.singleShot(100, self.update_task_queue_display)

    def check_login_mode_and_emulators(self):
        """检查登录模式和模拟器数量"""
        config = self.config.load_config()
        login_mode = config.get('auth', {}).get('login_mode', 'cloud')

        if login_mode == 'local':
            # 本地模式，检查模拟器数量
            enabled_emulators = [e for e in config.get('emulators', []) if e.get('enabled', True)]

            if len(enabled_emulators) > 1:
                QMessageBox.warning(
                    self,
                    "配置调整",
                    f"本地登录模式仅支持单个模拟器。\n当前配置了 {len(enabled_emulators)} 个模拟器。\n系统将自动禁用多余的模拟器。"
                )

                # 只保留第一个模拟器
                for i, emulator in enumerate(config['emulators']):
                    if i > 0:
                        emulator['enabled'] = False
                self.config.save_config(config)

    def adjust_ui_for_login_mode(self):
        """根据登录模式调整界面"""
        config = self.config.load_config()
        login_mode = config.get('auth', {}).get('login_mode', 'cloud')

        if login_mode == 'local':
            # 本地模式，禁用云端功能
            if hasattr(self, 'cloud_check'):
                self.cloud_check.setChecked(False)
                self.cloud_check.setEnabled(False)
                self.cloud_check.setToolTip("本地登录模式不支持云端功能")

            if hasattr(self, 'cloud_config_btn'):
                self.cloud_config_btn.setEnabled(False)
                self.cloud_config_btn.setToolTip("本地登录模式不支持云端配置")

            # 更新状态栏
            self.statusBar().showMessage("本地模式 - 仅支持单模拟器")
        else:
            # 云端模式
            if hasattr(self, 'cloud_check'):
                self.cloud_check.setEnabled(True)
                self.cloud_check.setToolTip("启用云端任务执行")

            if hasattr(self, 'cloud_config_btn'):
                self.cloud_config_btn.setEnabled(True)
                self.cloud_config_btn.setToolTip("配置云端参数")

            # 更新状态栏
            self.statusBar().showMessage("云端模式 - 支持多模拟器")

    def _init_cloud_config_defaults(self):
        """初始化云端配置默认值"""
        # 设置云端批量配置的默认值
        if not self.config.get('cloud.batch_size'):
            self.config.set('cloud.batch_size', 25)  # 增加默认值以确保所有设备都能分配到任务

        if not self.config.get('cloud.fetch_interval'):
            self.config.set('cloud.fetch_interval', 60)

        if not self.config.get('cloud.enabled'):
            self.config.set('cloud.enabled', False)

        # 保存配置
        self.config.save_config()

    def show_login_dialog(self):
        """显示登录对话框"""
        login_dialog = LoginDialog(self)
        result = login_dialog.exec_()

        if result != QDialog.Accepted:
            # 用户取消登录，退出程序
            QMessageBox.information(self, "提示", "需要登录才能使用系统")
            sys.exit(0)

    def get_modern_stylesheet(self):
        """获取现代化样式表 - 紫色系 OpenRouter 风格"""
        return """
            /* ========== 全局基础样式 ========== */
            QMainWindow, QWidget {
                background-color: #fafafa;
                font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
                font-size: 13px;
                color: #1f2937;
            }

            /* ========== 标签页样式 ========== */
            QTabWidget::pane {
                border: 1px solid #e5e7eb;
                border-radius: 12px;
                background-color: #ffffff;
                padding: 8px;
            }

            QTabBar::tab {
                background-color: #f3f4f6;
                color: #6b7280;
                padding: 10px 24px;
                margin-right: 4px;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                font-weight: 500;
            }

            QTabBar::tab:selected {
                background-color: #7c3aed;
                color: #ffffff;
            }

            QTabBar::tab:hover:!selected {
                background-color: #e5e7eb;
                color: #374151;
            }

            /* ========== 分组框样式（卡片风格） ========== */
            QGroupBox {
                background-color: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 12px;
                margin-top: 16px;
                padding: 16px;
                padding-top: 32px;
                font-weight: 600;
            }

            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 16px;
                top: 8px;
                color: #7c3aed;
                font-size: 14px;
                font-weight: 600;
            }

            /* ========== 按钮样式 ========== */
            QPushButton {
                background-color: #7c3aed;
                color: #ffffff;
                border: none;
                border-radius: 8px;
                padding: 10px 20px;
                font-weight: 600;
                font-size: 13px;
            }

            QPushButton:hover {
                background-color: #6d28d9;
            }

            QPushButton:pressed {
                background-color: #5b21b6;
            }

            QPushButton:disabled {
                background-color: #d1d5db;
                color: #9ca3af;
            }

            /* 次要按钮样式 */
            QPushButton[secondary="true"] {
                background-color: #ffffff;
                color: #374151;
                border: 1px solid #e5e7eb;
            }

            QPushButton[secondary="true"]:hover {
                background-color: #f3f4f6;
                border-color: #d1d5db;
            }

            /* 危险按钮样式 */
            QPushButton[danger="true"] {
                background-color: #ef4444;
            }

            QPushButton[danger="true"]:hover {
                background-color: #dc2626;
            }

            /* ========== 表格样式 ========== */
            QTableWidget {
                background-color: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 8px;
                gridline-color: #f3f4f6;
                selection-background-color: #ede9fe;
                selection-color: #5b21b6;
            }

            QTableWidget::item {
                padding: 8px 12px;
                border-bottom: 1px solid #f3f4f6;
            }

            QTableWidget::item:selected {
                background-color: #ede9fe;
                color: #5b21b6;
            }

            QHeaderView::section {
                background-color: #f9fafb;
                color: #6b7280;
                font-weight: 600;
                padding: 12px 8px;
                border: none;
                border-bottom: 2px solid #e5e7eb;
            }

            QHeaderView::section:first {
                border-top-left-radius: 8px;
            }

            QHeaderView::section:last {
                border-top-right-radius: 8px;
            }

            /* ========== 输入框样式 ========== */
            QLineEdit, QSpinBox, QDoubleSpinBox {
                background-color: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 8px;
                padding: 10px 12px;
                font-size: 13px;
                color: #1f2937;
            }

            QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
                border: 2px solid #7c3aed;
                padding: 9px 11px;
            }

            QLineEdit:disabled {
                background-color: #f3f4f6;
                color: #9ca3af;
            }

            /* ========== 下拉框样式 ========== */
            QComboBox {
                background-color: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 8px;
                padding: 10px 12px;
                font-size: 13px;
                color: #1f2937;
            }

            QComboBox:hover {
                border-color: #7c3aed;
            }

            QComboBox::drop-down {
                border: none;
                width: 30px;
            }

            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #6b7280;
                margin-right: 10px;
            }

            QComboBox QAbstractItemView {
                background-color: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 8px;
                selection-background-color: #ede9fe;
                selection-color: #5b21b6;
            }

            /* ========== 复选框样式 ========== */
            QCheckBox {
                spacing: 8px;
                font-size: 13px;
                color: #374151;
            }

            QCheckBox::indicator {
                width: 20px;
                height: 20px;
                border-radius: 4px;
                border: 2px solid #d1d5db;
                background-color: #ffffff;
            }

            QCheckBox::indicator:hover {
                border-color: #7c3aed;
            }

            QCheckBox::indicator:checked {
                background-color: #7c3aed;
                border-color: #7c3aed;
            }

            /* ========== 单选按钮样式 ========== */
            QRadioButton {
                spacing: 8px;
                font-size: 13px;
                color: #374151;
            }

            QRadioButton::indicator {
                width: 20px;
                height: 20px;
                border-radius: 10px;
                border: 2px solid #d1d5db;
                background-color: #ffffff;
            }

            QRadioButton::indicator:hover {
                border-color: #7c3aed;
            }

            QRadioButton::indicator:checked {
                background-color: #7c3aed;
                border-color: #7c3aed;
            }

            /* ========== 文本编辑器样式（日志区域 - 浅色风格） ========== */
            QPlainTextEdit, QTextEdit {
                background-color: #f8fafc;
                color: #1e293b;
                border: 1px solid #e2e8f0;
                border-radius: 8px;
                padding: 12px;
                font-family: "Consolas", "JetBrains Mono", monospace;
                font-size: 12px;
                selection-background-color: #ede9fe;
                selection-color: #5b21b6;
            }

            /* ========== 滚动条样式 ========== */
            QScrollBar:vertical {
                background-color: #f3f4f6;
                width: 10px;
                border-radius: 5px;
                margin: 0;
            }

            QScrollBar::handle:vertical {
                background-color: #d1d5db;
                border-radius: 5px;
                min-height: 30px;
            }

            QScrollBar::handle:vertical:hover {
                background-color: #9ca3af;
            }

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }

            QScrollBar:horizontal {
                background-color: #f3f4f6;
                height: 10px;
                border-radius: 5px;
            }

            QScrollBar::handle:horizontal {
                background-color: #d1d5db;
                border-radius: 5px;
                min-width: 30px;
            }

            QScrollBar::handle:horizontal:hover {
                background-color: #9ca3af;
            }

            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0;
            }

            /* ========== 状态栏样式 ========== */
            QStatusBar {
                background-color: #f9fafb;
                color: #6b7280;
                border-top: 1px solid #e5e7eb;
                padding: 8px;
            }

            /* ========== 工具提示样式 ========== */
            QToolTip {
                background-color: #1f2937;
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 8px 12px;
                font-size: 12px;
            }

            /* ========== 分割器样式 ========== */
            QSplitter::handle {
                background-color: #e5e7eb;
            }

            QSplitter::handle:horizontal {
                width: 2px;
            }

            QSplitter::handle:vertical {
                height: 2px;
            }

            /* ========== 标签样式 ========== */
            QLabel {
                color: #374151;
            }

            QLabel[heading="true"] {
                font-size: 18px;
                font-weight: 700;
                color: #1f2937;
            }

            QLabel[subheading="true"] {
                font-size: 14px;
                font-weight: 500;
                color: #6b7280;
            }

            QLabel[stats="true"] {
                font-size: 24px;
                font-weight: 700;
                color: #7c3aed;
            }

            /* ========== 消息框样式 ========== */
            QMessageBox {
                background-color: #ffffff;
            }

            QMessageBox QLabel {
                color: #374151;
                font-size: 13px;
            }

            /* ========== 对话框样式 ========== */
            QDialog {
                background-color: #ffffff;
                border-radius: 12px;
            }
        """

    def init_ui(self):
        """初始化界面"""
        self.setWindowTitle("阴阳师多模拟器并行任务系统")
        self.setGeometry(100, 100, 1200, 800)

        # 应用现代化全局样式表
        self.setStyleSheet(self.get_modern_stylesheet())

        # 中心窗口
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # 主布局
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        # 创建标签页
        self.tab_widget = QTabWidget()
        main_layout.addWidget(self.tab_widget)

        # 创建各个页面
        self.create_control_tab()
        self.create_emulator_tab()
        self.create_settings_tab()
        self.create_monitor_tab()
        self.create_image_recognition_tab()

        # 状态栏
        self.statusBar().showMessage("就绪")

    def init_system_tray(self):
        """初始化系统托盘图标"""
        # 检查系统托盘是否可用
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.log("系统托盘不可用", "WARNING")
            return

        # 创建系统托盘图标
        self.tray_icon = QSystemTrayIcon(self)

        # 设置托盘图标（使用默认图标或自定义图标）
        # 可以使用自定义图标文件：self.tray_icon.setIcon(QIcon('path/to/icon.png'))
        self.tray_icon.setIcon(self.style().standardIcon(self.style().SP_ComputerIcon))

        # 设置托盘提示文本
        self.tray_icon.setToolTip("阴阳师多模拟器并行任务系统")

        # 创建托盘菜单
        tray_menu = QMenu()

        # 添加菜单项
        show_action = QAction("显示主窗口", self)
        show_action.triggered.connect(self.show_normal_window)
        tray_menu.addAction(show_action)

        hide_action = QAction("最小化到托盘", self)
        hide_action.triggered.connect(self.hide_to_tray)
        tray_menu.addAction(hide_action)

        tray_menu.addSeparator()

        # 任务状态菜单项
        status_action = QAction("查看任务状态", self)
        status_action.triggered.connect(self.show_task_status_notification)
        tray_menu.addAction(status_action)

        tray_menu.addSeparator()

        # 通知设置
        self.enable_notification_action = QAction("启用通知", self)
        self.enable_notification_action.setCheckable(True)
        self.enable_notification_action.setChecked(self.is_notification_enabled())
        self.enable_notification_action.triggered.connect(self.toggle_notification)
        tray_menu.addAction(self.enable_notification_action)

        tray_menu.addSeparator()

        quit_action = QAction("退出", self)
        quit_action.triggered.connect(self.quit_application)
        tray_menu.addAction(quit_action)

        # 设置托盘菜单
        self.tray_icon.setContextMenu(tray_menu)

        # 双击托盘图标显示窗口
        self.tray_icon.activated.connect(self.tray_icon_activated)

        # 显示托盘图标
        self.tray_icon.show()

    def tray_icon_activated(self, reason):
        """托盘图标激活事件"""
        if reason == QSystemTrayIcon.DoubleClick:
            self.show_normal_window()

    def show_normal_window(self):
        """显示主窗口"""
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def hide_to_tray(self):
        """最小化到托盘"""
        self.hide()
        if hasattr(self, 'tray_icon'):
            self.tray_icon.showMessage(
                "阴阳师寄养系统",
                "程序已最小化到系统托盘",
                QSystemTrayIcon.Information,
                2000
            )

    def show_task_status_notification(self):
        """显示任务状态通知"""
        if not hasattr(self, 'tray_icon'):
            return

        # 获取当前任务状态
        if self.scheduler_running:
            status_msg = "系统运行中\n"
            if hasattr(self, 'scheduler') and self.scheduler:
                # 添加更多状态信息
                status_msg += f"活动设备: {len(self.emulator_status)}个"
        else:
            status_msg = "系统已停止"

        self.tray_icon.showMessage(
            "任务状态",
            status_msg,
            QSystemTrayIcon.Information,
            3000
        )

    def is_notification_enabled(self):
        """检查通知是否启用"""
        return self.config.get('general.email_notification', 'False') == 'True'

    def toggle_notification(self, checked):
        """切换通知状态"""
        self.config.set('general.email_notification', 'True' if checked else 'False')
        self.config.save_config()

        if hasattr(self, 'tray_icon'):
            msg = "通知已启用" if checked else "通知已禁用"
            self.tray_icon.showMessage(
                "通知设置",
                msg,
                QSystemTrayIcon.Information,
                2000
            )

    def show_notification(self, title, message, icon_type=QSystemTrayIcon.Information):
        """显示系统托盘通知"""
        if hasattr(self, 'tray_icon') and self.is_notification_enabled():
            self.tray_icon.showMessage(title, message, icon_type, 3000)

    def quit_application(self):
        """退出应用程序"""
        # 停止所有任务
        if self.scheduler_running:
            self.stop_system()

        # 隐藏托盘图标
        if hasattr(self, 'tray_icon'):
            self.tray_icon.hide()

        # 退出应用
        QApplication.quit()

    def _init_email_notifier(self):
        """初始化邮件通知器"""
        try:
            from module.base.email_notifier import EmailNotifier
            self.email_notifier = EmailNotifier()
        except Exception as e:
            self.email_notifier = None

    def _send_email_notification(self, subject, content, task_info=None):
        """发送邮件通知"""
        try:
            self.log(f"开始发送邮件通知: {subject}", "DEBUG")

            if not self.email_notifier:
                self.log("邮件通知器未初始化", "WARNING")
                return

            recipient_email = self.config.get('general.notification_email', '')
            self.log(f"收件人邮箱: {recipient_email}", "DEBUG")

            if not recipient_email:
                self.log("未配置通知邮箱", "WARNING")
                return

            # 在后台发送邮件，避免阻塞主线程
            import threading
            def send_email():
                try:
                    self.log(f"正在发送邮件到: {recipient_email}", "INFO")
                    success = self.email_notifier.send_notification(
                        recipient_email,
                        subject,
                        content,
                        task_info
                    )
                    if success:
                        self.log(f"邮件通知已发送至: {recipient_email}", "SUCCESS")
                    else:
                        self.log(f"邮件通知发送失败", "WARNING")
                except Exception as e:
                    self.log(f"邮件发送异常: {e}", "ERROR")

            thread = threading.Thread(target=send_email)
            thread.daemon = True
            thread.start()

        except Exception as e:
            self.log(f"发送邮件通知异常: {e}", "ERROR")

    def closeEvent(self, event):
        """窗口关闭事件"""
        # 检查是否有托盘图标
        if hasattr(self, 'tray_icon') and self.tray_icon.isVisible():
            # 最小化到托盘而不是退出
            event.ignore()
            self.hide_to_tray()
        else:
            # 正常关闭
            self.quit_application()
            event.accept()

    def create_control_tab(self):
        """创建控制标签页"""
        control_widget = QWidget()
        layout = QVBoxLayout(control_widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # 顶部控制栏
        control_bar = QHBoxLayout()
        control_bar.setSpacing(12)

        self.start_btn = QPushButton("▶ 启动系统")
        self.start_btn.clicked.connect(self.start_system)
        self.start_btn.setMinimumWidth(120)
        control_bar.addWidget(self.start_btn)

        self.stop_btn = QPushButton("■ 停止系统")
        self.stop_btn.clicked.connect(self.stop_system)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setProperty("danger", True)
        self.stop_btn.setMinimumWidth(120)
        control_bar.addWidget(self.stop_btn)

        control_bar.addSpacing(20)

        # 任务执行按钮已删除

        control_bar.addSpacing(20)

        self.cloud_check = QCheckBox("云端模式")
        cloud_enabled = self.config.get('cloud.enabled', True)
        if isinstance(cloud_enabled, str):
            cloud_enabled = cloud_enabled.lower() in ['true', '1', 'yes']
        self.cloud_check.setChecked(cloud_enabled)
        self.cloud_check.stateChanged.connect(self.toggle_cloud_mode)
        control_bar.addWidget(self.cloud_check)

        # 云端配置按钮
        self.cloud_config_btn = QPushButton("云端配置")
        self.cloud_config_btn.clicked.connect(self.show_cloud_config_dialog)
        self.cloud_config_btn.setProperty("secondary", True)
        control_bar.addWidget(self.cloud_config_btn)

        # Debug级别和游戏启动方式选择已删除

        control_bar.addStretch()

        layout.addLayout(control_bar)

        # 分割器
        splitter = QSplitter(Qt.Vertical)

        # 模拟器状态表格
        status_group = QGroupBox("模拟器状态")
        status_layout = QVBoxLayout(status_group)

        self.status_table = QTableWidget()
        self.status_table.setColumnCount(4)
        self.status_table.setHorizontalHeaderLabels([
            "模拟器", "类型", "状态", "当前任务"
        ])
        self.status_table.horizontalHeader().setStretchLastSection(True)
        status_layout.addWidget(self.status_table)

        splitter.addWidget(status_group)

        # 日志显示
        log_group = QGroupBox("系统日志")
        log_layout = QVBoxLayout(log_group)

        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumBlockCount(1000)
        log_layout.addWidget(self.log_text)

        # 日志控制按钮
        log_control = QHBoxLayout()
        log_control.setSpacing(12)

        clear_log_btn = QPushButton("🗑 清空界面日志")
        clear_log_btn.clicked.connect(self.clear_log)
        clear_log_btn.setProperty("secondary", True)
        log_control.addWidget(clear_log_btn)

        view_logs_btn = QPushButton("📁 查看日志文件")
        view_logs_btn.clicked.connect(self.view_log_files)
        view_logs_btn.setProperty("secondary", True)
        log_control.addWidget(view_logs_btn)

        log_control.addStretch()
        log_layout.addLayout(log_control)

        splitter.addWidget(log_group)

        layout.addWidget(splitter)

        self.tab_widget.addTab(control_widget, "主控制")

    def create_emulator_tab(self):
        """创建模拟器配置标签页"""
        emulator_widget = QWidget()
        layout = QVBoxLayout(emulator_widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # 模拟器列表
        list_group = QGroupBox("模拟器列表")
        list_layout = QVBoxLayout(list_group)
        list_layout.setSpacing(12)

        # 工具栏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        add_btn = QPushButton("➕ 添加")
        add_btn.clicked.connect(self.add_emulator)
        toolbar.addWidget(add_btn)

        edit_btn = QPushButton("✏️ 编辑")
        edit_btn.clicked.connect(self.edit_emulator)
        edit_btn.setProperty("secondary", True)
        toolbar.addWidget(edit_btn)

        delete_btn = QPushButton("🗑 删除")
        delete_btn.clicked.connect(self.delete_emulator)
        delete_btn.setProperty("danger", True)
        toolbar.addWidget(delete_btn)

        test_btn = QPushButton("🔗 测试连接")
        test_btn.clicked.connect(self.test_emulator)
        test_btn.setProperty("secondary", True)
        toolbar.addWidget(test_btn)

        test_all_ipc_btn = QPushButton("📡 测试所有IPC")
        test_all_ipc_btn.clicked.connect(self.test_all_ipc_screenshots)
        test_all_ipc_btn.setProperty("secondary", True)
        toolbar.addWidget(test_all_ipc_btn)

        toolbar.addStretch()

        list_layout.addLayout(toolbar)

        # 模拟器表格
        self.emulator_table = QTableWidget()
        self.emulator_table.setColumnCount(7)
        self.emulator_table.setHorizontalHeaderLabels([
            "ID", "名称", "类型", "ADB端口", "窗口名称", "状态", "优先级"
        ])
        self.emulator_table.setSelectionBehavior(QTableWidget.SelectRows)
        list_layout.addWidget(self.emulator_table)

        layout.addWidget(list_group)

        # 任务分配策略已删除

        self.tab_widget.addTab(emulator_widget, "模拟器配置")

    def create_settings_tab(self):
        """创建设置标签页"""
        settings_widget = QWidget()

        # 创建滚动区域
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)

        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setContentsMargins(16, 16, 16, 16)
        scroll_layout.setSpacing(16)

        # 通用设置
        general_group = QGroupBox("通用设置")
        general_layout = QGridLayout(general_group)
        general_layout.setSpacing(12)
        general_layout.setColumnStretch(1, 1)

        self.setting_widgets = {}

        settings = [
            ("ADB路径:", "general.adb_path", QLineEdit, ""),
            ("IPC DLL路径:", "general.ipc_dll_path", QLineEdit, ""),
            ("MuMu安装目录:", "general.nemu_folder", QLineEdit, ""),
            ("登录信息地址:", "general.login_data_root", QLineEdit, "C:/data/logindata"),
            ("截图方式:", "general.screenshot_method", QComboBox, ["ADB", "IPC"])
        ]

        for i, (label, key, widget_type, default) in enumerate(settings):
            label_widget = QLabel(label)
            label_widget.setStyleSheet("font-weight: 500;")
            general_layout.addWidget(label_widget, i, 0)

            if widget_type == QLineEdit:
                widget = QLineEdit()
                widget.setText(str(self.config.get(key, default)))

                # 如果是IPC DLL路径或MuMu安装目录，添加浏览按钮
                if key == "general.ipc_dll_path":
                    widget_layout = QHBoxLayout()
                    widget_layout.setSpacing(8)
                    widget_layout.addWidget(widget)
                    browse_btn = QPushButton("📁 浏览")
                    browse_btn.clicked.connect(self.browse_ipc_dll)
                    browse_btn.setProperty("secondary", True)
                    widget_layout.addWidget(browse_btn)
                    general_layout.addLayout(widget_layout, i, 1)
                elif key == "general.nemu_folder":
                    widget_layout = QHBoxLayout()
                    widget_layout.setSpacing(8)
                    widget_layout.addWidget(widget)
                    browse_btn = QPushButton("📁 浏览")
                    browse_btn.clicked.connect(self.browse_nemu_folder)
                    browse_btn.setProperty("secondary", True)
                    widget_layout.addWidget(browse_btn)
                    diagnose_btn = QPushButton("🔍 诊断")
                    diagnose_btn.clicked.connect(self.diagnose_nemu_config)
                    diagnose_btn.setProperty("secondary", True)
                    widget_layout.addWidget(diagnose_btn)
                    general_layout.addLayout(widget_layout, i, 1)
                elif key == "general.adb_path":
                    widget_layout = QHBoxLayout()
                    widget_layout.setSpacing(8)
                    widget_layout.addWidget(widget)
                    browse_btn = QPushButton("📁 浏览")
                    browse_btn.clicked.connect(self.browse_adb_path)
                    browse_btn.setProperty("secondary", True)
                    widget_layout.addWidget(browse_btn)
                    general_layout.addLayout(widget_layout, i, 1)
                elif key == "general.login_data_root":
                    widget_layout = QHBoxLayout()
                    widget_layout.setSpacing(8)
                    widget_layout.addWidget(widget)
                    browse_btn = QPushButton("📁 浏览")
                    browse_btn.clicked.connect(self.browse_login_data_root)
                    browse_btn.setProperty("secondary", True)
                    widget_layout.addWidget(browse_btn)
                    general_layout.addLayout(widget_layout, i, 1)

                else:
                    general_layout.addWidget(widget, i, 1)
            elif widget_type == QComboBox:
                widget = QComboBox()
                widget.addItems(default)
                widget.setCurrentText(str(self.config.get(key, default[0])))

                # 如果是截图方式选择，添加测试按钮
                if key == "general.screenshot_method":
                    widget_layout = QHBoxLayout()
                    widget_layout.setSpacing(8)
                    widget_layout.addWidget(widget)
                    test_btn = QPushButton("📷 测试截图")
                    test_btn.clicked.connect(self.test_screenshot_methods)
                    widget_layout.addWidget(test_btn)
                    general_layout.addLayout(widget_layout, i, 1)
                    # 保存下拉框引用
                    self.screenshot_method_combo = widget
                else:
                    general_layout.addWidget(widget, i, 1)

            self.setting_widgets[key] = widget

        scroll_layout.addWidget(general_group)

        # 邮件通知设置
        email_group = QGroupBox("邮件通知")
        email_layout = QGridLayout(email_group)

        email_settings = [
            ("启用通知:", "general.email_notification", QCheckBox),
            ("通知邮箱:", "general.notification_email", QLineEdit),
            ("失败通知:", "general.notify_failure", QCheckBox)
        ]

        for i, (label, key, widget_type) in enumerate(email_settings):
            email_layout.addWidget(QLabel(label), i, 0)

            if widget_type == QCheckBox:
                widget = QCheckBox()
                widget.setChecked(self.config.get(key, "True") == "True")
            else:
                widget = QLineEdit()
                widget.setText(str(self.config.get(key, "")))

            email_layout.addWidget(widget, i, 1)
            self.setting_widgets[key] = widget

        scroll_layout.addWidget(email_group)

        # 调试设置
        debug_group = QGroupBox("调试设置")
        debug_layout = QGridLayout(debug_group)

        debug_settings = [
            ("OCR调试:", "debug.ocr_debug", QCheckBox),
            ("自动关闭时间(秒):", "debug.ocr_auto_close_time", QSpinBox),
            ("放卡时间OCR调试:", "debug.fangka_time_ocr_debug", QCheckBox),
        ]

        for i, (label, key, widget_type) in enumerate(debug_settings):
            debug_layout.addWidget(QLabel(label), i, 0)

            if widget_type == QCheckBox:
                # 根据不同的调试选项设置不同的提示文本
                if key == "debug.ocr_debug":
                    widget = QCheckBox("启用已寄养OCR识别结果显示")
                elif key == "debug.fangka_time_ocr_debug":
                    widget = QCheckBox("启用放卡前时间识别弹窗确认")
                    widget.setToolTip("启用后，放卡前识别到剩余时间时会弹窗确认是否继续")
                else:
                    widget = QCheckBox("启用")

                value = self.config.get(key, False)
                # 确保值是布尔类型
                if isinstance(value, str):
                    value = value.lower() in ['true', '1', 'yes']
                elif not isinstance(value, bool):
                    value = bool(value)
                widget.setChecked(value)
            elif widget_type == QSpinBox:
                widget = QSpinBox()
                widget.setRange(0, 30)  # 0表示需要手动关闭，最多30秒
                widget.setValue(self.config.get(key, 3))  # 默认3秒
                widget.setSuffix(" 秒 (0=手动关闭)")
            else:
                widget = QLineEdit()
                widget.setText(str(self.config.get(key, "")))

            debug_layout.addWidget(widget, i, 1)
            self.setting_widgets[key] = widget

        scroll_layout.addWidget(debug_group)

        # 游戏设置
        game_group = QGroupBox("游戏设置")
        game_layout = QGridLayout(game_group)

        game_settings = [
            ("启动方式:", "game.startyys_type", QComboBox, ["am_start", "monkey", "activity"]),
            ("跨区下拉次数:", "game.cross_server_swipe_count", QLineEdit, "10")
        ]

        for i, (label, key, widget_type, default) in enumerate(game_settings):
            game_layout.addWidget(QLabel(label), i, 0)

            if widget_type == QComboBox:
                widget = QComboBox()
                widget.addItems(default)
                current_value = str(self.config.get(key, default[0]))
                if current_value in default:
                    widget.setCurrentText(current_value)
                game_layout.addWidget(widget, i, 1)

            elif widget_type == QLineEdit:
                widget = QLineEdit()
                widget.setText(str(self.config.get(key, default)))
                widget.setPlaceholderText("输入数字，如: 10")
                game_layout.addWidget(widget, i, 1)

            self.setting_widgets[key] = widget

        scroll_layout.addWidget(game_group)

        # 延迟设置
        delay_group = QGroupBox("延迟设置 (分钟/秒)")
        delay_layout = QGridLayout(delay_group)

        delay_settings = [
            ("成功延迟:", "delays.success", 362),
            ("无目标延迟:", "delays.no_target", 60),
            ("被踢延迟:", "delays.kicked", 60),
            ("时间限制:", "delays.time_limit", 30),
            ("无效延迟:", "delays.invalid", 10080),
            ("错误延迟:", "delays.error", 60),
            ("退寮延迟:", "delays.tuiliao", 120),
            # 新增 4 个错误码延迟配置
            ("放卡错误:", "delays.fangka_error", 30),
            ("进错区:", "delays.wrong_server", 360),
            ("藏宝阁:", "delays.treasure_pavilion", 1440),
            ("超时:", "delays.timeout", 60),
            # 放卡特定延迟配置
            ("无卡片:", "delays.fangka_no_card", 14400),
            ("超限高星:", "delays.fangka_over_high", 13800),
            ("超限低星:", "delays.fangka_over_low", 14400),
            ("卸下失败:", "delays.fangka_unload_fail", 600),
            ("OCR失败:", "delays.fangka_ocr_fail", 600),
            ("截图失败:", "delays.fangka_screenshot_fail", 600),
            ("检查异常:", "delays.fangka_check_error", 600),
            ("用户取消:", "delays.fangka_user_cancel", 600),
            # 滑动延迟
            ("滑动延迟:", "delays.swipe", 0.8),
            ("跨区滑动:", "delays.swipe_cross", 0.8),
            ("本地滑动:", "delays.swipe_local", 1.2),
            ("快速滑动:", "delays.swipe_fast", 0.3)
        ]

        for i, (label, key, default) in enumerate(delay_settings):
            row = i // 2
            col = (i % 2) * 2

            delay_layout.addWidget(QLabel(label), row, col)

            widget = QLineEdit()
            widget.setText(str(self.config.get(key, default)))
            delay_layout.addWidget(widget, row, col + 1)
            self.setting_widgets[key] = widget

        scroll_layout.addWidget(delay_group)

        # 高级设置组（原高级延迟设置对话框中的配置）
        advanced_group = QGroupBox("高级设置")
        advanced_layout = QGridLayout(advanced_group)

        # 跨区快速下拉次数
        advanced_layout.addWidget(QLabel("跨区快速下拉次数:"), 0, 0)
        cross_swipe_spinbox = QSpinBox()
        cross_swipe_spinbox.setMinimum(1)
        cross_swipe_spinbox.setMaximum(50)
        cross_swipe_spinbox.setValue(int(self.config.get('game.cross_server_swipe_count', 10)))
        cross_swipe_spinbox.setSuffix(" 次")
        cross_swipe_spinbox.setToolTip("跨区刷新时快速下拉的次数")
        advanced_layout.addWidget(cross_swipe_spinbox, 0, 1)
        self.setting_widgets['game.cross_server_swipe_count'] = cross_swipe_spinbox

        # 连续失败3次跳过一天
        skip_failures_checkbox = QCheckBox("连续失败3次自动跳过一天（云端模式）")
        skip_failures_checkbox.setToolTip("启用后，如果一个任务连续失败3次，下次寄养时间将自动设置为24小时后")
        skip_failures_value = self.config.get('game.skip_after_3_failures', False)
        if isinstance(skip_failures_value, str):
            skip_failures_value = skip_failures_value.lower() in ['true', '1', 'yes']
        skip_failures_checkbox.setChecked(skip_failures_value)
        advanced_layout.addWidget(skip_failures_checkbox, 1, 0, 1, 2)
        self.setting_widgets['game.skip_after_3_failures'] = skip_failures_checkbox

        scroll_layout.addWidget(advanced_group)

        # 云端设置已移至主控制面板，不再在系统设置中显示

        # 保存按钮
        save_btn = QPushButton("💾 保存所有设置")
        save_btn.setMinimumHeight(45)
        save_btn.setStyleSheet("""
            QPushButton {
                font-size: 15px;
                font-weight: 600;
            }
        """)
        save_btn.clicked.connect(self.save_all_settings)
        scroll_layout.addWidget(save_btn)

        scroll_area.setWidget(scroll_widget)

        # 主布局
        main_layout = QVBoxLayout(settings_widget)
        main_layout.addWidget(scroll_area)

        self.tab_widget.addTab(settings_widget, "系统设置")

    def create_monitor_tab(self):
        """创建监控标签页"""
        monitor_widget = QWidget()
        layout = QVBoxLayout(monitor_widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # 任务队列
        queue_group = QGroupBox("任务队列")
        queue_layout = QVBoxLayout(queue_group)

        self.task_table = QTableWidget()
        self.task_table.setColumnCount(8)
        self.task_table.setHorizontalHeaderLabels([
            "ID", "账号", "类型", "模式", "状态", "分配", "创建时间", "开始时间"
        ])
        queue_layout.addWidget(self.task_table)

        layout.addWidget(queue_group)

        # 控制按钮
        control_layout = QHBoxLayout()
        control_layout.setSpacing(12)

        refresh_task_btn = QPushButton("🔄 刷新任务")
        refresh_task_btn.clicked.connect(self.refresh_tasks)
        control_layout.addWidget(refresh_task_btn)

        clear_completed_btn = QPushButton("🗑 清空完成")
        clear_completed_btn.clicked.connect(self.clear_completed_tasks)
        clear_completed_btn.setProperty("secondary", True)
        control_layout.addWidget(clear_completed_btn)

        control_layout.addStretch()
        layout.addLayout(control_layout)

        self.tab_widget.addTab(monitor_widget, "任务监控")

    def create_image_recognition_tab(self):
        """创建图像识别配置标签页"""
        recognition_widget = QWidget()
        layout = QVBoxLayout(recognition_widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # 配置管理组
        config_group = QGroupBox("配置管理")
        config_layout = QVBoxLayout(config_group)
        config_layout.setSpacing(12)

        # 工具栏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        # 打开配置编辑器按钮
        edit_config_btn = QPushButton("🖼️ 打开配置编辑器")
        edit_config_btn.clicked.connect(self.open_image_recognition_config)
        toolbar.addWidget(edit_config_btn)

        # 重新加载配置按钮
        reload_config_btn = QPushButton("🔄 重新加载配置")
        reload_config_btn.clicked.connect(self.reload_image_recognition_config)
        reload_config_btn.setProperty("secondary", True)
        toolbar.addWidget(reload_config_btn)

        # 添加分隔符
        separator = QLabel("│")
        separator.setStyleSheet("color: #d1d5db; padding: 0 8px;")
        toolbar.addWidget(separator)

        # 添加设备选择下拉框
        device_label = QLabel("测试设备:")
        device_label.setStyleSheet("font-weight: 500;")
        toolbar.addWidget(device_label)
        self.recognition_device_combo = QComboBox()
        self.recognition_device_combo.setMaximumWidth(200)
        self.recognition_device_combo.setToolTip("选择要测试的模拟器设备")

        # 添加手动输入选项
        self.recognition_device_combo.addItem("手动输入端口", "manual")

        # 添加已配置的模拟器
        try:
            for emu in self.config.get('emulators', []):
                if emu.get('enabled', False):
                    name = emu.get('name', f"模拟器{emu.get('id', '')}")
                    port = emu.get('adb_port', '')
                    self.recognition_device_combo.addItem(f"{name} ({port})", port)
        except:
            pass

        toolbar.addWidget(self.recognition_device_combo)

        # 添加ADB端口输入框（仅在手动输入时显示）
        self.recognition_adb_port_input = QLineEdit()
        self.recognition_adb_port_input.setPlaceholderText("例如: 16384")
        self.recognition_adb_port_input.setMaximumWidth(120)
        self.recognition_adb_port_input.setToolTip("输入要测试的模拟器ADB端口\n例如: 16384 或 127.0.0.1:16384")
        self.recognition_adb_port_input.setVisible(True)  # 默认显示
        toolbar.addWidget(self.recognition_adb_port_input)

        # 设备选择变化时的处理
        def on_device_changed(index):
            is_manual = self.recognition_device_combo.currentData() == "manual"
            self.recognition_adb_port_input.setVisible(is_manual)
            if not is_manual:
                # 自动填充选中设备的端口
                port = self.recognition_device_combo.currentData()
                self.recognition_adb_port_input.setText(port)

        self.recognition_device_combo.currentIndexChanged.connect(on_device_changed)

        # 如果有模拟器，默认选择第一个
        if self.recognition_device_combo.count() > 1:
            self.recognition_device_combo.setCurrentIndex(1)
            on_device_changed(1)

        # 测试识别按钮
        test_recognition_btn = QPushButton("🧪 测试识别")
        test_recognition_btn.setToolTip("使用指定设备截图并测试图像识别")
        test_recognition_btn.clicked.connect(self.test_image_recognition)
        toolbar.addWidget(test_recognition_btn)

        toolbar.addStretch()
        config_layout.addLayout(toolbar)

        # 当前配置显示
        self.recognition_config_table = QTableWidget()
        self.recognition_config_table.setColumnCount(6)
        self.recognition_config_table.setHorizontalHeaderLabels([
            "任务名称", "描述", "状态", "阈值", "动作", "图片路径"
        ])
        self.recognition_config_table.horizontalHeader().setStretchLastSection(True)
        config_layout.addWidget(self.recognition_config_table)

        layout.addWidget(config_group)

        # 运行状态组
        status_group = QGroupBox("运行状态")
        status_layout = QVBoxLayout(status_group)
        status_layout.setSpacing(12)

        # 使用水平布局来并排显示日志和截图预览
        status_h_layout = QHBoxLayout()
        status_h_layout.setSpacing(16)

        # 左侧：状态和日志
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # 状态信息
        self.recognition_status_label = QLabel("⏸ 状态: 未运行")
        self.recognition_status_label.setStyleSheet("font-weight: 600; font-size: 14px; color: #6b7280; padding: 8px 0;")
        left_layout.addWidget(self.recognition_status_label)

        # 执行日志
        log_title = QLabel("执行日志:")
        log_title.setStyleSheet("font-weight: 500; color: #374151;")
        left_layout.addWidget(log_title)

        self.recognition_log_text = QTextEdit()
        self.recognition_log_text.setReadOnly(True)
        self.recognition_log_text.setMaximumHeight(150)
        left_layout.addWidget(self.recognition_log_text)

        status_h_layout.addWidget(left_widget, 2)  # 占2/3宽度

        # 右侧：截图预览
        preview_widget = QWidget()
        preview_layout = QVBoxLayout(preview_widget)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(8)

        preview_title = QLabel("截图预览:")
        preview_title.setStyleSheet("font-weight: 500; color: #374151;")
        preview_layout.addWidget(preview_title)

        self.recognition_preview_label = QLabel()
        self.recognition_preview_label.setMinimumSize(200, 150)
        self.recognition_preview_label.setMaximumSize(300, 200)
        self.recognition_preview_label.setScaledContents(True)
        self.recognition_preview_label.setStyleSheet("""
            QLabel {
                border: 2px solid #e5e7eb;
                background-color: #f9fafb;
                border-radius: 8px;
            }
        """)
        self.recognition_preview_label.setAlignment(Qt.AlignCenter)
        self.recognition_preview_label.setText("截图预览")
        preview_layout.addWidget(self.recognition_preview_label)

        status_h_layout.addWidget(preview_widget, 1)  # 占1/3宽度

        status_layout.addLayout(status_h_layout)
        layout.addWidget(status_group)

        # 全局设置组
        settings_group = QGroupBox("全局设置")
        settings_layout = QFormLayout(settings_group)
        settings_layout.setSpacing(12)

        # 检查间隔
        self.recognition_interval_spin = QDoubleSpinBox()
        self.recognition_interval_spin.setRange(0.5, 10.0)
        self.recognition_interval_spin.setSingleStep(0.5)
        self.recognition_interval_spin.setValue(2.0)
        self.recognition_interval_spin.setSuffix(" 秒")
        self.recognition_interval_spin.valueChanged.connect(self.update_recognition_interval)
        settings_layout.addRow("检查间隔:", self.recognition_interval_spin)

        # 启用日志
        self.recognition_logging_check = QCheckBox("启用详细日志")
        self.recognition_logging_check.setChecked(True)
        self.recognition_logging_check.stateChanged.connect(self.update_recognition_logging)
        settings_layout.addRow("日志记录:", self.recognition_logging_check)

        layout.addWidget(settings_group)

        # 初始化时加载配置
        self.load_recognition_config_display()

        self.tab_widget.addTab(recognition_widget, "图像识别")

    def open_image_recognition_config(self):
        """打开图像识别配置编辑器"""
        try:
            from image_recognition_gui import ImageRecognitionConfigDialog
            dialog = ImageRecognitionConfigDialog(self)
            if dialog.exec_():
                # 配置保存后重新加载显示
                self.load_recognition_config_display()
                self.reload_image_recognition_config()
                QMessageBox.information(self, "成功", "配置已更新")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"打开配置编辑器失败: {e}")
            self.log(f"打开图像识别配置失败: {e}", "ERROR")

    def reload_image_recognition_config(self):
        """重新加载图像识别配置"""
        try:
            from module.base.image_recognition import image_recognition_manager
            image_recognition_manager.reload_config()
            self.load_recognition_config_display()
            self.recognition_log_text.append(f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 配置已重新加载")
            QMessageBox.information(self, "成功", "图像识别配置已重新加载")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"重新加载配置失败: {e}")
            self.log(f"重新加载图像识别配置失败: {e}", "ERROR")

    def test_image_recognition(self):
        """测试图像识别功能"""
        try:
            # 获取选择的设备端口
            if self.recognition_device_combo.currentData() == "manual":
                # 手动输入模式
                adb_port = self.recognition_adb_port_input.text().strip()
                if not adb_port:
                    QMessageBox.warning(self, "警告", "请输入要测试的设备ADB端口")
                    return
            else:
                # 从下拉框选择
                adb_port = self.recognition_device_combo.currentData()
                if not adb_port:
                    QMessageBox.warning(self, "警告", "请选择要测试的设备")
                    return

            # 格式化设备ID
            if ':' not in str(adb_port):
                device_id = f"127.0.0.1:{adb_port}"
            else:
                device_id = str(adb_port)

            self.recognition_log_text.append(f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 开始测试识别...")
            self.recognition_log_text.append(
                f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 使用设备: {device_id}")

            # 使用指定设备进行截图
            from module.base.method.adb import screenshot, set_current_adb_device

            # 设置当前设备
            set_current_adb_device(device_id)
            self.recognition_log_text.append(f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 正在截图...")

            # 获取截图
            test_screenshot = screenshot(force_new=True, device_id=device_id)

            if test_screenshot is None:
                error_msg = f"无法从设备 {device_id} 获取截图，请检查设备连接"
                self.recognition_log_text.append(f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] {error_msg}")
                QMessageBox.warning(self, "警告", error_msg)
                return

            # 显示截图信息
            height, width = test_screenshot.shape[:2]
            self.recognition_log_text.append(
                f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 截图成功: {width}x{height}")

            # 显示截图预览
            import cv2
            # 转换为QPixmap并显示 - 需要保持RGB图像引用，避免QImage访问已释放内存
            rgb_image = cv2.cvtColor(test_screenshot, cv2.COLOR_BGR2RGB).copy()
            bytes_per_line = rgb_image.strides[0]
            q_image = QImage(rgb_image.data, width, height, bytes_per_line, QImage.Format_RGB888)
            pixmap = QPixmap.fromImage(q_image.copy())  # copy()确保数据完全复制到pixmap
            # 缩放到预览标签的大小
            scaled_pixmap = pixmap.scaled(self.recognition_preview_label.size(),
                                          Qt.KeepAspectRatio,
                                          Qt.SmoothTransformation)
            self.recognition_preview_label.setPixmap(scaled_pixmap)

            # 执行识别测试，传入截图
            from module.base.image_recognition import check_and_handle_images
            executed_tasks = check_and_handle_images(screenshot_img=test_screenshot)

            if executed_tasks:
                msg = f"成功执行任务: {', '.join(executed_tasks)}"
                self.recognition_log_text.append(f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] ✅ {msg}")

                # 可选：保存测试截图和识别结果
                import cv2
                import os
                from datetime import datetime
                test_dir = "C:/data/test_recognition"
                if not os.path.exists(test_dir):
                    os.makedirs(test_dir)

                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                screenshot_path = os.path.join(test_dir, f"test_{timestamp}.png")
                cv2.imwrite(screenshot_path, test_screenshot)
                self.recognition_log_text.append(
                    f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 截图已保存: {screenshot_path}")

                QMessageBox.information(self, "测试结果", msg)
            else:
                self.recognition_log_text.append(
                    f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] ℹ️ 未找到匹配的图片")
                QMessageBox.information(self, "测试结果", "未找到匹配的图片")

        except Exception as e:
            error_msg = f"测试失败: {e}"
            self.recognition_log_text.append(f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] ❌ {error_msg}")
            QMessageBox.critical(self, "错误", error_msg)
            self.log(f"测试图像识别失败: {e}", "ERROR")

    def load_recognition_config_display(self):
        """加载并显示图像识别配置"""
        try:
            import json
            import os

            config_path = "C:/data/config/image_recognition_config.json"
            if not os.path.exists(config_path):
                self.recognition_config_table.setRowCount(0)
                return

            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)

            tasks = config.get('recognition_tasks', [])
            self.recognition_config_table.setRowCount(len(tasks))

            for row, task in enumerate(tasks):
                self.recognition_config_table.setItem(row, 0, QTableWidgetItem(task.get('name', '')))
                self.recognition_config_table.setItem(row, 1, QTableWidgetItem(task.get('description', '')))

                # 状态
                status = "启用" if task.get('enabled', False) else "禁用"
                status_item = QTableWidgetItem(status)
                if task.get('enabled', False):
                    status_item.setForeground(QColor(0, 128, 0))
                else:
                    status_item.setForeground(QColor(128, 128, 128))
                self.recognition_config_table.setItem(row, 2, status_item)

                # 阈值
                self.recognition_config_table.setItem(row, 3, QTableWidgetItem(str(task.get('threshold', 0.8))))

                # 动作
                self.recognition_config_table.setItem(row, 4, QTableWidgetItem(task.get('action', 'click')))

                # 图片路径
                self.recognition_config_table.setItem(row, 5, QTableWidgetItem(task.get('image_path', '')))

            # 更新全局设置显示
            global_settings = config.get('global_settings', {})
            self.recognition_interval_spin.setValue(global_settings.get('check_interval', 2.0))
            self.recognition_logging_check.setChecked(global_settings.get('enable_logging', True))

            # 更新状态
            self.recognition_status_label.setText(f"状态: 已加载 {len(tasks)} 个任务")

        except Exception as e:
            self.log(f"加载图像识别配置显示失败: {e}", "ERROR")

    def update_recognition_interval(self, value):
        """更新识别检查间隔"""
        try:
            import json
            config_path = "C:/data/config/image_recognition_config.json"

            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)

            if 'global_settings' not in config:
                config['global_settings'] = {}
            config['global_settings']['check_interval'] = value

            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=4)

            self.recognition_log_text.append(
                f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 检查间隔已更新为 {value} 秒")

        except Exception as e:
            self.log(f"更新检查间隔失败: {e}", "ERROR")

    def update_recognition_logging(self, state):
        """更新识别日志设置"""
        try:
            import json
            config_path = "C:/data/config/image_recognition_config.json"

            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)

            if 'global_settings' not in config:
                config['global_settings'] = {}
            config['global_settings']['enable_logging'] = (state == Qt.Checked)

            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=4)

            status = "启用" if state == Qt.Checked else "禁用"
            self.recognition_log_text.append(f"[{QDateTime.currentDateTime().toString('hh:mm:ss')}] 详细日志已{status}")

        except Exception as e:
            self.log(f"更新日志设置失败: {e}", "ERROR")

    def load_data(self):
        """加载数据"""
        self.load_emulator_list()
        self.update_status_display()

    def load_emulator_list(self):
        """加载模拟器列表"""
        try:
            # 防止重入
            if hasattr(self, '_loading_emulators'):
                return
            self._loading_emulators = True

            emulators = self.config.get('emulators', [])

            self.emulator_table.setRowCount(len(emulators))

            for i, emu in enumerate(emulators):
                self.emulator_table.setItem(i, 0, QTableWidgetItem(str(emu['id'])))
                self.emulator_table.setItem(i, 1, QTableWidgetItem(emu['name']))
                self.emulator_table.setItem(i, 2, QTableWidgetItem(emu['type']))
                self.emulator_table.setItem(i, 3, QTableWidgetItem(emu['adb_port']))
                self.emulator_table.setItem(i, 4, QTableWidgetItem(emu['window_name']))
                self.emulator_table.setItem(i, 5, QTableWidgetItem("启用" if emu['enabled'] else "禁用"))
                self.emulator_table.setItem(i, 6, QTableWidgetItem(str(emu.get('priority', 1))))

            # 检查登录模式并更新状态栏
            config = self.config.load_config()
            login_mode = config.get('auth', {}).get('login_mode', 'cloud')
            enabled_count = sum(1 for e in emulators if e.get('enabled', True))

            if login_mode == 'local':
                status_msg = f"本地模式 - 已配置 {len(emulators)} 个模拟器，{enabled_count} 个启用 (仅支持1个)"
                if enabled_count > 1:
                    status_msg += " ⚠️ 警告：启用数量超限"
            else:
                status_msg = f"云端模式 - 已配置 {len(emulators)} 个模拟器，{enabled_count} 个启用"

            self.statusBar().showMessage(status_msg)
        except Exception as e:
            self.log(f"加载模拟器列表失败: {e}", "ERROR")
        finally:
            # 清除重入标志
            if hasattr(self, '_loading_emulators'):
                del self._loading_emulators

    def update_single_device_status(self, device_id: str, status: dict):
        """更新单个设备状态（事件驱动）"""
        emulators = self.config.get('emulators', [])
        enabled_emulators = [e for e in emulators if e['enabled']]

        # 找到对应的行
        for i, emu in enumerate(enabled_emulators):
            if emu.get('adb_port', '') == device_id:
                # 只更新这一行
                self.status_table.setItem(i, 2, QTableWidgetItem(status.get('status', '就绪')))
                self.status_table.setItem(i, 3, QTableWidgetItem(status.get('current_task', '无')))
                break

    def update_status_display(self):
        """更新状态显示（全量更新，用于初始化和降级模式）"""
        emulators = self.config.get('emulators', [])
        enabled_emulators = [e for e in emulators if e['enabled']]

        self.status_table.setRowCount(len(enabled_emulators))

        for i, emu in enumerate(enabled_emulators):
            # 使用adb_port作为key，因为设备状态是用device_id(即adb_port)存储的
            device_id = emu.get('adb_port', '')
            status = self.emulator_status.get(device_id, {})

            self.status_table.setItem(i, 0, QTableWidgetItem(emu['name']))
            self.status_table.setItem(i, 1, QTableWidgetItem(emu['type']))
            self.status_table.setItem(i, 2, QTableWidgetItem(status.get('status', '就绪')))
            self.status_table.setItem(i, 3, QTableWidgetItem(status.get('current_task', '无')))

    def update_task_queue_display(self, task_list=None):
        """更新任务队列显示 - 参考本地模式实现"""
        try:
            from datetime import datetime

            # 初始化变量
            pending_tasks = []
            running_tasks = []

            # 如果有调度器，获取当前任务队列
            if hasattr(self, 'scheduler') and self.scheduler:
                # 从调度器获取任务信息
                try:
                    # 使用新增的方法获取任务信息
                    pending_tasks = self.scheduler.get_pending_tasks()
                    running_task_dict = self.scheduler.get_running_tasks()

                    # 调试日志
                    if pending_tasks:
                        self.log(f"📊 队列中有 {len(pending_tasks)} 个等待任务", "DEBUG")

                    # 转换运行任务格式
                    for device_id, task_info in running_task_dict.items():
                        running_tasks.append({
                            'device_id': device_id,
                            'status': task_info['status'],
                            'start_time': task_info['start_time']
                        })

                    if running_tasks:
                        self.log(f"🏃 有 {len(running_tasks)} 个任务正在执行", "DEBUG")

                except Exception as e:
                    self.log(f"获取调度器任务信息失败: {e}", "WARNING")
                    import traceback
                    traceback.print_exc()
                    # 确保变量有默认值
                    pending_tasks = []
                    running_tasks = []

            # 确保task_list有默认值
            if task_list is None:
                task_list = []

            # 总是尝试从本地文件加载任务（不管是否有调度器数据）
            local_tasks_from_file = []
            try:
                from asserts.loadconfig import loadConfig
                data = loadConfig()

                for item in data:
                    # 过滤掉失效信息
                    if item['details'].get('name') == '失效信息':
                        continue

                    # 获取任务ID
                    task_id = item['details']['id']

                    # 检查这个任务是否正在执行中
                    is_running = False
                    for running_task in running_tasks:
                        device_status = self.emulator_status.get(running_task['device_id'], {})
                        current_task = device_status.get('current_task', '')
                        if f"ID:{task_id}" in current_task:
                            is_running = True
                            break

                    # 如果任务不在执行中，添加到待执行列表
                    if not is_running:
                        # 构建时间字符串和datetime对象用于排序
                        time_str = f"{item['time']['year']}-{item['time']['month']:02d}-{item['time']['day']:02d} {item['time']['hour']:02d}:{item['time']['minute']:02d}"

                        # 创建datetime对象用于排序
                        try:
                            sort_time = datetime(
                                item['time']['year'],
                                item['time']['month'],
                                item['time']['day'],
                                item['time']['hour'],
                                item['time']['minute']
                            )
                        except:
                            sort_time = datetime.now()

                        local_tasks_from_file.append({
                            'id': task_id,
                            'name': item['details']['name'],
                            'server': item['server'],
                            'type': self.get_task_type_from_data(item),
                            'status': '等待中',
                            'device': '未分配',
                            'created_time': time_str,
                            'start_time': '',
                            'sort_time': sort_time  # 用于排序的时间对象
                        })

                if local_tasks_from_file:
                    # 按执行时间排序（从早到晚），使用datetime对象排序更准确
                    local_tasks_from_file.sort(key=lambda x: x.get('sort_time', datetime.now()))

                    # 移除sort_time字段（不需要显示）
                    for task in local_tasks_from_file:
                        task.pop('sort_time', None)

            except Exception as e:
                self.log(f"加载本地任务数据失败: {e}", "WARNING")
                local_tasks_from_file = []

            # 合并所有任务数据
            all_tasks = []

            # 首先添加从data.json读取的待执行任务
            all_tasks.extend(local_tasks_from_file)

            # 添加队列中等待的任务（如果有的话）
            for task in pending_tasks:
                # 本地模式下，pending_tasks包含的是task对象
                try:
                    # 获取任务信息
                    task_id = getattr(task, 'id', 'N/A')
                    task_name = getattr(task, 'name', 'N/A')
                    task_server = getattr(task, 'server', 'N/A')

                    # 获取任务类型
                    task_type = '寄养'
                    if hasattr(task, 'fangka_type') and task.fangka_type != "无":
                        task_type = '放卡'

                    # 获取时间信息
                    created_time = 'N/A'
                    if hasattr(task, 'year'):
                        created_time = f"{task.year}-{task.month:02d}-{task.day:02d} {task.hour:02d}:{task.minute:02d}"
                    elif hasattr(task, 'target_time'):
                        created_time = task.target_time.strftime('%Y-%m-%d %H:%M')

                    all_tasks.append({
                        'id': task_id,
                        'name': task_name,
                        'server': task_server,
                        'type': task_type,
                        'status': '等待中',
                        'device': '未分配',
                        'created_time': created_time,
                        'start_time': ''
                    })

                    self.log(f"📋 队列任务: ID={task_id}, 名称={task_name}, 类型={task_type}", "DEBUG")
                except Exception as e:
                    self.log(f"解析队列任务失败: {e}", "WARNING")

            # 添加正在运行的任务
            for task_info in running_tasks:
                # 尝试从设备状态中获取任务详情
                device_status = self.emulator_status.get(task_info['device_id'], {})
                current_task = device_status.get('current_task', '执行中')

                # 从current_task中提取ID和名称
                task_id = 'RUNNING'
                task_name = 'N/A'
                if current_task and current_task != '无' and current_task != '执行中':
                    if 'ID:' in current_task and ' - ' in current_task:
                        parts = current_task.split(' - ', 1)
                        if len(parts) == 2:
                            task_id_part = parts[0].replace('ID:', '').strip()
                            task_name = parts[1].strip()
                            task_id = task_id_part

                all_tasks.append({
                    'id': task_id,
                    'name': task_name,
                    'server': 'N/A',
                    'type': '执行中',
                    'status': '执行中',
                    'device': task_info['device_id'],
                    'created_time': 'N/A',
                    'start_time': task_info.get('start_time', datetime.now().strftime('%H:%M:%S'))
                })

            # 如果有传入的任务列表，也加入显示
            if task_list:
                all_tasks.extend(task_list)

            # 更新表格显示
            self.task_table.setRowCount(len(all_tasks))

            for row, task in enumerate(all_tasks):
                # ID
                self.task_table.setItem(row, 0, QTableWidgetItem(str(task.get('id', 'N/A'))))

                # 账号
                name_item = QTableWidgetItem(str(task.get('name', 'N/A')))
                self.task_table.setItem(row, 1, name_item)

                # 类型
                task_type = task.get('type', '未知')
                type_item = QTableWidgetItem(task_type)
                if task_type == '寄养任务':
                    type_item.setForeground(QColor("#3498db"))  # 蓝色
                elif '放卡' in task_type:
                    type_item.setForeground(QColor("#9b59b6"))  # 紫色
                elif task_type == '执行中':
                    type_item.setForeground(QColor("#e74c3c"))  # 红色
                self.task_table.setItem(row, 2, type_item)

                # 模式 (服务器)
                self.task_table.setItem(row, 3, QTableWidgetItem(str(task.get('server', 'N/A'))))

                # 状态
                status = task.get('status', '未知')
                status_item = QTableWidgetItem(status)
                if status == '等待中':
                    status_item.setForeground(QColor("#f39c12"))  # 橙色
                elif status == '执行中':
                    status_item.setForeground(QColor("#e74c3c"))  # 红色
                elif status == '已完成':
                    status_item.setForeground(QColor("#27ae60"))  # 绿色
                elif status == '失败':
                    status_item.setForeground(QColor("#e74c3c"))  # 红色
                self.task_table.setItem(row, 4, status_item)

                # 分配设备
                device_text = task.get('device', '未分配')
                if device_text != '未分配' and device_text != 'N/A':
                    # 显示简化的设备名称
                    if ':' in device_text:
                        port = device_text.split(':')[1]
                        device_text = f"设备:{port}"
                device_item = QTableWidgetItem(device_text)
                self.task_table.setItem(row, 5, device_item)

                # 创建时间
                self.task_table.setItem(row, 6, QTableWidgetItem(str(task.get('created_time', 'N/A'))))

                # 开始时间
                self.task_table.setItem(row, 7, QTableWidgetItem(str(task.get('start_time', ''))))

            # 调整列宽
            self.task_table.resizeColumnsToContents()

        except Exception as e:
            self.log(f"更新任务队列显示失败: {e}", "ERROR")

    def get_task_type_from_data(self, item):
        """从数据项获取任务类型"""
        try:
            fangka_type = item.get('fangka_type', '无')
            if fangka_type and fangka_type != '无':
                return f"放卡任务({fangka_type})"
            else:
                return "寄养任务"
        except:
            return "未知任务"

    def get_task_status_from_data(self, item):
        """从数据项获取任务状态"""
        try:
            from datetime import datetime

            # 检查task类是否可用
            if not TASK_AVAILABLE:
                return "未知"

            from module.base.task import task

            # 创建临时任务对象来判断状态
            # 从数据中获取过期时间
            expiration_time = item.get('Expirationtime', {})

            temp_task = task(
                server=item['server'],
                id=item['details']['id'],
                year=item['time']['year'],
                month=item['time']['month'],
                day=item['time']['day'],
                hour=item['time']['hour'],
                minute=item['time']['minute'],
                name=item['details']['name'],
                kuaqu=item['details'].get('kuaqu', ''),  # 从details中获取跨区信息
                mode=item['details'].get('mode', ''),  # 从details中获取模式信息
                expiration_year=expiration_time.get('year', 2030),  # 如果没有过期时间，设置为未来
                expiration_month=expiration_time.get('month', 12),
                expiration_day=expiration_time.get('day', 31),
                # 跳过时间段配置
                skip_periods=item.get('skip_periods', [])
            )

            if temp_task.is_expired():
                return "已过期"
            elif temp_task.is_time_exceeded():
                return "待执行"
            else:
                return "等待中"
        except Exception as e:
            # 记录具体错误信息以便调试
            if hasattr(self, 'log'):
                self.log(f"获取任务状态失败: {e}", "WARNING")
            return "未知"

    def get_task_type_from_obj(self, task_obj):
        """从任务对象获取任务类型"""
        try:
            if hasattr(task_obj, 'fangka_type'):
                fangka_type = getattr(task_obj, 'fangka_type', '无')
                if fangka_type and fangka_type != '无':
                    return f"放卡任务({fangka_type})"
            return "寄养任务"
        except:
            return "未知任务"

    def start_status_timer(self):
        """启动状态更新定时器"""
        if hasattr(self, 'status_timer'):
            self.status_timer.start(1000)  # 每秒更新一次
            self.log("状态定时器已启动", "INFO")

    def on_status_timer(self):
        """定时器触发时的处理"""
        try:
            # 更新模拟器状态显示
            self.update_status_display()

            # 更新任务队列显示
            self.update_task_queue_display()

        except Exception as e:
            self.log(f"定时更新失败: {e}", "ERROR")

    def start_system(self):
        """启动系统"""
        # 检查登录模式和模拟器数量
        config = self.config.load_config()
        login_mode = config.get('auth', {}).get('login_mode', 'cloud')
        enabled_emulators = [e for e in config.get('emulators', []) if e.get('enabled', True)]

        if login_mode == 'local' and len(enabled_emulators) > 1:
            QMessageBox.critical(
                self,
                "启动失败",
                f"本地登录模式仅支持单个模拟器。\n当前配置了 {len(enabled_emulators)} 个启用的模拟器。\n请在模拟器配置中禁用多余的模拟器。"
            )
            return

        self.log("系统启动中...", "INFO")
        self.start_btn.setEnabled(False)

        # 检查是否勾选云端模式
        is_cloud_mode = self.cloud_check.isChecked()

        if is_cloud_mode:
            # 本地模式不允许云端执行
            if login_mode == 'local':
                QMessageBox.warning(self, "警告", "本地登录模式不支持云端任务执行")
                self.start_btn.setEnabled(True)
                self.cloud_check.setChecked(False)
                return
            self._start_cloud_mode()
        else:
            self._start_local_mode()

    def _start_cloud_mode(self):
        """启动云端模式"""
        try:
            self.log("🌐 启动云端批量模式...", "INFO")

            # 验证云端模式的前置条件
            admin_code = get_admin_code()
            if not admin_code:
                QMessageBox.warning(self, "警告", "未找到管理员代码，请先登录")
                self.start_btn.setEnabled(True)
                return

            # 获取启用的模拟器设备
            all_emulators = self.config.get('emulators', [])
            emulators = [e for e in all_emulators if e.get('enabled', False)]

            # 分离扫码模拟器和寄养模拟器
            # 扫码模拟器(type='scan')只处理扫码任务，不处理寄养/放卡任务
            jiyang_emulators = [e for e in emulators if e.get('type', 'jiyang') != 'scan']
            scan_emulators = [e for e in emulators if e.get('type') == 'scan']

            if not jiyang_emulators and not scan_emulators:
                self.log("未配置启用的模拟器，云端模式需要至少一个设备", "WARNING")
                self.start_btn.setEnabled(True)
                return

            # 构建设备列表（只包含寄养模拟器）
            device_list = []
            device_configs = []
            for emu in jiyang_emulators:
                adb_port = emu['adb_port']
                if ':' in adb_port and adb_port.startswith('127.0.0.1:'):
                    device_id = adb_port
                elif ':' in adb_port:
                    device_id = adb_port
                else:
                    device_id = f"127.0.0.1:{adb_port}"

                # 创建设备配置信息，包含完整的模拟器配置
                device_config = {
                    'device_id': device_id,
                    'config': emu  # 完整的模拟器配置
                }
                device_configs.append(device_config)
                self.log(f"准备寄养设备: {emu['name']} ({device_id})", "INFO")

            # 显示分组选择对话框
            selected_group_key = None
            selected_group_name = None
            
            group_dialog = GroupSelectionDialog(self)
            if group_dialog.exec_() == QDialog.Accepted:
                selected_group_key = group_dialog.get_selected_group()
                selected_group_name = group_dialog.get_selected_group_name()
                
                if selected_group_key:
                    self.log(f"📁 已选择分组: {selected_group_name} ({selected_group_key})", "INFO")
                else:
                    self.log("📋 未选择分组，将获取全部任务", "INFO")
            else:
                # 用户取消了分组选择
                self.log("❌ 已取消云端模式启动", "WARNING")
                self.start_btn.setEnabled(True)
                self.scheduler_running = False
                return
            
            # 创建云端任务执行器并传入设备配置列表（仅寄养设备）
            if device_configs:  # 只有当有寄养设备时才创建执行器
                self.cloud_executor = CloudTaskExecutor(self)  # 传入self作为父窗口
                self.cloud_executor.set_device_configs(device_configs)
                self.cloud_executor.set_selected_group(selected_group_key, selected_group_name)  # 设置选中的分组
            else:
                self.cloud_executor = None
                self.log("没有寄养设备，只能处理扫码任务", "WARNING")

            # 提前初始化TaskManager（在启动之前）
            if self.cloud_executor:
                from module.tasks import get_task_manager
                self.cloud_executor.task_manager = get_task_manager(len(device_configs))

            # 连接信号
            if self.cloud_executor:
                self.cloud_executor.status_update.connect(self.on_cloud_status_update)
                self.cloud_executor.task_update.connect(self.on_cloud_task_update)

            # 从配置获取批量参数并启动云端执行器
            if self.cloud_executor:
                batch_size = 25  # 硬编码为25，不从配置读取
                fetch_interval = self.config.get('cloud.fetch_interval', 60)
                self.cloud_executor.set_batch_config(batch_size, fetch_interval)

                self.log(f"📊 云端配置: 批量大小={batch_size}, 获取间隔={fetch_interval}秒", "INFO")
                self.log(f"📱 寄养设备数: {len(device_configs)}", "INFO")
                
                # 显示分组信息
                if selected_group_key:
                    self.log(f"📁 任务分组: {selected_group_name}", "SUCCESS")
                else:
                    self.log(f"📋 任务范围: 全部任务", "INFO")

                # 启动云端执行器
                self.cloud_executor.start_execution()

            # 设置状态
            self.scheduler_running = True
            self.log("✅ 云端批量模式已启动", "SUCCESS")

            # 处理扫码模拟器（已经在前面分离出来了）
            if scan_emulators:
                # 使用第一个扫码模拟器（可以不在device_configs中）
                scan_emu = scan_emulators[0]
                scan_device_id = scan_emu.get('adb_port', '')
                if ':' not in scan_device_id:
                    scan_device_id = f"127.0.0.1:{scan_device_id}"

                self.log(f"🔍 配置扫码专用模拟器: {scan_emu['name']} ({scan_device_id})", "INFO")
                self.log("📌 扫码模拟器不会处理寄养/放卡任务", "INFO")

                # 创建并启动扫码任务执行器，传入分组信息
                if SCAN_HANDLER_AVAILABLE:
                    self.scan_executor = ScanTaskExecutor(scan_device_id, group_key=selected_group_key)
                    self.scan_executor.status_update.connect(lambda msg: self.log(msg, "INFO"))
                    self.scan_executor.log_message.connect(self.log)
                    self.scan_executor.start()
                    if selected_group_key:
                        self.log(f"✅ 扫码任务执行器已启动: {scan_emu['name']} (分组: {selected_group_name})", "SUCCESS")
                    else:
                        self.log(f"✅ 扫码任务执行器已启动: {scan_emu['name']} (全部任务)", "SUCCESS")
                else:
                    self.log("⚠️ 扫码任务处理器模块不可用，跳过扫码任务", "WARNING")
            else:
                self.scan_executor = None
                self.log("未配置扫码模拟器，跳过扫码任务", "DEBUG")

            # 启动状态更新定时器
            self.start_status_timer()
            self.log("🚀 云端批量执行系统启动完成！", "SUCCESS")
            self.start_btn.setText("停止系统")
            self.stop_btn.setEnabled(True)  # 启用停止按钮
            status_msg = []
            if device_configs:
                status_msg.append(f"{len(device_configs)}个寄养设备")
            if scan_emulators:
                status_msg.append(f"1个扫码设备")
            self.statusBar().showMessage(f"云端批量模式运行中 - {', '.join(status_msg)}")

        except Exception as e:
            self.log(f"启动云端模式异常: {e}", "ERROR")
            import traceback
            traceback.print_exc()
            self.start_btn.setEnabled(True)

    def _start_local_mode(self):
        """启动本地模式"""
        if not SCHEDULER_AVAILABLE:
            QMessageBox.critical(self, "错误", "调度器模块未找到，无法启动系统")
            self.start_btn.setEnabled(True)
            return

        try:
            # 获取配置的模拟器列表（只获取启用的）
            all_emulators = self.config.get('emulators', [])
            emulators = [e for e in all_emulators if e.get('enabled', False)]

            if not emulators:
                self.log("未配置启用的模拟器，请先在模拟器配置中启用设备", "WARNING")
                self.start_btn.setEnabled(True)
                return

            # 构建设备列表
            device_list = []
            for emu in emulators:
                # adb_port 可能已经包含完整地址格式，需要处理
                adb_port = emu['adb_port']
                if ':' in adb_port and adb_port.startswith('127.0.0.1:'):
                    # 已经是完整格式
                    device_id = adb_port
                elif ':' in adb_port:
                    # 其他完整格式
                    device_id = adb_port
                else:
                    # 只有端口号，需要添加主机地址
                    device_id = f"127.0.0.1:{adb_port}"

                device_list.append(device_id)
                self.log(f"准备设备: {emu['name']} ({device_id})", "INFO")

            if not device_list:
                self.log("没有可用的设备，无法启动系统", "ERROR")
                self.start_btn.setEnabled(True)
                return

            # 创建多线程调度器
            self.scheduler = MultiDeviceScheduler(max_concurrent_devices=len(device_list))

            # 设置GUI日志回调
            self.scheduler.log_callback = self.log

            # 添加设备到调度器
            for device_id in device_list:
                if self.scheduler.add_device(device_id):
                    self.log(f"✅ 设备已添加: {device_id}", "SUCCESS")
                else:
                    self.log(f"❌ 添加设备失败: {device_id}", "ERROR")

            # 添加任务完成回调（使用线程安全的包装器）
            def safe_task_callback(result):
                # 使用元类型系统调用主线程的方法
                QMetaObject.invokeMethod(self, "_on_task_completed_safe",
                                         Qt.QueuedConnection,
                                         Q_ARG(object, result))

            self.scheduler.add_task_completion_callback(safe_task_callback)

            # 添加设备状态变化回调（使用线程安全的包装器）
            def safe_device_callback(device_id, state, task_info=None):
                # 使用元类型系统调用主线程的方法
                QMetaObject.invokeMethod(self, "_on_device_status_changed_safe",
                                         Qt.QueuedConnection,
                                         Q_ARG(str, device_id),
                                         Q_ARG(object, state),
                                         Q_ARG(object, task_info))

            self.scheduler.add_device_status_callback(safe_device_callback)

            # 启动调度器（本地模式）
            if self.scheduler.start_local_mode():
                self.log(f"✅ 多线程调度器已启动，设备数: {len(device_list)}", "SUCCESS")
            else:
                self.log("❌ 多线程调度器启动失败", "ERROR")
                # 清理失败的调度器
                try:
                    self.scheduler.cleanup()
                except:
                    pass
                self.scheduler = None
                self.start_btn.setEnabled(True)
                return

            # 多线程调度器已启动
            self.scheduler_running = True
            self.log(f"📱 多线程调度器已就绪 - 设备数: {len(device_list)}", "SUCCESS")

            # 检查是否有扫码模拟器配置
            scan_emulators = [e for e in emulators if e.get('type') == 'scan' and e.get('enabled', False)]
            if scan_emulators:
                # 只使用第一个扫码模拟器
                scan_emu = scan_emulators[0]
                scan_device_id = scan_emu.get('adb_port', '')
                if ':' not in scan_device_id:
                    scan_device_id = f"127.0.0.1:{scan_device_id}"

                self.log(f"🔍 配置扫码专用模拟器: {scan_emu['name']} ({scan_device_id})", "INFO")
                self.log("📌 扫码模拟器不会处理寄养/放卡任务", "INFO")

                # 创建并启动扫码任务执行器，传入分组信息
                if SCAN_HANDLER_AVAILABLE:
                    self.scan_executor = ScanTaskExecutor(scan_device_id, group_key=selected_group_key)
                    self.scan_executor.status_update.connect(lambda msg: self.log(msg, "INFO"))
                    self.scan_executor.log_message.connect(self.log)
                    self.scan_executor.start()
                    if selected_group_key:
                        self.log(f"✅ 扫码任务执行器已启动: {scan_emu['name']} (分组: {selected_group_name})", "SUCCESS")
                    else:
                        self.log(f"✅ 扫码任务执行器已启动: {scan_emu['name']} (全部任务)", "SUCCESS")
                else:
                    self.log("⚠️ 扫码任务处理器模块不可用，跳过扫码任务", "WARNING")
            else:
                self.scan_executor = None
                self.log("未配置扫码模拟器，跳过扫码任务", "DEBUG")

            # 启动状态更新定时器
            self.start_status_timer()
            self.log("🚀 多设备多进程调度系统启动完成！", "SUCCESS")
            self.start_btn.setText("停止系统")
            self.stop_btn.setEnabled(True)  # 启用停止按钮
            self.statusBar().showMessage(f"系统运行中 - {len(device_list)}个设备")

        except Exception as e:
            self.log(f"启动系统异常: {e}", "ERROR")
            import traceback
            error_details = traceback.format_exc()
            self.log(f"错误详情:\n{error_details}", "ERROR")

            # 清理可能部分初始化的调度器
            if hasattr(self, 'scheduler') and self.scheduler:
                try:
                    self.scheduler.cleanup()
                except:
                    pass
                self.scheduler = None

            self.start_btn.setEnabled(True)
            QMessageBox.critical(self, "启动失败", f"系统启动失败: {e}\n\n请检查配置和日志获取更多信息。")

    def stop_system(self):
        """停止系统（只停止调度，不影响正在执行的任务）"""
        reply = QMessageBox.question(
            self,
            "确认",
            "确定要停止调度系统吗？\n\n注意：已分配的任务将继续执行完成。",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.log("正在停止调度系统...", "WARNING")
            self.stop_btn.setEnabled(False)

            try:
                # 检查当前运行的是哪种模式
                if hasattr(self, 'cloud_executor') and self.cloud_executor:
                    # 停止云端执行器（只停止获取新任务，不中断执行中的任务）
                    self.cloud_executor.paused = True  # 先暂停
                    self.cloud_executor.running = False  # 再停止
                    self.log("云端调度已停止（执行中的任务将继续完成）", "INFO")
                    # 注意：这里只停止调度，不立即清理资源，让任务继续执行
                    # 如果需要完全停止并清理，需要调用：
                    # self.cloud_executor.stop_execution()
                    # self.cloud_executor.wait()
                    # self.cloud_executor.deleteLater()
                    # self.cloud_executor = None

                elif self.scheduler and self.scheduler_running:
                    # 停止多线程调度器（只停止调度线程，不停止执行线程）
                    if hasattr(self.scheduler, 'running'):
                        self.scheduler.running = False  # 停止调度循环
                    self.log("本地调度已停止（执行中的任务将继续完成）", "INFO")

                    # 不立即清理资源，让任务继续执行
                    # self.scheduler = None
                else:
                    self.log("系统未在运行", "INFO")

                # 停止扫码任务执行器
                if hasattr(self, 'scan_executor') and self.scan_executor:
                    self.scan_executor.stop()
                    self.scan_executor.wait()  # 等待线程结束
                    self.scan_executor.deleteLater()  # 释放线程资源
                    self.log("扫码任务执行器已停止并清理", "INFO")
                    self.scan_executor = None

                # 通用停止处理
                self.scheduler_running = False

                self.log("系统已停止", "INFO")
                self.statusBar().showMessage("系统已停止")

            except Exception as e:
                self.log(f"停止系统异常: {e}", "ERROR")
                import traceback
                traceback.print_exc()

            finally:
                self.start_btn.setEnabled(True)
                self.start_btn.setText("启动系统")

    def on_cloud_status_update(self, status_message):
        """云端状态更新回调"""
        self.log(status_message, 'INFO')

    def on_cloud_task_update(self, task_instance):
        """云端任务更新回调"""
        if task_instance:
            self.log(f"正在执行任务: {task_instance.name} (ID: {task_instance.id})", "INFO")

    def toggle_cloud_mode(self):
        """切换云端模式"""
        enabled = self.cloud_check.isChecked()
        self.config.set('cloud.enabled', enabled)
        self.config.save_config()
        mode = "云端" if enabled else "本地"
        self.log(f"已切换到{mode}模式", "INFO")

    def show_cloud_config_dialog(self):
        """显示云端配置对话框"""
        dialog = CloudConfigDialog(self, self.config)
        if dialog.exec_() == QDialog.Accepted:
            batch_size = 25  # 硬编码为25，不从配置读取
            fetch_interval = self.config.get('cloud.fetch_interval', 60)
            self.log(f"云端配置已更新: 批量大小={batch_size}, 获取间隔={fetch_interval}秒", "INFO")

            # 如果云端执行器正在运行，更新其配置
            if hasattr(self, 'cloud_executor') and self.cloud_executor and self.cloud_executor.running:
                self.cloud_executor.set_batch_config(batch_size, fetch_interval)
                self.log("已应用新的云端配置到运行中的执行器", "INFO")

    # change_debug_level 函数已删除

    # change_launch_method 函数已删除

    def add_emulator(self):
        """添加模拟器"""
        # 检查登录模式
        config = self.config.load_config()
        login_mode = config.get('auth', {}).get('login_mode', 'cloud')

        # 本地模式下检查模拟器数量
        if login_mode == 'local':
            emulators = config.get('emulators', [])
            enabled_emulators = [e for e in emulators if e.get('enabled', True)]

            if len(emulators) >= 1:  # 如果已经有一个模拟器（不管是否启用）
                QMessageBox.warning(
                    self,
                    "本地模式限制",
                    "本地模式仅支持一个模拟器\n\n"
                    "如需使用多个模拟器，请退出并使用云端模式登录"
                )
                return

        dialog = EmulatorDialog(self, self.config)
        # 删除processEvents，避免卡死
        result = dialog.exec_()
        if result == QDialog.Accepted:
            data = dialog.get_data()
            emulators = self.config.get('emulators', [])
            emulators.append(data)
            self.config.set('emulators', emulators)
            self.config.save_config()
            self.load_emulator_list()
            self.log(f"添加模拟器: {data['name']}", "SUCCESS")

    def edit_emulator(self):
        """编辑模拟器"""
        row = self.emulator_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "提示", "请先选择要编辑的模拟器")
            return

        emu_id = int(self.emulator_table.item(row, 0).text())
        emulators = self.config.get('emulators', [])
        emu_data = next((e for e in emulators if e['id'] == emu_id), None)

        if emu_data:
            dialog = EmulatorDialog(self, self.config, emu_data)
            # 删除processEvents，避免卡死
            result = dialog.exec_()
            if result == QDialog.Accepted:
                data = dialog.get_data()

                # 检查登录模式和启用状态变更
                config = self.config.load_config()
                login_mode = config.get('auth', {}).get('login_mode', 'cloud')

                if login_mode == 'local':
                    # 如果是从禁用改为启用
                    if not emu_data.get('enabled', True) and data.get('enabled', True):
                        # 检查其他启用的模拟器数量
                        enabled_count = sum(1 for e in emulators
                                            if e['id'] != emu_id and e.get('enabled', True))
                        if enabled_count >= 1:
                            QMessageBox.warning(
                                self,
                                "本地模式限制",
                                "本地模式仅支持一个启用的模拟器\n\n"
                                "如需启用多个模拟器，请退出并使用云端模式登录"
                            )
                            return

                for i, e in enumerate(emulators):
                    if e['id'] == emu_id:
                        emulators[i] = data
                        break
                self.config.set('emulators', emulators)
                self.config.save_config()
                self.load_emulator_list()
                self.log(f"编辑模拟器: {data['name']}", "SUCCESS")

    def delete_emulator(self):
        """删除模拟器"""
        row = self.emulator_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "提示", "请先选择要删除的模拟器")
            return

        reply = QMessageBox.question(self, "确认", "确定要删除选中的模拟器吗？",
                                     QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            emu_id = int(self.emulator_table.item(row, 0).text())
            emulators = self.config.get('emulators', [])
            emulators = [e for e in emulators if e['id'] != emu_id]
            self.config.set('emulators', emulators)
            self.config.save_config()
            self.load_emulator_list()
            self.log(f"删除模拟器 ID: {emu_id}", "SUCCESS")

    def test_emulator(self):
        """测试所有模拟器连接"""
        emulators = self.config.get('emulators', [])
        if not emulators:
            QMessageBox.warning(self, "提示", "没有配置的模拟器")
            return

        self.log("开始测试所有模拟器连接...", "INFO")

        # 检查ADB模块是否可用
        if not ADB_AVAILABLE:
            QMessageBox.warning(self, "错误", "ADB模块未找到，无法进行连接测试")
            return

        # 优先从 multi_emulator_config.json 获取ADB路径
        # 使用配置管理器，它会自动从 multi_emulator_config.json 读取
        adb_path = self.config.get('general.adb_path', 'adb')
        if not adb_path:
            adb_path = 'adb'

        self.log(f"使用ADB路径: {adb_path} (从配置文件读取)", "INFO")

        # 在单独线程中执行测试，避免阻塞UI
        self.test_thread = TestEmulatorThread(emulators, adb_path, self)
        self.test_thread.log_signal.connect(self.handle_test_log)
        self.test_thread.result_signal.connect(self.handle_test_result)
        self.test_thread.start()

    def handle_test_log(self, message, level):
        """处理测试线程的日志"""
        self.log(message, level)

    def handle_test_result(self, results):
        """处理测试结果"""
        # 显示测试结果
        success_count = sum(1 for r in results if r['success'])
        fail_count = len(results) - success_count

        message = f"测试完成\n成功: {success_count}\n失败: {fail_count}\n\n"

        for result in results:
            status = "✅" if result['success'] else "❌"
            message += f"{status} {result['name']} ({result['port']})\n"
            if not result['success'] and result.get('error'):
                message += f"   错误: {result['error']}\n"

        QMessageBox.information(self, "测试结果", message)
        self.log(f"测试完成: 成功 {success_count}, 失败 {fail_count}", "INFO")

    def test_all_ipc_screenshots(self):
        """测试所有模拟器的IPC截图"""
        # 重复的测试代码已删除，以下是原始的 test_all_ipc_screenshots 函数
        emulators = self.config.get('emulators', [])
        if not emulators:
            QMessageBox.warning(self, "提示", "没有配置的模拟器")
            return

        # 筛选有IPC instance ID的模拟器
        ipc_emulators = [e for e in emulators if e.get('ipc_instance_id', '').strip()]
        if not ipc_emulators:
            QMessageBox.warning(self, "提示", "没有配置IPC Instance ID的模拟器\n请先编辑模拟器并设置Instance ID")
            return

        self.log(f"开始测试 {len(ipc_emulators)} 个模拟器的IPC截图...", "INFO")

        # 导入IPC模块
        try:
            from module.screenshot.nemu_ipc_wrapper import NemuIpcWrapper
        except ImportError:
            QMessageBox.warning(self, "错误", "IPC截图模块未找到")
            return

        # 从全局配置获取DLL路径
        dll_path = self.config.get('general.ipc_dll_path', '').strip()

        # 如果没有配置DLL路径，提示用户配置
        if not dll_path:
            QMessageBox.warning(self, "错误", "请先在设置中配置IPC DLL路径")
            return

        # 验证DLL文件存在
        if not os.path.exists(dll_path):
            QMessageBox.warning(self, "错误", f"DLL文件不存在: {dll_path}\n请在设置中重新配置")
            return

        # 严格使用配置文件中的nemu_folder路径，不进行自动纠错
        nemu_folder = self.config.get("general.nemu_folder", "").strip()

        if not nemu_folder:
            self.log("nemu_folder未配置，请在设置中配置MuMu安装路径", "ERROR")
            return

        self.log(f"使用配置的nemu_folder: {nemu_folder}", "INFO")

        self.log(f"使用MuMu目录: {nemu_folder}", "INFO")

        # 创建结果显示窗口
        result_dialog = QDialog(self)
        result_dialog.setWindowTitle("IPC截图测试结果")
        result_dialog.setModal(True)
        result_dialog.resize(800, 600)

        main_layout = QVBoxLayout()

        # 创建滚动区域
        scroll_area = QScrollArea()
        scroll_widget = QWidget()
        scroll_layout = QGridLayout()

        success_count = 0
        failed_emulators = []

        # 测试每个模拟器
        row = 0
        col = 0
        max_cols = 2  # 每行显示2个截图

        for emulator in ipc_emulators:
            name = emulator.get('name', '未命名')
            instance_id = emulator.get('ipc_instance_id', '')

            try:
                instance_id = int(instance_id)

                # 创建分组框
                group = QGroupBox(f"{name} (实例{instance_id})")
                group_layout = QVBoxLayout()

                # 直接使用NemuClient，因为我们有DLL路径
                from module.screenshot.nemu_ipc import NemuClient

                # 创建一个简单的logger
                class SimpleLogger:
                    def info(self, msg): print(f"[INFO] {msg}")

                    def error(self, msg): print(f"[ERROR] {msg}")

                    def warning(self, msg): print(f"[WARNING] {msg}")

                    def debug(self, msg): pass

                # 创建客户端
                logger = SimpleLogger()
                print(f"[DEBUG] 模拟器{name}: 尝试连接实例 {instance_id}")
                client = NemuClient(nemu_folder=nemu_folder, instance_id=instance_id, logger=logger)
                if hasattr(client, 'dll_path'):
                    client.dll_path = dll_path

                # 连接
                try:
                    client.connect()
                    print(f"[DEBUG] {name} 连接成功")
                except Exception as connect_error:
                    print(f"[DEBUG] {name} 连接失败: {connect_error}")
                    error_msg = f"无法连接到实例 {instance_id}"
                    error_msg += f"\n错误: {str(connect_error)}"
                    error_msg += f"\n\n请确保:\n1. 模拟器正在运行\n2. 实例ID正确(当前: {instance_id})"
                    raise Exception(error_msg)

                # 截图
                img = client.screenshot()
                if img is None:
                    raise Exception("截图失败")

                # 转换为QPixmap显示
                import cv2
                height, width = img.shape[:2]

                # 缩放到合适大小
                max_size = 300
                scale = max_size / max(width, height)
                new_width = int(width * scale)
                new_height = int(height * scale)
                img_small = cv2.resize(img, (new_width, new_height))

                # BGR转RGB
                img_rgb = cv2.cvtColor(img_small, cv2.COLOR_BGR2RGB).copy()

                # 转换为QImage - 使用copy确保数据被正确复制
                h, w, c = img_rgb.shape
                bytes_per_line = img_rgb.strides[0]
                q_image = QImage(img_rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)

                # 图片标签
                label = QLabel()
                label.setPixmap(QPixmap.fromImage(q_image.copy()))
                group_layout.addWidget(label)

                # 信息标签
                info_label = QLabel(f"分辨率: {width}x{height}\n状态: ✅ 成功")
                info_label.setStyleSheet("color: green;")
                group_layout.addWidget(info_label)

                group.setLayout(group_layout)
                scroll_layout.addWidget(group, row, col)

                # 清理
                client.disconnect()

                success_count += 1
                self.log(f"✅ {name} IPC截图成功", "SUCCESS")

            except Exception as e:
                # 创建错误显示
                group = QGroupBox(f"{name} (实例{instance_id})")
                group_layout = QVBoxLayout()

                # 错误信息
                error_label = QLabel(f"❌ 截图失败\n{str(e)}")
                error_label.setStyleSheet("color: red;")
                error_label.setWordWrap(True)
                group_layout.addWidget(error_label)

                group.setLayout(group_layout)
                scroll_layout.addWidget(group, row, col)

                failed_emulators.append(f"{name}: {str(e)}")
                self.log(f"❌ {name} IPC截图失败: {str(e)}", "ERROR")

            # 更新位置
            col += 1
            if col >= max_cols:
                col = 0
                row += 1

        scroll_widget.setLayout(scroll_layout)
        scroll_area.setWidget(scroll_widget)
        scroll_area.setWidgetResizable(True)

        main_layout.addWidget(scroll_area)

        # 添加汇总信息
        summary_label = QLabel(f"测试结果: {success_count}/{len(ipc_emulators)} 成功")
        if success_count == len(ipc_emulators):
            summary_label.setStyleSheet("color: green; font-weight: bold;")
        else:
            summary_label.setStyleSheet("color: orange; font-weight: bold;")
        main_layout.addWidget(summary_label)

        # 关闭按钮
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(result_dialog.close)
        main_layout.addWidget(close_btn)

        result_dialog.setLayout(main_layout)
        result_dialog.exec_()

        # 显示汇总
        if failed_emulators:
            self.log(f"IPC截图测试完成: {success_count}/{len(ipc_emulators)} 成功", "WARNING")
        else:
            self.log(f"IPC截图测试完成: 所有模拟器测试成功", "SUCCESS")

    def browse_ipc_dll(self):
        """浏览选择IPC DLL文件"""
        from PyQt5.QtWidgets import QFileDialog
        dll_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择external_renderer_ipc.dll文件",
            "C:\\",
            "DLL文件 (*.dll)"
        )
        if dll_path:
            # 更新输入框
            if "general.ipc_dll_path" in self.setting_widgets:
                self.setting_widgets["general.ipc_dll_path"].setText(dll_path)
            # 立即保存到配置
            self.config.set("general.ipc_dll_path", dll_path)
            self.config.save_config()
            self.log(f"IPC DLL路径已设置: {dll_path}", "SUCCESS")

    def browse_adb_path(self):
        """浏览选择ADB可执行文件"""
        from PyQt5.QtWidgets import QFileDialog
        current_path = self.setting_widgets.get("general.adb_path", QLineEdit()).text()
        if not current_path:
            current_path = r"C:\Program Files"

        adb_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择adb.exe文件",
            current_path,
            "可执行文件 (adb.exe);;所有文件 (*.*)"
        )
        if adb_path:
            self.setting_widgets["general.adb_path"].setText(adb_path)

    # save_allocation 函数已删除

    def save_all_settings(self):
        """保存所有设置"""
        try:
            for key, widget in self.setting_widgets.items():
                if isinstance(widget, QCheckBox):
                    value = "True" if widget.isChecked() else "False"
                elif isinstance(widget, QComboBox):
                    value = widget.currentText()
                elif isinstance(widget, QSpinBox):
                    value = widget.value()
                else:
                    value = widget.text()

                # 清理路径格式
                if key in ['general.adb_path', 'general.nemu_folder'] and value:
                    # 移除r'...'格式
                    if value.startswith("r'") and value.endswith("'"):
                        value = value[2:-1]
                    elif value.startswith("r\"") and value.endswith("\""):
                        value = value[2:-1]
                    elif value.startswith("'") and value.endswith("'"):
                        value = value[1:-1]
                    elif value.startswith('"') and value.endswith('"'):
                        value = value[1:-1]

                # 处理延迟设置的数值转换
                if key.startswith('delays.'):
                    try:
                        value = float(value)
                    except:
                        pass

                self.config.set(key, value)

            self.config.save_config()

            # 重置ErrorCodeManager以重新加载配置（确保GUI设置优先）
            try:
                from module.base.error_codes import reset_error_code_manager
                reset_error_code_manager()
            except Exception:
                pass

            # 同步登录信息地址到环境变量，供推送用户数据使用
            try:
                import os as _os
                _os.environ["LOGIN_DATA_ROOT"] = str(self.config.get('general.login_data_root', 'C:/data/logindata'))
            except Exception:
                pass
            self.log("所有设置已保存", "SUCCESS")
            QMessageBox.information(self, "成功", "所有设置已保存")
        except Exception as e:
            self.log(f"保存设置失败: {e}", "ERROR")
            QMessageBox.critical(self, "错误", f"保存设置失败: {e}")

    def refresh_tasks(self):
        """刷新任务列表"""
        self.log("刷新任务列表...", "INFO")
        # TODO: 实际刷新任务

    def clear_completed_tasks(self):
        """清空已完成任务"""
        reply = QMessageBox.question(self, "确认", "确定要清空所有已完成的任务吗？",
                                     QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            # TODO: 清空已完成任务
            self.log("已清空完成任务", "INFO")

    def clear_log(self):
        """清空日志"""
        self.log_text.clear()

    def write_log_to_file(self, timestamp, level, message):
        """将日志写入文件"""
        try:
            log_dir = "C:/data/logs"
            os.makedirs(log_dir, exist_ok=True)

            # 按日期创建日志文件
            from datetime import datetime
            date_str = datetime.now().strftime("%Y-%m-%d")
            log_file = os.path.join(log_dir, f"system_{date_str}.log")

            with open(log_file, 'a', encoding='utf-8') as f:
                f.write(f"[{timestamp}] [{level}] {message}\n")
        except Exception as e:
            print(f"写入日志文件失败: {e}")

    def log(self, message, level="INFO", emulator_id=None, emulator_name=None, task_type=None):
        """添加日志"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        context = {}

        if emulator_id is not None:
            context['emulator_id'] = emulator_id
        if emulator_name:
            context['emulator_name'] = emulator_name
        if task_type:
            context['task_type'] = task_type

        self.log_queue.put((timestamp, level, message, context))

    def append_log(self, timestamp, level, message, context=None):
        """添加日志到GUI显示（日志已由统一日志模块写入文件）"""
        if context is None:
            context = {}

        color_map = {
            'INFO': 'black',
            'SUCCESS': 'green',
            'WARNING': 'orange',
            'ERROR': 'red',
            'OCR': 'blue',  # OCR调试信息用蓝色
            'DEBUG': 'gray'
        }
        color = color_map.get(level, 'black')

        # 显示到界面
        display_message = message
        if context.get('emulator_name'):
            display_message = f"[{context['emulator_name']}] {message}"

        self.log_text.appendHtml(
            f'<span style="color: {color}">[{timestamp}] [{level}] {display_message}</span>'
        )

    # manual_jiyang_task 函数已删除
    # manual_fangka_task 函数已删除

    @pyqtSlot(object)
    def _on_task_completed_safe(self, result):
        """线程安全的任务完成回调（在主线程中执行）"""
        self.on_task_completed(result)

    def on_task_completed(self, result):
        """任务完成回调"""
        try:
            # 兼容两种格式：ProcessTaskInfo对象和字典
            if isinstance(result, dict):
                # MultiDeviceScheduler返回的是字典格式
                task_id = result.get('task_id', 'unknown')
                device_id = result.get('device_id', 'unknown')
                success = result.get('success', False)
                execution_time = result.get('execution_time', 0)
                error_message = result.get('error', None)
            else:
                # ProcessTaskInfo对象格式
                task_id = getattr(result, 'task_id', 'unknown')
                device_id = getattr(result, 'device_id', 'unknown')
                state = getattr(result, 'state', None)
                error_message = getattr(result, 'error_message', None)

                # 判断任务是否成功
                from module.scheduler.multi_process_scheduler import ProcessTaskState
                success = state == ProcessTaskState.COMPLETED

                # 计算执行时间
                start_time = getattr(result, 'start_time', 0)
                end_time = getattr(result, 'end_time', 0)
                execution_time = end_time - start_time if start_time and end_time else 0

            if success:
                self.log(f"任务完成: {task_id} 在设备 {device_id} - 耗时: {execution_time:.1f}秒",
                         "SUCCESS", task_type="任务完成")

                # 显示系统托盘通知（成功）
                self.show_notification(
                    "任务完成",
                    f"{task_id} 在设备 {device_id} 执行成功\n耗时: {execution_time:.1f}秒",
                    QSystemTrayIcon.Information
                )

                # 成功不发送邮件通知

                # 获取额外信息
                if isinstance(result, dict) and 'additional_data' in result:
                    additional_data = result['additional_data']
                    if additional_data and 'activated_hours' in additional_data:
                        hours = additional_data['activated_hours']
                        self.log(f"放卡任务激活成功: {hours}小时", "SUCCESS", task_type="放卡")
            else:
                error_msg = error_message or '未知错误'
                is_skipped = result.get('skipped', False) if isinstance(result, dict) else False

                # 检查是否是跳过时间段的情况
                if is_skipped and error_msg == '在跳过时间段内':
                    self.log(f"⏭️ 跳过任务: {task_id} 在设备 {device_id} - 在跳过时间段内，已设置时间到边界时间",
                             "INFO", task_type="跳过执行")
                else:
                    self.log(f"任务失败: {task_id} 在设备 {device_id} - 错误: {error_msg}",
                             "ERROR", task_type="任务失败")

                    # 显示系统托盘通知（失败）
                    if self.config.get('general.notify_failure', 'True') == 'True':
                        self.show_notification(
                            "任务失败",
                            f"{task_id} 在设备 {device_id} 执行失败\n错误: {error_msg}",
                            QSystemTrayIcon.Warning
                        )

                    # 发送邮件通知（失败）
                    if self.config.get('general.email_notification', 'False') == 'True' and \
                            self.config.get('general.notify_failure', 'True') == 'True':
                        self._send_email_notification(
                            "任务执行失败",
                            f"任务 {task_id} 在设备 {device_id} 执行失败",
                            {
                                'id': task_id,
                                'device': device_id,
                                'result': '失败',
                                'error': error_msg
                            }
                        )
            # 任务完成后更新任务队列显示
            QTimer.singleShot(0, self.update_task_queue_display)

        except Exception as e:
            self.log(f"处理任务完成回调异常: {e}", "ERROR")

    @pyqtSlot(str, object, object)
    def _on_device_status_changed_safe(self, device_id, state, task_info):
        """线程安全的设备状态变化回调（在主线程中执行）"""
        self.on_device_status_changed(device_id, state, task_info)

    def on_device_status_changed(self, device_id, state, task_info=None):
        """设备状态变化回调"""
        try:
            # 更新模拟器状态显示
            status_info = {
                'status': state.value,
                'last_update': datetime.now()
            }

            # 如果有任务信息，添加到状态中
            if task_info:
                # 优先使用detail_id，如果没有则使用task_id
                task_id_display = task_info.get('detail_id', task_info.get('task_id', '?'))
                task_name = task_info.get('task_name', '未知')
                task_type = task_info.get('task_type', 'unknown')
                # 转换任务类型为中文
                task_type_cn = '寄养' if task_type == 'foster' else '放卡' if task_type == 'card' else task_type
                task_display = f"ID{task_id_display}-{task_name} {task_type_cn}"
                status_info['current_task'] = task_display
                self.log(f"设备状态变化: {device_id} -> {state.value} (任务: {task_display})", "INFO")
            elif state.value in ["IDLE", "空闲"]:
                status_info['current_task'] = '无'
                self.log(f"设备状态变化: {device_id} -> {state.value} (当前任务: 无)", "INFO")
            else:
                # 保持之前的任务信息（如果有的话）
                old_status = self.emulator_status.get(device_id, {})
                status_info['current_task'] = old_status.get('current_task', '无')
                self.log(f"设备状态变化: {device_id} -> {state.value}", "INFO")

            self.emulator_status[device_id] = status_info

            # 强制刷新显示 - 使用QTimer确保在主线程中执行
            QTimer.singleShot(0, self.update_status_display)
            # 同时更新任务队列显示
            QTimer.singleShot(0, self.update_task_queue_display)

        except Exception as e:
            self.log(f"处理设备状态回调异常: {e}", "ERROR")

    def view_log_files(self):
        """查看日志文件"""
        files = self.log_manager.get_log_files()

        if not files:
            QMessageBox.information(self, "提示", "没有找到日志文件")
            return

        # 创建日志文件查看对话框
        dialog = QDialog(self)
        dialog.setWindowTitle("日志文件管理")
        dialog.resize(800, 600)

        layout = QVBoxLayout()

        # 文件列表
        file_table = QTableWidget()
        file_table.setColumnCount(4)
        file_table.setHorizontalHeaderLabels(["文件名", "类型", "大小", "修改时间"])
        file_table.setRowCount(len(files))

        for i, file_info in enumerate(files):
            file_table.setItem(i, 0, QTableWidgetItem(file_info['name']))

            # 判断文件类型
            if 'system_' in file_info['name']:
                file_type = '系统日志'
            elif 'emulator_' in file_info['name']:
                file_type = '模拟器日志'
            elif 'task_' in file_info['name']:
                file_type = '任务日志'
            else:
                file_type = '其他'

            file_table.setItem(i, 1, QTableWidgetItem(file_type))
            file_table.setItem(i, 2, QTableWidgetItem(f"{file_info['size']} bytes"))
            file_table.setItem(i, 3, QTableWidgetItem(file_info['modified'].strftime("%Y-%m-%d %H:%M:%S")))

        file_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(file_table)

        # 按钮
        button_layout = QHBoxLayout()

        open_btn = QPushButton("打开文件")

        def open_selected_file():
            row = file_table.currentRow()
            if row >= 0:
                file_path = files[row]['path']
                import subprocess
                try:
                    subprocess.run(['notepad.exe', file_path])
                except:
                    QMessageBox.warning(dialog, "错误", "无法打开文件")

        open_btn.clicked.connect(open_selected_file)
        button_layout.addWidget(open_btn)

        open_dir_btn = QPushButton("打开日志目录")

        def open_log_directory():
            import subprocess
            try:
                subprocess.run(['explorer', self.log_manager.log_dir])
            except:
                QMessageBox.warning(dialog, "错误", "无法打开目录")

        open_dir_btn.clicked.connect(open_log_directory)
        button_layout.addWidget(open_dir_btn)

        button_layout.addStretch()

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.close)
        button_layout.addWidget(close_btn)

        layout.addLayout(button_layout)

        dialog.setLayout(layout)
        dialog.exec_()

    def browse_nemu_folder(self):
        """浏览MuMu安装目录"""
        current_path = self.setting_widgets.get("general.nemu_folder", QLineEdit()).text()
        if not current_path:
            current_path = r"C:\Program Files\Netease"

        folder = QFileDialog.getExistingDirectory(
            self, "选择MuMu Player 12安装目录", current_path
        )
        if folder:
            self.setting_widgets["general.nemu_folder"].setText(folder)

    def browse_login_data_root(self):
        """浏览登录信息地址根目录"""
        current_path = self.setting_widgets.get("general.login_data_root", QLineEdit()).text()
        if not current_path:
            current_path = r"C:\data\logindata"

        folder = QFileDialog.getExistingDirectory(self, "选择登录信息根目录", current_path)
        if folder:
            self.setting_widgets["general.login_data_root"].setText(folder)

    def diagnose_nemu_config(self):
        """诊断MuMu配置"""
        from diagnose_nemu_ipc import (
            find_mumu_installations, check_dll_files, test_dll_loading,
            check_mumu_processes, check_adb_connection
        )

        # 创建诊断对话框
        dialog = QDialog(self)
        dialog.setWindowTitle("MuMu IPC 诊断报告")
        dialog.setModal(True)
        dialog.resize(800, 600)

        layout = QVBoxLayout()

        # 诊断结果显示
        result_text = QPlainTextEdit()
        result_text.setReadOnly(True)
        result_text.setFont(QFont("Consolas", 10))
        layout.addWidget(result_text)

        # 按钮
        button_layout = QHBoxLayout()

        refresh_btn = QPushButton("重新诊断")

        def run_diagnosis():
            result_text.clear()
            result_text.appendPlainText("=" * 50)
            result_text.appendPlainText(" MuMu Player 12 IPC 连接诊断报告")
            result_text.appendPlainText("=" * 50)

            try:
                # 1. 查找MuMu安装目录
                result_text.appendPlainText("\n1. 查找 MuMu 安装目录:")
                install_paths = find_mumu_installations()
                if install_paths:
                    for path in install_paths:
                        result_text.appendPlainText(f"   [OK] 找到: {path}")
                else:
                    result_text.appendPlainText("   [ERROR] 未找到MuMu安装目录")

                # 2. 检查DLL文件
                result_text.appendPlainText("\n2. 检查 IPC DLL 文件:")
                dll_paths = check_dll_files(install_paths)
                if dll_paths:
                    for dll in dll_paths:
                        result_text.appendPlainText(f"   [OK] 找到: {dll}")
                else:
                    result_text.appendPlainText("   [ERROR] 未找到可用的DLL文件")

                # 3. 测试DLL加载
                result_text.appendPlainText("\n3. 测试 DLL 加载:")
                loadable_dlls = test_dll_loading(dll_paths)
                if loadable_dlls:
                    for dll in loadable_dlls:
                        result_text.appendPlainText(f"   [OK] 可加载: {dll}")
                        # 自动填充配置
                        if hasattr(self, 'setting_widgets') and "general.nemu_folder" in self.setting_widgets:
                            suggested_folder = dll.split("\\shell\\sdk\\")[0] if "\\shell\\sdk\\" in dll else \
                                dll.split("\\nx_device\\")[0] if "\\nx_device\\" in dll else \
                                    dll.split("\\nx_main\\")[0] if "\\nx_main\\" in dll else ""
                            if suggested_folder:
                                self.setting_widgets["general.nemu_folder"].setText(suggested_folder)
                                result_text.appendPlainText(f"   [SUGGEST] 建议设置MuMu目录为: {suggested_folder}")
                else:
                    result_text.appendPlainText("   [ERROR] 没有可加载的DLL")

                # 4. 检查进程
                result_text.appendPlainText("\n4. 检查 MuMu 进程:")
                # 这里简化检查，避免导入错误
                try:
                    import subprocess
                    result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq NemuPlayer.exe'],
                                            capture_output=True, text=True, encoding='gbk')
                    if 'NemuPlayer.exe' in result.stdout:
                        result_text.appendPlainText("   [OK] MuMu主进程正在运行")
                    else:
                        result_text.appendPlainText("   [ERROR] MuMu主进程未运行")
                except:
                    result_text.appendPlainText("   [WARNING] 无法检查进程状态")

                # 5. 检查ADB连接
                result_text.appendPlainText("\n5. 检查 ADB 连接:")
                try:
                    import subprocess
                    result = subprocess.run(['adb', 'devices'], capture_output=True, text=True)
                    if '127.0.0.1:16416' in result.stdout:
                        result_text.appendPlainText("   [OK] 找到 MuMu 设备连接 (127.0.0.1:16416)")
                    else:
                        result_text.appendPlainText("   [ERROR] 未找到 MuMu 设备连接")
                except:
                    result_text.appendPlainText("   [ERROR] ADB命令未找到或执行失败")

                # 6. 修复建议
                result_text.appendPlainText("\n" + "=" * 50)
                result_text.appendPlainText(" 修复建议")
                result_text.appendPlainText("=" * 50)

                if not install_paths:
                    result_text.appendPlainText("[ERROR] 未找到 MuMu Player 12")
                    result_text.appendPlainText("   建议: 安装 MuMu Player 12，版本需 >= 3.8.13")
                elif not loadable_dlls:
                    result_text.appendPlainText("[ERROR] IPC功能不可用")
                    result_text.appendPlainText("   建议: 升级 MuMu Player 12 到最新版本")
                else:
                    result_text.appendPlainText("[OK] 配置检查通过！")
                    result_text.appendPlainText("   建议保存设置并重启应用")

            except Exception as e:
                result_text.appendPlainText(f"\n诊断过程中出现错误: {str(e)}")

        refresh_btn.clicked.connect(run_diagnosis)
        button_layout.addWidget(refresh_btn)

        button_layout.addStretch()

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.close)
        button_layout.addWidget(close_btn)

        layout.addLayout(button_layout)
        dialog.setLayout(layout)

        # 自动运行诊断
        run_diagnosis()

        dialog.exec_()

    def test_screenshot_methods(self):
        """测试不同截图方式的性能和效果"""
        # 创建测试结果对话框
        dialog = QDialog(self)
        dialog.setWindowTitle("截图方式测试")
        dialog.setModal(True)
        dialog.resize(1000, 700)

        layout = QVBoxLayout()

        # 设备选择
        device_group = QGroupBox("选择测试设备")
        device_layout = QHBoxLayout()

        device_combo = QComboBox()
        emulators = self.config.get('emulators', [])
        for emu in emulators:
            if emu.get('enabled', False):
                device_combo.addItem(f"{emu['name']} ({emu['adb_port']})", emu['adb_port'])

        device_layout.addWidget(QLabel("测试设备:"))
        device_layout.addWidget(device_combo)
        device_layout.addStretch()
        device_group.setLayout(device_layout)
        layout.addWidget(device_group)

        # 添加区域截图测试选项
        area_group = QGroupBox("区域截图测试（可选）")
        area_layout = QHBoxLayout()

        self.area_test_check = QCheckBox("测试指定区域截图")
        self.area_test_check.setChecked(False)
        area_layout.addWidget(self.area_test_check)

        area_layout.addWidget(QLabel("区域坐标:"))

        # 左上角X
        area_layout.addWidget(QLabel("X1:"))
        self.area_x1_spin = QSpinBox()
        self.area_x1_spin.setRange(0, 9999)
        self.area_x1_spin.setValue(697)  # 默认使用放卡OCR区域
        self.area_x1_spin.setEnabled(False)
        area_layout.addWidget(self.area_x1_spin)

        # 左上角Y
        area_layout.addWidget(QLabel("Y1:"))
        self.area_y1_spin = QSpinBox()
        self.area_y1_spin.setRange(0, 9999)
        self.area_y1_spin.setValue(196)
        self.area_y1_spin.setEnabled(False)
        area_layout.addWidget(self.area_y1_spin)

        # 右下角X
        area_layout.addWidget(QLabel("X2:"))
        self.area_x2_spin = QSpinBox()
        self.area_x2_spin.setRange(0, 9999)
        self.area_x2_spin.setValue(764)
        self.area_x2_spin.setEnabled(False)
        area_layout.addWidget(self.area_x2_spin)

        # 右下角Y
        area_layout.addWidget(QLabel("Y2:"))
        self.area_y2_spin = QSpinBox()
        self.area_y2_spin.setRange(0, 9999)
        self.area_y2_spin.setValue(220)
        self.area_y2_spin.setEnabled(False)
        area_layout.addWidget(self.area_y2_spin)

        # 预设按钮
        preset_btn = QPushButton("使用放卡OCR区域")
        preset_btn.setEnabled(False)

        def use_fangka_preset():
            self.area_x1_spin.setValue(697)
            self.area_y1_spin.setValue(196)
            self.area_x2_spin.setValue(764)
            self.area_y2_spin.setValue(220)

        preset_btn.clicked.connect(use_fangka_preset)
        area_layout.addWidget(preset_btn)

        # 启用/禁用区域输入
        def toggle_area_inputs(checked):
            self.area_x1_spin.setEnabled(checked)
            self.area_y1_spin.setEnabled(checked)
            self.area_x2_spin.setEnabled(checked)
            self.area_y2_spin.setEnabled(checked)
            preset_btn.setEnabled(checked)

        self.area_test_check.toggled.connect(toggle_area_inputs)

        area_layout.addStretch()
        area_group.setLayout(area_layout)
        layout.addWidget(area_group)

        # 结果显示区域
        result_group = QGroupBox("测试结果")
        result_layout = QGridLayout()

        # ADB截图结果
        adb_label = QLabel("ADB截图")
        adb_label.setAlignment(Qt.AlignCenter)
        adb_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        result_layout.addWidget(adb_label, 0, 0)

        self.adb_image_label = QLabel()
        self.adb_image_label.setMinimumSize(400, 300)
        self.adb_image_label.setMaximumSize(400, 300)
        self.adb_image_label.setScaledContents(True)
        self.adb_image_label.setStyleSheet("border: 1px solid #ccc;")
        self.adb_image_label.setAlignment(Qt.AlignCenter)
        self.adb_image_label.setText("ADB截图将显示在这里")
        result_layout.addWidget(self.adb_image_label, 1, 0)

        self.adb_time_label = QLabel("耗时: -")
        self.adb_time_label.setAlignment(Qt.AlignCenter)
        result_layout.addWidget(self.adb_time_label, 2, 0)

        self.adb_status_label = QLabel("状态: 未测试")
        self.adb_status_label.setAlignment(Qt.AlignCenter)
        result_layout.addWidget(self.adb_status_label, 3, 0)

        # IPC截图结果
        ipc_label = QLabel("IPC截图")
        ipc_label.setAlignment(Qt.AlignCenter)
        ipc_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        result_layout.addWidget(ipc_label, 0, 1)

        self.ipc_image_label = QLabel()
        self.ipc_image_label.setMinimumSize(400, 300)
        self.ipc_image_label.setMaximumSize(400, 300)
        self.ipc_image_label.setScaledContents(True)
        self.ipc_image_label.setStyleSheet("border: 1px solid #ccc;")
        self.ipc_image_label.setAlignment(Qt.AlignCenter)
        self.ipc_image_label.setText("IPC截图将显示在这里")
        result_layout.addWidget(self.ipc_image_label, 1, 1)

        self.ipc_time_label = QLabel("耗时: -")
        self.ipc_time_label.setAlignment(Qt.AlignCenter)
        result_layout.addWidget(self.ipc_time_label, 2, 1)

        self.ipc_status_label = QLabel("状态: 未测试")
        self.ipc_status_label.setAlignment(Qt.AlignCenter)
        result_layout.addWidget(self.ipc_status_label, 3, 1)

        result_group.setLayout(result_layout)
        layout.addWidget(result_group)

        # 统计信息
        stats_group = QGroupBox("性能对比")
        stats_layout = QFormLayout()

        self.stats_text = QPlainTextEdit()
        self.stats_text.setReadOnly(True)
        self.stats_text.setMaximumHeight(100)
        stats_layout.addRow(self.stats_text)

        stats_group.setLayout(stats_layout)
        layout.addWidget(stats_group)

        # 按钮
        button_layout = QHBoxLayout()

        test_btn = QPushButton("开始测试")

        def run_test():
            """执行截图测试"""
            if device_combo.count() == 0:
                QMessageBox.warning(dialog, "警告", "没有可用的设备")
                return

            device_port = device_combo.currentData()
            device_id = f"127.0.0.1:{device_port}" if ':' not in str(device_port) else device_port

            self.log(f"开始测试截图方式，设备: {device_id}", "INFO")

            # 重置显示
            self.adb_image_label.setText("测试中...")
            self.ipc_image_label.setText("测试中...")
            self.adb_time_label.setText("耗时: 测试中...")
            self.ipc_time_label.setText("耗时: 测试中...")
            self.adb_status_label.setText("状态: 测试中...")
            self.ipc_status_label.setText("状态: 测试中...")
            self.stats_text.clear()

            # 删除processEvents，避免卡死

            import time
            import cv2
            import numpy as np

            # 测试ADB截图
            adb_success = False
            adb_time = 0
            adb_image = None
            try:
                from module.base.method.adb import screenshot as adb_screenshot
                from module.base.method.adb import set_current_adb_device

                # 设置当前设备
                set_current_adb_device(device_id)

                # 检查是否测试区域截图
                if self.area_test_check.isChecked():
                    # 测试区域截图
                    from module.base.method.adb import screenshot_area
                    x1 = self.area_x1_spin.value()
                    y1 = self.area_y1_spin.value()
                    x2 = self.area_x2_spin.value()
                    y2 = self.area_y2_spin.value()

                    self.log(f"测试区域截图: ({x1},{y1}) - ({x2},{y2})", "INFO")

                    # 多次测试取平均值
                    test_count = 3
                    total_time = 0
                    for i in range(test_count):
                        start_time = time.time()
                        adb_image = screenshot_area((x1, y1, x2, y2), device_id=device_id)
                        elapsed = time.time() - start_time
                        total_time += elapsed
                        self.log(f"ADB区域截图测试 {i + 1}/{test_count}: {elapsed * 1000:.1f}ms", "INFO")

                    adb_time = (total_time / test_count) * 1000  # 转换为毫秒

                    if adb_image is not None:
                        adb_success = True
                        # 转换为QPixmap显示 - 保持RGB图像引用，避免内存访问错误
                        height, width = adb_image.shape[:2]
                        rgb_image = cv2.cvtColor(adb_image, cv2.COLOR_BGR2RGB).copy()
                        bytes_per_line = rgb_image.strides[0]
                        q_image = QImage(rgb_image.data, width, height, bytes_per_line, QImage.Format_RGB888)
                        pixmap = QPixmap.fromImage(q_image.copy())
                        self.adb_image_label.setPixmap(pixmap)
                        self.adb_time_label.setText(f"耗时: {adb_time:.1f}ms")
                        self.adb_status_label.setText(f"状态: ✅ 区域成功 ({width}x{height})")
                        self.adb_status_label.setStyleSheet("color: green;")
                    else:
                        raise Exception("ADB区域截图返回空")
                else:
                    # 测试全屏截图
                    # 多次测试取平均值
                    test_count = 3
                    total_time = 0
                    for i in range(test_count):
                        start_time = time.time()
                        adb_image = adb_screenshot(force_new=True, device_id=device_id)
                        elapsed = time.time() - start_time
                        total_time += elapsed
                        self.log(f"ADB截图测试 {i + 1}/{test_count}: {elapsed * 1000:.1f}ms", "INFO")

                    adb_time = (total_time / test_count) * 1000  # 转换为毫秒

                    if adb_image is not None:
                        adb_success = True
                        # 转换为QPixmap显示 - 保持RGB图像引用，避免内存访问错误
                        height, width = adb_image.shape[:2]
                        rgb_image = cv2.cvtColor(adb_image, cv2.COLOR_BGR2RGB).copy()
                        bytes_per_line = rgb_image.strides[0]
                        q_image = QImage(rgb_image.data, width, height, bytes_per_line, QImage.Format_RGB888)
                        pixmap = QPixmap.fromImage(q_image.copy())
                        self.adb_image_label.setPixmap(pixmap)
                        self.adb_time_label.setText(f"耗时: {adb_time:.1f}ms")
                        self.adb_status_label.setText(f"状态: ✅ 成功 ({width}x{height})")
                        self.adb_status_label.setStyleSheet("color: green;")
                    else:
                        raise Exception("ADB截图返回空")

            except Exception as e:
                self.adb_image_label.setText(f"ADB截图失败\n{str(e)}")
                self.adb_time_label.setText("耗时: -")
                self.adb_status_label.setText(f"状态: ❌ 失败")
                self.adb_status_label.setStyleSheet("color: red;")
                self.log(f"ADB截图失败: {e}", "ERROR")

            # 测试IPC截图
            ipc_success = False
            ipc_time = 0
            ipc_image = None
            try:
                # 检查IPC配置
                ipc_dll_path = self.config.get('general.ipc_dll_path', '')
                if not ipc_dll_path or not os.path.exists(ipc_dll_path):
                    raise Exception("IPC DLL路径未配置或文件不存在")

                # 获取对应设备的IPC实例ID
                ipc_instance_id = None
                for emu in emulators:
                    if str(emu.get('adb_port')) == str(device_port):
                        ipc_instance_id = emu.get('ipc_instance_id')
                        break

                if not ipc_instance_id:
                    raise Exception("该设备未配置IPC实例ID")

                from module.screenshot.nemu_ipc import NemuClient

                # 创建简单的logger代理
                class SimpleLogger:
                    def info(self, msg):
                        print(f"[INFO] {msg}")

                    def error(self, msg):
                        print(f"[ERROR] {msg}")

                    def warning(self, msg):
                        print(f"[WARNING] {msg}")

                    def debug(self, msg):
                        print(f"[DEBUG] {msg}")

                # 创建IPC客户端
                # 严格使用配置文件中的路径
                nemu_folder = self.config.get('general.nemu_folder', '')
                if not nemu_folder:
                    self.log("nemu_folder未配置", "ERROR")
                    self.ipc_test_result.setText("错误：MuMu安装路径未配置")
                    return

                simple_logger = SimpleLogger()
                client = NemuClient(nemu_folder=nemu_folder,
                                    instance_id=int(ipc_instance_id),
                                    logger=simple_logger)
                if hasattr(client, 'dll_path'):
                    client.dll_path = ipc_dll_path

                # 连接
                client.connect()

                # 检查是否测试区域截图
                if self.area_test_check.isChecked():
                    # 测试区域截图
                    x1 = self.area_x1_spin.value()
                    y1 = self.area_y1_spin.value()
                    x2 = self.area_x2_spin.value()
                    y2 = self.area_y2_spin.value()

                    self.log(f"测试IPC区域截图: ({x1},{y1}) - ({x2},{y2})", "INFO")

                    # 多次测试取平均值
                    test_count = 3
                    total_time = 0
                    for i in range(test_count):
                        start_time = time.time()
                        # 先获取全屏截图，然后裁剪区域
                        full_image = client.screenshot()
                        if full_image is not None:
                            # 裁剪指定区域
                            ipc_image = full_image[y1:y2, x1:x2]
                        else:
                            ipc_image = None
                        elapsed = time.time() - start_time
                        total_time += elapsed
                        self.log(f"IPC区域截图测试 {i + 1}/{test_count}: {elapsed * 1000:.1f}ms", "INFO")

                    ipc_time = (total_time / test_count) * 1000  # 转换为毫秒

                    # 断开连接
                    client.disconnect()

                    if ipc_image is not None:
                        ipc_success = True
                        # 转换为QPixmap显示 - 保持RGB图像引用，避免内存访问错误
                        height, width = ipc_image.shape[:2]
                        rgb_image = cv2.cvtColor(ipc_image, cv2.COLOR_BGR2RGB).copy()
                        bytes_per_line = rgb_image.strides[0]
                        q_image = QImage(rgb_image.data, width, height, bytes_per_line, QImage.Format_RGB888)
                        pixmap = QPixmap.fromImage(q_image.copy())
                        self.ipc_image_label.setPixmap(pixmap)
                        self.ipc_time_label.setText(f"耗时: {ipc_time:.1f}ms")
                        self.ipc_status_label.setText(f"状态: ✅ 区域成功 ({width}x{height})")
                        self.ipc_status_label.setStyleSheet("color: green;")
                    else:
                        raise Exception("IPC区域截图返回空")
                else:
                    # 测试全屏截图
                    # 多次测试取平均值
                    test_count = 3
                    total_time = 0
                    for i in range(test_count):
                        start_time = time.time()
                        ipc_image = client.screenshot()
                        elapsed = time.time() - start_time
                        total_time += elapsed
                        self.log(f"IPC截图测试 {i + 1}/{test_count}: {elapsed * 1000:.1f}ms", "INFO")

                    ipc_time = (total_time / test_count) * 1000  # 转换为毫秒

                    # 断开连接
                    client.disconnect()

                    if ipc_image is not None:
                        ipc_success = True
                        # 转换为QPixmap显示 - 保持RGB图像引用，避免内存访问错误
                        height, width = ipc_image.shape[:2]
                        rgb_image = cv2.cvtColor(ipc_image, cv2.COLOR_BGR2RGB).copy()
                        bytes_per_line = rgb_image.strides[0]
                        q_image = QImage(rgb_image.data, width, height, bytes_per_line, QImage.Format_RGB888)
                        pixmap = QPixmap.fromImage(q_image.copy())
                        self.ipc_image_label.setPixmap(pixmap)
                        self.ipc_time_label.setText(f"耗时: {ipc_time:.1f}ms")
                        self.ipc_status_label.setText(f"状态: ✅ 成功 ({width}x{height})")
                        self.ipc_status_label.setStyleSheet("color: green;")
                    else:
                        raise Exception("IPC截图返回空")

            except Exception as e:
                self.ipc_image_label.setText(f"IPC截图失败\n{str(e)}")
                self.ipc_time_label.setText("耗时: -")
                self.ipc_status_label.setText(f"状态: ❌ 失败")
                self.ipc_status_label.setStyleSheet("color: red;")
                self.log(f"IPC截图失败: {e}", "ERROR")

            # 生成对比统计
            stats = []
            test_type = "区域截图" if self.area_test_check.isChecked() else "全屏截图"
            stats.append(f"📊 测试类型: {test_type}")

            if self.area_test_check.isChecked():
                x1, y1 = self.area_x1_spin.value(), self.area_y1_spin.value()
                x2, y2 = self.area_x2_spin.value(), self.area_y2_spin.value()
                stats.append(f"📐 区域大小: {x2 - x1}x{y2 - y1} 像素")
                stats.append(f"📍 区域坐标: ({x1},{y1}) - ({x2},{y2})")

            if adb_success and ipc_success:
                speed_ratio = adb_time / ipc_time if ipc_time > 0 else 0
                faster_method = "IPC" if ipc_time < adb_time else "ADB"
                speed_diff = abs(adb_time - ipc_time)

                stats.append(f"🏆 更快的方式: {faster_method}")
                stats.append(f"⚡ 速度提升: {speed_ratio:.2f}倍 (快{speed_diff:.1f}ms)")
                stats.append(f"📊 ADB平均耗时: {adb_time:.1f}ms")
                stats.append(f"📊 IPC平均耗时: {ipc_time:.1f}ms")

                # 建议
                if ipc_time < adb_time * 0.5:  # IPC快50%以上
                    stats.append(f"💡 建议: 使用IPC截图，性能提升显著")
                elif adb_time < ipc_time * 0.5:  # ADB快50%以上
                    stats.append(f"💡 建议: 使用ADB截图，性能更好")
                else:
                    stats.append(f"💡 建议: 两种方式性能相近，可根据稳定性选择")
            elif adb_success:
                stats.append("✅ ADB截图可用")
                stats.append("❌ IPC截图不可用")
                stats.append("💡 建议: 使用ADB截图")
            elif ipc_success:
                stats.append("❌ ADB截图不可用")
                stats.append("✅ IPC截图可用")
                stats.append("💡 建议: 使用IPC截图")
            else:
                stats.append("❌ 两种截图方式都不可用")
                stats.append("💡 请检查配置和设备连接")

            self.stats_text.setPlainText("\n".join(stats))
            self.log("截图测试完成", "SUCCESS")

        test_btn.clicked.connect(run_test)
        button_layout.addWidget(test_btn)

        button_layout.addStretch()

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.close)
        button_layout.addWidget(close_btn)

        layout.addLayout(button_layout)
        dialog.setLayout(layout)
        dialog.exec_()

    def closeEvent(self, event):
        """关闭事件 - 确保所有线程正确退出"""
        reply = QMessageBox.question(
            self, "确认", "确定要退出系统吗？",
            QMessageBox.Yes | QMessageBox.No
        )

        if reply == QMessageBox.Yes:
            self.log("正在关闭系统...", "WARNING")

            # 1. 首先设置停止标志，通知所有线程准备退出
            self._stop_all_threads = True

            # 2. 停止云端执行器
            if hasattr(self, 'cloud_executor') and self.cloud_executor:
                try:
                    self.cloud_executor.stop_execution()
                    self.cloud_executor.wait(2000)  # 给予更多时间完成日志写入
                    if self.cloud_executor.isRunning():
                        self.cloud_executor.terminate()  # 强制终止
                        self.cloud_executor.wait(500)
                    self.cloud_executor.deleteLater()  # 释放线程资源
                except:
                    pass

            # 3. 停止本地调度器
            if hasattr(self, 'scheduler') and self.scheduler:
                try:
                    self.scheduler.cleanup()
                except:
                    pass

            # 4. 停止所有设备执行器
            if hasattr(self, 'device_executors'):
                for device_id, executor in self.device_executors.items():
                    try:
                        executor.stop_execution()
                        executor.wait(2000)  # 给予更多时间
                        if executor.isRunning():
                            executor.terminate()
                            executor.wait(500)
                        executor.deleteLater()  # 释放线程资源
                    except:
                        pass
            
            # 4.5 停止扫码执行器
            if hasattr(self, 'scan_executor') and self.scan_executor:
                try:
                    self.scan_executor.stop()
                    self.scan_executor.wait(2000)
                    if self.scan_executor.isRunning():
                        self.scan_executor.terminate()
                        self.scan_executor.wait(500)
                    self.scan_executor.deleteLater()  # 释放线程资源
                except:
                    pass

            # 5. 停止工作线程
            if hasattr(self, 'worker_threads'):
                for thread in self.worker_threads.values():
                    try:
                        thread.stop()
                        thread.wait(2000)
                        if thread.isRunning():
                            thread.terminate()
                            thread.wait(500)
                    except:
                        pass

            # 6. 停止日志线程（倒数第二个停止）
            if hasattr(self, 'log_thread') and self.log_thread:
                try:
                    self.log_thread.stop()
                    self.log_thread.wait(2000)
                    if self.log_thread.isRunning():
                        self.log_thread.terminate()
                        self.log_thread.wait(500)
                except:
                    pass

            # 7. 最后关闭日志系统
            try:
                from module.base.logger_manager import shutdown_logger
                shutdown_logger()
            except:
                pass

            # 6. 停止定时器
            if hasattr(self, 'status_timer') and self.status_timer:
                self.status_timer.stop()

            if hasattr(self, 'scheduler_timer') and self.scheduler_timer:
                self.scheduler_timer.stop()

            event.accept()
        else:
            event.ignore()


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')

    window = MultiEmulatorMainWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
