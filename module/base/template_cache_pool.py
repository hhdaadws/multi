"""
模板图像缓存池
避免重复读取模板文件，提升匹配性能
"""
import cv2
import numpy as np
import threading
from typing import Dict, Optional, Tuple
from pathlib import Path
import hashlib
from module.base.logger_manager import logger


class TemplateCache:
    """单个模板的缓存"""
    def __init__(self, path: str):
        self.path = path
        self.image = None
        self.gray = None
        self.shape = None
        self.hash = None
        self.load_count = 0
        self._load()
    
    def _load(self):
        """加载模板图像"""
        try:
            self.image = cv2.imread(self.path, cv2.IMREAD_UNCHANGED)
            if self.image is not None:
                # 预处理为灰度图
                if len(self.image.shape) == 3:
                    self.gray = cv2.cvtColor(self.image, cv2.COLOR_BGR2GRAY)
                else:
                    self.gray = self.image
                
                self.shape = self.image.shape[:2]
                
                # 计算哈希值用于验证
                self.hash = hashlib.md5(self.image.tobytes()).hexdigest()[:8]
                
                logger.debug(f"模板加载成功: {self.path} ({self.shape[1]}x{self.shape[0]})")
        except Exception as e:
            logger.error(f"模板加载失败 {self.path}: {e}")
    
    def get_image(self) -> Optional[np.ndarray]:
        """获取模板图像"""
        self.load_count += 1
        return self.image
    
    def get_gray(self) -> Optional[np.ndarray]:
        """获取灰度模板"""
        self.load_count += 1
        return self.gray


class TemplateCachePool:
    """全局模板缓存池（单例）"""
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        if hasattr(self, '_initialized'):
            return
        
        self.cache: Dict[str, TemplateCache] = {}
        self.lock = threading.RLock()
        self.max_cache_size = 500  # 最大缓存模板数
        self.hit_count = 0
        self.miss_count = 0
        self._initialized = True
        
        logger.info("模板缓存池初始化完成")
    
    def get_template(self, path: str) -> Optional[np.ndarray]:
        """获取模板图像（带缓存）"""
        with self.lock:
            if path in self.cache:
                self.hit_count += 1
                return self.cache[path].get_image()
            else:
                self.miss_count += 1
                # 检查缓存大小
                if len(self.cache) >= self.max_cache_size:
                    self._evict_lru()
                
                # 加载新模板
                template = TemplateCache(path)
                if template.image is not None:
                    self.cache[path] = template
                    return template.image
                return None
    
    def get_gray_template(self, path: str) -> Optional[np.ndarray]:
        """获取灰度模板（带缓存）"""
        with self.lock:
            if path in self.cache:
                self.hit_count += 1
                return self.cache[path].get_gray()
            else:
                self.miss_count += 1
                # 检查缓存大小
                if len(self.cache) >= self.max_cache_size:
                    self._evict_lru()
                
                # 加载新模板
                template = TemplateCache(path)
                if template.gray is not None:
                    self.cache[path] = template
                    return template.gray
                return None
    
    def _evict_lru(self):
        """淘汰最少使用的模板"""
        if not self.cache:
            return
        
        # 找出使用次数最少的模板
        min_path = min(self.cache.keys(), 
                      key=lambda k: self.cache[k].load_count)
        del self.cache[min_path]
        logger.debug(f"淘汰模板: {min_path}")
    
    def preload_templates(self, paths: list):
        """预加载模板列表"""
        logger.info(f"预加载 {len(paths)} 个模板...")
        loaded = 0
        for path in paths:
            if self.get_template(path) is not None:
                loaded += 1
        logger.info(f"预加载完成: {loaded}/{len(paths)} 个模板")
    
    def clear_cache(self):
        """清空缓存"""
        with self.lock:
            count = len(self.cache)
            self.cache.clear()
            self.hit_count = 0
            self.miss_count = 0
            logger.info(f"清空模板缓存: {count} 个模板")
    
    def get_stats(self) -> dict:
        """获取缓存统计"""
        with self.lock:
            total = self.hit_count + self.miss_count
            hit_rate = (self.hit_count / total * 100) if total > 0 else 0
            
            return {
                'cache_size': len(self.cache),
                'hit_count': self.hit_count,
                'miss_count': self.miss_count,
                'hit_rate': hit_rate,
                'max_size': self.max_cache_size
            }


