"""
数据源管理模块 - 处理本地data.json和任务数据加载
"""

import json
import os
import time
from datetime import datetime
from typing import List, Dict, Any, Optional, Callable
from collections import deque
import threading
from pathlib import Path

from module.base.logger_manager import logger
from module.base.task import task
from .exceptions import DataSourceError


class TaskDataLoader:
    """任务数据加载器 - 将data.json数据转换为task对象"""
    
    @staticmethod
    def json_to_task(item: Dict[str, Any]) -> task:
        """
        将data.json中的单个条目转换为task对象
        
        Args:
            item: data.json中的任务条目
            
        Returns:
            task: 转换后的任务对象
        """
        try:
            return task(
                server=item.get('server', ''),
                id=item['details']['id'],
                year=item['time']['year'],
                month=item['time']['month'],
                day=item['time']['day'],
                hour=item['time']['hour'],
                minute=item['time']['minute'],
                name=item['details']['name'],
                kuaqu=item['details']['kuaqu'],
                mode=item['details']['mode'],
                expiration_year=item['Expirationtime']['year'],
                expiration_month=item['Expirationtime']['month'],
                expiration_day=item['Expirationtime']['day'],
                targetid=item['details'].get('targetid', ''),
                system=item['details'].get('system', '安卓'),
                # 放卡相关字段
                fangka_type=item['details'].get('fangka_type', '无'),
                fangka_order=item['details'].get('fangka_order', '从低到高'),
                fangka_min=item['details'].get('fangka_min', 1),
                fangka_max=item['details'].get('fangka_max', 6),
                friend_request=item['details'].get('friend_request', '否'),
                lunchbox=item['details'].get('lunchbox', '是'),
                foster_count=item['details'].get('foster_count', 5),
                fostered_count=item['details'].get('fostered_count', 0),
                # 放卡时间字段
                card_year=item.get('card_time', {}).get('year', 2020),
                card_month=item.get('card_time', {}).get('month', 1),
                card_day=item.get('card_time', {}).get('day', 1),
                card_hour=item.get('card_time', {}).get('hour', 0),
                card_minute=item.get('card_time', {}).get('minute', 0),
                # 跳过时间段字段
                skip_periods=item.get('skip_periods', [])
            )
        except KeyError as e:
            raise DataSourceError(f"任务数据缺少必要字段: {e}", str(item))
        except Exception as e:
            raise DataSourceError(f"转换任务数据失败: {e}", str(item))
    
    @staticmethod
    def task_to_json(t: task) -> Dict[str, Any]:
        """
        将task对象转换为data.json格式
        
        Args:
            t: 任务对象
            
        Returns:
            Dict: data.json格式的任务数据
        """
        try:
            return {
                "server": t.server,
                "designate": "否",  # 默认值
                "enable_priority": "体力优先",  # 默认值
                "Expirationtime": {
                    "year": t.expiration_time.year,
                    "month": t.expiration_time.month,
                    "day": t.expiration_time.day
                },
                "time": {
                    "year": t.year,
                    "month": t.month,
                    "day": t.day,
                    "hour": t.hour,
                    "minute": t.minute
                },
                "details": {
                    "id": t.id,
                    "kuaqu": t.kuaqu,
                    "name": t.name,
                    "mode": t.mode,
                    "targetid": t.targetid,
                    "system": getattr(t, 'system', '安卓'),
                    "friend_request": getattr(t, 'friend_request', '否'),
                    "lunchbox": getattr(t, 'lunchbox', '是'),
                    "foster_count": getattr(t, 'foster_count', 5),
                    "fostered_count": getattr(t, 'fostered_count', 0),
                    "fangka_type": getattr(t, 'fangka_type', '无'),
                    "fangka_order": getattr(t, 'fangka_order', '从低到高'),
                    "fangka_min": getattr(t, 'fangka_min', 1),
                    "fangka_max": getattr(t, 'fangka_max', 6)
                },
                "card_time": {
                    "year": t.card_time.year,
                    "month": t.card_time.month,
                    "day": t.card_time.day,
                    "hour": t.card_time.hour,
                    "minute": t.card_time.minute
                },
                "skip_periods": getattr(t, 'skip_periods', [])
            }
        except Exception as e:
            raise DataSourceError(f"转换task对象为JSON失败: {e}")


