#!/usr/bin/env python3
"""
性能监控器 - 监控系统性能和缓存效率
"""

import time
import threading
from typing import Dict, Any
from module.base.screenshot_cache import screenshot_cache
from module.base.logger_manager import logger

class PerformanceMonitor:
    """性能监控器"""
    
    def __init__(self):
        self.stats = {
            'start_time': time.time(),
            'tasks_completed': 0,
            'api_calls': 0,
            'screenshots_taken': 0,
            'errors': 0
        }
        self.lock = threading.Lock()
        self.running = False
        self.monitor_thread = None
    
    def start_monitoring(self, interval: int = 60):
        """开始性能监控"""
        if self.running:
            return
            
        self.running = True
        
        def monitor_loop():
            while self.running:
                try:
                    time.sleep(interval)
                    if self.running:
                        self.log_performance_stats()
                except Exception as e:
                    logger.error(f"性能监控异常: {e}")
        
        self.monitor_thread = threading.Thread(target=monitor_loop, daemon=True)
        self.monitor_thread.start()
        logger.info(f"🔍 性能监控已启动 (间隔: {interval}秒)")
    
    def stop_monitoring(self):
        """停止性能监控"""
        self.running = False
        if self.monitor_thread:
            self.monitor_thread.join(timeout=5)
    
    def log_performance_stats(self):
        """记录性能统计"""
        with self.lock:
            uptime = time.time() - self.stats['start_time']
            hours = uptime / 3600
            
            # 获取截图缓存统计
            cache_stats = screenshot_cache.get_cache_stats()
            
            logger.info("📊 系统性能统计:")
            logger.info(f"   🕐 运行时间: {hours:.1f}小时")
            logger.info(f"   ✅ 完成任务: {self.stats['tasks_completed']}个")
            logger.info(f"   🌐 API调用: {self.stats['api_calls']}次")
            logger.info(f"   📷 截图请求: {cache_stats['total_requests']}次")
            logger.info(f"   🎯 缓存命中率: {cache_stats['hit_rate']}")
            logger.info(f"   ❌ 错误次数: {self.stats['errors']}次")
            
            if hours > 0:
                tasks_per_hour = self.stats['tasks_completed'] / hours
                logger.info(f"   ⚡ 任务效率: {tasks_per_hour:.1f}任务/小时")
    
    def record_task_completion(self):
        """记录任务完成"""
        with self.lock:
            self.stats['tasks_completed'] += 1
    
    def record_api_call(self):
        """记录API调用"""
        with self.lock:
            self.stats['api_calls'] += 1
    
    def record_error(self):
        """记录错误"""
        with self.lock:
            self.stats['errors'] += 1
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        with self.lock:
            uptime = time.time() - self.stats['start_time']
            cache_stats = screenshot_cache.get_cache_stats()
            
            return {
                'uptime_hours': uptime / 3600,
                'tasks_completed': self.stats['tasks_completed'],
                'api_calls': self.stats['api_calls'],
                'errors': self.stats['errors'],
                'tasks_per_hour': (self.stats['tasks_completed'] / (uptime / 3600)) if uptime > 0 else 0,
                'cache_hit_rate': cache_stats.get('hit_rate', '0.0%'),
                'total_screenshot_requests': cache_stats.get('total_requests', 0)
            }

# 全局性能监控实例
performance_monitor = PerformanceMonitor()