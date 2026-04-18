"""
ADB连接池管理器
使用持久化的ADB shell连接，避免频繁创建进程导致的性能问题
"""
import subprocess
import threading
import queue
import time
import os
import sys
from typing import Optional, Dict, Tuple
from module.base.logger_manager import logger

# Windows平台下隐藏控制台窗口
if sys.platform == 'win32':
    CREATE_NO_WINDOW = 0x08000000
else:
    CREATE_NO_WINDOW = 0


class ADBConnection:
    """单个ADB shell连接"""
    
    def __init__(self, device_id: str, adb_path: str):
        self.device_id = device_id
        self.adb_path = adb_path
        self.process = None
        self.lock = threading.Lock()
        self.last_used = time.time()
        self.command_count = 0
        self._connect()
    
    def _connect(self):
        """建立持久化的ADB shell连接"""
        try:
            cmd = [self.adb_path, "-s", self.device_id, "shell"]
            self.process = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
                bufsize=0,  # 无缓冲
                text=False  # 使用二进制模式
            )
            logger.info(f"ADB连接建立: {self.device_id}")
        except Exception as e:
            logger.error(f"ADB连接失败 {self.device_id}: {e}")
            self.process = None
    
    def execute(self, command: str, timeout: float = 5.0) -> Tuple[bool, str]:
        """执行shell命令"""
        with self.lock:
            if not self.process or self.process.poll() is not None:
                # 连接已断开，重新连接
                self._connect()
                if not self.process:
                    return False, "Connection failed"
            
            try:
                # 发送命令
                self.process.stdin.write(f"{command}\n".encode())
                self.process.stdin.flush()
                
                # 读取结果（简化版，实际需要更复杂的处理）
                self.last_used = time.time()
                self.command_count += 1
                
                # 对于简单命令，立即返回成功
                # 复杂的输出读取需要更精细的处理
                return True, ""
                
            except Exception as e:
                logger.error(f"命令执行失败: {e}")
                return False, str(e)
    
    def close(self):
        """关闭连接"""
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=2)
            except:
                self.process.kill()
            self.process = None
            logger.info(f"ADB连接关闭: {self.device_id}")


class ADBBatchExecutor:
    """批量执行ADB命令，减少进程创建"""
    
    def __init__(self, device_id: str, adb_path: str):
        self.device_id = device_id
        self.adb_path = adb_path
        self.command_queue = []
        self.lock = threading.Lock()
        self.last_flush = time.time()
        self.batch_size = 5  # 批量执行的命令数
        self.batch_interval = 0.1  # 批量执行间隔（秒）
    
    def add_command(self, command: str, callback=None):
        """添加命令到队列"""
        with self.lock:
            self.command_queue.append((command, callback))
            
            # 检查是否需要立即执行
            should_flush = False
            if len(self.command_queue) >= self.batch_size:
                should_flush = True
            elif time.time() - self.last_flush > self.batch_interval:
                should_flush = True
            
            if should_flush:
                self._flush_commands()
    
    def _flush_commands(self):
        """批量执行命令（需要在锁内调用）"""
        if not self.command_queue:
            return
        
        # 创建批处理脚本
        batch_commands = []
        callbacks = []
        
        for cmd, callback in self.command_queue:
            batch_commands.append(cmd)
            callbacks.append(callback)
        
        self.command_queue.clear()
        self.last_flush = time.time()
        
        # 执行批量命令
        threading.Thread(
            target=self._execute_batch,
            args=(batch_commands, callbacks),
            daemon=True
        ).start()
    
    def _execute_batch(self, commands: list, callbacks: list):
        """在新线程中执行批量命令"""
        try:
            # 将多个命令合并为一个shell脚本
            script = " && ".join(commands)
            full_cmd = f'"{self.adb_path}" -s {self.device_id} shell "{script}"'
            
            process = subprocess.Popen(
                full_cmd,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW
            )
            
            stdout, stderr = process.communicate(timeout=10)
            
            # 调用回调函数
            for callback in callbacks:
                if callback:
                    callback(True, stdout)
                    
        except Exception as e:
            logger.error(f"批量执行失败: {e}")
            for callback in callbacks:
                if callback:
                    callback(False, str(e))
    
    def flush(self):
        """强制执行所有待处理命令"""
        with self.lock:
            self._flush_commands()


