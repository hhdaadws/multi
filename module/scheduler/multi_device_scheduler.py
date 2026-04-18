"""
多设备任务调度器 - 核心调度模块

负责协调多个模拟器设备执行任务，包括：
- 任务队列管理
- 设备状态监控
- 智能任务分配
- 执行结果处理
- 本地模式数据源集成
"""

import time
import threading
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Callable, Set
from concurrent.futures import ThreadPoolExecutor, Future
from queue import Queue, Empty
import json

from module.base.logger_manager import logger
from module.adb import get_multi_device_adb
from module.tasks import get_task_manager, TaskManager
from module.base.task import task

from .scheduler_states import SchedulerState, DeviceState, DeviceInfo, SchedulerStats
from .data_source import LocalDataSource
from .task_allocator import TaskAllocator, AllocationStrategy, AllocationRequest, TaskPriority
from .exceptions import SchedulerError, DeviceError, AllocationError
from ..ocr.ocr import v4timeocr


class MultiDeviceScheduler:
    """多设备任务调度器"""
    
    def __init__(self, max_concurrent_devices: int = 5):
        """
        初始化多设备调度器
        
        Args:
            max_concurrent_devices: 最大并发设备数
        """
        self.scheduler_id = f"scheduler_{int(time.time())}"
        self.max_concurrent_devices = max_concurrent_devices
        
        # 状态管理
        self.state = SchedulerState.STOPPED
        self.start_time: Optional[datetime] = None
        
        # 核心组件
        self.adb_controller = get_multi_device_adb()
        self.task_manager = get_task_manager(max_concurrent_devices)
        self.data_source = LocalDataSource()
        self.task_allocator = TaskAllocator(AllocationStrategy.LOAD_BALANCED)
        
        # 线程管理
        self.scheduler_thread: Optional[threading.Thread] = None
        self.device_monitor_thread: Optional[threading.Thread] = None
        self.running = False
        self.paused = False
        self.thread_lock = threading.RLock()
        
        # 设备管理
        self.registered_devices: Set[str] = set()
        self.device_executors: Dict[str, ThreadPoolExecutor] = {}
        self.device_futures: Dict[str, Future] = {}  # device_id -> current_task_future
        
        # 任务队列
        self.pending_tasks: Queue = Queue()
        self.completed_tasks: List[Dict] = []
        self.failed_tasks: List[Dict] = []
        
        # 回调函数
        self.task_completion_callbacks: List[Callable] = []
        self.device_status_callbacks: List[Callable] = []
        
        # 统计信息
        self.stats = SchedulerStats()
        
        # 配置
        self.check_interval = 10  # 任务检查间隔(秒)
        self.device_monitor_interval = 30  # 设备监控间隔(秒)
        self.max_task_retries = 3
        
        logger.info(f"🚀 多设备调度器初始化完成 - ID: {self.scheduler_id}")
    
    def add_device(self, device_id: str) -> bool:
        """
        添加设备到调度器
        
        Args:
            device_id: 设备ID (如: "127.0.0.1:16384")
            
        Returns:
            bool: 添加是否成功
        """
        try:
            if device_id in self.registered_devices:
                logger.warning(f"设备已存在: {device_id}")
                return True
            
            # 尝试连接设备
            logger.info(f"🔌 连接设备: {device_id}")
            host, port = device_id.split(':')
            connected = self.adb_controller.connect_device(host, port)
            
            if not connected:
                logger.error(f"❌ 设备连接失败: {device_id}")
                return False
            
            # 检查设备是否在线
            online_devices = self.adb_controller.get_online_devices()
            if device_id not in online_devices:
                logger.error(f"❌ 设备不在线: {device_id}")
                return False
            
            # 创建设备信息
            device_info = DeviceInfo(
                device_id=device_id,
                state=DeviceState.IDLE,
                last_activity=datetime.now()
            )
            
            # 注册到分配器
            self.task_allocator.register_device(device_id, device_info)
            
            # 创建设备专用线程池
            self.device_executors[device_id] = ThreadPoolExecutor(
                max_workers=1, 
                thread_name_prefix=f"device_{device_id.replace(':', '_')}"
            )
            
            self.registered_devices.add(device_id)
            self._update_stats()
            
            logger.info(f"✅ 设备添加成功: {device_id}")
            self._notify_device_status_callbacks(device_id, DeviceState.IDLE)
            
            return True
            
        except Exception as e:
            logger.error(f"❌ 添加设备异常: {device_id} - {e}")
            return False
    
    def remove_device(self, device_id: str, force: bool = False) -> bool:
        """
        移除设备
        
        Args:
            device_id: 设备ID
            force: 是否强制移除（即使有任务在执行）
            
        Returns:
            bool: 移除是否成功
        """
        try:
            if device_id not in self.registered_devices:
                logger.warning(f"设备不存在: {device_id}")
                return True
            
            # 检查是否有正在执行的任务
            if device_id in self.device_futures and not self.device_futures[device_id].done():
                if not force:
                    logger.warning(f"设备 {device_id} 有任务正在执行，无法移除")
                    return False
                else:
                    # 强制取消任务
                    future = self.device_futures[device_id]
                    future.cancel()
                    logger.warning(f"强制取消设备 {device_id} 的执行任务")
            
            # 清理资源
            if device_id in self.device_executors:
                self.device_executors[device_id].shutdown(wait=True)
                del self.device_executors[device_id]
            
            if device_id in self.device_futures:
                del self.device_futures[device_id]
            
            # 从分配器注销
            self.task_allocator.unregister_device(device_id)
            
            self.registered_devices.remove(device_id)
            self._update_stats()
            
            logger.info(f"✅ 设备移除成功: {device_id}")
            self._notify_device_status_callbacks(device_id, DeviceState.OFFLINE)
            
            return True
            
        except Exception as e:
            logger.error(f"❌ 移除设备异常: {device_id} - {e}")
            return False
    
    def start_local_mode(self):
        """启动本地模式调度"""
        with self.thread_lock:
            if self.state != SchedulerState.STOPPED:
                logger.warning(f"调度器已在运行: {self.state.value}")
                return False
            
            try:
                self.state = SchedulerState.STARTING
                self.running = True
                self.paused = False
                self.start_time = datetime.now()
                
                logger.info("🚀 启动本地模式任务调度")
                
                # 启动主调度线程
                self.scheduler_thread = threading.Thread(
                    target=self._scheduler_loop,
                    name=f"scheduler_{self.scheduler_id}",
                    daemon=True
                )
                self.scheduler_thread.start()
                
                # 启动设备监控线程
                self.device_monitor_thread = threading.Thread(
                    target=self._device_monitor_loop,
                    name=f"device_monitor_{self.scheduler_id}",
                    daemon=True
                )
                self.device_monitor_thread.start()
                
                self.state = SchedulerState.RUNNING
                logger.info("✅ 本地模式调度器启动成功")
                return True
                
            except Exception as e:
                self.state = SchedulerState.ERROR
                logger.error(f"❌ 启动调度器失败: {e}")
                return False
    
    def pause(self):
        """暂停调度"""
        with self.thread_lock:
            if self.state != SchedulerState.RUNNING:
                return False
            
            self.paused = True
            self.state = SchedulerState.PAUSED
            logger.info("⏸️ 调度器已暂停")
            return True
    
    def resume(self):
        """恢复调度"""
        with self.thread_lock:
            if self.state != SchedulerState.PAUSED:
                return False
            
            self.paused = False
            self.state = SchedulerState.RUNNING
            logger.info("▶️ 调度器已恢复")
            return True
    
    def stop(self):
        """停止调度器"""
        with self.thread_lock:
            if self.state == SchedulerState.STOPPED:
                return True
            
            logger.info("🛑 停止调度器...")
            self.state = SchedulerState.STOPPING
            self.running = False
            
            # 等待线程结束
            if self.scheduler_thread and self.scheduler_thread.is_alive():
                self.scheduler_thread.join(timeout=10)
            
            if self.device_monitor_thread and self.device_monitor_thread.is_alive():
                self.device_monitor_thread.join(timeout=5)
            
            # 停止所有设备的任务执行
            for device_id in list(self.device_futures.keys()):
                future = self.device_futures[device_id]
                if not future.done():
                    future.cancel()
            
            # 关闭设备线程池
            for executor in self.device_executors.values():
                executor.shutdown(wait=True)
            
            self.state = SchedulerState.STOPPED
            logger.info("✅ 调度器已停止")
            return True
    
    def _scheduler_loop(self):
        """主调度循环"""
        logger.info("📋 调度器主循环启动")
        
        while self.running:
            try:
                # 检查暂停状态
                if self.paused:
                    time.sleep(1)
                    continue
                
                # 从数据源加载可执行任务
                executable_tasks = self.data_source.get_executable_tasks()
                
                if executable_tasks:
                    logger.info(f"📋 发现 {len(executable_tasks)} 个可执行任务")
                    
                    # 记录当前设备状态
                    device_status = self.get_device_status()
                    for status in device_status:
                        logger.info(f"🔍 设备状态: {status['device_id']} - {status['state']} (活跃任务: {status['active_tasks']})")
                    
                    # 处理每个可执行任务
                    for task_obj in executable_tasks:
                        if not self.running or self.paused:
                            break
                        
                        # 检查任务是否已经在执行
                        if self._is_task_running(task_obj.id):
                            logger.info(f"⏭️ 跳过已执行任务: ID={task_obj.id}, 用户={task_obj.name}")
                            continue
                        
                        # 检查任务是否最近刚更新过时间（避免立即重新调度刚完成OCR的任务）
                        if hasattr(self, 'recently_updated_tasks') and str(task_obj.id) in self.recently_updated_tasks:
                            if time.time() < self.recently_updated_tasks[str(task_obj.id)]:
                                logger.info(f"⏳ 跳过最近更新的任务: ID={task_obj.id}, 用户={task_obj.name}")
                                continue
                            else:
                                # 清理过期的记录
                                del self.recently_updated_tasks[str(task_obj.id)]
                        
                        logger.info(f"🎯 准备分配任务: ID={task_obj.id}, 用户={task_obj.name}, 放卡类型={getattr(task_obj, 'fangka_type', '无')}")
                        
                        # 尝试分配任务
                        self._try_allocate_and_execute_task(task_obj)
                
                # 清理完成的任务
                self._cleanup_completed_tasks()
                
                # 更新统计信息
                self._update_stats()
                
                # 等待下一轮检查
                time.sleep(self.check_interval)
                
            except Exception as e:
                logger.error(f"❌ 调度循环异常: {e}")
                time.sleep(5)  # 异常时稍长等待
        
        logger.info("📋 调度器主循环结束")
    
    def _device_monitor_loop(self):
        """设备监控循环"""
        logger.info("🔍 设备监控循环启动")
        
        while self.running:
            try:
                if not self.paused:
                    self._monitor_devices()
                
                time.sleep(self.device_monitor_interval)
                
            except Exception as e:
                logger.error(f"❌ 设备监控异常: {e}")
                time.sleep(10)
        
        logger.info("🔍 设备监控循环结束")
    
    def _try_allocate_and_execute_task(self, task_obj: task):
        """尝试分配并执行任务"""
        try:
            task_id = str(task_obj.id)
            
            # 确定任务优先级 - 强制所有任务为放卡任务高优先级
            priority = TaskPriority.HIGH  # 所有任务都作为高优先级放卡任务
            
            # 创建分配请求
            request = AllocationRequest(
                task_obj=task_obj,
                priority=priority,
                max_retries=self.max_task_retries
            )
            
            # 分配任务到设备
            allocated_device = self.task_allocator.allocate_task(request)
            if not allocated_device:
                logger.debug(f"无可用设备执行任务: {task_id}")
                return
            
            # 检查设备是否已经有任务在执行（防止竞争条件）
            if allocated_device in self.device_futures and not self.device_futures[allocated_device].done():
                logger.warning(f"设备 {allocated_device} 已有任务执行中，跳过任务 {task_id}")
                # 释放任务分配
                self.task_allocator.deallocate_task(task_id, False)
                return
            
            # 立即更新设备状态为忙碌（防止重复分配）
            self.task_allocator.update_device_state(allocated_device, DeviceState.BUSY)
            
            # 通知设备状态变化，包含任务信息
            task_info = {
                'task_id': str(task_id),  # 确保task_id是字符串
                'task_name': getattr(task_obj, 'name', ''),
                'task_type': '放卡' if (hasattr(task_obj, 'fangka_type') and task_obj.fangka_type != "无") else '寄养',
                'detail_id': getattr(task_obj, 'detail_id', task_id)  # 添加detail_id
            }
            logger.info(f"📋 通知设备状态: {allocated_device} -> BUSY, 任务信息: {task_info}")
            self._notify_device_status_callbacks_with_task(allocated_device, DeviceState.BUSY, task_info)
            
            # 提交任务到设备线程池
            executor = self.device_executors[allocated_device]
            future = executor.submit(self._execute_task_on_device, task_obj, allocated_device)
            
            # 记录执行信息
            self.device_futures[allocated_device] = future
            
            # 添加完成回调
            future.add_done_callback(
                lambda f: self._on_task_completed(f, task_obj, allocated_device)
            )
            
            logger.info(f"📤 [设备{allocated_device}] 任务已提交执行: {task_id}")
            
        except Exception as e:
            logger.error(f"❌ 分配执行任务异常: {e}")
    
    def _execute_task_on_device(self, task_obj: task, device_id: str) -> Dict:
        """在指定设备上执行任务"""
        task_id = str(task_obj.id)
        start_time = time.time()
        
        # 在执行前再次检查任务是否被OCR更新（避免执行已更新时间的任务）
        if hasattr(self, 'recently_updated_tasks') and task_id in self.recently_updated_tasks:
            if time.time() < self.recently_updated_tasks[task_id]:
                logger.info(f"⏭️ 跳过执行：任务 {task_id} 已被OCR更新，无需执行")
                return {
                    'task_id': task_id,
                    'device_id': device_id,
                    'success': True,
                    'execution_time': 0.0,
                    'result': None,
                    'error_code': None,
                    'skip_callback': True  # 标记跳过callback处理
                }
        
        logger.info(f"🎯 [设备{device_id}] 开始执行任务: {task_id}")
        
        try:
            # 设备状态已在分配时设置为BUSY，这里不需要重复设置
            
            # 检查跳过时间段
            if hasattr(task_obj, 'skip_periods') and task_obj.skip_periods:
                from datetime import datetime
                current_time = datetime.now()
                is_in_skip, skip_period = task_obj.is_in_skip_period(current_time)
                if is_in_skip:
                    # 在跳过时间段内，更新时间到边界并跳过执行
                    next_available_time = task_obj.get_next_available_time()
                    if task_obj.target_time != next_available_time:
                        task_obj.update_target_time(next_available_time)
                        skip_start = f"{skip_period['start_hour']:02d}:{skip_period['start_minute']:02d}"
                        skip_end = f"{skip_period['end_hour']:02d}:{skip_period['end_minute']:02d}"
                        next_time_str = f"{next_available_time.hour:02d}:{next_available_time.minute:02d}"
                        
                        # 通过GUI日志回调输出跳过信息
                        skip_message = f"⏭️ 跳过任务 ID={task_obj.id}({task_obj.name}) - 当前在跳过时间段({skip_start}-{skip_end})内，并设置时间到{next_time_str}"
                        logger.info(skip_message)
                        
                        # 通知GUI日志回调（如果存在）
                        if hasattr(self, 'log_callback') and self.log_callback:
                            self.log_callback(skip_message, "INFO")
                        
                        # 保存时间更新到data.json
                        try:
                            from module.scheduler.data_source import LocalDataSource
                            data_source = LocalDataSource()
                            success = data_source.update_task(task_obj)
                            if success:
                                save_message = f"✅ 已将任务 {task_obj.id} 边界时间({next_time_str})保存到data.json"
                                logger.info(save_message)
                                # 同时输出到GUI
                                if hasattr(self, 'log_callback') and self.log_callback:
                                    self.log_callback(save_message, "SUCCESS")
                            else:
                                logger.error(f"❌ 保存任务 {task_obj.id} 边界时间失败")
                        except Exception as e:
                            logger.error(f"保存跳过时间段更新失败: {e}")
                    else:
                        skip_start = f"{skip_period['start_hour']:02d}:{skip_period['start_minute']:02d}"
                        skip_end = f"{skip_period['end_hour']:02d}:{skip_period['end_minute']:02d}"
                        logger.debug(f"任务 ID={task_obj.id}({task_obj.name}) 在跳过时间段({skip_start}-{skip_end})，时间已为边界时间，继续等待")
                    
                    # 跳过执行，返回跳过结果
                    return {
                        'task_id': str(task_obj.id),
                        'device_id': device_id,
                        'success': False,
                        'execution_time': 0.0,
                        'skipped': True,
                        'error': '在跳过时间段内'
                    }
            
            # 根据时间条件选择执行方法，而不是仅看配置
            should_execute_foster = task_obj.is_time_exceeded()  # 寄养时间是否到了
            should_execute_fangka = (
                hasattr(task_obj, 'fangka_type') and task_obj.fangka_type and task_obj.fangka_type != "无" and
                hasattr(task_obj, 'is_card_time_exceeded') and task_obj.is_card_time_exceeded()  # 放卡时间是否到了
            )
            
            # 优先级：寄养任务优先于放卡任务
            # 记录实际执行的任务类型
            actual_task_type = None
            if should_execute_foster:
                # 寄养任务
                actual_task_type = 'jiyang'
                logger.info(f"执行寄养任务 (任务ID: {task_obj.id}, 设备: {device_id})")
                execution_id = self.task_manager.execute_jiyang_task(task_obj, device_id)
            elif should_execute_fangka:
                # 放卡任务
                actual_task_type = 'fangka'
                logger.info(f"执行放卡任务 (任务ID: {task_obj.id}, 设备: {device_id})")
                execution_id = self.task_manager.execute_fangka_task(task_obj, device_id)
            else:
                # 都没到时间，应该不会到这里（调度器筛选有问题）
                logger.warning(f"任务ID {task_obj.id} 被调度但时间条件都不满足")
                return {
                    'task_id': str(task_obj.id),
                    'device_id': device_id,
                    'success': False,
                    'execution_time': 0.0,
                    'error': '时间条件不满足'
                }
            
            # 等待任务完成
            result = self.task_manager.wait_for_task(execution_id, timeout=1800)  # 30分钟超时
            
            execution_time = time.time() - start_time
            
            if result and result.success:
                logger.info(f"✅ 任务执行成功: {task_id} ({execution_time:.1f}秒)")
                return {
                    'task_id': task_id,
                    'device_id': device_id,
                    'success': True,
                    'execution_time': execution_time,
                    'result': result,
                    'task_type': actual_task_type  # 添加实际执行的任务类型
                }
            else:
                error_msg = result.error_message if result else "任务执行失败"
                # 提取错误码（如果有）
                error_code = None
                if result and hasattr(result, 'additional_data') and result.additional_data:
                    error_code = result.additional_data.get('result', None)
                
                logger.error(f"❌ 任务执行失败: {task_id} - {error_msg}")
                return {
                    'task_id': task_id,
                    'device_id': device_id,
                    'success': False,
                    'execution_time': execution_time,
                    'error': error_msg,
                    'error_code': error_code,
                    'task_type': actual_task_type  # 添加实际执行的任务类型
                }
                
        except Exception as e:
            execution_time = time.time() - start_time
            logger.error(f"❌ 任务执行异常: {task_id} - {e}")
            return {
                'task_id': task_id,
                'device_id': device_id,
                'success': False,
                'execution_time': execution_time,
                'error': str(e)
            }
        finally:
            # 恢复设备为空闲状态
            try:
                self.task_allocator.update_device_state(device_id, DeviceState.IDLE)
            except:
                pass
    
    def _on_task_completed(self, future: Future, task_obj: task, device_id: str):
        """任务完成回调"""
        task_id = str(task_obj.id)
        
        try:
            # 获取执行结果
            result = future.result(timeout=1)
            success = result.get('success', False)
            
            # 检查是否是跳过执行的任务，如果是则不处理时间更新
            if result.get('skip_callback', False):
                logger.info(f"⏭️ 跳过callback时间更新：任务 {task_id} 已被OCR更新")
                # 仍然需要释放任务分配和设备
                self.task_allocator.deallocate_task(task_id, success)
                self.task_allocator.update_device_state(device_id, DeviceState.IDLE)
                if device_id in self.device_futures:
                    del self.device_futures[device_id]
                return
            
            # 释放任务分配
            self.task_allocator.deallocate_task(task_id, success)
            
            # 恢复设备状态为空闲
            self.task_allocator.update_device_state(device_id, DeviceState.IDLE)
            
            # 清理设备future记录
            if device_id in self.device_futures:
                del self.device_futures[device_id]
            
            # 记录结果
            if success:
                self.completed_tasks.append(result)
                logger.info(f"✅ 任务完成: {task_id}")
                
                # 检查是否是放卡任务并更新放卡时间
                # 使用result中的task_type字段来准确判断任务类型
                task_type = result.get('task_type')
                is_fangka_task = task_type == 'fangka'
                
                # 如果没有task_type字段（兼容旧版本），则回退到task_id判断
                if task_type is None:
                    is_fangka_task = 'fangka' in task_id
                    logger.warning(f"任务结果中没有task_type字段，使用task_id判断: {task_id}")
                
                if is_fangka_task:
                    try:
                        # 获取放卡激活的小时数
                        from module.jiyang.jiyang import last_fangka_activated_hours
                        from datetime import datetime, timedelta
                        
                        if last_fangka_activated_hours:
                            # 计算下次放卡时间
                            next_card_time = datetime.now() + timedelta(hours=last_fangka_activated_hours)
                            
                            # 更新task对象的放卡时间
                            task_obj.card_time = next_card_time
                            task_obj.card_year = next_card_time.year
                            task_obj.card_month = next_card_time.month
                            task_obj.card_day = next_card_time.day
                            task_obj.card_hour = next_card_time.hour
                            task_obj.card_minute = next_card_time.minute
                            
                            # 保存更新后的任务
                            self.data_source.update_task(task_obj)
                            logger.info(f"🎴 放卡任务成功，激活{last_fangka_activated_hours}小时，下次放卡时间：{next_card_time.strftime('%Y-%m-%d %H:%M')}")
                            
                            # 放卡任务不需要更新target_time（寄养时间），直接返回
                            return
                        else:
                            logger.warning("放卡任务成功，但未获取到激活时间")
                    except Exception as e:
                        logger.error(f"更新放卡时间失败: {e}")
                
                # 更新任务的执行时间，防止立即重新执行
                try:
                    from datetime import datetime, timedelta
                    from module.base.utils import load_variables_from_txt
                    
                    # 检查是否是code 20（已寄养识别到时间）的情况
                    task_result = result.get('result')
                    if task_result and hasattr(task_result, 'additional_data'):
                        additional_data = task_result.additional_data
                        if additional_data and additional_data.get('result') != 0:
                            # Code 20: 已寄养识别到时间
                            # 尝试获取OCR识别的时间
                            try:
                                # 获取设备专用的截图区域
                                from module.base.method.adb import set_current_adb_device, screenshot_area
                                from module.ocr.ocr import ocrtime, normalize_time, add_delay
                                
                                # 设置当前设备
                                set_current_adb_device(device_id)
                                
                                # 截取时间区域（与jiyang.py相同的区域），确保使用正确的设备
                                print("使用新ocr截图区域")
                                time_img = screenshot_area((860, 93, 923, 107), device_id)
                                if time_img is not None:


                                    # OCR识别时间，根据调试设置决定是否保存图片
                                    ocr_result = normalize_time(v4timeocr(time_img))
                                    print("ocr结果")
                                    print(ocr_result)
                                    # 确保OCR结果是字符串
                                    if isinstance(ocr_result, tuple):
                                        time_str = str(ocr_result[0]) if ocr_result else "0"
                                    else:
                                        time_str = str(ocr_result) if ocr_result else "0"
                                    

                                    logger.info(f"🔍 OCR调试 - 规范化后的时间: {time_str}")
                                    
                                    logger.info(f"🕐 OCR识别到的时间: {time_str}")
                                    
                                    if time_str and time_str != 0 and time_str != "0":
                                        # 判断是否为时间格式
                                        import re
                                        pattern = r'^([01]\d|2[0-3]):([0-5]\d):([0-5]\d)$'
                                        if re.match(pattern, time_str):
                                            logger.info("✅ 时间格式正确，使用OCR识别的时间")
                                            next_execution_time = add_delay(time_str)
                                        else:
                                            logger.info("⚠️ 时间格式不正确，使用默认延迟")
                                            config = load_variables_from_txt()
                                            delay_time_limit = int(config.get('delay_time_limit', '30'))
                                            next_execution_time = datetime.now() + timedelta(minutes=delay_time_limit)
                                    else:
                                        logger.info("⚠️ OCR未识别到时间，使用默认延迟")
                                        config = load_variables_from_txt()
                                        delay_time_limit = int(config.get('delay_time_limit', '30'))
                                        next_execution_time = datetime.now() + timedelta(minutes=delay_time_limit)
                                else:
                                    logger.warning("⚠️ 无法截取时间区域，使用默认延迟")
                                    config = load_variables_from_txt()
                                    delay_time_limit = int(config.get('delay_time_limit', '30'))
                                    next_execution_time = datetime.now() + timedelta(minutes=delay_time_limit)
                                
                            except Exception as ocr_error:
                                logger.error(f"OCR处理失败: {ocr_error}")
                                config = load_variables_from_txt()
                                delay_time_limit = int(config.get('delay_time_limit', '30'))
                                next_execution_time = datetime.now() + timedelta(minutes=delay_time_limit)
                            
                            # OCR识别完成后关闭游戏并执行清理操作
                            try:
                                from module.base.method.adb import close_yys
                                close_yys()
                                logger.info(f"🎮 已关闭游戏 (设备: {device_id})")
                                logger.info(f"✅ 设备清理完成 (设备: {device_id})")
                            except Exception as close_error:
                                logger.error(f"关闭游戏或清理失败: {close_error}")
                        else:
                            # 其他成功情况，使用默认的成功延迟
                            config = load_variables_from_txt()
                            delay_success = int(config.get('delay_success', '362'))
                            next_execution_time = datetime.now() + timedelta(minutes=delay_success)
                    else:
                        # 没有额外数据，使用默认的成功延迟
                        config = load_variables_from_txt()
                        delay_success = int(config.get('delay_success', '362'))
                        next_execution_time = datetime.now() + timedelta(minutes=delay_success)
                    
                    # 寄养任务成功完成后关闭游戏（包括所有成功情况）
                    try:
                        # 检查是否是寄养任务
                        if 'jiyang' in task_id or (task_result and hasattr(task_result, 'task_type')):
                            from module.base.method.adb import set_current_adb_device, close_yys
                            set_current_adb_device(device_id)
                            close_yys()
                            logger.info(f"🎮 寄养任务完成，已关闭游戏 (设备: {device_id})")
                    except Exception as close_error:
                        logger.error(f"关闭游戏失败: {close_error}")
                    
                    # 更新任务的target_time
                    task_obj.target_time = next_execution_time
                    task_obj.year = next_execution_time.year
                    task_obj.month = next_execution_time.month
                    task_obj.day = next_execution_time.day
                    task_obj.hour = next_execution_time.hour
                    task_obj.minute = next_execution_time.minute
                    
                    # 保存更新后的任务
                    update_success = self.data_source.update_task(task_obj)
                    if update_success:
                        logger.info(f"📅 任务 {task_id} 下次执行时间更新为: {next_execution_time.strftime('%Y-%m-%d %H:%M')}")
                        
                        # OCR成功更新时间后，标记任务为成功完成，避免被立即重新调度
                        # 将任务添加到一个短期排除列表，避免立即重新执行
                        if not hasattr(self, 'recently_updated_tasks'):
                            self.recently_updated_tasks = {}
                        
                        # 记录最近更新的任务，30秒内不重新调度
                        self.recently_updated_tasks[task_id] = time.time() + 30
                        logger.info(f"🚫 任务 {task_id} 已标记为最近更新，30秒内不会重新调度")
                        
                        # 强制刷新数据源缓存，确保立即生效
                        time.sleep(0.5)  # 短暂延迟确保文件写入完成
                        self.data_source.load_tasks(force_reload=True)  # 强制重新加载任务
                        logger.info(f"✅ 任务 {task_id} 时间更新已确认生效")
                        
                        # OCR成功处理后，立即返回，避免触发错误的重试逻辑
                        return
                    else:
                        logger.error(f"❌ 任务 {task_id} 时间更新失败")
                except Exception as e:
                    logger.error(f"更新任务执行时间失败: {e}")
            else:
                # 失败的任务根据错误类型决定是否重试
                error_code = result.get('error_code', None)
                error_msg = result.get('error', '')
                is_skipped = result.get('skipped', False)
                
                # 检查是否是跳过时间段的失败，如果是则不更新时间
                if is_skipped and error_msg == '在跳过时间段内':
                    logger.info(f"⏭️ 任务 {task_id} 跳过时间段执行完成，时间已正确设置为边界时间，无需重试")
                    self.failed_tasks.append(result)
                    return
                
                # 检查任务是否已被OCR成功更新（避免覆盖OCR更新的时间）
                if hasattr(self, 'recently_updated_tasks') and task_id in self.recently_updated_tasks:
                    if time.time() < self.recently_updated_tasks[task_id]:
                        logger.info(f"🚫 任务 {task_id} 已被OCR成功更新，跳过失败重试逻辑")
                        return
                
                try:
                    from datetime import datetime, timedelta
                    from module.base.utils import load_variables_from_txt
                    
                    # 从配置文件读取各种延迟时间
                    config = load_variables_from_txt()
                    
                    # 根据错误码计算延迟时间（分钟）
                    if error_code == 1:
                        delay = int(config.get('delay_no_target', '60'))  # 没找到目标
                        delay_reason = "未找到合适目标"
                    elif error_code == 2:
                        delay = int(config.get('delay_kicked', '60'))  # 账号被挤下线
                        delay_reason = "账号被挤下线"
                    elif error_code == 20:
                        # Code 20 在成功分支中处理，这里是备用逻辑
                        delay = int(config.get('delay_time_limit', '30'))  # 默认30分钟
                        delay_reason = "已寄养(检测到时间限制)"
                    elif error_code == 2000:
                        delay = int(config.get('delay_invalid', '10080'))  # 登录失效（7天）
                        delay_reason = "登录失效"
                        # 将任务名称改为失效信息
                        task_obj.name = "失效信息"
                    elif error_code == 3000:
                        delay = int(config.get('delay_error', '60'))  # 界面错误
                        delay_reason = "界面错误"
                    elif error_code == 4:
                        delay = int(config.get('delay_tuiliao', '120'))  # 退寮
                        delay_reason = "检测到退寮"
                    else:
                        delay = int(config.get('delay_error', '60'))  # 其他错误
                        delay_reason = f"错误码 {error_code}"
                    
                    next_execution_time = datetime.now() + timedelta(minutes=delay)
                    task_obj.target_time = next_execution_time
                    task_obj.year = next_execution_time.year
                    task_obj.month = next_execution_time.month
                    task_obj.day = next_execution_time.day
                    task_obj.hour = next_execution_time.hour
                    task_obj.minute = next_execution_time.minute
                    
                    update_success = self.data_source.update_task(task_obj)
                    if update_success:
                        logger.info(f"⏰ 任务 {task_id} {delay_reason}，{delay}分钟后重试")
                        
                        # 强制刷新数据源缓存，确保立即生效
                        time.sleep(0.5)  # 短暂延迟确保文件写入完成
                        self.data_source.load_tasks(force_reload=True)  # 强制重新加载任务
                        logger.info(f"✅ 失败任务 {task_id} 时间更新已确认生效")
                    else:
                        logger.error(f"❌ 失败任务 {task_id} 时间更新失败")
                except Exception as e:
                    logger.error(f"更新失败任务时间失败: {e}")
                
                self.failed_tasks.append(result)
                logger.error(f"❌ 任务失败: {task_id}")
            
            # 通知回调
            self._notify_task_completion_callbacks(result)
            
        except Exception as e:
            logger.error(f"❌ 任务完成处理异常: {task_id} - {e}")
            # 确保清理资源
            self.task_allocator.deallocate_task(task_id, False)
            # 恢复设备状态为空闲
            try:
                self.task_allocator.update_device_state(device_id, DeviceState.IDLE)
            except:
                pass
            if device_id in self.device_futures:
                del self.device_futures[device_id]
    
    def _monitor_devices(self):
        """监控设备状态"""
        try:
            # 获取在线设备列表
            online_devices = set(self.adb_controller.get_online_devices())
            
            # 检查已注册设备的状态
            for device_id in list(self.registered_devices):
                if device_id in online_devices:
                    # 设备在线，更新状态
                    current_allocation = self.task_allocator.get_device_load(device_id)
                    if current_allocation['active_tasks'] == 0:
                        self.task_allocator.update_device_state(device_id, DeviceState.IDLE)
                else:
                    # 设备离线
                    logger.warning(f"⚠️ 设备离线: {device_id}")
                    self.task_allocator.update_device_state(device_id, DeviceState.OFFLINE)
            
            # 清理过期的任务分配
            self.task_allocator.cleanup_stale_allocations()
            
        except Exception as e:
            logger.error(f"❌ 设备监控异常: {e}")
    
    def _is_task_running(self, task_id: str) -> bool:
        """检查任务是否正在运行"""
        task_id_str = str(task_id)
        
        # 检查任务分配器中是否有此任务
        allocation_info = self.task_allocator.get_allocation_info(task_id_str)
        if allocation_info:
            return True
        
        # 检查任务管理器中是否有此任务
        return self.task_manager.is_task_running(task_id_str)
    
    def _cleanup_completed_tasks(self):
        """清理完成的任务记录"""
        max_history = 100  # 最多保留100个历史记录
        
        if len(self.completed_tasks) > max_history:
            self.completed_tasks = self.completed_tasks[-max_history:]
        
        if len(self.failed_tasks) > max_history:
            self.failed_tasks = self.failed_tasks[-max_history:]
    
    def _update_stats(self):
        """更新统计信息"""
        try:
            self.stats.total_devices = len(self.registered_devices)
            self.stats.online_devices = 0
            self.stats.idle_devices = 0
            self.stats.busy_devices = 0
            
            for device_id in self.registered_devices:
                try:
                    device_load = self.task_allocator.get_device_load(device_id)
                    state = device_load['state']
                    
                    if state != "离线":
                        self.stats.online_devices += 1
                        
                        if state == "空闲":
                            self.stats.idle_devices += 1
                        elif state == "忙碌":
                            self.stats.busy_devices += 1
                            
                except:
                    continue
            
            self.stats.running_tasks = len(self.device_futures)
            self.stats.completed_tasks = len(self.completed_tasks)
            self.stats.failed_tasks = len(self.failed_tasks)
            
            if self.start_time:
                self.stats.uptime_seconds = int((datetime.now() - self.start_time).total_seconds())
            
        except Exception as e:
            logger.error(f"❌ 更新统计信息异常: {e}")
    
    def get_stats(self) -> Dict:
        """获取调度器统计信息"""
        self._update_stats()
        return {
            'total': self.stats.total_devices,
            'waiting': self.pending_tasks.qsize(),
            'running': self.stats.running_tasks,
            'completed': self.stats.completed_tasks,
            'failed': self.stats.failed_tasks,
            'online_devices': self.stats.online_devices,
            'idle_devices': self.stats.idle_devices,
            'busy_devices': self.stats.busy_devices,
            'uptime': self.stats.uptime_seconds
        }
    
    def get_pending_tasks(self) -> List:
        """获取当前待处理任务列表（不会从队列中移除）"""
        tasks = []
        temp_tasks = []
        
        try:
            # 暂时取出所有任务
            while not self.pending_tasks.empty():
                try:
                    task = self.pending_tasks.get_nowait()
                    temp_tasks.append(task)
                    tasks.append(task)
                except:
                    break
            
            # 重新放回队列
            for task in temp_tasks:
                self.pending_tasks.put(task)
                
        except Exception as e:
            logger.error(f"获取待处理任务列表异常: {e}")
            
        return tasks
    
    def get_running_tasks(self) -> Dict:
        """获取当前运行中的任务信息"""
        running_tasks = {}
        try:
            for device_id, future in self.device_futures.items():
                if future and not future.done():
                    running_tasks[device_id] = {
                        'status': '执行中',
                        'start_time': datetime.now().strftime('%H:%M:%S')
                    }
        except Exception as e:
            logger.error(f"获取运行任务信息异常: {e}")
            
        return running_tasks
    
    def _notify_task_completion_callbacks(self, result: Dict):
        """通知任务完成回调"""
        for callback in self.task_completion_callbacks:
            try:
                callback(result)
            except Exception as e:
                logger.error(f"❌ 任务完成回调异常: {e}")
    
    def _notify_device_status_callbacks(self, device_id: str, state: DeviceState):
        """通知设备状态回调"""
        for callback in self.device_status_callbacks:
            try:
                callback(device_id, state)
            except Exception as e:
                logger.error(f"❌ 设备状态回调异常: {e}")
    
    def _notify_device_status_callbacks_with_task(self, device_id: str, state: DeviceState, task_info: Dict = None):
        """通知设备状态回调（包含任务信息）"""
        for callback in self.device_status_callbacks:
            try:
                # 检查回调函数的参数个数
                import inspect
                sig = inspect.signature(callback)
                params = sig.parameters
                
                # 如果是方法，第一个参数是self，所以需要3个参数；如果是函数，需要2个参数
                if len(params) >= 3:
                    # 支持task_info参数
                    callback(device_id, state, task_info)
                else:
                    # 不支持task_info参数
                    callback(device_id, state)
                    
            except Exception as e:
                logger.error(f"❌ 设备状态回调异常: {e}")
    
    # ==================== 公共接口 ====================
    
    def get_status(self) -> Dict:
        """获取调度器状态"""
        self._update_stats()
        
        return {
            'scheduler_id': self.scheduler_id,
            'state': self.state.value,
            'uptime': self.stats.uptime_seconds,
            'registered_devices': list(self.registered_devices),
            'stats': self.stats.to_dict()
        }
    
    def get_device_status(self) -> List[Dict]:
        """获取所有设备状态"""
        device_status = []
        
        for device_id in self.registered_devices:
            try:
                load_info = self.task_allocator.get_device_load(device_id)
                device_status.append(load_info)
            except Exception as e:
                device_status.append({
                    'device_id': device_id,
                    'error': str(e)
                })
        
        return device_status
    
    def add_task_completion_callback(self, callback: Callable[[Dict], None]):
        """添加任务完成回调"""
        self.task_completion_callbacks.append(callback)
    
    def add_device_status_callback(self, callback: Callable[[str, DeviceState], None]):
        """添加设备状态回调"""
        self.device_status_callbacks.append(callback)
    
    def force_reload_tasks(self):
        """强制重新加载任务"""
        try:
            self.data_source.load_tasks(force_reload=True)
            logger.info("✅ 任务数据已重新加载")
        except Exception as e:
            logger.error(f"❌ 重新加载任务失败: {e}")
    
    def get_task_queue_info(self) -> Dict:
        """获取任务队列信息"""
        try:
            data_stats = self.data_source.get_stats()
            return {
                'data_source_stats': data_stats,
                'pending_tasks': self.pending_tasks.qsize(),
                'completed_tasks': len(self.completed_tasks),
                'failed_tasks': len(self.failed_tasks)
            }
        except Exception as e:
            return {'error': str(e)}
    
    def cleanup(self):
        """清理资源"""
        logger.info("🧹 清理调度器资源")
        
        # 停止调度器
        self.stop()
        
        # 移除所有设备
        for device_id in list(self.registered_devices):
            self.remove_device(device_id, force=True)
        
        # 清理任务管理器
        try:
            from module.tasks import cleanup_task_manager
            cleanup_task_manager()
        except:
            pass
        
        logger.info("✅ 调度器资源清理完成")