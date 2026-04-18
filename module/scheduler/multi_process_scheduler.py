"""
多进程设备调度器 - 彻底解决设备同步问题
每个设备运行在独立进程中，完全隔离内存空间和状态
"""

import multiprocessing
import time
import queue
import json
import threading
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Any
from enum import Enum
from datetime import datetime

from module.base.logger_manager import logger
from module.base.task import task


class ProcessTaskState(Enum):
    """进程任务状态"""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class ProcessTaskInfo:
    """进程任务信息"""
    task_id: str
    device_id: str
    task_data_json: str  # 序列化的任务数据
    state: ProcessTaskState
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    result: Optional[Any] = None
    error_message: Optional[str] = None
    process_id: Optional[int] = None


def device_process_worker(device_id: str, task_queue: multiprocessing.Queue, result_queue: multiprocessing.Queue):
    """
    设备进程工作函数 - 在独立进程中运行
    
    Args:
        device_id: 设备ID
        task_queue: 任务队列
        result_queue: 结果队列
    """
    import sys
    import os
    
    # 确保能导入模块
    sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    
    try:
        # 在独立进程中设置设备上下文
        from module.base.method.adb import set_current_adb_device, get_current_adb_device
        set_current_adb_device(device_id)
        
        # 验证设备上下文设置
        current_device = get_current_adb_device()
        print(f"[进程{os.getpid()}] 设备{device_id} 工作进程启动")
        print(f"[进程{os.getpid()}] 验证当前设备上下文: {current_device}")
        
        if current_device != device_id:
            print(f"[进程{os.getpid()}] 警告：设备上下文设置失败！期望:{device_id} 实际:{current_device}")
        
        # 导入任务执行模块
        from module.tasks.task_manager import get_task_manager
        task_manager = get_task_manager(max_concurrent_tasks=1)  # 每个进程只执行一个任务
        
        while True:
            try:
                # 从队列获取任务（阻塞等待）
                task_info_dict = task_queue.get(timeout=30)  # 30秒超时
                
                if task_info_dict is None:  # 退出信号
                    print(f"[进程{os.getpid()}] 设备{device_id} 收到退出信号")
                    break
                
                # 反序列化任务信息
                task_info = ProcessTaskInfo(**task_info_dict)
                print(f"[进程{os.getpid()}] 设备{device_id} 接收任务: {task_info.task_id}")
                
                # 反序列化任务数据
                task_data_dict = json.loads(task_info.task_data_json)
                
                # 创建task对象，提供所有必需参数
                task_data = task(
                    server=task_data_dict.get('server', ''),
                    id=task_data_dict.get('id', 0),
                    year=task_data_dict.get('year', 2025),
                    month=task_data_dict.get('month', 1),
                    day=task_data_dict.get('day', 1),
                    hour=task_data_dict.get('hour', 0),
                    minute=task_data_dict.get('minute', 0),
                    name=task_data_dict.get('name', ''),
                    kuaqu=task_data_dict.get('kuaqu', '否'),
                    mode=task_data_dict.get('mode', '勾玉优先'),
                    fangka_type=task_data_dict.get('fangka_type', '无'),
                    expiration_year=task_data_dict.get('expiration_year', 2025),
                    expiration_month=task_data_dict.get('expiration_month', 12),
                    expiration_day=task_data_dict.get('expiration_day', 31)
                )
                
                # 设置其他属性
                for key, value in task_data_dict.items():
                    if hasattr(task_data, key):
                        setattr(task_data, key, value)
                
                # 更新任务状态
                task_info.state = ProcessTaskState.RUNNING
                task_info.start_time = time.time()
                task_info.process_id = os.getpid()
                
                # 发送状态更新
                result_queue.put(asdict(task_info))
                
                # 在任务执行前再次验证设备上下文
                verify_device = get_current_adb_device()
                print(f"[进程{os.getpid()}] 任务执行前验证设备: {verify_device}")
                if verify_device != device_id:
                    print(f"[进程{os.getpid()}] 严重警告：设备上下文已改变！重新设置...")
                    set_current_adb_device(device_id)
                    verify_device = get_current_adb_device()
                    print(f"[进程{os.getpid()}] 重新设置后验证: {verify_device}")
                
                # 执行任务
                try:
                    if hasattr(task_data, 'fangka_type') and task_data.fangka_type != "无":
                        # 放卡任务
                        execution_id = task_manager.execute_fangka_task(task_data, device_id)
                        result = task_manager.wait_for_task(execution_id)
                    else:
                        # 寄养任务
                        execution_id = task_manager.execute_jiyang_task(task_data, device_id)
                        result = task_manager.wait_for_task(execution_id)
                    
                    # 任务完成
                    task_info.state = ProcessTaskState.COMPLETED
                    task_info.end_time = time.time()
                    task_info.result = result.success if result else False
                    task_info.error_message = result.error_message if result and result.error_message else None
                    
                    print(f"[进程{os.getpid()}] 设备{device_id} 任务完成: {task_info.task_id}")
                    
                except Exception as e:
                    # 任务失败
                    task_info.state = ProcessTaskState.FAILED
                    task_info.end_time = time.time()
                    task_info.error_message = str(e)
                    
                    print(f"[进程{os.getpid()}] 设备{device_id} 任务失败: {task_info.task_id} - {e}")
                
                # 发送最终结果
                result_queue.put(asdict(task_info))
                
            except queue.Empty:
                # 队列超时，继续等待
                continue
            except Exception as e:
                print(f"[进程{os.getpid()}] 设备{device_id} 处理任务异常: {e}")
                continue
                
    except Exception as e:
        print(f"[进程{os.getpid()}] 设备{device_id} 工作进程异常: {e}")
    finally:
        print(f"[进程{os.getpid()}] 设备{device_id} 工作进程退出")


