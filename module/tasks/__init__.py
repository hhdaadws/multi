"""
任务系统模块 - 现代化任务执行架构

支持的任务类型:
- 扫码任务 (ScanTask)
- 寄养任务 (FosterTask) 
- 放卡任务 (FangkaTask)

主要特性:
- 多模拟器并发支持
- 现代化ADB操作
- 智能坐标生成
- 独立任务日志
- 状态机驱动
- 错误恢复机制

Usage:
    from module.tasks import FangkaTaskExecutor
    
    # 执行放卡任务
    executor = FangkaTaskExecutor(device_id="127.0.0.1:16384")
    success = executor.execute_task(task_data)
"""

# 任务执行器
from .fangka_task import FangkaTaskExecutor

# 任务管理器
from .task_manager import TaskManager, get_task_manager, cleanup_task_manager

# 任务状态和异常
from .task_states import TaskState, TaskType, FangkaState
from .exceptions import TaskError, TaskExecutionError, TaskTimeoutError

__version__ = "1.0.0"
__author__ = "Task System Team"

__all__ = [
    # 执行器
    'FangkaTaskExecutor',
    
    # 任务管理器
    'TaskManager',
    'get_task_manager', 
    'cleanup_task_manager',
    
    # 状态和异常
    'TaskState',
    'TaskType', 
    'FangkaState',
    'TaskError', 
    'TaskExecutionError',
    'TaskTimeoutError'
]