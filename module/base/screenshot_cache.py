"""
截图缓存管理器 - 优化截图性能
"""
import time
import threading
from typing import Optional
import numpy as np


class ScreenshotCache:
    """多模拟器共享截图缓存管理器，减少重复截图调用"""
    
    def __init__(self, cache_ttl: float = 0.3):
        """
        初始化截图缓存
        
        Args:
            cache_ttl: 缓存生存时间（秒），默认300ms
        """
        self.cache_ttl = cache_ttl
        self.cache = {}  # 格式: {device_id: {image, timestamp}}
        self.lock = threading.Lock()
        self.stats = {
            'total_requests': 0,
            'cache_hits': 0,
            'cache_misses': 0
        }
    
    def get_screenshot(self, screenshot_func, device_id: str = 'default', force_new: bool = False) -> Optional[np.ndarray]:
        """
        获取截图，优先从缓存获取，支持多模拟器共享
        
        Args:
            screenshot_func: 截图函数
            device_id: 设备ID (如 '127.0.0.1:16448')
            force_new: 是否强制获取新截图
            
        Returns:
            截图图像数组
        """
        with self.lock:
            self.stats['total_requests'] += 1
            current_time = time.time()
            
            # 检查缓存是否有效
            if not force_new and device_id in self.cache:
                cache_data = self.cache[device_id]
                if current_time - cache_data['timestamp'] < self.cache_ttl:
                    self.stats['cache_hits'] += 1
                    return cache_data['image']
            
            # 获取新截图
            self.stats['cache_misses'] += 1
            try:
                new_screenshot = screenshot_func()
                if new_screenshot is not None:
                    self.cache[device_id] = {
                        'image': new_screenshot,
                        'timestamp': current_time
                    }
                    return new_screenshot
                return None
            except Exception as e:
                print(f"截图失败 (设备: {device_id}): {e}")
                return None
    
    def clear_cache(self, device_id: str = None):
        """清空缓存"""
        with self.lock:
            if device_id:
                self.cache.pop(device_id, None)
            else:
                self.cache.clear()
    
    def cleanup_expired(self):
        """清理过期的缓存"""
        with self.lock:
            current_time = time.time()
            expired_keys = [
                device_id for device_id, cache_data in self.cache.items()
                if current_time - cache_data['timestamp'] > self.cache_ttl
            ]
            for key in expired_keys:
                del self.cache[key]
    
    def get_cache_stats(self):
        """获取缓存统计信息"""
        with self.lock:
            hit_rate = (self.stats['cache_hits'] / self.stats['total_requests']) * 100 if self.stats['total_requests'] > 0 else 0
            return {
                'total_requests': self.stats['total_requests'],
                'cache_hits': self.stats['cache_hits'],
                'cache_misses': self.stats['cache_misses'],
                'hit_rate': f"{hit_rate:.1f}%",
                'cached_devices': len(self.cache)
            }
    
    def set_ttl(self, ttl: float):
        """设置缓存生存时间"""
        self.cache_ttl = ttl


# 全局截图缓存实例
screenshot_cache = ScreenshotCache()