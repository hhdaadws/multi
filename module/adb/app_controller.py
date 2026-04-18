"""
应用控制器 - 实现应用的启动、关闭、管理等功能
"""

import time
from typing import List, Optional, Dict, Any

from .adb_manager import ADBManager
from .exceptions import ADBError, AppNotFoundError


class AppController:
    """
    应用控制器 - 负责应用生命周期管理
    
    功能包括:
    - 启动应用
    - 关闭应用
    - 检查应用状态
    - 应用信息获取
    - 权限管理
    """
    
    # 阴阳师相关包名常量
    ONMYOJI_PACKAGES = {
        'main': 'com.netease.onmyoji.wyzymnqsd_cps',
        'main_activity': 'com.netease.onmyoji.Launcher',
        'service': 'com.netease.onmyoji.service.OnmyojiService',
        # 常见的其他包名变体
        'variants': [
            'com.netease.onmyoji.wyzymnqsd_cps',
            'com.netease.onmyoji',
            'com.netease.onmyoji.na',
            'com.netease.onmyoji.baidu',
            'com.netease.onmyoji.huawei',
            'com.netease.onmyoji.xiaomi',
            'com.netease.onmyoji.oppo',
            'com.netease.onmyoji.vivo'
        ]
    }
    
    def __init__(self, adb_manager: ADBManager, device_id: str):
        """
        初始化应用控制器
        
        Args:
            adb_manager: ADB管理器实例
            device_id: 目标设备ID
        """
        self.adb_manager = adb_manager
        self.device_id = device_id
    
    def _log(self, message: str, level: str = "INFO"):
        """记录日志"""
        self.adb_manager._log(message, level, self.device_id)
    
    def _execute(self, command: List[str], timeout: Optional[int] = None):
        """执行ADB命令"""
        return self.adb_manager.execute_command(self.device_id, command, timeout)
    
    # ==================== 应用启动 ====================
    
    def start_app(self, package_name: str, activity_name: str = None, 
                  wait_time: int = 5, extras: Dict[str, str] = None) -> bool:
        """
        启动应用
        
        Args:
            package_name: 应用包名
            activity_name: Activity名称，None则启动主Activity
            wait_time: 等待时间
            extras: 额外参数
            
        Returns:
            启动是否成功
        """
        try:
            if activity_name:
                target = f"{package_name}/{activity_name}"
            else:
                target = package_name
            
            command = ["shell", "am", "start"]
            
            # 添加额外参数
            if extras:
                for key, value in extras.items():
                    command.extend(["-e", key, str(value)])
            
            # 添加目标
            if activity_name:
                command.extend(["-n", target])
            else:
                command.extend(["-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", target])
            
            returncode, stdout, stderr = self._execute(command, timeout=15)
            
            if returncode == 0:
                self._log(f"App started successfully: {package_name}")
                
                # 等待应用启动
                if wait_time > 0:
                    time.sleep(wait_time)
                    
                    # 详细验证应用状态
                    self._log(f"开始验证应用启动状态: {package_name}", "INFO")
                    
                    # 1. 检查进程是否存在
                    is_running = self.is_app_running(package_name)
                    self._log(f"进程检查: {'运行中' if is_running else '未运行'}", "INFO")
                    
                    if is_running:
                        # 2. 检查应用前台状态
                        try:
                            cmd_result = self._execute(["shell", "dumpsys", "window", "windows", "|", "grep", "-E", "mCurrentFocus.*" + package_name.split('.')[-1]], timeout=5)
                            has_focus = cmd_result[0] == 0 and package_name.split('.')[-1] in cmd_result[1]
                            self._log(f"前台检查: {'在前台' if has_focus else '不在前台'}", "INFO")
                        except:
                            has_focus = False
                            self._log(f"前台检查: 检查失败", "WARNING")
                        
                        # 3. 检查最近的崩溃日志
                        try:
                            crash_cmd = self._execute(["shell", "logcat", "-d", "-t", "50", "*:E"], timeout=3)
                            if crash_cmd[0] == 0:
                                crash_lines = [line for line in crash_cmd[1].split('\n') 
                                             if 'FATAL' in line and package_name in line]
                                if crash_lines:
                                    self._log(f"发现崩溃日志: {crash_lines[-1][:80]}...", "ERROR")
                                else:
                                    self._log(f"崩溃检查: 无崩溃记录", "INFO")
                        except:
                            self._log(f"崩溃检查: 检查失败", "WARNING")
                        
                        self._log(f"App verified running: {package_name}")
                        return True
                    else:
                        # 4. 应用进程不存在，检查启动错误
                        try:
                            error_cmd = self._execute(["shell", "logcat", "-d", "-t", "30", "ActivityManager:*"], timeout=3)
                            if error_cmd[0] == 0:
                                error_lines = [line for line in error_cmd[1].split('\n') 
                                             if package_name in line and ('Error' in line or 'Exception' in line)]
                                if error_lines:
                                    self._log(f"启动错误: {error_lines[-1][:80]}...", "ERROR")
                                else:
                                    self._log(f"错误检查: 未发现明显错误", "INFO")
                        except:
                            self._log(f"错误检查: 检查失败", "WARNING")
                        
                        # 执行深度诊断
                        self._diagnose_app_issues(package_name)
                        self._log(f"App failed to start properly: {package_name}", "WARNING")
                        return False
                return True
            else:
                self._log(f"Failed to start app {package_name}: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Error starting app {package_name}: {e}", "ERROR")
            return False
    
    def start_app_monkey(self, package_name: str, event_count: int = 1) -> bool:
        """
        使用monkey命令启动应用
        
        Args:
            package_name: 应用包名
            event_count: 事件数量
            
        Returns:
            启动是否成功
        """
        try:
            command = ["shell", "monkey", "-p", package_name, "-v", str(event_count)]
            returncode, stdout, stderr = self._execute(command, timeout=15)
            
            if returncode == 0:
                self._log(f"App started via monkey: {package_name}")
                time.sleep(3)  # 等待启动完成
                return self.is_app_running(package_name)
            else:
                self._log(f"Monkey start failed for {package_name}: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Error monkey starting app {package_name}: {e}", "ERROR")
            return False
    
    # ==================== 阴阳师专用启动方法 ====================
    
    def start_onmyoji(self, method: str = "activity", retry_count: int = 3) -> bool:
        """
        启动阴阳师游戏
        
        Args:
            method: 启动方法 ('activity', 'monkey', 'both')
            retry_count: 重试次数
            
        Returns:
            启动是否成功
        """
        package = self.ONMYOJI_PACKAGES['main']
        activity = self.ONMYOJI_PACKAGES['main_activity']
        
        for attempt in range(retry_count):
            self._log(f"Starting Onmyoji, attempt {attempt + 1}/{retry_count}")
            
            success = False
            
            if method in ('activity', 'both'):
                # 方法1: 使用Activity启动
                success = self.start_app(package, activity, wait_time=5)
                
            if not success and method in ('monkey', 'both'):
                # 方法2: 使用monkey启动
                success = self.start_app_monkey(package)
            
            if success:
                # 额外验证游戏是否正常运行
                time.sleep(3)
                if self.is_onmyoji_running():
                    self._log("Onmyoji started and verified running")
                    return True
                else:
                    self._log("Onmyoji started but not properly running", "WARNING")
            
            if attempt < retry_count - 1:
                self._log(f"Retry starting Onmyoji in 2 seconds...")
                time.sleep(2)
        
        self._log("Failed to start Onmyoji after all attempts", "ERROR")
        return False
    
    # ==================== 应用关闭 ====================
    
    def stop_app(self, package_name: str, force: bool = True) -> bool:
        """
        关闭应用
        
        Args:
            package_name: 应用包名
            force: 是否强制关闭
            
        Returns:
            关闭是否成功
        """
        try:
            if force:
                command = ["shell", "am", "force-stop", package_name]
            else:
                command = ["shell", "am", "kill", package_name]
            
            returncode, stdout, stderr = self._execute(command, timeout=10)
            
            if returncode == 0:
                self._log(f"App stopped: {package_name}")
                
                # 验证应用是否真的关闭了
                time.sleep(1)
                if not self.is_app_running(package_name):
                    self._log(f"App verified stopped: {package_name}")
                    return True
                else:
                    self._log(f"App may still be running: {package_name}", "WARNING")
                    return False
            else:
                self._log(f"Failed to stop app {package_name}: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Error stopping app {package_name}: {e}", "ERROR")
            return False
    
    def kill_app_process(self, package_name: str) -> bool:
        """
        杀死应用进程
        
        Args:
            package_name: 应用包名
            
        Returns:
            操作是否成功
        """
        try:
            # 先获取进程ID
            pids = self.get_app_pids(package_name)
            if not pids:
                self._log(f"No running processes found for {package_name}")
                return True
            
            # 杀死所有相关进程
            success = True
            for pid in pids:
                command = ["shell", "kill", "-9", str(pid)]
                returncode, stdout, stderr = self._execute(command)
                if returncode != 0:
                    self._log(f"Failed to kill process {pid}: {stderr}", "WARNING")
                    success = False
            
            if success:
                self._log(f"All processes killed for {package_name}")
            
            return success
            
        except Exception as e:
            self._log(f"Error killing app process {package_name}: {e}", "ERROR")
            return False
    
    def close_onmyoji(self, method: str = "force") -> bool:
        """
        关闭阴阳师游戏
        
        Args:
            method: 关闭方法 ('force', 'normal', 'kill')
            
        Returns:
            关闭是否成功
        """
        package = self.ONMYOJI_PACKAGES['main']
        
        if method == "force":
            success = self.stop_app(package, force=True)
        elif method == "normal":
            success = self.stop_app(package, force=False)
        elif method == "kill":
            success = self.kill_app_process(package)
        else:
            success = self.stop_app(package, force=True)
        
        if success:
            # 额外验证
            time.sleep(1)
            if not self.is_onmyoji_running():
                self._log("Onmyoji successfully closed")
                return True
        
        self._log("Failed to close Onmyoji properly", "WARNING")
        return False
    
    # ==================== 应用状态检查 ====================
    
    def is_app_running(self, package_name: str) -> bool:
        """
        检查应用是否正在运行
        
        Args:
            package_name: 应用包名
            
        Returns:
            应用是否运行中
        """
        try:
            # 方法1: 使用pidof检查进程
            command = ["shell", "pidof", package_name]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0 and stdout.strip():
                pids = stdout.strip().split()
                self._log(f"App {package_name} is running with PIDs: {pids}")
                return True
            
            # 方法2: 如果pidof失败，使用ps检查
            command = ["shell", "ps", "|", "grep", package_name]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0 and package_name in stdout:
                self._log(f"App {package_name} found in process list")
                return True
            
            return False
            
        except Exception as e:
            self._log(f"Error checking if app {package_name} is running: {e}", "ERROR")
            return False
    
    def is_onmyoji_running(self) -> bool:
        """检查阴阳师是否正在运行"""
        return self.is_app_running(self.ONMYOJI_PACKAGES['main'])
    
    def get_app_pids(self, package_name: str) -> List[int]:
        """
        获取应用的进程ID列表
        
        Args:
            package_name: 应用包名
            
        Returns:
            进程ID列表
        """
        try:
            command = ["shell", "pidof", package_name]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0 and stdout.strip():
                pids = [int(pid) for pid in stdout.strip().split()]
                return pids
            
            return []
            
        except Exception as e:
            self._log(f"Error getting PIDs for {package_name}: {e}", "ERROR")
            return []
    
    # ==================== 应用信息 ====================
    
    def get_app_info(self, package_name: str) -> Optional[Dict[str, Any]]:
        """
        获取应用信息
        
        Args:
            package_name: 应用包名
            
        Returns:
            应用信息字典 或 None
        """
        try:
            command = ["shell", "dumpsys", "package", package_name]
            returncode, stdout, stderr = self._execute(command, timeout=20)
            
            if returncode != 0:
                return None
            
            # 解析输出
            info = {
                'package_name': package_name,
                'version_name': None,
                'version_code': None,
                'is_system_app': False,
                'install_location': None,
                'target_sdk': None
            }
            
            for line in stdout.split('\n'):
                line = line.strip()
                if 'versionName=' in line:
                    info['version_name'] = line.split('versionName=')[1].split()[0]
                elif 'versionCode=' in line:
                    info['version_code'] = line.split('versionCode=')[1].split()[0]
                elif 'system=' in line:
                    info['is_system_app'] = 'true' in line.lower()
                elif 'targetSdk=' in line:
                    info['target_sdk'] = line.split('targetSdk=')[1].split()[0]
            
            return info
            
        except Exception as e:
            self._log(f"Error getting app info for {package_name}: {e}", "ERROR")
            return None
    
    def get_installed_packages(self, system_apps: bool = False) -> List[str]:
        """
        获取已安装的应用包列表
        
        Args:
            system_apps: 是否包含系统应用
            
        Returns:
            包名列表
        """
        try:
            if system_apps:
                command = ["shell", "pm", "list", "packages"]
            else:
                command = ["shell", "pm", "list", "packages", "-3"]  # 只显示第三方应用
            
            returncode, stdout, stderr = self._execute(command, timeout=30)
            
            if returncode != 0:
                return []
            
            packages = []
            for line in stdout.split('\n'):
                if line.startswith('package:'):
                    package = line.replace('package:', '').strip()
                    packages.append(package)
            
            return packages
            
        except Exception as e:
            self._log(f"Error getting installed packages: {e}", "ERROR")
            return []
    
    # ==================== 权限管理 ====================
    
    def grant_permission(self, package_name: str, permission: str) -> bool:
        """
        授予应用权限
        
        Args:
            package_name: 应用包名
            permission: 权限名称
            
        Returns:
            操作是否成功
        """
        try:
            command = ["shell", "pm", "grant", package_name, permission]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0:
                self._log(f"Permission granted: {permission} to {package_name}")
                return True
            else:
                self._log(f"Failed to grant permission {permission} to {package_name}: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Error granting permission: {e}", "ERROR")
            return False
    
    def revoke_permission(self, package_name: str, permission: str) -> bool:
        """撤销应用权限"""
        try:
            command = ["shell", "pm", "revoke", package_name, permission]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0:
                self._log(f"Permission revoked: {permission} from {package_name}")
                return True
            else:
                self._log(f"Failed to revoke permission {permission} from {package_name}: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Error revoking permission: {e}", "ERROR")
            return False
    
    # ==================== 便捷方法 ====================
    
    def restart_app(self, package_name: str, activity_name: str = None) -> bool:
        """重启应用"""
        self._log(f"Restarting app: {package_name}")
        
        # 先关闭
        if self.is_app_running(package_name):
            if not self.stop_app(package_name):
                self._log(f"Failed to stop app before restart: {package_name}", "WARNING")
        
        # 等待关闭完成
        time.sleep(2)
        
        # 再启动
        return self.start_app(package_name, activity_name)
    
    def restart_onmyoji(self) -> bool:
        """重启阴阳师"""
        self._log("Restarting Onmyoji...")
        
        # 先关闭
        if self.is_onmyoji_running():
            if not self.close_onmyoji():
                self._log("Failed to close Onmyoji before restart", "WARNING")
        
        # 等待关闭完成
        time.sleep(3)
        
        # 再启动
        return self.start_onmyoji()
    
    def ensure_app_running(self, package_name: str, activity_name: str = None, 
                          max_attempts: int = 3) -> bool:
        """
        确保应用运行中，如果未运行则启动
        
        Args:
            package_name: 应用包名
            activity_name: Activity名称
            max_attempts: 最大尝试次数
            
        Returns:
            应用是否正在运行
        """
        for attempt in range(max_attempts):
            if self.is_app_running(package_name):
                return True
            
            self._log(f"App not running, starting... (attempt {attempt + 1}/{max_attempts})")
            
            if package_name == self.ONMYOJI_PACKAGES['main']:
                success = self.start_onmyoji()
            else:
                success = self.start_app(package_name, activity_name)
            
            if success:
                return True
            
            time.sleep(2)
        
        return False
    
    def _diagnose_app_issues(self, package_name: str):
        """执行应用问题诊断"""
        self._log("🔍 开始应用问题深度诊断...", "INFO")
        
        try:
            # 1. 检查应用安装状态
            self._log("1. 检查应用安装状态", "INFO")
            
            # 获取所有包列表并筛选
            self._log("   获取所有应用包列表...", "INFO")
            all_packages_cmd = self._execute(["shell", "pm", "list", "packages"], timeout=15)
            
            found_packages = []
            target_found = False
            
            if all_packages_cmd[0] == 0:
                all_output = all_packages_cmd[1]
                lines = all_output.split('\n')
                
                # 检查指定包名是否存在
                for line in lines:
                    if line.strip() and 'package:' in line:
                        pkg_name = line.replace('package:', '').strip()
                        if pkg_name == package_name:
                            target_found = True
                            break
                
                if target_found:
                    self._log(f"   ✅ 应用已安装: {package_name}", "INFO")
                else:
                    self._log(f"   ❌ 指定包名未找到: {package_name}", "WARNING")
                    
                    # 搜索所有相关的包名
                    self._log("   🔍 搜索所有阴阳师相关应用...", "INFO")
                    for line in lines:
                        if line.strip() and 'package:' in line:
                            pkg_name = line.replace('package:', '').strip()
                            if pkg_name and ('onmyoji' in pkg_name.lower() or 
                                           ('netease' in pkg_name.lower() and 'onmyoji' in pkg_name.lower())):
                                found_packages.append(pkg_name)
                    
                    if found_packages:
                        self._log("   📱 发现以下相关应用:", "INFO")
                        for pkg in set(found_packages):
                            self._log(f"     - {pkg}", "INFO")
                    else:
                        self._log("   ❌ 未发现任何阴阳师相关应用", "ERROR")
                        # 显示一些调试信息
                        total_packages = len([l for l in lines if 'package:' in l])
                        self._log(f"   📊 设备上共有 {total_packages} 个应用", "INFO")
                        return
            else:
                self._log(f"   ❌ 获取应用列表失败: {all_packages_cmd[2]}", "ERROR")
                return
            
            # 2. 检查应用版本信息
            self._log("2. 检查应用版本信息", "INFO")
            version_cmd = self._execute(["shell", "dumpsys", "package", package_name, "|", "grep", "versionName"], timeout=5)
            if version_cmd[0] == 0:
                version_info = version_cmd[1].strip()
                self._log(f"   版本信息: {version_info}", "INFO")
            
            # 3. 检查应用权限
            self._log("3. 检查应用权限状态", "INFO")
            perm_cmd = self._execute(["shell", "dumpsys", "package", package_name, "|", "grep", "-A20", "requested permissions"], timeout=10)
            if perm_cmd[0] == 0:
                perm_lines = perm_cmd[1].split('\n')[:10]  # 只显示前10行
                for line in perm_lines:
                    if 'android.permission' in line:
                        self._log(f"   {line.strip()}", "INFO")
            
            # 4. 检查最近的系统日志
            self._log("4. 检查系统日志中的应用信息", "INFO")
            logcat_cmd = self._execute(["shell", "logcat", "-d", "-t", "100", "*:W"], timeout=8)
            if logcat_cmd[0] == 0:
                log_lines = [line for line in logcat_cmd[1].split('\n') 
                           if package_name in line or 'onmyoji' in line.lower()]
                if log_lines:
                    self._log("   发现相关日志:", "INFO")
                    for line in log_lines[-5:]:  # 显示最近5条
                        self._log(f"     {line.strip()}", "INFO")
                else:
                    self._log("   未发现相关错误日志", "INFO")
            
            # 5. 检查内存和存储状态
            self._log("5. 检查设备资源状态", "INFO")
            # 检查内存
            mem_cmd = self._execute(["shell", "cat", "/proc/meminfo", "|", "grep", "MemAvailable"], timeout=3)
            if mem_cmd[0] == 0:
                self._log(f"   内存状态: {mem_cmd[1].strip()}", "INFO")
            
            # 检查存储
            storage_cmd = self._execute(["shell", "df", "/data"], timeout=3)
            if storage_cmd[0] == 0:
                storage_lines = storage_cmd[1].split('\n')
                if len(storage_lines) > 1:
                    self._log(f"   存储状态: {storage_lines[1]}", "INFO")
            
            # 6. 检查GPU和显示相关
            self._log("6. 检查显示和GPU状态", "INFO")
            gpu_cmd = self._execute(["shell", "dumpsys", "SurfaceFlinger", "|", "grep", "-i", "gpu"], timeout=5)
            if gpu_cmd[0] == 0 and gpu_cmd[1].strip():
                gpu_info = gpu_cmd[1].split('\n')[0]
                self._log(f"   GPU信息: {gpu_info.strip()}", "INFO")
            
            # 7. 尝试不同的启动方法测试
            self._log("7. 测试不同启动方法", "INFO")
            
            # 测试Activity启动
            activity_cmd = self._execute([
                "shell", "am", "start", 
                "-n", f"{package_name}/com.netease.onmyoji.Launcher"
            ], timeout=10)
            self._log(f"   Activity启动测试: {'成功' if activity_cmd[0] == 0 else '失败'}", "INFO")
            
            # 测试Monkey启动
            monkey_cmd = self._execute([
                "shell", "monkey", "-p", package_name, "-v", "1"
            ], timeout=10)
            self._log(f"   Monkey启动测试: {'成功' if monkey_cmd[0] == 0 else '失败'}", "INFO")
            
            self._log("🔍 应用问题诊断完成", "INFO")
            
        except Exception as e:
            self._log(f"诊断过程出现异常: {e}", "ERROR")
    
    def detect_onmyoji_package(self) -> Optional[str]:
        """自动检测阴阳师的实际包名"""
        try:
            self._log("🔍 自动检测阴阳师包名...", "INFO")
            
            # 方法1: 先获取所有包列表，然后筛选
            self._log("   执行命令: pm list packages", "INFO")
            all_packages_cmd = self._execute(["shell", "pm", "list", "packages"], timeout=10)
            self._log(f"   命令返回码: {all_packages_cmd[0]}", "INFO")
            
            found_packages = []
            if all_packages_cmd[0] == 0:
                all_output = all_packages_cmd[1]
                self._log(f"   获取到 {len(all_output.split())} 条包信息", "INFO")
                
                # 在代码中筛选包含onmyoji或netease的包
                lines = all_output.split('\n')
                for line in lines:
                    if line.strip() and 'package:' in line:
                        pkg_name = line.replace('package:', '').strip()
                        if pkg_name and ('onmyoji' in pkg_name.lower() or 'netease' in pkg_name.lower()):
                            found_packages.append(pkg_name)
            else:
                self._log(f"   获取包列表失败: {all_packages_cmd[2]}", "ERROR")
            
            if found_packages:
                self._log(f"   发现 {len(found_packages)} 个阴阳师相关包:", "INFO")
                for pkg in found_packages:
                    self._log(f"     - {pkg}", "INFO")
                
                # 返回第一个找到的包，通常是主包
                detected_package = found_packages[0]
                self._log(f"   ✅ 选择包名: {detected_package}", "INFO")
                return detected_package
            else:
                self._log("   ❌ 未发现阴阳师应用", "WARNING")
                return None
                
        except Exception as e:
            self._log(f"检测包名异常: {e}", "ERROR")
            return None