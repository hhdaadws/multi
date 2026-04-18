"""
任务分配器模块 - 智能分配任务到可用设备
"""

import time
import random
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Set, Tuple
from enum import Enum
from dataclasses import dataclass

from module.base.logger_manager import logger
from module.base.task import task
from .scheduler_states import DeviceInfo, DeviceState, TaskAllocation, TaskPriority
from .exceptions import AllocationError, DeviceError


class AllocationStrategy(Enum):
    """任务分配策略"""
    ROUND_ROBIN = "轮询分配"          # 轮流分配给设备
    LEAST_BUSY = "最少忙碌"           # 分配给最空闲的设备
    RANDOM = "随机分配"               # 随机选择设备
    PRIORITY_BASED = "基于优先级"     # 根据任务优先级分配
    LOAD_BALANCED = "负载均衡"        # 综合考虑设备负载
    DEVICE_AFFINITY = "设备亲和性"    # 相同任务类型倾向于同一设备


@dataclass
class AllocationRequest:
    """任务分配请求"""
    task_obj: task
    priority: TaskPriority
    preferred_devices: Optional[List[str]] = None
    excluded_devices: Optional[List[str]] = None
    max_retries: int = 3
    timeout_seconds: int = 1800  # 30分钟默认超时


class TaskAllocator:
    """任务分配器 - 负责将任务智能分配给可用设备"""
    
    def __init__(self, strategy: AllocationStrategy = AllocationStrategy.LOAD_BALANCED):
        """
        初始化任务分配器
        
        Args:
            strategy: 分配策略
        """
        self.strategy = strategy
        self.devices: Dict[str, DeviceInfo] = {}
        self.allocations: Dict[str, TaskAllocation] = {}  # task_id -> allocation
        self.device_allocations: Dict[str, Set[str]] = {}  # device_id -> set of task_ids
        self.round_robin_index = 0
        self.device_task_history: Dict[str, List[str]] = {}  # 设备任务类型历史
        
        logger.info(f"任务分配器初始化 - 策略: {strategy.value}")
    
    def register_device(self, device_id: str, device_info: Optional[DeviceInfo] = None):
        """
        注册设备
        
        Args:
            device_id: 设备ID
            device_info: 设备信息，如果为None则创建默认信息
        """
        if device_info is None:
            device_info = DeviceInfo(
                device_id=device_id,
                state=DeviceState.OFFLINE
            )
        
        self.devices[device_id] = device_info
        self.device_allocations[device_id] = set()
        self.device_task_history[device_id] = []
        
        logger.info(f"设备已注册: {device_id}")
    
    def unregister_device(self, device_id: str):
        """注销设备"""
        if device_id in self.devices:
            # 检查是否有正在执行的任务
            if device_id in self.device_allocations and self.device_allocations[device_id]:
                logger.warning(f"设备 {device_id} 仍有正在执行的任务，强制注销")
                # 清理该设备的所有分配
                task_ids_to_remove = list(self.device_allocations[device_id])
                for task_id in task_ids_to_remove:
                    self.deallocate_task(task_id)
            
            del self.devices[device_id]
            del self.device_allocations[device_id]
            del self.device_task_history[device_id]
            
            logger.info(f"设备已注销: {device_id}")
    
    def update_device_state(self, device_id: str, new_state: DeviceState):
        """更新设备状态"""
        if device_id not in self.devices:
            raise DeviceError(f"设备未注册: {device_id}")
        
        old_state = self.devices[device_id].state
        self.devices[device_id].state = new_state
        self.devices[device_id].last_activity = datetime.now()
        
        logger.debug(f"设备状态更新: {device_id} {old_state.value} -> {new_state.value}")
    
    def allocate_task(self, request: AllocationRequest) -> Optional[str]:
        """
        分配任务
        
        Args:
            request: 分配请求
            
        Returns:
            Optional[str]: 分配到的设备ID，如果无法分配返回None
        """
        task_obj = request.task_obj
        task_id = str(task_obj.id)
        
        logger.info(f"开始分配任务: ID={task_id}, 用户={task_obj.name}, 优先级={request.priority.value}")
        
        try:
            # 检查任务是否已经被分配
            if task_id in self.allocations:
                existing_allocation = self.allocations[task_id]
                logger.warning(f"任务 {task_id} 已分配给设备 {existing_allocation.device_id}")
                return existing_allocation.device_id
            
            # 获取可用设备
            available_devices = self._get_available_devices(request)
            logger.info(f"🔍 任务 {task_id} 可用设备列表: {available_devices}")
            if not available_devices:
                logger.warning(f"❌ 无可用设备执行任务 {task_id}")
                return None
            
            # 根据策略选择设备
            selected_device = self._select_device(available_devices, request)
            if not selected_device:
                logger.error(f"❌ 选择设备失败: 任务 {task_id}")
                return None
            
            logger.info(f"✅ 任务 {task_id} 选中设备: {selected_device} (策略: {self.strategy.value})")
            
            # 创建任务分配
            task_type = self._get_task_type(task_obj)
            allocation = TaskAllocation(
                task_id=task_id,
                device_id=selected_device,
                allocated_at=datetime.now(),
                priority=request.priority,
                task_type=task_type,
                estimated_duration=self._estimate_task_duration(task_obj, task_type)
            )
            
            # 记录分配信息
            self.allocations[task_id] = allocation
            self.device_allocations[selected_device].add(task_id)
            
            # 更新设备状态
            self.devices[selected_device].state = DeviceState.BUSY
            self.devices[selected_device].current_task_id = task_id
            
            # 记录设备任务历史
            self.device_task_history[selected_device].append(task_type)
            # 限制历史记录长度
            if len(self.device_task_history[selected_device]) > 10:
                self.device_task_history[selected_device] = self.device_task_history[selected_device][-10:]
            
            logger.info(f"任务分配成功: {task_id} -> {selected_device} ({task_type})")
            return selected_device
            
        except Exception as e:
            logger.error(f"任务分配异常: {e}")
            return None
    
    def deallocate_task(self, task_id: str, success: bool = False):
        """
        释放任务分配
        
        Args:
            task_id: 任务ID
            success: 任务是否执行成功
        """
        task_id = str(task_id)
        
        if task_id not in self.allocations:
            logger.warning(f"尝试释放未分配的任务: {task_id}")
            return
        
        allocation = self.allocations[task_id]
        device_id = allocation.device_id
        
        # 移除分配记录
        del self.allocations[task_id]
        if device_id in self.device_allocations:
            self.device_allocations[device_id].discard(task_id)
        
        # 更新设备状态
        if device_id in self.devices:
            device_info = self.devices[device_id]
            device_info.current_task_id = None
            device_info.update_task_result(success)
            
            # 如果设备没有其他任务，设置为空闲
            if not self.device_allocations[device_id]:
                device_info.state = DeviceState.IDLE
        
        execution_time = (datetime.now() - allocation.allocated_at).total_seconds()
        logger.info(f"任务分配已释放: {task_id} ({device_id}) - 成功={success}, 耗时={execution_time:.1f}秒")
    
    def _get_available_devices(self, request: AllocationRequest) -> List[str]:
        """获取可用设备列表"""
        available = []
        
        logger.info(f"🔍 检查可用设备 (总设备数: {len(self.devices)})")
        for device_id, device_info in self.devices.items():
            logger.info(f"   设备 {device_id}: 状态={device_info.state.value}, 可用={device_info.is_available}")
            
            # 检查设备是否在线且空闲
            if not device_info.is_available:
                logger.info(f"   └─ ❌ 设备不可用: {device_id}")
                continue
            
            # 检查设备是否有正在执行的任务
            active_tasks = self.device_allocations.get(device_id, set())
            if active_tasks:
                logger.info(f"   └─ ❌ 设备有活跃任务: {device_id} (任务数: {len(active_tasks)})")
                continue
            
            # 检查首选设备
            if request.preferred_devices and device_id not in request.preferred_devices:
                logger.info(f"   └─ ❌ 不在首选设备列表: {device_id}")
                continue
            
            # 检查排除设备
            if request.excluded_devices and device_id in request.excluded_devices:
                logger.info(f"   └─ ❌ 在排除设备列表: {device_id}")
                continue
            
            # 检查设备错误次数
            if device_info.error_count > 5:  # 错误次数过多的设备暂时排除
                logger.info(f"   └─ ❌ 错误次数过多: {device_id} ({device_info.error_count}次)")
                continue
            
            logger.info(f"   └─ ✅ 设备可用: {device_id}")
            available.append(device_id)
        
        logger.debug(f"可用设备: {available}")
        return available
    
    def _select_device(self, available_devices: List[str], request: AllocationRequest) -> Optional[str]:
        """根据策略选择设备"""
        if not available_devices:
            return None
        
        if len(available_devices) == 1:
            return available_devices[0]
        
        try:
            if self.strategy == AllocationStrategy.ROUND_ROBIN:
                return self._select_round_robin(available_devices)
            
            elif self.strategy == AllocationStrategy.LEAST_BUSY:
                return self._select_least_busy(available_devices)
            
            elif self.strategy == AllocationStrategy.RANDOM:
                return random.choice(available_devices)
            
            elif self.strategy == AllocationStrategy.PRIORITY_BASED:
                return self._select_priority_based(available_devices, request)
            
            elif self.strategy == AllocationStrategy.LOAD_BALANCED:
                return self._select_load_balanced(available_devices, request)
            
            elif self.strategy == AllocationStrategy.DEVICE_AFFINITY:
                return self._select_device_affinity(available_devices, request)
            
            else:
                # 默认使用轮询
                return self._select_round_robin(available_devices)
                
        except Exception as e:
            logger.error(f"设备选择异常: {e}")
            return available_devices[0]  # 降级到简单选择
    
    def _select_round_robin(self, devices: List[str]) -> str:
        """轮询选择设备"""
        device = devices[self.round_robin_index % len(devices)]
        self.round_robin_index += 1
        return device
    
    def _select_least_busy(self, devices: List[str]) -> str:
        """选择最空闲的设备"""
        def get_busy_score(device_id: str) -> float:
            device_info = self.devices[device_id]
            active_tasks = len(self.device_allocations[device_id])
            error_penalty = device_info.error_count * 0.1
            return active_tasks + error_penalty
        
        return min(devices, key=get_busy_score)
    
    def _select_priority_based(self, devices: List[str], request: AllocationRequest) -> str:
        """基于优先级选择设备"""
        if request.priority in [TaskPriority.HIGH, TaskPriority.URGENT]:
            # 高优先级任务选择最空闲的设备
            return self._select_least_busy(devices)
        else:
            # 低优先级任务使用轮询
            return self._select_round_robin(devices)
    
    def _select_load_balanced(self, devices: List[str], request: AllocationRequest) -> str:
        """负载均衡选择设备"""
        def calculate_score(device_id: str) -> float:
            device_info = self.devices[device_id]
            
            # 基础分数：当前任务数量
            active_tasks = len(self.device_allocations[device_id])
            score = active_tasks * 10
            
            # 错误率惩罚
            if device_info.total_tasks_executed > 0:
                error_rate = device_info.failed_tasks / device_info.total_tasks_executed
                score += error_rate * 20
            
            # 设备错误次数惩罚
            score += device_info.error_count * 5
            
            # 任务类型亲和性奖励
            task_type = self._get_task_type(request.task_obj)
            if device_id in self.device_task_history:
                recent_types = self.device_task_history[device_id][-3:]  # 最近3个任务
                if recent_types and recent_types[-1] == task_type:
                    score -= 2  # 相同类型的任务给予小幅奖励
            
            return score
        
        return min(devices, key=calculate_score)
    
    def _select_device_affinity(self, devices: List[str], request: AllocationRequest) -> str:
        """基于设备亲和性选择"""
        task_type = self._get_task_type(request.task_obj)
        
        # 优先选择最近执行过相同类型任务的设备
        for device_id in devices:
            if device_id in self.device_task_history:
                recent_types = self.device_task_history[device_id][-3:]
                if recent_types and recent_types[-1] == task_type:
                    return device_id
        
        # 否则使用负载均衡策略
        return self._select_load_balanced(devices, request)
    
    def _get_task_type(self, task_obj: task) -> str:
        """获取任务类型"""
        fangka_type = getattr(task_obj, 'fangka_type', '无')
        
        # 根据实际放卡类型判断任务类型
        if fangka_type == '无':
            return "寄养"
        else:
            return "放卡"
    
    def _estimate_task_duration(self, task_obj: task, task_type: str) -> int:
        """估算任务执行时间（秒）"""
        base_durations = {
            "寄养": 300,      # 5分钟
            "放卡": 600,      # 10分钟
            "寄养优先": 900,   # 15分钟
        }
        
        return base_durations.get(task_type, 300)
    
    def get_device_load(self, device_id: str) -> Dict[str, any]:
        """获取设备负载信息"""
        if device_id not in self.devices:
            raise DeviceError(f"设备未注册: {device_id}")
        
        device_info = self.devices[device_id]
        active_tasks = len(self.device_allocations[device_id])
        
        return {
            'device_id': device_id,
            'state': device_info.state.value,
            'active_tasks': active_tasks,
            'current_task_id': device_info.current_task_id,
            'total_tasks_executed': device_info.total_tasks_executed,
            'successful_tasks': device_info.successful_tasks,
            'failed_tasks': device_info.failed_tasks,
            'success_rate': device_info.success_rate,
            'error_count': device_info.error_count,
            'last_activity': device_info.last_activity.isoformat() if device_info.last_activity else None
        }
    
    def get_allocation_info(self, task_id: str) -> Optional[Dict[str, any]]:
        """获取任务分配信息"""
        task_id = str(task_id)
        if task_id not in self.allocations:
            return None
        
        allocation = self.allocations[task_id]
        return {
            'task_id': allocation.task_id,
            'device_id': allocation.device_id,
            'allocated_at': allocation.allocated_at.isoformat(),
            'priority': allocation.priority.value,
            'task_type': allocation.task_type,
            'estimated_duration': allocation.estimated_duration,
            'retry_count': allocation.retry_count
        }
    
    def get_statistics(self) -> Dict[str, any]:
        """获取分配器统计信息"""
        total_devices = len(self.devices)
        online_devices = sum(1 for d in self.devices.values() if d.state != DeviceState.OFFLINE)
        idle_devices = sum(1 for d in self.devices.values() if d.state == DeviceState.IDLE)
        busy_devices = sum(1 for d in self.devices.values() if d.state == DeviceState.BUSY)
        
        total_allocations = len(self.allocations)
        
        # 计算成功率
        total_executed = sum(d.total_tasks_executed for d in self.devices.values())
        total_successful = sum(d.successful_tasks for d in self.devices.values())
        success_rate = (total_successful / total_executed * 100) if total_executed > 0 else 0
        
        return {
            'strategy': self.strategy.value,
            'total_devices': total_devices,
            'online_devices': online_devices,
            'idle_devices': idle_devices,
            'busy_devices': busy_devices,
            'active_allocations': total_allocations,
            'total_tasks_executed': total_executed,
            'total_successful_tasks': total_successful,
            'overall_success_rate': round(success_rate, 2),
            'device_utilization': round((busy_devices / online_devices * 100) if online_devices > 0 else 0, 2)
        }
    
    def cleanup_stale_allocations(self, max_age_hours: int = 2):
        """清理过期的任务分配"""
        cutoff_time = datetime.now() - timedelta(hours=max_age_hours)
        stale_tasks = []
        
        for task_id, allocation in self.allocations.items():
            if allocation.allocated_at < cutoff_time:
                stale_tasks.append(task_id)
        
        for task_id in stale_tasks:
            logger.warning(f"清理过期任务分配: {task_id}")
            self.deallocate_task(task_id, success=False)
        
        if stale_tasks:
            logger.info(f"清理了 {len(stale_tasks)} 个过期任务分配")
    
    def reset_device_errors(self, device_id: str):
        """重置设备错误计数"""
        if device_id in self.devices:
            self.devices[device_id].error_count = 0
            logger.info(f"设备错误计数已重置: {device_id}")
    
    def set_strategy(self, new_strategy: AllocationStrategy):
        """更改分配策略"""
        old_strategy = self.strategy
        self.strategy = new_strategy
        logger.info(f"分配策略已更改: {old_strategy.value} -> {new_strategy.value}")