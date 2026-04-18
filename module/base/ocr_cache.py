"""
OCR缓存模块
用于缓存OCR识别结果，减少重复识别，提高性能
"""
import time
import hashlib
import numpy as np
from typing import Dict, Tuple, Any, Callable, Optional
from module.base.logger_manager import logger


class OCRCache:
    """OCR结果缓存类"""
    
    def __init__(self, default_ttl: float = 3.0, max_cache_size: int = 100):
        """
        初始化OCR缓存
        
        Args:
            default_ttl: 默认缓存时间（秒）
            max_cache_size: 最大缓存条目数
        """
        self.cache: Dict[str, Tuple[Any, float]] = {}
        self.default_ttl = default_ttl
        self.max_cache_size = max_cache_size
        self.hit_count = 0
        self.miss_count = 0
        
    def _compute_image_hash(self, image: np.ndarray) -> str:
        """
        计算图像哈希值
        使用快速哈希算法，对小的变化敏感
        
        Args:
            image: numpy数组格式的图像
            
        Returns:
            图像哈希字符串
        """
        try:
            # 将图像转换为字节
            if len(image.shape) == 3:
                # 彩色图像，取一个通道减少计算量
                image_bytes = image[:, :, 0].tobytes()
            else:
                image_bytes = image.tobytes()
            
            # 使用MD5快速哈希
            return hashlib.md5(image_bytes).hexdigest()
        except Exception as e:
            logger.error(f"计算图像哈希失败: {e}")
            return ""
    
    def get_cached_result(self, image: np.ndarray, ocr_func: Callable, 
                         ttl: Optional[float] = None) -> Any:
        """
        获取缓存的OCR结果，如果没有则执行OCR并缓存
        
        Args:
            image: 要识别的图像
            ocr_func: OCR识别函数
            ttl: 缓存时间，None则使用默认值
            
        Returns:
            OCR识别结果
        """
        # 计算图像哈希
        img_hash = self._compute_image_hash(image)
        if not img_hash:
            # 哈希失败，直接执行OCR
            return ocr_func(image)
        
        # 检查缓存
        current_time = time.time()
        if img_hash in self.cache:
            result, timestamp = self.cache[img_hash]
            cache_ttl = ttl if ttl is not None else self.default_ttl
            
            if current_time - timestamp < cache_ttl:
                self.hit_count += 1
                logger.debug(f"OCR缓存命中 (命中率: {self.get_hit_rate():.1%})")
                return result
            else:
                # 缓存过期，删除
                del self.cache[img_hash]
        
        # 缓存未命中，执行OCR
        self.miss_count += 1
        logger.debug(f"OCR缓存未命中，执行识别")
        
        result = ocr_func(image)
        
        # 存入缓存
        self._add_to_cache(img_hash, result, current_time)
        
        return result
    
    def _add_to_cache(self, key: str, value: Any, timestamp: float):
        """添加到缓存，如果超过最大容量则删除最旧的"""
        # 检查缓存大小
        if len(self.cache) >= self.max_cache_size:
            # 删除最旧的条目
            oldest_key = min(self.cache.keys(), 
                           key=lambda k: self.cache[k][1])
            del self.cache[oldest_key]
            logger.debug(f"缓存已满，删除最旧条目")
        
        self.cache[key] = (value, timestamp)
    
    def clear_cache(self):
        """清空缓存"""
        self.cache.clear()
        logger.info("OCR缓存已清空")
    
    def get_hit_rate(self) -> float:
        """获取缓存命中率"""
        total = self.hit_count + self.miss_count
        if total == 0:
            return 0.0
        return self.hit_count / total
    
    def get_stats(self) -> Dict[str, Any]:
        """获取缓存统计信息"""
        return {
            "cache_size": len(self.cache),
            "hit_count": self.hit_count,
            "miss_count": self.miss_count,
            "hit_rate": f"{self.get_hit_rate():.1%}",
            "max_size": self.max_cache_size
        }


# 全局OCR缓存实例
_global_ocr_cache = OCRCache()


def get_ocr_cache() -> OCRCache:
    """获取全局OCR缓存实例"""
    return _global_ocr_cache


def cached_ocr(image: np.ndarray, ocr_func: Callable, ttl: float = 3.0) -> Any:
    """
    便捷函数：执行带缓存的OCR识别
    
    Args:
        image: 要识别的图像
        ocr_func: OCR识别函数
        ttl: 缓存时间（秒）
        
    Returns:
        OCR识别结果
    """
    return _global_ocr_cache.get_cached_result(image, ocr_func, ttl)