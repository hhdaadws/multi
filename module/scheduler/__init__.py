"""
任务调度器模块 - 多模拟器任务分配与调度

主要功能:
- 多模拟器并发任务执行
- 本地data.json数据源支持  
- 智能任务分配算法
- 实时任务状态监控
- 负载均衡与设备管理

支持的执行模式:
- 本地模式: 读取data.json任务数据
- 云端模式: 从API服务器获取任务

Usage:
    from module.scheduler import MultiDeviceScheduler
    
    # 初始化调度器
    scheduler = MultiDeviceScheduler()
    
    # 添加模拟器设备
    scheduler.add_device("127.0.0.1:16384")
    
    # 启动本地模式任务调度
    scheduler.start_local_mode()
"""

# 核心调度器
from .multi_device_scheduler import MultiDeviceScheduler

# 数据源管理
from .data_source import LocalDataSource, TaskDataLoader

# 任务分配器
from .task_allocator import TaskAllocator, AllocationStrategy, AllocationRequest

# 调度策略
from .scheduler_states import SchedulerState, DeviceState, TaskPriority

# 异常定义
from .exceptions import (
    SchedulerError, DeviceError, AllocationError, DataSourceError, 
    TaskExecutionError, DeviceConnectionError, TaskTimeoutError
)

__version__ = "1.0.0"
__author__ = "Scheduler System Team"

__all__ = [
    # 核心调度器
    'MultiDeviceScheduler',
    
    # 数据源
    'LocalDataSource',
    'TaskDataLoader',
    
    # 任务分配
    'TaskAllocator', 
    'AllocationStrategy',
    'AllocationRequest',
    
    # 状态管理
    'SchedulerState',
    'DeviceState',
    'TaskPriority',
    
    # 异常
    'SchedulerError',
    'DeviceError', 
    'AllocationError',
    'DataSourceError',
    'TaskExecutionError',
    'DeviceConnectionError',
    'TaskTimeoutError'
]