#!/usr/bin/env python3
"""
云端API客户端模块 - 处理新版API接口
"""

import requests
import json
from datetime import datetime
from module.base.logger_manager import logger


class CloudAPIClient:
    """云端API客户端"""
    
    def __init__(self, base_url, admin_code):
        self.base_url = base_url.rstrip('/')
        self.admin_code = admin_code
        self.session = requests.Session()
        self.session.timeout = 30  # 30秒超时
        self.current_batch = []  # 当前批次任务
        self.batch_index = 0  # 当前处理索引
        
    def get_next_task(self):
        """
        获取下一个任务
        
        Returns:
            dict: 任务数据，如果无任务返回None
        """
        try:
            url = f"{self.base_url}/api/tasks/{self.admin_code}/next/"
            logger.info(f"获取下一个任务: {url}")
            
            response = self.session.get(url)
            
            if response.status_code == 200:
                task_data = response.json()
                logger.info(f"获取到任务: ID={task_data.get('id')}, 类型={task_data.get('task_type')}")
                return task_data
            elif response.status_code == 204:
                logger.info("暂无可用任务")
                return None
            else:
                logger.error(f"获取任务失败: HTTP {response.status_code}")
                logger.error(f"响应内容: {response.text}")
                return None
                
        except Exception as e:
            logger.error(f"获取下一个任务时出现异常: {e}")
            return None
    
    def get_scan_task(self):
        """
        获取扫码任务（新API）
        
        Returns:
            dict: 扫码任务数据，如果无任务返回None
        """
        try:
            url = f"{self.base_url}/api/scan-tasks/acquire/"
            data = {"admin_code": self.admin_code}
            logger.info(f"获取扫码任务: {url}")
            
            response = self.session.post(url, json=data)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success'):
                    task_data = result['task']
                    logger.info(f"获取到扫码任务: ID={task_data.get('id')}")
                    return task_data
                else:
                    logger.warning(f"扫码任务获取失败: {result.get('error', '未知错误')}")
                    return None
            elif response.status_code == 404:
                logger.info("暂无扫码任务")
                return None
            else:
                logger.error(f"获取扫码任务失败: HTTP {response.status_code}")
                logger.error(f"响应内容: {response.text}")
                return None
                
        except Exception as e:
            logger.error(f"获取扫码任务时出现异常: {e}")
            return None
    
    def update_task_time(self, detail_id, task_type, **kwargs):
        """
        更新任务时间（新API格式）
        
        Args:
            detail_id (int): 详情ID (从task_data['user_data']['details']['id']获取)，作为URL路径参数
            task_type (str): 任务类型 ("foster", "card", "scan")
            **kwargs: 更新字段，必须包含user_id
        
        Returns:
            bool: 更新是否成功
        """
        try:
            # 新API: URL路径中的{identifier}就是detail_id
            url = f"{self.base_url}/api/tasks/{self.admin_code}/{detail_id}/update/"
            
            # 根据任务类型构建请求体
            update_data = {}
            
            # 必须包含user_id
            if 'user_id' in kwargs:
                update_data['user_id'] = kwargs['user_id']
            else:
                logger.error("更新任务时缺少必需的user_id参数")
                return False
            
            # 设置任务类型（中文）
            if task_type == "foster":
                update_data['type'] = '寄养'
                
                # 寄养任务更新
                if 'next_time' in kwargs:
                    next_time = kwargs['next_time']
                    if isinstance(next_time, datetime):
                        update_data.update({
                            'time_year': next_time.year,
                            'time_month': next_time.month,
                            'time_day': next_time.day,
                            'time_hour': next_time.hour,
                            'time_minute': next_time.minute
                        })
                
                # 可选字段
                if 'is_invalid' in kwargs:
                    update_data['is_invalid'] = kwargs['is_invalid']
                    
            elif task_type == "card":
                update_data['type'] = '放卡'
                
                # 放卡任务更新
                if 'next_card_time' in kwargs:
                    next_card_time = kwargs['next_card_time']
                    if isinstance(next_card_time, datetime):
                        update_data.update({
                            'card_time_year': next_card_time.year,
                            'card_time_month': next_card_time.month,
                            'card_time_day': next_card_time.day,
                            'card_time_hour': next_card_time.hour,
                            'card_time_minute': next_card_time.minute
                        })
                
                # 可选字段
                if 'is_invalid' in kwargs:
                    update_data['is_invalid'] = kwargs['is_invalid']
                        
            elif task_type == "scan":
                # 扫码任务暂时不需要更新
                pass
            
            # 添加奖励信息（如果有）
            if 'reward' in kwargs:
                update_data['reward'] = kwargs['reward']
            else:
                update_data['reward'] = ''  # 默认空字符串
            
            # 添加成功标志
            if 'is_success' in kwargs:
                update_data['is_success'] = kwargs['is_success']
            else:
                update_data['is_success'] = True  # 默认成功
            
            # 添加错误信息
            if 'error_message' in kwargs:
                update_data['error_message'] = kwargs['error_message']
            else:
                update_data['error_message'] = ''  # 默认空字符串
            
            # 添加完成时间
            if 'completion_time' in kwargs:
                update_data['completion_time'] = kwargs['completion_time']
            else:
                # 使用当前时间作为完成时间
                update_data['completion_time'] = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
            
            logger.info(f"更新任务时间: detail_id={detail_id}, 类型={task_type}")
            logger.info(f"请求URL: {url}")
            logger.info(f"请求数据: {json.dumps(update_data, ensure_ascii=False, indent=2)}")
            
            response = self.session.post(url, json=update_data)
            
            if response.status_code == 200:
                result = response.json()
                logger.info(f"任务时间更新成功: {result.get('message', '成功')}")
                logger.info(f"响应数据: {json.dumps(result, ensure_ascii=False, indent=2)}")
                return True
            else:
                logger.error(f"更新任务时间失败: HTTP {response.status_code}")
                logger.error(f"响应内容: {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"更新任务时间时出现异常: {e}")
            return False
    
    def get_task_stats(self):
        """
        获取任务统计信息
        
        Returns:
            dict: 任务统计数据，如果失败返回None
        """
        try:
            url = f"{self.base_url}/api/tasks/{self.admin_code}/stats/"
            logger.info(f"获取任务统计: {url}")
            
            response = self.session.get(url)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success'):
                    stats = result['statistics']
                    logger.info(f"任务统计: 寄养={stats.get('foster_ready', 0)}, 放卡={stats.get('card_ready', 0)}, 总计={stats.get('total_ready', 0)}")
                    return stats
                else:
                    logger.warning("获取任务统计失败")
                    return None
            else:
                logger.error(f"获取任务统计失败: HTTP {response.status_code}")
                logger.error(f"响应内容: {response.text}")
                return None
                
        except Exception as e:
            logger.error(f"获取任务统计时出现异常: {e}")
            return None
    
    def get_batch_tasks(self, limit=15, task_type='all', create_tasks=True):
        """
        批量获取任务
        
        Args:
            limit (int): 获取任务数量限制 (默认10, 最大50)
            task_type (str): 任务类型过滤 ('foster', 'card', 'all') (默认'all')
            create_tasks (bool): 是否创建任务记录 (默认True)
            
        Returns:
            list: 任务列表，如果失败返回空列表
        """
        try:
            url = f"{self.base_url}/api/tasks/{self.admin_code}/batch/"
            params = {
                'limit': min(limit, 50),  # 限制最大50个
                'type': task_type,
                'create_tasks': 'true' if create_tasks else 'false'
            }
            
            logger.info(f"批量获取任务: {url}")
            logger.info(f"请求参数: {params}")
            
            response = self.session.get(url, params=params)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success'):
                    tasks = result['tasks']
                    task_summary = result.get('task_summary', {})
                    logger.info(f"批量获取到 {len(tasks)} 个任务: 寄养={task_summary.get('foster_count', 0)}, 放卡={task_summary.get('card_count', 0)}")
                    
                    # 更新当前批次
                    self.current_batch = tasks
                    self.batch_index = 0
                    
                    return tasks
                else:
                    error_msg = result.get('error', '未知错误')
                    logger.warning(f"批量获取任务失败: {error_msg}")
                    logger.warning(f"完整响应: {result}")
                    return []
            else:
                logger.error(f"批量获取任务失败: HTTP {response.status_code}")
                logger.error(f"响应内容: {response.text}")
                return []
                
        except Exception as e:
            logger.error(f"批量获取任务时出现异常: {e}")
            return []
    
    def get_users_tasks(self, limit=10, task_type='all', group=None):
        """
        获取用户任务列表（新API，支持分组）
        
        Args:
            limit (int): 获取用户数量限制 (默认10, 最大50)
            task_type (str): 任务类型过滤 ('foster', 'card', 'all') (默认'all')
            group (str): 分组标识，如 'group_d5ca2dc1' (可选)
            
        Returns:
            list: 用户任务列表，如果失败返回空列表
        """
        try:
            url = f"{self.base_url}/api/tasks/{self.admin_code}/users/"
            params = {
                'limit': min(limit, 50),  # 限制最大50个
                'type': task_type
            }
            
            # 如果指定了分组，添加分组参数
            if group:
                params['group'] = group
                logger.info(f"📊 使用分组过滤: {group}")
            
            logger.info(f"获取用户任务: {url}")
            logger.info(f"请求参数: {params}")
            
            response = self.session.get(url, params=params)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success'):
                    users = result.get('users', [])
                    count = result.get('count', 0)
                    
                    # 统计任务类型
                    foster_count = sum(1 for u in users if u.get('type') == 'foster')
                    card_count = sum(1 for u in users if u.get('type') == 'card')
                    
                    logger.info(f"获取到 {count} 个用户任务: 寄养={foster_count}, 放卡={card_count}")
                    
                    # 更新当前批次
                    self.current_batch = users
                    self.batch_index = 0
                    
                    return users
                else:
                    error_msg = result.get('error', '未知错误')
                    logger.warning(f"获取用户任务失败: {error_msg}")
                    return []
            else:
                logger.error(f"获取用户任务失败: HTTP {response.status_code}")
                logger.error(f"响应内容: {response.text}")
                return []
                
        except Exception as e:
            logger.error(f"获取用户任务时出现异常: {e}")
            return []
    
    def get_groups(self):
        """
        获取管理员下的分组列表
        
        Returns:
            list: 分组列表，包含每个分组的详细信息
                  如果失败返回空列表
        """
        try:
            url = f"{self.base_url}/api/tasks/{self.admin_code}/groups/"
            logger.info(f"获取分组列表: {url}")
            
            response = self.session.get(url)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success'):
                    groups = result.get('groups', [])
                    count = result.get('count', 0)
                    
                    logger.info(f"✅ 获取到 {count} 个分组")
                    for group in groups:
                        logger.info(f"  - {group.get('name')}: {group.get('group_key')} "
                                  f"(ID范围: {group.get('detail_id_min')}-{group.get('detail_id_max')}, "
                                  f"用户数: {group.get('user_count')})")
                    
                    return groups
                else:
                    error_msg = result.get('error', '未知错误')
                    logger.error(f"获取分组失败: {error_msg}")
                    return []
            else:
                logger.error(f"获取分组失败: HTTP {response.status_code}")
                logger.error(f"响应内容: {response.text}")
                return []
                
        except Exception as e:
            logger.error(f"获取分组时出现异常: {e}")
            return []
    
    def get_next_batch_task(self):
        """
        从当前批次中获取下一个任务
        
        Returns:
            dict: 任务数据，如果批次已完成返回None
        """
        if not self.current_batch or self.batch_index >= len(self.current_batch):
            logger.info("当前批次已完成")
            return None
        
        task = self.current_batch[self.batch_index]
        self.batch_index += 1
        
        logger.info(f"从批次获取任务: 索引={self.batch_index-1}/{len(self.current_batch)}, ID={task.get('id')}, 类型={task.get('task_type')}")
        return task
    
    def is_batch_complete(self):
        """检查当前批次是否已完成"""
        return not self.current_batch or self.batch_index >= len(self.current_batch)
    
    def get_batch_progress(self):
        """获取批次处理进度"""
        if not self.current_batch:
            return {'completed': 0, 'total': 0, 'progress': 0.0}
        
        total = len(self.current_batch)
        completed = self.batch_index
        progress = (completed / total) * 100 if total > 0 else 0.0
        
        return {
            'completed': completed,
            'total': total,
            'progress': progress
        }
    
    def convert_api_task_to_local_format(self, api_task):
        """
        将API任务数据转换为本地任务格式
        
        Args:
            api_task (dict): API返回的任务数据
            
        Returns:
            dict: 本地格式的任务数据
        """
        try:
            task_type = api_task.get('task_type', '')
            
            # 处理扫码任务的新格式
            if task_type == 'scan':
                user_data = api_task.get('user_data', {})
                local_task = {
                    'api_task_id': api_task.get('id'),
                    'task_type': 'scan',
                    'server': user_data.get('server', ''),
                    'Expirationtime': user_data.get('Expirationtime', {
                        'year': 2025, 'month': 12, 'day': 31
                    }),
                    'time': user_data.get('time', {}),
                    'details': user_data.get('details', {}),
                    'user_info': {
                        'id': api_task.get('user_id'),
                        'username': f"user_{api_task.get('user_id', 'unknown')}",
                        'scan_enabled': True
                    }
                }
            else:
                # 处理寄养和放卡任务的格式
                user_info = api_task.get('user_info', api_task.get('user', {}))
                user_data = user_info.get('user_data', api_task.get('user_data', {}))
                
                local_task = {
                    'api_task_id': api_task.get('id'),
                    'task_type': task_type,
                    'server': user_data.get('server', ''),
                    'Expirationtime': user_data.get('Expirationtime', {
                        'year': 2025, 'month': 12, 'day': 31
                    }),
                    'time': user_data.get('time', {}),
                    'card_time': user_data.get('card_time', {}),
                    'details': user_data.get('details', {}),
                    'user_info': {
                        'id': user_info.get('id'),
                        'username': user_info.get('username'),
                        'scan_enabled': user_info.get('scan_enabled', False)
                    }
                }
            
            logger.debug(f"转换API任务为本地格式: ID={api_task.get('id')}, 类型={task_type}")
            return local_task
            
        except Exception as e:
            logger.error(f"转换API任务数据失败: {e}")
            return None


def get_api_urls():
    """获取API配置URL - 固定使用122.51.151.73:8000"""
    base_url = 'http://122.51.151.73:8000'
    
    return {
        'base': base_url,
        'next_task': f"{base_url}/api/tasks/{{admin_code}}/next/",
        'update_task': f"{base_url}/api/tasks/{{admin_code}}/{{task_id}}/update/"
    }


def create_cloud_api_client():
    """创建云端API客户端实例"""
    try:
        # 获取admin_code
        with open('C:/data/config/admin_code.txt', 'r', encoding='utf-8') as f:
            admin_code = f.read().strip()
        
        # 获取基础URL
        api_urls = get_api_urls()
        base_url = api_urls['base']
        
        return CloudAPIClient(base_url, admin_code)
        
    except Exception as e:
        logger.error(f"创建云端API客户端失败: {e}")
        return None