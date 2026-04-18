"""
匹配优化器模块 - 多级缓存和智能匹配优化
"""

import time
import threading
from typing import Dict, List, Optional, Tuple, Any, Union
from dataclasses import dataclass
from datetime import datetime, timedelta
from collections import OrderedDict, deque
import numpy as np
import cv2
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib

from module.base.logger_manager import logger
from module.screenshot.screenshot_manager import get_screenshot_manager
from module.screenshot.template_manager import get_template_manager, TemplateScene


@dataclass
class CacheEntry:
    """缓存条目"""
    key: str
    value: Any
    timestamp: datetime
    hit_count: int = 0
    
    def is_valid(self, ttl_ms: int) -> bool:
        """检查缓存是否有效"""
        age_ms = (datetime.now() - self.timestamp).total_seconds() * 1000
        return age_ms < ttl_ms


class MultiLevelCache:
    """多级缓存系统"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        
        # L1缓存 - 最近匹配结果（极短TTL）
        self.l1_cache: OrderedDict[str, CacheEntry] = OrderedDict()
        self.l1_ttl = config.get("l1_ttl", 5000)  # 5秒
        self.l1_max_size = config.get("l1_size", 20)
        
        # L2缓存 - 区域截图（中等TTL）
        self.l2_cache: OrderedDict[str, CacheEntry] = OrderedDict()
        self.l2_ttl = config.get("l2_ttl", 30000)  # 30秒
        self.l2_max_size = config.get("l2_size", 100)
        
        # 缓存统计
        self.stats = {
            "l1_hits": 0,
            "l1_misses": 0,
            "l2_hits": 0,
            "l2_misses": 0,
            "total_requests": 0
        }
        
        self.lock = threading.Lock()
    
    def _generate_key(self, data: Union[str, np.ndarray, Tuple]) -> str:
        """生成缓存键"""
        if isinstance(data, str):
            return data
        elif isinstance(data, np.ndarray):
            # 对图像数据生成哈希
            return hashlib.md5(data.tobytes()).hexdigest()
        elif isinstance(data, tuple):
            # 对元组生成键
            return "_".join(str(x) for x in data)
        else:
            return str(data)
    
    def get_l1(self, key: str) -> Optional[Any]:
        """从L1缓存获取"""
        with self.lock:
            self.stats["total_requests"] += 1
            
            if key in self.l1_cache:
                entry = self.l1_cache[key]
                if entry.is_valid(self.l1_ttl):
                    # 移到末尾（LRU）
                    self.l1_cache.move_to_end(key)
                    entry.hit_count += 1
                    self.stats["l1_hits"] += 1
                    return entry.value
                else:
                    # 过期，删除
                    del self.l1_cache[key]
            
            self.stats["l1_misses"] += 1
            return None
    
    def put_l1(self, key: str, value: Any):
        """放入L1缓存"""
        with self.lock:
            # 检查容量
            while len(self.l1_cache) >= self.l1_max_size:
                self.l1_cache.popitem(last=False)
            
            self.l1_cache[key] = CacheEntry(
                key=key,
                value=value,
                timestamp=datetime.now()
            )
    
    def get_l2(self, key: str) -> Optional[Any]:
        """从L2缓存获取"""
        with self.lock:
            if key in self.l2_cache:
                entry = self.l2_cache[key]
                if entry.is_valid(self.l2_ttl):
                    self.l2_cache.move_to_end(key)
                    entry.hit_count += 1
                    self.stats["l2_hits"] += 1
                    return entry.value
                else:
                    del self.l2_cache[key]
            
            self.stats["l2_misses"] += 1
            return None
    
    def put_l2(self, key: str, value: Any):
        """放入L2缓存"""
        with self.lock:
            while len(self.l2_cache) >= self.l2_max_size:
                self.l2_cache.popitem(last=False)
            
            self.l2_cache[key] = CacheEntry(
                key=key,
                value=value,
                timestamp=datetime.now()
            )
    
    def clear(self, level: str = "all"):
        """清空缓存"""
        with self.lock:
            if level in ["all", "l1"]:
                self.l1_cache.clear()
            if level in ["all", "l2"]:
                self.l2_cache.clear()
    
    def get_hit_rate(self) -> Dict[str, float]:
        """获取命中率"""
        total = self.stats["total_requests"]
        if total == 0:
            return {"l1": 0.0, "l2": 0.0, "overall": 0.0}
        
        l1_rate = self.stats["l1_hits"] / total
        l2_rate = self.stats["l2_hits"] / total
        overall_rate = (self.stats["l1_hits"] + self.stats["l2_hits"]) / total
        
        return {
            "l1": l1_rate,
            "l2": l2_rate,
            "overall": overall_rate
        }


class MatchOptimizer:
    """匹配优化器"""
    
    def __init__(self, config_path: str = "C:/data/config/match_optimizer_config.json"):
        self.config = self._load_config(config_path)
        
        # 获取管理器实例
        self.screenshot_manager = get_screenshot_manager()
        self.template_manager = get_template_manager()
        
        # 多级缓存
        self.cache = MultiLevelCache(self.config.get("cache_levels", {}))
        
        # 线程池
        self.executor = ThreadPoolExecutor(
            max_workers=self.config.get("parallel_threads", 4)
        )
        
        # ROI检测历史
        self.roi_history: Dict[str, deque] = {}
        self.roi_lock = threading.Lock()
        
        # 场景缓存
        self.current_scene = TemplateScene.UNKNOWN
        self.scene_timestamp = datetime.now()
        self.scene_ttl = 10000  # 10秒
        
        # 预测缓存
        self.prediction_cache: Dict[str, List[str]] = {}
        
        # 性能统计
        self.performance_stats = {
            "total_matches": 0,
            "cached_matches": 0,
            "parallel_matches": 0,
            "roi_optimized": 0,
            "scene_optimized": 0
        }
    
    def _load_config(self, config_path: str) -> dict:
        """加载配置"""
        import json
        import os
        
        default_config = {
            "parallel_threads": 4,
            "use_gpu": False,
            "cache_levels": {
                "l1_ttl": 5000,
                "l2_ttl": 30000,
                "l1_size": 20,
                "l2_size": 100
            },
            "algorithms": {
                "primary": "TM_CCOEFF_NORMED",
                "fallback": "TM_SQDIFF_NORMED"
            },
            "optimization": {
                "adaptive": True,
                "roi_detection": True,
                "scene_recognition": True,
                "predictive_caching": True
            }
        }
        
        if os.path.exists(config_path):
            try:
                with open(config_path, 'r', encoding='utf-8') as f:
                    loaded_config = json.load(f)
                    default_config.update(loaded_config)
            except Exception as e:
                logger.error(f"加载匹配优化器配置失败: {e}")
        
        return default_config
    
    def match_single(self,
                    template_name: str,
                    screenshot: Optional[np.ndarray] = None,
                    threshold: Optional[float] = None,
                    use_cache: bool = True,
                    region: Optional[Tuple[int, int, int, int]] = None) -> Optional[Tuple[int, int, float]]:
        """
        优化的单模板匹配
        
        Args:
            template_name: 模板名称
            screenshot: 截图（None则自动截图）
            threshold: 匹配阈值
            use_cache: 是否使用缓存
            region: 指定区域
        
        Returns:
            (x, y, confidence) 或 None
        """
        self.performance_stats["total_matches"] += 1
        
        # 生成缓存键
        cache_key = f"match_{template_name}_{region}_{threshold}"
        
        # L1缓存检查
        if use_cache:
            cached = self.cache.get_l1(cache_key)
            if cached is not None:
                self.performance_stats["cached_matches"] += 1
                logger.debug(f"L1缓存命中: {template_name}")
                return cached
        
        # 获取截图
        if screenshot is None:
            # 检查L2缓存的截图
            if use_cache and region:
                region_key = f"region_{region}"
                cached_screenshot = self.cache.get_l2(region_key)
                if cached_screenshot is not None:
                    screenshot = cached_screenshot
                    logger.debug(f"L2缓存命中（区域截图）: {region}")
                else:
                    screenshot = self.screenshot_manager.screenshot(region=region)
                    if screenshot is not None:
                        self.cache.put_l2(region_key, screenshot)
            else:
                screenshot = self.screenshot_manager.screenshot(region=region)
        
        if screenshot is None:
            return None
        
        # ROI优化
        if self.config["optimization"]["roi_detection"] and not region:
            optimized_region = self._predict_roi(template_name)
            if optimized_region:
                self.performance_stats["roi_optimized"] += 1
                region = optimized_region
        
        # 执行匹配
        result = self.template_manager.match_template(
            screenshot, template_name, threshold, region
        )
        
        # 更新缓存
        if use_cache and result is not None:
            self.cache.put_l1(cache_key, result)
        
        # 更新ROI历史
        if result is not None:
            self._update_roi_history(template_name, result)
        
        return result
    
    def match_multiple(self,
                      template_names: List[str],
                      screenshot: Optional[np.ndarray] = None,
                      threshold: Optional[float] = None,
                      parallel: bool = True,
                      stop_on_first: bool = False) -> Dict[str, Optional[Tuple[int, int, float]]]:
        """
        优化的多模板匹配
        
        Args:
            template_names: 模板名称列表
            screenshot: 截图
            threshold: 匹配阈值
            parallel: 是否并行
            stop_on_first: 找到第一个就停止
        
        Returns:
            匹配结果字典
        """
        # 场景优化
        if self.config["optimization"]["scene_recognition"]:
            filtered_templates = self._filter_by_scene(template_names)
            if filtered_templates != template_names:
                self.performance_stats["scene_optimized"] += 1
                template_names = filtered_templates
        
        # 预测优化（按可能性排序）
        if self.config["optimization"]["predictive_caching"]:
            template_names = self._sort_by_prediction(template_names)
        
        # 获取截图
        if screenshot is None:
            screenshot = self.screenshot_manager.screenshot()
            if screenshot is None:
                return {name: None for name in template_names}
        
        results = {}
        
        if parallel and len(template_names) > 1 and not stop_on_first:
            # 并行匹配
            self.performance_stats["parallel_matches"] += 1
            
            futures = {}
            for name in template_names:
                future = self.executor.submit(
                    self.match_single, name, screenshot, threshold, True, None
                )
                futures[future] = name
            
            for future in as_completed(futures):
                name = futures[future]
                try:
                    result = future.result(timeout=1.0)
                    results[name] = result
                    
                    if stop_on_first and result is not None:
                        # 取消其他任务
                        for f in futures:
                            if f != future:
                                f.cancel()
                        break
                        
                except Exception as e:
                    logger.error(f"并行匹配失败 {name}: {e}")
                    results[name] = None
        else:
            # 串行匹配
            for name in template_names:
                result = self.match_single(name, screenshot, threshold, True, None)
                results[name] = result
                
                if stop_on_first and result is not None:
                    break
        
        return results
    
    def match_scene(self,
                   screenshot: Optional[np.ndarray] = None,
                   auto_update: bool = True) -> Dict[str, Optional[Tuple[int, int, float]]]:
        """
        匹配当前场景的所有相关模板
        
        Args:
            screenshot: 截图
            auto_update: 是否自动更新场景
        
        Returns:
            匹配结果
        """
        # 获取截图
        if screenshot is None:
            screenshot = self.screenshot_manager.screenshot()
            if screenshot is None:
                return {}
        
        # 检测场景
        if auto_update or self._is_scene_expired():
            self.current_scene = self.template_manager.detect_scene(screenshot)
            self.scene_timestamp = datetime.now()
        
        # 获取场景模板
        templates = self.template_manager.get_templates_by_scene(self.current_scene)
        template_names = [t.name for t in templates]
        
        # 按优先级排序
        template_names.sort(key=lambda n: self.template_manager.get_template(n).priority, reverse=True)
        
        # 执行匹配
        return self.match_multiple(template_names, screenshot, parallel=True)
    
    def find_and_click(self,
                      template_name: str,
                      screenshot: Optional[np.ndarray] = None,
                      threshold: Optional[float] = None,
                      offset: Tuple[int, int] = (0, 0)) -> bool:
        """
        查找并点击模板
        
        Args:
            template_name: 模板名称
            screenshot: 截图
            threshold: 匹配阈值
            offset: 点击偏移
        
        Returns:
            是否成功点击
        """
        result = self.match_single(template_name, screenshot, threshold)
        
        if result:
            x, y, confidence = result
            template = self.template_manager.get_template(template_name)
            
            if template:
                # 计算点击位置（模板中心）
                h, w = template.image.shape[:2]
                click_x = x + w // 2 + offset[0]
                click_y = y + h // 2 + offset[1]
                
                # 执行点击（需要ADB或其他点击方法）
                logger.info(f"点击 {template_name} at ({click_x}, {click_y})")
                # TODO: 实际点击操作
                
                return True
        
        return False
    
    def _predict_roi(self, template_name: str) -> Optional[Tuple[int, int, int, int]]:
        """预测模板可能出现的区域"""
        with self.roi_lock:
            if template_name not in self.roi_history:
                return None
            
            history = self.roi_history[template_name]
            if len(history) < 3:
                return None
            
            # 计算历史位置的平均值和标准差
            positions = list(history)
            xs = [p[0] for p in positions]
            ys = [p[1] for p in positions]
            
            avg_x = sum(xs) / len(xs)
            avg_y = sum(ys) / len(ys)
            
            # 计算标准差
            std_x = (sum((x - avg_x) ** 2 for x in xs) / len(xs)) ** 0.5
            std_y = (sum((y - avg_y) ** 2 for y in ys) / len(ys)) ** 0.5
            
            # 生成预测区域（平均值±2倍标准差）
            margin = 2
            x1 = max(0, int(avg_x - margin * std_x))
            y1 = max(0, int(avg_y - margin * std_y))
            x2 = int(avg_x + margin * std_x + 100)  # 加上模板大小
            y2 = int(avg_y + margin * std_y + 100)
            
            return (x1, y1, x2 - x1, y2 - y1)
    
    def _update_roi_history(self, template_name: str, position: Tuple[int, int, float]):
        """更新ROI历史"""
        with self.roi_lock:
            if template_name not in self.roi_history:
                self.roi_history[template_name] = deque(maxlen=10)
            
            self.roi_history[template_name].append(position[:2])
    
    def _filter_by_scene(self, template_names: List[str]) -> List[str]:
        """根据场景过滤模板"""
        if self.current_scene == TemplateScene.UNKNOWN:
            return template_names
        
        scene_templates = self.template_manager.get_templates_by_scene(self.current_scene)
        scene_template_names = {t.name for t in scene_templates}
        
        # 只保留场景相关的模板
        filtered = [name for name in template_names if name in scene_template_names]
        
        # 如果过滤后为空，返回原列表
        return filtered if filtered else template_names
    
    def _sort_by_prediction(self, template_names: List[str]) -> List[str]:
        """根据预测排序模板（最可能匹配的在前）"""
        # 基于使用频率和成功率排序
        def get_score(name: str) -> float:
            template = self.template_manager.get_template(name)
            if not template:
                return 0
            
            # 综合考虑优先级、使用次数和成功率
            priority_score = template.priority / 10.0
            usage_score = min(template.usage_count / 100.0, 1.0)
            success_score = template.success_rate
            
            return priority_score * 0.3 + usage_score * 0.3 + success_score * 0.4
        
        return sorted(template_names, key=get_score, reverse=True)
    
    def _is_scene_expired(self) -> bool:
        """检查场景缓存是否过期"""
        age_ms = (datetime.now() - self.scene_timestamp).total_seconds() * 1000
        return age_ms > self.scene_ttl
    
    def clear_cache(self, level: str = "all"):
        """清空缓存"""
        self.cache.clear(level)
        
        if level == "all":
            with self.roi_lock:
                self.roi_history.clear()
            self.prediction_cache.clear()
            self.current_scene = TemplateScene.UNKNOWN
    
    def get_statistics(self) -> Dict[str, Any]:
        """获取统计信息"""
        return {
            "cache_hit_rates": self.cache.get_hit_rate(),
            "cache_sizes": {
                "l1": len(self.cache.l1_cache),
                "l2": len(self.cache.l2_cache)
            },
            "performance": self.performance_stats,
            "roi_history_size": len(self.roi_history),
            "current_scene": self.current_scene.value
        }
    
    def optimize_settings(self):
        """根据统计信息自动优化设置"""
        if not self.config["optimization"]["adaptive"]:
            return
        
        hit_rates = self.cache.get_hit_rate()
        
        # 如果L1命中率低，增加TTL
        if hit_rates["l1"] < 0.3:
            self.cache.l1_ttl = min(self.cache.l1_ttl * 1.5, 10000)
            logger.info(f"L1 TTL增加到 {self.cache.l1_ttl}ms")
        
        # 如果L2命中率低，增加缓存大小
        if hit_rates["l2"] < 0.5:
            self.cache.l2_max_size = min(self.cache.l2_max_size + 20, 200)
            logger.info(f"L2缓存大小增加到 {self.cache.l2_max_size}")
        
        # 如果ROI优化效果好，继续使用
        if self.performance_stats["total_matches"] > 100:
            roi_rate = self.performance_stats["roi_optimized"] / self.performance_stats["total_matches"]
            self.config["optimization"]["roi_detection"] = roi_rate > 0.2


# 全局实例
_match_optimizer = None


def get_match_optimizer() -> MatchOptimizer:
    """获取全局匹配优化器实例"""
    global _match_optimizer
    if _match_optimizer is None:
        _match_optimizer = MatchOptimizer()
    return _match_optimizer