class ADBConnectionPool:
    """ADB连接池管理器（单例）"""
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        if hasattr(self, '_initialized'):
            return
        
        self.connections: Dict[str, ADBConnection] = {}
        self.batch_executors: Dict[str, ADBBatchExecutor] = {}
        self.lock = threading.Lock()
        self._initialized = True
        
        # 定期清理空闲连接
        self.cleanup_thread = threading.Thread(target=self._cleanup_loop, daemon=True)
        self.cleanup_thread.start()
        
        logger.info("ADB连接池初始化完成")
    
    def get_connection(self, device_id: str, adb_path: str) -> ADBConnection:
        """获取或创建连接"""
        with self.lock:
            if device_id not in self.connections:
                self.connections[device_id] = ADBConnection(device_id, adb_path)
            return self.connections[device_id]
    
    def get_batch_executor(self, device_id: str, adb_path: str) -> ADBBatchExecutor:
        """获取批量执行器"""
        with self.lock:
            if device_id not in self.batch_executors:
                self.batch_executors[device_id] = ADBBatchExecutor(device_id, adb_path)
            return self.batch_executors[device_id]
    
    def execute_command(self, device_id: str, adb_path: str, command: str) -> Tuple[bool, str]:
        """执行单个命令（使用连接池）"""
        conn = self.get_connection(device_id, adb_path)
        return conn.execute(command)
    
    def batch_command(self, device_id: str, adb_path: str, command: str, callback=None):
        """添加批量命令"""
        executor = self.get_batch_executor(device_id, adb_path)
        executor.add_command(command, callback)
    
    def _cleanup_loop(self):
        """定期清理空闲连接"""
        while True:
            time.sleep(60)  # 每分钟检查一次
            with self.lock:
                # 清理超过5分钟未使用的连接
                idle_time = 300
                current_time = time.time()
                
                to_remove = []
                for device_id, conn in self.connections.items():
                    if current_time - conn.last_used > idle_time:
                        conn.close()
                        to_remove.append(device_id)
                
                for device_id in to_remove:
                    del self.connections[device_id]
                    logger.info(f"清理空闲连接: {device_id}")
    
    def close_all(self):
        """关闭所有连接"""
        with self.lock:
            for conn in self.connections.values():
                conn.close()
            self.connections.clear()
            
            # 刷新所有批量执行器
            for executor in self.batch_executors.values():
                executor.flush()
            self.batch_executors.clear()
            
            logger.info("所有ADB连接已关闭")


# 全局连接池实例
_adb_pool = None
_pool_lock = threading.Lock()


def get_adb_connection_pool() -> ADBConnectionPool:
    """获取全局ADB连接池"""
    global _adb_pool
    if _adb_pool is None:
        with _pool_lock:
            if _adb_pool is None:
                _adb_pool = ADBConnectionPool()
    return _adb_pool


# 快捷函数
def execute_adb_command(device_id: str, adb_path: str, command: str) -> Tuple[bool, str]:
    """使用连接池执行ADB命令"""
    pool = get_adb_connection_pool()
    return pool.execute_command(device_id, adb_path, command)


def batch_adb_command(device_id: str, adb_path: str, command: str, callback=None):
    """批量执行ADB命令"""
    pool = get_adb_connection_pool()
    pool.batch_command(device_id, adb_path, command, callback)


def optimize_adb_click(x: int, y: int, device_id: str, adb_path: str):
    """优化的点击操作（使用批量执行）"""
    command = f"input tap {x} {y}"
    batch_adb_command(device_id, adb_path, command)
    logger.debug(f"[ADB连接池模式] 批量执行点击: ({x}, {y})")


def optimize_adb_swipe(x1: int, y1: int, x2: int, y2: int, duration: int, device_id: str, adb_path: str):
    """优化的滑动操作（使用批量执行）"""
    command = f"input swipe {x1} {y1} {x2} {y2} {duration}"
    batch_adb_command(device_id, adb_path, command)
    logger.debug(f"[ADB连接池模式] 批量执行滑动: ({x1},{y1}) -> ({x2},{y2})")


def optimize_start_app(package: str, activity: str, device_id: str, adb_path: str):
    """优化的启动应用操作"""
    command = f"am start -n {package}/{activity}"
    batch_adb_command(device_id, adb_path, command)
    logger.debug(f"[ADB连接池模式] 启动应用: {package}")


def optimize_stop_app(package: str, device_id: str, adb_path: str):
    """优化的停止应用操作"""
    command = f"am force-stop {package}"
    batch_adb_command(device_id, adb_path, command)
    logger.debug(f"[ADB连接池模式] 停止应用: {package}")


def optimize_monkey_start(package: str, device_id: str, adb_path: str):
    """优化的monkey启动应用操作"""
    command = f"monkey -p {package} -v 1"
    batch_adb_command(device_id, adb_path, command)
    logger.debug(f"[ADB连接池模式] Monkey启动: {package}")


def optimize_check_app_running(package: str, device_id: str, adb_path: str) -> bool:
    """优化的检查应用运行状态（同步执行）"""
    try:
        pool = get_adb_connection_pool()
        # 这个需要同步返回结果，暂时使用传统方式
        # TODO: 实现同步执行机制
        import subprocess
        cmd = f'"{adb_path}" -s {device_id} shell pidof {package}'
        process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000)
        stdout, stderr = process.communicate(timeout=5)
        result = len(stdout.strip()) > 0
        logger.debug(f"[ADB连接池模式] 检查应用运行: {package} = {result}")
        return result
    except:
        return False


def optimize_input_text(text: str, device_id: str, adb_path: str):
    """优化的文本输入操作"""
    # 处理特殊字符
    text = text.replace(' ', '%s').replace('"', '\\"')
    command = f'input text "{text}"'
    batch_adb_command(device_id, adb_path, command)
    logger.debug(f"[ADB连接池模式] 输入文本: {text[:20]}...")


def optimize_key_event(keycode: str, device_id: str, adb_path: str):
    """优化的按键事件操作"""
    command = f"input keyevent {keycode}"
    batch_adb_command(device_id, adb_path, command)
    logger.debug(f"[ADB连接池模式] 按键事件: {keycode}")