class FastTemplateMatcher:
    """快速模板匹配器"""
    
    def __init__(self):
        self.cache_pool = get_template_cache_pool()
        # 匹配参数优化
        self.resize_factor = 0.5  # 缩小图像加速匹配
        self.use_gray = True  # 使用灰度图匹配
        self.method = cv2.TM_CCOEFF_NORMED  # 匹配方法
    
    def match_template(self, screen: np.ndarray, template_path: str, 
                       threshold: float = 0.8, region: Tuple[int, int, int, int] = None) -> Tuple[bool, Optional[Tuple[int, int]], float]:
        """
        快速模板匹配
        
        Args:
            screen: 屏幕截图
            template_path: 模板路径
            threshold: 匹配阈值
            region: 匹配区域 (x1, y1, x2, y2)
        
        Returns:
            (是否找到, 中心坐标, 置信度)
        """
        # 从缓存获取模板
        if self.use_gray:
            template = self.cache_pool.get_gray_template(template_path)
        else:
            template = self.cache_pool.get_template(template_path)
        
        if template is None:
            return False, None, 0.0
        
        # 裁剪搜索区域
        if region:
            x1, y1, x2, y2 = region
            search_area = screen[y1:y2, x1:x2]
        else:
            search_area = screen
            x1 = y1 = 0
        
        # 转换为灰度图
        if self.use_gray and len(search_area.shape) == 3:
            search_gray = cv2.cvtColor(search_area, cv2.COLOR_BGR2GRAY)
        else:
            search_gray = search_area
        
        # 可选：缩小图像加速（牺牲精度）
        if self.resize_factor < 1.0:
            h, w = search_gray.shape[:2]
            new_h = int(h * self.resize_factor)
            new_w = int(w * self.resize_factor)
            search_resized = cv2.resize(search_gray, (new_w, new_h))
            
            th, tw = template.shape[:2]
            new_th = int(th * self.resize_factor)
            new_tw = int(tw * self.resize_factor)
            template_resized = cv2.resize(template, (new_tw, new_th))
            
            # 在缩小的图像上匹配
            result = cv2.matchTemplate(search_resized, template_resized, self.method)
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
            
            # 恢复原始坐标
            if max_val >= threshold:
                orig_x = int(max_loc[0] / self.resize_factor) + x1
                orig_y = int(max_loc[1] / self.resize_factor) + y1
                center_x = orig_x + tw // 2
                center_y = orig_y + th // 2
                return True, (center_x, center_y), max_val
        else:
            # 原始尺寸匹配
            result = cv2.matchTemplate(search_gray, template, self.method)
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
            
            if max_val >= threshold:
                center_x = max_loc[0] + template.shape[1] // 2 + x1
                center_y = max_loc[1] + template.shape[0] // 2 + y1
                return True, (center_x, center_y), max_val
        
        return False, None, 0.0


# 全局实例
_template_cache_pool = None
_pool_lock = threading.Lock()


def get_template_cache_pool() -> TemplateCachePool:
    """获取全局模板缓存池"""
    global _template_cache_pool
    if _template_cache_pool is None:
        with _pool_lock:
            if _template_cache_pool is None:
                _template_cache_pool = TemplateCachePool()
    return _template_cache_pool


def get_fast_matcher() -> FastTemplateMatcher:
    """获取快速匹配器实例"""
    return FastTemplateMatcher()


# 预加载常用模板
def preload_common_templates():
    """预加载常用模板"""
    import os
    import glob
    
    pool = get_template_cache_pool()
    
    # 常用模板目录
    template_dirs = [
        'C:/data/jiyang/',
        'C:/data/fangka/',
    ]
    
    templates = []
    for dir_path in template_dirs:
        if os.path.exists(dir_path):
            templates.extend(glob.glob(os.path.join(dir_path, '*.png')))
    
    if templates:
        pool.preload_templates(templates)
        stats = pool.get_stats()
        logger.info(f"模板缓存统计: {stats}")