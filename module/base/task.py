from datetime import datetime
from typing import Dict, Any

from module.base.Timer import Timer


class task():
    def __init__(self, server, id, year, month, day, hour, minute, name, kuaqu, mode, targetid='', expiration_year=2000, expiration_month=2, expiration_day=2, system="安卓", 
                 fangka_type="无", fangka_order="从低到高", fangka_min=1, fangka_max=6, friend_request="否", lunchbox="是", foster_count=5, fostered_count=0,
                 card_year=2020, card_month=1, card_day=1, card_hour=0, card_minute=0, skip_periods=None, custom_priority=None):
        self.target_time = datetime(year, month, day, hour, minute)
        self.year = year
        self.month = month
        self.day = day
        self.hour = hour
        self.system = system
        self.minute = minute
        self.server = server
        self.id = id
        self.expiration_time = datetime(expiration_year, expiration_month, expiration_day)
        self.name = name
        self.kuaqu = kuaqu
        self.mode = mode
        self.targetid = targetid
        # 新增字段
        self.fangka_type = fangka_type
        self.fangka_order = fangka_order
        self.fangka_min = fangka_min
        self.fangka_max = fangka_max
        self.friend_request = friend_request
        self.lunchbox = lunchbox
        self.foster_count = foster_count
        self.fostered_count = fostered_count
        # 放卡时间字段
        self.card_time = datetime(card_year, card_month, card_day, card_hour, card_minute)
        self.card_year = card_year
        self.card_month = card_month
        self.card_day = card_day
        self.card_hour = card_hour
        self.card_minute = card_minute
        # 跳过时间段字段
        self.skip_periods = skip_periods or []
        # 自定义优先级配置（云端模式使用）
        self.custom_priority = custom_priority
    def is_expired(self):
        return datetime.now() > self.expiration_time

    def __repr__(self):
        return (f"task(server={self.server}, "
                f"id={self.id}, target_time={self.target_time})")

    # 或者使用 __str__ 也是可以的
    def __str__(self):
        return (f"Server: {self.server}, "
                f"ID: {self.id}, Target Time: {self.target_time}")
    def is_time_exceeded(self):
        # 获取当前系统时间
        current_time = datetime.now()
        # 判断当前时间是否超过设定的时间
        return current_time > self.target_time
    
    def is_card_time_exceeded(self):
        """检查放卡时间是否到了"""
        current_time = datetime.now()
        return current_time > self.card_time
    
    def _is_time_in_period(self, check_time, period):
        """检查指定时间是否在跳过时间段内（排除边界时间点）"""
        start_hour = period.get('start_hour', 0)
        start_minute = period.get('start_minute', 0)
        end_hour = period.get('end_hour', 0)
        end_minute = period.get('end_minute', 0)
        
        current_time_minutes = check_time.hour * 60 + check_time.minute
        start_minutes = start_hour * 60 + start_minute
        end_minutes = end_hour * 60 + end_minute
        
        # 处理跨天情况
        if start_minutes <= end_minutes:
            # 同一天内的时间段，排除边界时间点
            return start_minutes < current_time_minutes < end_minutes
        else:
            # 跨天的时间段，排除边界时间点
            return current_time_minutes > start_minutes or current_time_minutes < end_minutes
    
    def _get_period_end_time(self, current_time, period):
        """获取时间段的结束时间"""
        end_hour = period.get('end_hour', 0)
        end_minute = period.get('end_minute', 0)
        
        # 创建今天的结束时间
        end_time = current_time.replace(hour=end_hour, minute=end_minute, second=0, microsecond=0)
        
        # 如果结束时间小于当前时间（跨天情况），则使用明天的结束时间
        if end_time <= current_time:
            end_time = end_time.replace(day=end_time.day + 1)
            
        return end_time
    
    def is_in_skip_period(self, check_time=None):
        """检查当前时间或指定时间是否在跳过时间段内"""
        if check_time is None:
            check_time = datetime.now()
            
        for period in self.skip_periods:
            if not period.get('enabled', True):
                continue
                
            if self._is_time_in_period(check_time, period):
                return True, period
                
        return False, None
    
    def get_next_available_time(self):
        """获取下一个可执行时间（跳过时间段边界）"""
        current_time = datetime.now()
        
        # 检查当前是否在跳过时间段
        is_in_skip, current_period = self.is_in_skip_period(current_time)
        
        if is_in_skip:
            # 在跳过时间段内，返回该时间段的结束时间
            return self._get_period_end_time(current_time, current_period)
        
        # 不在跳过时间段，返回原始目标时间
        return self.target_time
    
    def update_target_time(self, new_time):
        """更新目标时间"""
        self.target_time = new_time
        self.year = new_time.year
        self.month = new_time.month
        self.day = new_time.day
        self.hour = new_time.hour
        self.minute = new_time.minute