class LocalDataSource:
    """本地data.json数据源管理器"""
    
    def __init__(self, data_file_path: str = 'C:/data/config/data.json'):
        """
        初始化本地数据源
        
        Args:
            data_file_path: data.json文件路径
        """
        self.data_file_path = data_file_path
        self.loader = TaskDataLoader()
        self.last_modified_time: Optional[float] = None
        self.cached_tasks: List[task] = []
        self.cache_lock = threading.RLock()
        self.file_watchers: List[Callable] = []
        
        # 确保数据目录存在
        self._ensure_data_directory()
        
        logger.info(f"本地数据源初始化: {data_file_path}")
    
    def _ensure_data_directory(self):
        """确保数据目录存在"""
        data_dir = Path(self.data_file_path).parent
        data_dir.mkdir(parents=True, exist_ok=True)
        
        # 如果文件不存在，创建空的JSON数组
        if not os.path.exists(self.data_file_path):
            with open(self.data_file_path, 'w', encoding='utf-8') as f:
                json.dump([], f, indent=2, ensure_ascii=False)
            logger.info(f"创建空的数据文件: {self.data_file_path}")
    
    def load_tasks(self, force_reload: bool = False) -> List[task]:
        """
        加载任务列表
        
        Args:
            force_reload: 是否强制重新加载
            
        Returns:
            List[task]: 任务对象列表
        """
        with self.cache_lock:
            try:
                # 检查文件是否存在
                if not os.path.exists(self.data_file_path):
                    logger.warning(f"数据文件不存在: {self.data_file_path}")
                    return []
                
                # 获取文件修改时间
                current_modified_time = os.path.getmtime(self.data_file_path)
                
                # 如果文件未修改且有缓存，返回缓存
                if (not force_reload and 
                    self.last_modified_time == current_modified_time and 
                    self.cached_tasks):
                    logger.debug("使用缓存的任务数据")
                    return self.cached_tasks.copy()
                
                # 加载并解析文件
                with open(self.data_file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                
                if not isinstance(data, list):
                    raise DataSourceError("data.json格式错误：根元素必须是数组")
                
                # 转换为task对象列表
                tasks = []
                invalid_count = 0
                
                for i, item in enumerate(data):
                    try:
                        # 过滤掉失效信息
                        if (isinstance(item.get('details'), dict) and 
                            item['details'].get('name') == '失效信息'):
                            invalid_count += 1
                            logger.debug(f"跳过失效任务: ID={item['details'].get('id')}")
                            continue
                        
                        task_obj = self.loader.json_to_task(item)
                        tasks.append(task_obj)
                        
                    except Exception as e:
                        logger.error(f"解析第{i+1}个任务失败: {e}")
                        continue
                
                # 按执行时间排序
                tasks.sort(key=lambda t: min(t.target_time, t.card_time))
                
                # 更新缓存
                self.cached_tasks = tasks
                self.last_modified_time = current_modified_time
                
                logger.info(f"加载任务完成: 有效任务={len(tasks)}, 跳过失效={invalid_count}")
                
                # 通知文件监听器
                self._notify_watchers()
                
                return tasks.copy()
                
            except json.JSONDecodeError as e:
                raise DataSourceError(f"JSON解析错误: {e}", self.data_file_path)
            except Exception as e:
                raise DataSourceError(f"加载任务失败: {e}", self.data_file_path)
    
    def save_tasks(self, tasks: List[task]) -> bool:
        """
        保存任务列表到data.json
        
        Args:
            tasks: 要保存的任务列表
            
        Returns:
            bool: 保存是否成功
        """
        with self.cache_lock:
            try:
                # 首先加载现有数据以保留失效信息
                existing_data = []
                if os.path.exists(self.data_file_path):
                    try:
                        with open(self.data_file_path, 'r', encoding='utf-8') as f:
                            existing_data = json.load(f)
                    except:
                        existing_data = []
                
                # 提取失效信息和原有skip_periods配置
                invalid_items = []
                existing_skip_periods = {}  # 保存原有的skip_periods配置，key为task id
                
                for item in existing_data:
                    if (isinstance(item.get('details'), dict) and 
                        item['details'].get('name') == '失效信息'):
                        invalid_items.append(item)
                    else:
                        # 保存原有任务的skip_periods配置
                        if 'details' in item and 'id' in item['details']:
                            task_id = item['details']['id']
                            skip_periods = item.get('skip_periods', [])
                            if skip_periods:  # 只保存非空的skip_periods
                                existing_skip_periods[task_id] = skip_periods
                
                # 转换任务对象为JSON格式，并合并原有的skip_periods配置
                task_items = []
                for task_obj in tasks:
                    try:
                        task_json = self.loader.task_to_json(task_obj)
                        
                        # 如果原数据中有该任务的skip_periods配置，且当前任务的skip_periods为空，则使用原配置
                        task_id = task_obj.id
                        if (task_id in existing_skip_periods and 
                            not task_json.get('skip_periods')):  # 当前skip_periods为空或不存在
                            task_json['skip_periods'] = existing_skip_periods[task_id]
                            logger.info(f"恢复任务 {task_id} 的skip_periods配置: {existing_skip_periods[task_id]}")
                        
                        task_items.append(task_json)
                    except Exception as e:
                        logger.error(f"转换任务 {task_obj.id} 失败: {e}")
                        continue
                
                # 合并有效任务和失效信息
                all_items = task_items + invalid_items
                
                # 备份原文件
                backup_path = self.data_file_path + '.bak'
                if os.path.exists(self.data_file_path):
                    try:
                        os.rename(self.data_file_path, backup_path)
                    except:
                        pass  # 备份失败不影响保存
                
                # 写入新数据
                with open(self.data_file_path, 'w', encoding='utf-8') as f:
                    json.dump(all_items, f, indent=2, ensure_ascii=False)
                
                # 删除备份文件
                if os.path.exists(backup_path):
                    try:
                        os.remove(backup_path)
                    except:
                        pass
                
                # 更新缓存
                self.cached_tasks = tasks.copy()
                self.last_modified_time = os.path.getmtime(self.data_file_path)
                
                logger.info(f"保存任务完成: {len(task_items)}个有效任务, {len(invalid_items)}个失效信息")
                return True
                
            except Exception as e:
                logger.error(f"保存任务失败: {e}")
                # 尝试恢复备份
                backup_path = self.data_file_path + '.bak'
                if os.path.exists(backup_path):
                    try:
                        os.rename(backup_path, self.data_file_path)
                        logger.info("已恢复备份文件")
                    except:
                        logger.error("恢复备份文件失败")
                return False
    
    def get_executable_tasks(self) -> List[task]:
        """
        获取可执行的任务列表
        
        Returns:
            List[task]: 可执行的任务列表
        """
        tasks = self.load_tasks()
        executable_tasks = []
        
        current_time = datetime.now()
        
        for task_obj in tasks:
            # 跳过已过期的任务
            if task_obj.is_expired():
                continue
            
            # 检查任务是否可执行
            if self._is_task_executable(task_obj):
                executable_tasks.append(task_obj)
        
        logger.info(f"找到可执行任务: {len(executable_tasks)}个")
        return executable_tasks
    
    def _is_task_executable(self, task_obj: task) -> bool:
        """
        判断任务是否可执行
        
        Args:
            task_obj: 任务对象
            
        Returns:
            bool: 是否可执行
        """
        # 检查寄养任务是否可执行
        if self._is_foster_task_executable(task_obj):
            return True
            
        # 检查放卡任务是否可执行
        if self._is_fangka_task_executable(task_obj):
            return True
            
        return False
    
    def _is_foster_task_executable(self, task_obj: task) -> bool:
        """检查寄养任务是否可执行"""
        # 不管有没有放卡配置，都要检查寄养时间
        # 寄养和放卡是两个独立的任务类型
        return task_obj.is_time_exceeded()
    
    def _is_fangka_task_executable(self, task_obj: task) -> bool:
        """检查放卡任务是否可执行"""
        fangka_type = getattr(task_obj, 'fangka_type', '无')
        if fangka_type != '无':
            # 检查放卡时间是否到期
            return task_obj.is_card_time_exceeded()
        return False
    
    def add_file_watcher(self, callback: Callable):
        """添加文件变化监听器"""
        self.file_watchers.append(callback)
    
    def remove_file_watcher(self, callback: Callable):
        """移除文件变化监听器"""
        if callback in self.file_watchers:
            self.file_watchers.remove(callback)
    
    def _notify_watchers(self):
        """通知文件监听器"""
        for callback in self.file_watchers:
            try:
                callback()
            except Exception as e:
                logger.error(f"文件监听器回调异常: {e}")
    
    def is_file_modified(self) -> bool:
        """检查文件是否被修改"""
        if not os.path.exists(self.data_file_path):
            return False
        
        current_modified = os.path.getmtime(self.data_file_path)
        return current_modified != self.last_modified_time
    
    def get_task_by_id(self, task_id: str) -> Optional[task]:
        """根据ID获取任务"""
        tasks = self.load_tasks()
        for task_obj in tasks:
            if str(task_obj.id) == str(task_id):
                return task_obj
        return None
    
    def update_task(self, updated_task: task) -> bool:
        """更新单个任务"""
        try:
            tasks = self.load_tasks()
            
            # 找到并更新任务
            found = False
            for i, task_obj in enumerate(tasks):
                if str(task_obj.id) == str(updated_task.id):
                    tasks[i] = updated_task
                    found = True
                    break
            
            if not found:
                logger.warning(f"未找到要更新的任务: ID={updated_task.id}")
                return False
            
            # 保存更新后的任务列表
            return self.save_tasks(tasks)
            
        except Exception as e:
            logger.error(f"更新任务失败: {e}")
            return False
    
    def get_stats(self) -> Dict[str, Any]:
        """获取数据源统计信息"""
        try:
            tasks = self.load_tasks()
            current_time = datetime.now()
            
            stats = {
                'total_tasks': len(tasks),
                'expired_tasks': 0,
                'executable_tasks': 0,
                'foster_ready': 0,
                'fangka_ready': 0,
                'file_path': self.data_file_path,
                'file_exists': os.path.exists(self.data_file_path),
                'last_modified': self.last_modified_time,
                'cache_size': len(self.cached_tasks)
            }
            
            for task_obj in tasks:
                if task_obj.is_expired():
                    stats['expired_tasks'] += 1
                    continue
                
                should_execute_foster = task_obj.is_time_exceeded()
                should_execute_fangka = (
                    hasattr(task_obj, 'is_card_time_exceeded') and 
                    task_obj.is_card_time_exceeded() and 
                    getattr(task_obj, 'fangka_type', '无') in ['太鼓', '斗鱼']
                )
                
                if should_execute_foster:
                    stats['foster_ready'] += 1
                    stats['executable_tasks'] += 1
                
                if should_execute_fangka:
                    stats['fangka_ready'] += 1
                    if not should_execute_foster:  # 避免重复计数
                        stats['executable_tasks'] += 1
            
            return stats
            
        except Exception as e:
            logger.error(f"获取数据源统计信息失败: {e}")
            return {'error': str(e)}