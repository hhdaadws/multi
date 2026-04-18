"""
调度器状态定义模块
"""

from enum import Enum, auto
from dataclasses import dataclass
from typing import Optional, Dict, Any
from datetime import datetime


class SchedulerState(Enum):
    """调度器状态"""
    STOPPED = "停止"
    STARTING = "启动中"
    RUNNING = "运行中"
    PAUSED = "暂停"
    STOPPING = "停止中"
    ERROR = "错误"


class DeviceState(Enum):
    """设备状态"""
    OFFLINE = "离线"
    ONLINE = "在线"  
    IDLE = "空闲"
    BUSY = "忙碌"
    ERROR = "错误"
    CONNECTING = "连接中"
    DISCONNECTING = "断开中"


class TaskPriority(Enum):
    """任务优先级"""
    LOW = 1
    NORMAL = 2
    HIGH = 3
    URGENT = 4


@dataclass
class DeviceInfo:
    """设备信息"""
    device_id: str
    state: DeviceState
    current_task_id: Optional[str] = None
    last_activity: Optional[datetime] = None
    error_count: int = 0
    total_tasks_executed: int = 0
    successful_tasks: int = 0
    failed_tasks: int = 0
    
    @property
    def success_rate(self) -> float:
        """任务成功率"""
        if self.total_tasks_executed == 0:
            return 0.0
        return self.successful_tasks / self.total_tasks_executed * 100
    
    @property  
    def is_available(self) -> bool:
        """设备是否可用"""
        return self.state in [DeviceState.ONLINE, DeviceState.IDLE]
    
    def update_task_result(self, success: bool):
        """更新任务执行结果"""
        self.total_tasks_executed += 1
        if success:
            self.successful_tasks += 1
        else:
            self.failed_tasks += 1
        self.last_activity = datetime.now()


@dataclass
class TaskAllocation:
    """任务分配信息"""
    task_id: str
    device_id: str
    allocated_at: datetime
    priority: TaskPriority
    task_type: str
    estimated_duration: int  # 预估执行时间(秒)
    retry_count: int = 0
    
    @property
    def is_high_priority(self) -> bool:
        """是否为高优先级任务"""
        return self.priority in [TaskPriority.HIGH, TaskPriority.URGENT]


@dataclass
class SchedulerStats:
    """调度器统计信息"""
    total_devices: int = 0
    online_devices: int = 0
    idle_devices: int = 0
    busy_devices: int = 0
    total_tasks: int = 0
    pending_tasks: int = 0
    running_tasks: int = 0
    completed_tasks: int = 0
    failed_tasks: int = 0
    uptime_seconds: int = 0
    
    @property
    def device_utilization(self) -> float:
        """设备利用率"""
        if self.online_devices == 0:
            return 0.0
        return self.busy_devices / self.online_devices * 100
    
    @property
    def task_success_rate(self) -> float:
        """任务成功率"""
        total_finished = self.completed_tasks + self.failed_tasks
        if total_finished == 0:
            return 0.0
        return self.completed_tasks / total_finished * 100
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return {
            'total_devices': self.total_devices,
            'online_devices': self.online_devices,
            'idle_devices': self.idle_devices,
            'busy_devices': self.busy_devices,
            'total_tasks': self.total_tasks,
            'pending_tasks': self.pending_tasks,
            'running_tasks': self.running_tasks,
            'completed_tasks': self.completed_tasks,
            'failed_tasks': self.failed_tasks,
            'uptime_seconds': self.uptime_seconds,
            'device_utilization': round(self.device_utilization, 2),
            'task_success_rate': round(self.task_success_rate, 2)
        }