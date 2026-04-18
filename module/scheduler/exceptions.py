"""
调度器异常定义模块
"""

from typing import Optional, List


class SchedulerError(Exception):
    """调度器基础异常"""
    
    def __init__(self, message: str, scheduler_id: Optional[str] = None):
        self.message = message
        self.scheduler_id = scheduler_id
        super().__init__(self.message)
    
    def __str__(self):
        if self.scheduler_id:
            return f"[调度器 {self.scheduler_id}] {self.message}"
        return self.message


class DeviceError(SchedulerError):
    """设备相关异常"""
    
    def __init__(self, message: str, device_id: Optional[str] = None, scheduler_id: Optional[str] = None):
        self.device_id = device_id
        super().__init__(message, scheduler_id)
    
    def __str__(self):
        base_msg = self.message
        if self.device_id:
            base_msg = f"[设备 {self.device_id}] {base_msg}"
        if self.scheduler_id:
            base_msg = f"[调度器 {self.scheduler_id}] {base_msg}"
        return base_msg


class AllocationError(SchedulerError):
    """任务分配异常"""
    
    def __init__(self, message: str, task_id: Optional[str] = None, scheduler_id: Optional[str] = None):
        self.task_id = task_id
        super().__init__(message, scheduler_id)
    
    def __str__(self):
        base_msg = self.message
        if self.task_id:
            base_msg = f"[任务 {self.task_id}] {base_msg}"
        if self.scheduler_id:
            base_msg = f"[调度器 {self.scheduler_id}] {base_msg}"
        return base_msg


class DataSourceError(SchedulerError):
    """数据源异常"""
    
    def __init__(self, message: str, source_path: Optional[str] = None, scheduler_id: Optional[str] = None):
        self.source_path = source_path
        super().__init__(message, scheduler_id)
    
    def __str__(self):
        base_msg = self.message
        if self.source_path:
            base_msg = f"[数据源 {self.source_path}] {base_msg}"
        if self.scheduler_id:
            base_msg = f"[调度器 {self.scheduler_id}] {base_msg}"
        return base_msg


class TaskExecutionError(SchedulerError):
    """任务执行异常"""
    
    def __init__(self, message: str, task_id: Optional[str] = None, device_id: Optional[str] = None, 
                 error_code: Optional[int] = None, scheduler_id: Optional[str] = None):
        self.task_id = task_id
        self.device_id = device_id
        self.error_code = error_code
        super().__init__(message, scheduler_id)
    
    def __str__(self):
        parts = []
        if self.scheduler_id:
            parts.append(f"调度器 {self.scheduler_id}")
        if self.task_id:
            parts.append(f"任务 {self.task_id}")
        if self.device_id:
            parts.append(f"设备 {self.device_id}")
        
        prefix = "[" + ", ".join(parts) + "]" if parts else ""
        
        message = f"{prefix} {self.message}" if prefix else self.message
        
        if self.error_code:
            message += f" (错误码: {self.error_code})"
            
        return message


class SchedulerConfigError(SchedulerError):
    """调度器配置异常"""
    
    def __init__(self, message: str, config_key: Optional[str] = None, scheduler_id: Optional[str] = None):
        self.config_key = config_key
        super().__init__(message, scheduler_id)
    
    def __str__(self):
        base_msg = self.message
        if self.config_key:
            base_msg = f"[配置项 {self.config_key}] {base_msg}"
        if self.scheduler_id:
            base_msg = f"[调度器 {self.scheduler_id}] {base_msg}"
        return base_msg


class DeviceConnectionError(DeviceError):
    """设备连接异常"""
    
    def __init__(self, message: str, device_id: str, connection_type: Optional[str] = None, 
                 scheduler_id: Optional[str] = None):
        self.connection_type = connection_type
        super().__init__(message, device_id, scheduler_id)
    
    def __str__(self):
        base_msg = super().__str__()
        if self.connection_type:
            base_msg += f" (连接类型: {self.connection_type})"
        return base_msg


class TaskTimeoutError(TaskExecutionError):
    """任务执行超时异常"""
    
    def __init__(self, message: str, task_id: str, device_id: str, timeout_seconds: int, 
                 scheduler_id: Optional[str] = None):
        self.timeout_seconds = timeout_seconds
        super().__init__(message, task_id, device_id, scheduler_id=scheduler_id)
    
    def __str__(self):
        base_msg = super().__str__()
        base_msg += f" (超时时间: {self.timeout_seconds}秒)"
        return base_msg


class ResourceExhaustionError(SchedulerError):
    """资源耗尽异常"""
    
    def __init__(self, message: str, resource_type: str, available: int, required: int, 
                 scheduler_id: Optional[str] = None):
        self.resource_type = resource_type
        self.available = available
        self.required = required
        super().__init__(message, scheduler_id)
    
    def __str__(self):
        base_msg = super().__str__()
        base_msg += f" (资源: {self.resource_type}, 可用: {self.available}, 需要: {self.required})"
        return base_msg