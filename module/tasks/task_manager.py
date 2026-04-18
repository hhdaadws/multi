"""
任务管理器 - 统一管理所有类型的任务执行

支持的任务类型:
- 扫码任务
- 寄养任务  
- 放卡任务

特性:
- 多设备并发执行
- 任务队列管理
- 执行状态监控
- 错误恢复机制
- 详细执行日志
"""

import time
import threading
from datetime import datetime
from typing import Dict, List, Optional, Any, Callable
from concurrent.futures import ThreadPoolExecutor, Future
from dataclasses import dataclass
from enum import Enum

from module.base.logger_manager import logger
from module.base.task import task
from .fangka_task import FangkaTaskExecutor
from .task_states import TaskType, TaskState
from .exceptions import TaskError, TaskExecutionError

# 导入寄养任务函数
try:
    # 直接导入jiyang模块，不再使用已删除的补丁文件
    from module.jiyang.jiyang import run as jiyang_run
    JIYANG_AVAILABLE = True
    logger.info("寄养任务模块已加载")
except ImportError as e:
    JIYANG_AVAILABLE = False
    logger.warning(f"寄养任务模块不可用: {e}")


@dataclass
class TaskExecutionResult:
    """任务执行结果"""
    task_id: str
    task_type: TaskType
    device_id: str
    success: bool
    execution_time: float
    error_message: Optional[str] = None
    additional_data: Optional[Dict[str, Any]] = None