class MultiProcessScheduler:
    """多进程设备调度器"""
    
    def __init__(self, device_list: List[str]):
        """
        初始化多进程调度器
        
        Args:
            device_list: 设备列表
        """
        self.device_list = device_list
        self.device_processes: Dict[str, multiprocessing.Process] = {}
        self.task_queues: Dict[str, multiprocessing.Queue] = {}
        self.result_queue = multiprocessing.Queue()
        
        # 任务管理
        self.running_tasks: Dict[str, ProcessTaskInfo] = {}
        self.completed_tasks: Dict[str, ProcessTaskInfo] = {}
        
        # 统计信息
        self.stats = {
            'total_tasks': 0,
            'completed_tasks': 0,
            'failed_tasks': 0,
            'running_tasks': 0
        }
        
        # 回调函数列表
        self.task_completion_callbacks = []
        
        # 启动结果处理线程
        self.result_thread = threading.Thread(target=self._process_results, daemon=True)
        self.result_thread_running = True
        self.result_thread.start()
        
        logger.info(f"🚀 多进程调度器初始化完成 - 设备: {device_list}")
    
    def start_device_processes(self):
        """启动设备进程"""
        for device_id in self.device_list:
            # 为每个设备创建任务队列
            task_queue = multiprocessing.Queue()
            self.task_queues[device_id] = task_queue
            
            # 创建设备进程
            process = multiprocessing.Process(
                target=device_process_worker,
                args=(device_id, task_queue, self.result_queue),
                name=f"Device-{device_id}"
            )
            
            process.start()
            self.device_processes[device_id] = process
            
            logger.info(f"📱 设备进程已启动: {device_id} (PID: {process.pid})")
    
    def submit_task(self, task_data: task, device_id: str) -> str:
        """
        提交任务到指定设备
        
        Args:
            task_data: 任务数据
            device_id: 设备ID
            
        Returns:
            str: 任务ID
        """
        if device_id not in self.device_list:
            raise ValueError(f"未知设备: {device_id}")
        
        # 生成任务ID
        task_id = f"task_{device_id}_{int(time.time() * 1000)}"
        
        # 序列化任务数据
        task_data_dict = {
            'id': getattr(task_data, 'id', ''),
            'name': getattr(task_data, 'name', ''),
            'server': getattr(task_data, 'server', ''),
            'fangka_type': getattr(task_data, 'fangka_type', '无'),
            'device': device_id,
            # 添加其他需要的属性
        }
        
        task_data_json = json.dumps(task_data_dict, ensure_ascii=False)
        
        # 创建任务信息
        task_info = ProcessTaskInfo(
            task_id=task_id,
            device_id=device_id,
            task_data_json=task_data_json,
            state=ProcessTaskState.PENDING
        )
        
        # 添加到运行任务列表
        self.running_tasks[task_id] = task_info
        
        # 发送到设备队列
        self.task_queues[device_id].put(asdict(task_info))
        
        self.stats['total_tasks'] += 1
        self.stats['running_tasks'] += 1
        
        logger.info(f"📋 任务已提交: {task_id} -> 设备{device_id}")
        return task_id
    
    def _process_results(self):
        """处理结果队列（运行在单独线程中）"""
        while self.result_thread_running:
            try:
                # 获取结果（阻塞等待）
                result_dict = self.result_queue.get(timeout=1)
                
                if result_dict is None:  # 退出信号
                    break
                
                # 更新任务状态
                task_info = ProcessTaskInfo(**result_dict)
                task_id = task_info.task_id
                
                if task_id in self.running_tasks:
                    self.running_tasks[task_id] = task_info
                    
                    # 如果任务完成，移动到完成列表
                    if task_info.state in [ProcessTaskState.COMPLETED, ProcessTaskState.FAILED]:
                        self.completed_tasks[task_id] = task_info
                        del self.running_tasks[task_id]
                        
                        self.stats['running_tasks'] -= 1
                        if task_info.state == ProcessTaskState.COMPLETED:
                            self.stats['completed_tasks'] += 1
                        else:
                            self.stats['failed_tasks'] += 1
                        
                        duration = task_info.end_time - task_info.start_time if task_info.end_time and task_info.start_time else 0
                        logger.info(f"✅ 任务完成: {task_id} 状态:{task_info.state.value} 耗时:{duration:.1f}秒")
                        
                        # 调用回调函数
                        self._notify_task_completion(task_info)
                
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"处理结果异常: {e}")
    
    def get_task_status(self, task_id: str) -> Optional[ProcessTaskInfo]:
        """获取任务状态"""
        if task_id in self.running_tasks:
            return self.running_tasks[task_id]
        elif task_id in self.completed_tasks:
            return self.completed_tasks[task_id]
        return None
    
    def get_running_tasks_count(self) -> int:
        """获取运行中任务数量"""
        return len(self.running_tasks)
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        return {
            **self.stats,
            'active_processes': len([p for p in self.device_processes.values() if p.is_alive()])
        }
    
    def add_task_completion_callback(self, callback):
        """添加任务完成回调函数"""
        self.task_completion_callbacks.append(callback)
    
    def _notify_task_completion(self, task_info: ProcessTaskInfo):
        """通知任务完成"""
        for callback in self.task_completion_callbacks:
            try:
                callback(task_info)
            except Exception as e:
                logger.error(f"任务完成回调异常: {e}")
    
    def shutdown(self):
        """关闭调度器"""
        logger.info("🛑 开始关闭多进程调度器...")
        
        # 停止结果处理线程
        self.result_thread_running = False
        self.result_queue.put(None)
        
        # 发送退出信号给所有设备进程
        for device_id, task_queue in self.task_queues.items():
            task_queue.put(None)
        
        # 等待所有进程退出
        for device_id, process in self.device_processes.items():
            process.join(timeout=10)
            if process.is_alive():
                logger.warning(f"强制终止设备进程: {device_id}")
                process.terminate()
                process.join()
        
        # 等待结果线程退出
        if self.result_thread.is_alive():
            self.result_thread.join(timeout=5)
        
        logger.info("✅ 多进程调度器已关闭")
    
    def get_device_status(self) -> Dict[str, str]:
        """获取设备状态"""
        status = {}
        for device_id, process in self.device_processes.items():
            if process.is_alive():
                # 检查设备是否有正在运行的任务
                device_tasks = [task for task in self.running_tasks.values() if task.device_id == device_id]
                if device_tasks:
                    status[device_id] = "BUSY"
                else:
                    status[device_id] = "IDLE"
            else:
                status[device_id] = "DEAD"
        
        return status