def create_task_from_api_data(api_data: Dict[str, Any]) -> 'task':
    """
    从API数据创建task对象
    
    Args:
        api_data: API返回的任务数据字典
        
    Returns:
        task: 创建的task对象
    """
    try:
        # 提取基本信息 - 兼容新API格式
        user_info = api_data.get('user_info', {})
        time_data = api_data.get('time', {})
        details_data = api_data.get('details', {})
        card_time_data = api_data.get('card_time', {})
        
        # 基本信息：优先从新格式获取，回退到旧格式
        server = api_data.get("server", "None")
        task_id = details_data.get("id", api_data.get("id", ""))
        name = user_info.get("username", api_data.get("name", "未知用户"))
        kuaqu = details_data.get("kuaqu", api_data.get("kuaqu", "否"))
        mode = details_data.get("mode", api_data.get("mode", "未知模式"))
        targetid = details_data.get("id", api_data.get("targetid", ""))
        system = api_data.get("system", "安卓")
        
        # 解析目标时间
        target_time_str = api_data.get("target_time", "")
        if target_time_str:
            try:
                target_time = datetime.fromisoformat(target_time_str.replace('Z', '+00:00'))
            except:
                # 如果解析失败，使用当前时间
                target_time = datetime.now()
        else:
            target_time = datetime.now()
        
        # 解析过期时间
        expiration_time_str = api_data.get("expiration_time", "")
        if expiration_time_str:
            try:
                expiration_time = datetime.fromisoformat(expiration_time_str.replace('Z', '+00:00'))
            except:
                expiration_time = datetime(2030, 12, 31)
        else:
            expiration_time = datetime(2030, 12, 31)
        
        # 解析放卡时间
        card_time_str = api_data.get("card_time", "")
        if card_time_str:
            try:
                card_time = datetime.fromisoformat(card_time_str.replace('Z', '+00:00'))
            except:
                card_time = datetime(2020, 1, 1)
        else:
            card_time = datetime(2020, 1, 1)
        
        # 解析跳过时间段
        skip_periods = api_data.get("skip_periods", [])
        
        # 创建task对象
        task_obj = task(
            server=server,
            id=task_id,
            year=target_time.year,
            month=target_time.month,
            day=target_time.day,
            hour=target_time.hour,
            minute=target_time.minute,
            name=name,
            kuaqu=kuaqu,
            mode=mode,
            targetid=targetid,
            expiration_year=expiration_time.year,
            expiration_month=expiration_time.month,
            expiration_day=expiration_time.day,
            system=system,
            fangka_type=api_data.get("fangka_type", "无"),
            fangka_order=api_data.get("fangka_order", "从低到高"),
            fangka_min=int(api_data.get("fangka_min", 1)),
            fangka_max=int(api_data.get("fangka_max", 6)),
            friend_request=api_data.get("friend_request", "否"),
            lunchbox=api_data.get("lunchbox", "是"),
            foster_count=int(api_data.get("foster_count", 5)),
            fostered_count=int(api_data.get("fostered_count", 0)),
            card_year=card_time.year,
            card_month=card_time.month,
            card_day=card_time.day,
            card_hour=card_time.hour,
            card_minute=card_time.minute,
            skip_periods=skip_periods
        )
        
        # 检查是否在跳过时间段，如果是，则调整目标时间到边界
        is_in_skip, skip_period = task_obj.is_in_skip_period(task_obj.target_time)
        if is_in_skip:
            next_available = task_obj.get_next_available_time()
            task_obj.update_target_time(next_available)
            print(f"DEBUG: 任务 {task_id} 原始时间在跳过时间段内，调整到: {next_available}", flush=True)
        
        print(f"DEBUG: task.py 创建任务对象 ID={task_id}, 放卡类型={api_data.get('fangka_type', '无')}", flush=True)
        
        return task_obj
        
    except Exception as e:
        print(f"❌ 从API数据创建task对象失败: {e}")
        # 返回一个基本的task对象
        return task(
            server="默认服务器",
            id="unknown",
            year=2025,
            month=1,
            day=1,
            hour=0,
            minute=0,
            name="未知任务",
            kuaqu="默认跨区",
            mode="默认模式"
        )