class TaskManager:
    """任务管理器 - 统一管理各类任务的执行"""
    
    def __init__(self, max_concurrent_tasks: int = 5):
        """
        初始化任务管理器
        
        Args:
            max_concurrent_tasks: 最大并发任务数
        """
        self.max_concurrent_tasks = max_concurrent_tasks
        self.logger = logger
        
        # 线程池执行器
        self.executor = ThreadPoolExecutor(max_workers=max_concurrent_tasks)
        
        # 任务状态跟踪
        self.running_tasks: Dict[str, Future] = {}
        self.task_results: Dict[str, TaskExecutionResult] = {}
        self.task_status: Dict[str, TaskState] = {}
        
        # 统计信息
        self.stats = {
            'total_tasks': 0,
            'successful_tasks': 0,
            'failed_tasks': 0,
            'cancelled_tasks': 0
        }
        
        # 回调函数
        self.task_completion_callbacks: List[Callable[[TaskExecutionResult], None]] = []
        
        self.logger.info(f"🚀 任务管理器初始化完成 - 最大并发数: {max_concurrent_tasks}")
    
    def should_execute_fangka_task(self, task_data: task) -> bool:
        """
        判断是否应该执行放卡任务
        
        Args:
            task_data: 任务数据
            
        Returns:
            bool: 是否应该执行
        """
        # 检查放卡类型
        if task_data.fangka_type == "无":
            self.logger.debug(f"任务 {task_data.id} 放卡类型为'无'，跳过执行")
            return False
        
        # 检查放卡时间是否到期
        if not task_data.is_card_time_exceeded():
            self.logger.debug(f"任务 {task_data.id} 放卡时间未到，跳过执行")
            return False
        
        self.logger.info(f"任务 {task_data.id} 满足放卡执行条件")
        return True
    
    def execute_fangka_task(self, task_data: task, device_id: str) -> str:
        """
        异步执行放卡任务
        
        Args:
            task_data: 任务数据
            device_id: 设备ID
            
        Returns:
            str: 任务执行ID
        """
        # 检查是否应该执行
        if not self.should_execute_fangka_task(task_data):
            # 创建跳过执行的结果
            task_execution_id = f"fangka_{task_data.id}_{int(time.time())}"
            result = TaskExecutionResult(
                task_id=task_execution_id,
                task_type=TaskType.FANGKA,
                device_id=device_id,
                success=True,
                execution_time=0.0,
                error_message=None,
                additional_data={"skipped": True, "reason": "不满足执行条件"}
            )
            self.task_results[task_execution_id] = result
            self.task_status[task_execution_id] = TaskState.SUCCESS
            self.stats['successful_tasks'] += 1
            self._notify_completion(result)
            return task_execution_id
        
        # 生成任务执行ID
        task_execution_id = f"fangka_{task_data.id}_{int(time.time())}"
        
        self.logger.info(f"📋 提交放卡任务: {task_execution_id}")
        self.logger.info(f"   - 用户: {task_data.name}")
        self.logger.info(f"   - 设备: {device_id}")
        self.logger.info(f"   - 放卡类型: {task_data.fangka_type}")
        
        # 提交到线程池执行
        future = self.executor.submit(self._execute_fangka_task_internal, task_data, device_id, task_execution_id)
        
        # 记录执行信息
        self.running_tasks[task_execution_id] = future
        self.task_status[task_execution_id] = TaskState.RUNNING
        self.stats['total_tasks'] += 1
        
        return task_execution_id
    
    def execute_jiyang_task(self, task_data: task, device_id: str) -> str:
        """
        异步执行寄养任务
        
        Args:
            task_data: 任务数据
            device_id: 设备ID
            
        Returns:
            str: 任务执行ID
        """
        if not JIYANG_AVAILABLE:
            # 创建失败结果
            task_execution_id = f"jiyang_{task_data.id}_{int(time.time())}"
            result = TaskExecutionResult(
                task_id=task_execution_id,
                task_type=TaskType.FOSTER,
                device_id=device_id,
                success=False,
                execution_time=0.0,
                error_message="寄养任务模块不可用",
                additional_data=None
            )
            self.task_results[task_execution_id] = result
            self.task_status[task_execution_id] = TaskState.FAILED
            self.stats['failed_tasks'] += 1
            self._notify_completion(result)
            return task_execution_id
        
        # 生成任务执行ID
        task_execution_id = f"jiyang_{task_data.id}_{int(time.time())}"
        
        self.logger.info(f"📋 [设备{device_id}] 提交寄养任务: {task_execution_id}")
        self.logger.info(f"   - 用户: {task_data.name}")
        self.logger.info(f"   - 服务器: {getattr(task_data, 'server', '未知')}")
        
        # 提交到线程池执行
        future = self.executor.submit(self._execute_jiyang_task_internal, task_data, device_id, task_execution_id)
        
        # 记录执行信息
        self.running_tasks[task_execution_id] = future
        self.task_status[task_execution_id] = TaskState.RUNNING
        self.stats['total_tasks'] += 1
        
        return task_execution_id
    
    def _execute_jiyang_task_internal(self, task_data: task, device_id: str, task_execution_id: str) -> TaskExecutionResult:
        """
        内部寄养任务执行方法
        
        Args:
            task_data: 任务数据
            device_id: 设备ID
            task_execution_id: 任务执行ID
            
        Returns:
            TaskExecutionResult: 执行结果
        """
        start_time = time.time()
        
        try:
            self.logger.info(f"🚀 开始执行寄养任务: {task_execution_id}")
            
            # 设置设备信息
            task_data.device = device_id
            
            # 设置线程本地的ADB设备上下文
            from module.base.method.adb import set_current_adb_device
            set_current_adb_device(device_id)
            self.logger.info(f"📱 [设备{device_id}] 设置任务线程ADB设备")
            
            # 获取设备专用队列 - 关键修复全局queue共享！
            from module.jiyang.device_state_manager import get_queue
            device_queue = get_queue()
            
            # 确保jiyang模块使用设备专用队列而不是全局队列
            import sys
            jiyang_module = sys.modules.get('module.jiyang.jiyang')
            if jiyang_module:
                # 临时替换全局queue为设备专用队列
                original_queue = getattr(jiyang_module, 'queue', None)
                jiyang_module.queue = device_queue
                logger.info(f"[设备{device_id}] 替换全局队列为设备专用队列")
            
            try:
                # 调用寄养任务函数
                result = jiyang_run(task_data)
            finally:
                # 不恢复原始队列，因为每个设备都需要自己的队列
                pass
            
            execution_time = time.time() - start_time
            
            # 处理可能的tuple返回值（包含图片的情况）
            time_img = None
            if isinstance(result, tuple):
                result_code = result[0]
                if len(result) > 1:
                    time_img = result[1]  # 保存时间图片，后续可能用于OCR
                self.logger.debug(f"寄养任务返回了图片数据")
            else:
                result_code = result
            
            # 处理结果 - 注意：jiyang返回0、20表示成功，其他值表示失败
            if result_code in [0, 20]:  # 返回值0、20表示成功
                if result_code == 0:
                    success_msg = "寄养任务执行成功"
                else:  # result_code == 20
                    success_msg = "已寄养（检测到时间限制）"
                self.logger.info(f"✅ {success_msg}: {task_execution_id} ({execution_time:.1f}秒)")
                additional_data = {"result": result_code, "message": success_msg}
                if time_img is not None:
                    additional_data["has_time_image"] = True
                
                task_result = TaskExecutionResult(
                    task_id=task_execution_id,
                    task_type=TaskType.FOSTER,
                    device_id=device_id,
                    success=True,
                    execution_time=execution_time,
                    error_message=None,
                    additional_data=additional_data
                )
                self.task_status[task_execution_id] = TaskState.SUCCESS
                self.stats['successful_tasks'] += 1
            else:
                # 根据错误码提供更详细的错误信息
                error_messages = {
                    1: "寄养失败（未找到目标或坑位被占）",
                    2: "账号被挤下线或退出",
                    4: "检测到退寮",
                    1000: "主循环异常结束",
                    2000: "登录数据异常或失效",
                    3000: "界面卡住或账号异常"
                }
                error_msg = error_messages.get(result_code, f"寄养任务失败 (错误码: {result_code})")
                
                self.logger.error(f"❌ 寄养任务执行失败: {task_execution_id} - {error_msg}")
                task_result = TaskExecutionResult(
                    task_id=task_execution_id,
                    task_type=TaskType.FOSTER,
                    device_id=device_id,
                    success=False,
                    execution_time=execution_time,
                    error_message=error_msg,
                    additional_data={"result": result_code}
                )
                self.task_status[task_execution_id] = TaskState.FAILED
                self.stats['failed_tasks'] += 1
                
        except Exception as e:
            execution_time = time.time() - start_time
            error_msg = f"寄养任务执行异常: {e}"
            self.logger.error(f"❌ {error_msg}")
            
            task_result = TaskExecutionResult(
                task_id=task_execution_id,
                task_type=TaskType.FOSTER,
                device_id=device_id,
                success=False,
                execution_time=execution_time,
                error_message=error_msg,
                additional_data=None
            )
            self.task_status[task_execution_id] = TaskState.FAILED
            self.stats['failed_tasks'] += 1
            
        finally:
            # 清理运行中的任务记录
            if task_execution_id in self.running_tasks:
                del self.running_tasks[task_execution_id]
        
        # 存储结果并通知
        self.task_results[task_execution_id] = task_result
        self._notify_completion(task_result)
        
        return task_result

    def _execute_fangka_task_internal(self, task_data: task, device_id: str, task_execution_id: str) -> TaskExecutionResult:
        """
        内部放卡任务执行函数
        
        Args:
            task_data: 任务数据
            device_id: 设备ID
            task_execution_id: 任务执行ID
            
        Returns:
            TaskExecutionResult: 执行结果
        """
        start_time = time.time()
        
        try:
            self.logger.info(f"🚀 开始执行放卡任务: {task_execution_id}")
            
            # 创建放卡任务执行器
            executor = FangkaTaskExecutor(device_id=device_id, task_id=task_execution_id)
            
            # 执行任务
            success = executor.execute_task(task_data)
            execution_time = time.time() - start_time
            
            # 获取执行统计信息
            stats = executor.get_execution_stats()
            
            # 创建执行结果
            result = TaskExecutionResult(
                task_id=task_execution_id,
                task_type=TaskType.FANGKA,
                device_id=device_id,
                success=success,
                execution_time=execution_time,
                error_message=None if success else "任务执行失败",
                additional_data=stats
            )
            
            # 更新状态和统计
            self.task_status[task_execution_id] = TaskState.SUCCESS if success else TaskState.FAILED
            if success:
                self.stats['successful_tasks'] += 1
                self.logger.info(f"✅ 放卡任务执行成功: {task_execution_id}")
            else:
                self.stats['failed_tasks'] += 1
                self.logger.error(f"❌ 放卡任务执行失败: {task_execution_id}")
            
            # 存储结果
            self.task_results[task_execution_id] = result
            
            # 清理运行中的任务记录
            if task_execution_id in self.running_tasks:
                del self.running_tasks[task_execution_id]
            
            # 通知完成
            self._notify_completion(result)
            
            return result
            
        except Exception as e:
            execution_time = time.time() - start_time
            error_message = f"放卡任务执行异常: {e}"
            
            self.logger.error(f"❌ {error_message}")
            
            # 创建失败结果
            result = TaskExecutionResult(
                task_id=task_execution_id,
                task_type=TaskType.FANGKA,
                device_id=device_id,
                success=False,
                execution_time=execution_time,
                error_message=error_message
            )
            
            # 更新状态和统计
            self.task_status[task_execution_id] = TaskState.FAILED
            self.stats['failed_tasks'] += 1
            self.task_results[task_execution_id] = result
            
            # 清理运行中的任务记录
            if task_execution_id in self.running_tasks:
                del self.running_tasks[task_execution_id]
            
            # 通知完成
            self._notify_completion(result)
            
            return result
    
    def execute_multiple_tasks(self, task_configs: List[Dict[str, Any]]) -> List[str]:
        """
        批量执行多个任务
        
        Args:
            task_configs: 任务配置列表，每个配置包含 task_data 和 device_id
            
        Returns:
            List[str]: 任务执行ID列表
        """
        execution_ids = []
        
        self.logger.info(f"📦 批量执行任务: {len(task_configs)} 个任务")
        
        for i, config in enumerate(task_configs):
            task_data = config.get('task_data')
            device_id = config.get('device_id')
            
            if not task_data or not device_id:
                self.logger.error(f"任务配置 {i} 缺少必要参数")
                continue
            
            # 根据任务类型执行
            if hasattr(task_data, 'fangka_type'):
                execution_id = self.execute_fangka_task(task_data, device_id)
                execution_ids.append(execution_id)
            else:
                self.logger.warning(f"未识别的任务类型: {type(task_data)}")
        
        return execution_ids
    
    def get_task_status(self, task_execution_id: str) -> Optional[TaskState]:
        """获取任务状态"""
        return self.task_status.get(task_execution_id)
    
    def get_task_result(self, task_execution_id: str) -> Optional[TaskExecutionResult]:
        """获取任务执行结果"""
        return self.task_results.get(task_execution_id)
    
    def is_task_running(self, task_execution_id: str) -> bool:
        """检查任务是否正在运行"""
        return task_execution_id in self.running_tasks
    
    def cancel_task(self, task_execution_id: str) -> bool:
        """取消任务执行"""
        if task_execution_id not in self.running_tasks:
            return False
        
        try:
            future = self.running_tasks[task_execution_id]
            cancelled = future.cancel()
            
            if cancelled:
                self.task_status[task_execution_id] = TaskState.CANCELLED
                self.stats['cancelled_tasks'] += 1
                del self.running_tasks[task_execution_id]
                self.logger.info(f"✅ 任务已取消: {task_execution_id}")
            else:
                self.logger.warning(f"无法取消任务 (可能已在执行): {task_execution_id}")
            
            return cancelled
            
        except Exception as e:
            self.logger.error(f"取消任务异常: {e}")
            return False
    
    def wait_for_task(self, task_execution_id: str, timeout: Optional[float] = None) -> Optional[TaskExecutionResult]:
        """
        等待任务完成
        
        Args:
            task_execution_id: 任务执行ID
            timeout: 超时时间（秒），None表示无限等待
            
        Returns:
            TaskExecutionResult: 任务结果，超时返回None
        """
        if task_execution_id not in self.running_tasks:
            return self.get_task_result(task_execution_id)
        
        try:
            future = self.running_tasks[task_execution_id]
            result = future.result(timeout=timeout)
            return result
            
        except Exception as e:
            self.logger.error(f"等待任务完成异常: {e}")
            return None
    
    def wait_for_all_tasks(self, timeout: Optional[float] = None) -> List[TaskExecutionResult]:
        """
        等待所有任务完成
        
        Args:
            timeout: 超时时间（秒），None表示无限等待
            
        Returns:
            List[TaskExecutionResult]: 所有任务结果
        """
        results = []
        
        if not self.running_tasks:
            return [result for result in self.task_results.values()]
        
        try:
            # 等待所有运行中的任务
            futures = list(self.running_tasks.values())
            for future in futures:
                try:
                    result = future.result(timeout=timeout)
                    results.append(result)
                except Exception as e:
                    self.logger.error(f"等待任务完成异常: {e}")
            
            return results
            
        except Exception as e:
            self.logger.error(f"等待所有任务完成异常: {e}")
            return results
    
    def add_completion_callback(self, callback: Callable[[TaskExecutionResult], None]):
        """添加任务完成回调函数"""
        self.task_completion_callbacks.append(callback)
    
    def _notify_completion(self, result: TaskExecutionResult):
        """通知任务完成"""
        for callback in self.task_completion_callbacks:
            try:
                callback(result)
            except Exception as e:
                self.logger.error(f"任务完成回调异常: {e}")
    
    def get_running_task_count(self) -> int:
        """获取正在运行的任务数量"""
        return len(self.running_tasks)
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        return {
            **self.stats,
            'running_tasks': len(self.running_tasks),
            'total_results': len(self.task_results),
            'success_rate': (self.stats['successful_tasks'] / self.stats['total_tasks'] * 100) if self.stats['total_tasks'] > 0 else 0.0
        }
    
    def cleanup(self):
        """清理资源"""
        self.logger.info("🧹 清理任务管理器资源")
        
        # 取消所有运行中的任务
        for task_id in list(self.running_tasks.keys()):
            self.cancel_task(task_id)
        
        # 关闭线程池
        self.executor.shutdown(wait=True)
        
        self.logger.info("✅ 任务管理器资源清理完成")


# 全局任务管理器实例
_task_manager_instance: Optional[TaskManager] = None
_task_manager_lock = threading.Lock()


def get_task_manager(max_concurrent_tasks: int = 5) -> TaskManager:
    """获取全局任务管理器实例"""
    global _task_manager_instance
    
    with _task_manager_lock:
        if _task_manager_instance is None:
            _task_manager_instance = TaskManager(max_concurrent_tasks)
        
        return _task_manager_instance


def cleanup_task_manager():
    """清理全局任务管理器"""
    global _task_manager_instance
    
    with _task_manager_lock:
        if _task_manager_instance:
            _task_manager_instance.cleanup()
            _task_manager_instance = None