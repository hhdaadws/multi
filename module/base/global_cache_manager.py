"""
全局缓存管理器 - 统一缓存架构
支持多线程安全的三级缓存机制，为寄养和放卡任务提供高性能缓存服务
"""

import time
import threading
import hashlib
import numpy as np
import platform
import subprocess
from typing import Dict, Optional, Tuple, Any, Union
from dataclasses import dataclass
from collections import OrderedDict
from datetime import datetime, timedelta
import cv2

from module.base.logger_manager import logger


def get_no_window_subprocess_args():
    """获取防止Windows闪黑框的subprocess参数
    
    Returns:
        dict: 包含startupinfo和creationflags的字典，可直接传给subprocess
    """
    kwargs = {}
    
    # 只在Windows系统上添加防闪黑框参数
    if platform.system() == 'Windows':
        # 方法51: 使用STARTUPINFO
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
        kwargs['startupinfo'] = startupinfo
        
        # 方法52: 使用CREATE_NO_WINDOW标志（Python 3.7+）
        if hasattr(subprocess, 'CREATE_NO_WINDOW'):
            kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
    
    return kwargs


@dataclass
class CacheEntry:
    """统一缓存条目"""
    key: str
    value: Any
    timestamp: float  # 毫秒时间戳
    confidence: float
    access_count: int = 0
    device_id: Optional[str] = None
    
    def is_valid(self, ttl_ms: int) -> bool:
        """检查缓存是否有效"""
        current_time = time.time() * 1000
        return (current_time - self.timestamp) < ttl_ms


class GlobalCacheManager:
    """
    全局缓存管理器 - 多线程安全的统一缓存系统
    
    三级缓存架构：
    - L1: 超快缓存 (300ms TTL) - 当前操作缓存
    - L2: 快速缓存 (2000ms TTL) - 短期状态缓存  
    - L3: 长期缓存 (10000ms TTL) - 高置信度结果缓存
    
    支持功能：
    - 截图缓存（全局共享）
    - 模板匹配结果缓存（全局共享）
    - 线程安全操作
    - 自动过期清理
    - 性能统计
    """
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        """单例模式"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        if hasattr(self, '_initialized'):
            return
            
        # 三级缓存存储
        self.l1_cache: OrderedDict[str, CacheEntry] = OrderedDict()  # 300ms
        self.l2_cache: OrderedDict[str, CacheEntry] = OrderedDict()  # 2000ms  
        self.l3_cache: OrderedDict[str, CacheEntry] = OrderedDict()  # 10000ms
        
        # 专用截图缓存（按设备ID分组，避免混淆）
        self.screenshot_cache: Dict[str, CacheEntry] = {}
        
        # 缓存配置
        self.config = {
            'l1_ttl': 200,      # L1缓存200ms（进一步降低）
            'l2_ttl': 500,      # L2缓存500ms（大幅降低，避免过期数据）
            'l3_ttl': 1000,     # L3缓存1秒（大幅降低，避免缓存错误结果）
            'screenshot_ttl': 1000,  # 截图缓存1秒（降低，确保及时更新）
            'l1_max_size': 30,  # 减小缓存大小
            'l2_max_size': 100,  # 减小缓存大小
            'l3_max_size': 200,  # 减小缓存大小
            'cleanup_interval': 10000,  # 10秒清理一次（更频繁）
        }
        
        # 添加截图最小间隔限制，防止过于频繁的IPC调用
        self.last_screenshot_time: Dict[str, float] = {}
        self.min_screenshot_interval = 100  # 最少100ms间隔
        
        # 屏幕变化检测
        self.last_screen_hash: Dict[str, str] = {}  # 上一次屏幕的哈希
        self.screen_change_threshold = 0.3  # 30%的变化认为是显著变化
        
        # 线程锁
        self.cache_lock = threading.RLock()
        self.screenshot_lock = threading.RLock()
        
        # 统计信息
        self.stats = {
            'l1_hits': 0, 'l1_misses': 0,
            'l2_hits': 0, 'l2_misses': 0, 
            'l3_hits': 0, 'l3_misses': 0,
            'screenshot_hits': 0, 'screenshot_misses': 0,
            'total_requests': 0,
            'cache_clears': 0
        }
        
        # 最后清理时间
        self.last_cleanup = time.time() * 1000
        
        self._initialized = True
        logger.info("🚀 全局缓存管理器初始化完成")
    
    def _get_current_time_ms(self) -> float:
        """获取当前时间(毫秒)"""
        return time.time() * 1000
    
    def _detect_screen_change(self, device_id: str, image: np.ndarray) -> bool:
        """
        检测屏幕是否发生显著变化
        
        Args:
            device_id: 设备ID
            image: 当前屏幕图像
            
        Returns:
            bool: 是否发生显著变化
        """
        if image is None or image.size == 0:
            return False
        
        # 计算当前屏幕的简化哈希（用于快速比较）
        h, w = image.shape[:2]
        # 采样关键区域计算哈希
        samples = []
        sample_points = [
            (w//4, h//4), (3*w//4, h//4),  # 上部
            (w//4, 3*h//4), (3*w//4, 3*h//4),  # 下部
            (w//2, h//2),  # 中心
        ]
        
        for x, y in sample_points:
            # 获取周围小区域
            x1, y1 = max(0, x-50), max(0, y-50)
            x2, y2 = min(w, x+50), min(h, y+50)
            # 确保有有效的区域
            if x2 > x1 and y2 > y1:
                region = image[y1:y2, x1:x2]
                if region is not None and region.size > 0:
                    # 降采样后计算哈希
                    if region.size > 1000:
                        region = region[::2, ::2]
                    samples.append(region.tobytes())
        
        current_hash = hashlib.md5(b''.join(samples)).hexdigest() if samples else "null"
        
        # 检查是否有上次的哈希
        if device_id in self.last_screen_hash:
            last_hash = self.last_screen_hash[device_id]
            changed = (current_hash != last_hash)
            
            if changed:
                logger.debug(f"检测到屏幕变化: {device_id}")
                # 清理该设备相关的模板匹配缓存
                self._clear_device_template_cache(device_id)
            
            self.last_screen_hash[device_id] = current_hash
            return changed
        else:
            # 第一次截图
            self.last_screen_hash[device_id] = current_hash
            return True
    
    def _clear_device_template_cache(self, device_id: str):
        """清理特定设备的模板匹配缓存"""
        with self.cache_lock:
            # 清理包含该设备ID的缓存条目
            for cache_dict in [self.l1_cache, self.l2_cache, self.l3_cache]:
                keys_to_remove = []
                for key, entry in cache_dict.items():
                    # 检查缓存键是否包含设备ID
                    if f"d_{device_id}" in key or (hasattr(entry, 'device_id') and entry.device_id == device_id):
                        keys_to_remove.append(key)
                
                for key in keys_to_remove:
                    del cache_dict[key]
            
            if keys_to_remove:
                logger.debug(f"清理设备 {device_id} 的模板缓存: {len(keys_to_remove)} 条")
    
    def _take_screenshot_direct(self, device_id: str = "default", force_new: bool = False) -> Optional[np.ndarray]:
        """
        直接调用底层截图函数，避免缓存递归
        
        Args:
            device_id: 设备ID
            force_new: 是否强制获取新截图
            
        Returns:
            截图图像数组
        """
        try:
            # 尝试使用NemuIPC截图
            use_nemu_ipc = True  # 可以从配置文件读取
            
            if use_nemu_ipc:
                try:
                    from module.screenshot.nemu_ipc_wrapper import get_nemu_ipc_wrapper
                    nemu_wrapper = get_nemu_ipc_wrapper()
                    
                    # 优先从系统设置获取ADB路径
                    try:
                        from module.base.method.adb import get_adb_path
                        adb_path = get_adb_path()
                    except:
                        # 如果获取失败，使用默认路径
                        adb_path = "D:\\Program Files\\Netease\\MuMuPlayer-12.0\\nx_main\\adb.exe"
                    
                    if nemu_wrapper.initialize(adb_path):
                        image = nemu_wrapper.screenshot(timeout=0.5)
                        if isinstance(image, np.ndarray) and len(image.shape) == 3:
                            return image
                except Exception as e:
                    logger.debug(f"NemuIPC截图失败: {e}")
            
            # 降级到ADB截图，直接调用底层实现
            return self._take_adb_screenshot_direct(device_id)
            
        except Exception as e:
            logger.error(f"直接截图失败: {e}")
            return None
    
    def _take_adb_screenshot_direct(self, device_id: str = "default") -> Optional[np.ndarray]:
        """直接调用ADB截图，不通过缓存系统"""
        try:
            import subprocess
            import tempfile
            import cv2
            import os
            
            # 从adb模块获取ADB路径，使用传入的device_id
            from module.base.method.adb import get_adb_path
            adb_path = get_adb_path()
            
            # 使用传入的device_id，如果是"default"则尝试获取当前设备
            if device_id == "default":
                from module.base.method.adb import get_current_adb_device
                device = get_current_adb_device()
            else:
                device = device_id
            
            # 创建临时文件
            temp_file = tempfile.mktemp(suffix='.png')
            
            try:
                # 方法1: 尝试直接输出到stdout（增加超时时间）
                result = subprocess.run(
                    [adb_path, "-s", device, "exec-out", "screencap", "-p"],
                    capture_output=True,
                    timeout=15,  # 增加超时时间到15秒
                    **get_no_window_subprocess_args()
                )
                
                if result.returncode == 0 and result.stdout:
                    with open(temp_file, 'wb') as f:
                        f.write(result.stdout)
                else:
                    # 方法2: 传统的文件方式
                    device_path = "/sdcard/screenshot.png"
                    
                    # 截图到设备
                    subprocess.run([adb_path, "-s", device, "shell", "screencap", "-p", device_path], 
                                 capture_output=True, timeout=5, **get_no_window_subprocess_args())
                    
                    # 拉取文件
                    subprocess.run([adb_path, "-s", device, "pull", device_path, temp_file], 
                                 capture_output=True, timeout=5, **get_no_window_subprocess_args())
                    
                    # 清理设备上的文件
                    subprocess.run([adb_path, "-s", device, "shell", "rm", device_path], 
                                 capture_output=True, timeout=1, **get_no_window_subprocess_args())
                
                if os.path.exists(temp_file):
                    # 读取图像
                    image = cv2.imread(temp_file)
                    os.remove(temp_file)
                    return image
                
            finally:
                # 确保临时文件被清理
                if os.path.exists(temp_file):
                    try:
                        os.remove(temp_file)
                    except:
                        pass
                        
        except Exception as e:
            logger.debug(f"直接ADB截图失败: {e}")
            
        return None
    
    def _generate_cache_key(self, 
                           template_name: str,
                           image: np.ndarray,
                           region: Optional[Tuple[int, int, int, int]] = None,
                           device_id: Optional[str] = None) -> str:
        """生成缓存键（更严格的哈希以避免误匹配）"""
        # 计算图像哈希
        if region:
            x1, y1, x2, y2 = region
            roi = image[y1:y2, x1:x2] if image is not None else None
        else:
            # 修复：使用更多区域采样，避免缓存误匹配
            roi = image
        
        if roi is not None and roi.size > 0:
            # 多区域采样以提高哈希唯一性
            h, w = roi.shape[:2]
            samples = []
            
            # 增加更多采样区域，特别是寄养相关的UI区域
            sample_regions = [
                (0, 0, min(200, w), min(200, h)),  # 左上角（增大范围）
                (max(0, w-200), 0, w, min(200, h)),  # 右上角（增大范围）
                (0, max(0, h-200), min(200, w), h),  # 左下角（增大范围）
                (max(0, w-200), max(0, h-200), w, h),  # 右下角（增大范围）
                (w//4, h//4, 3*w//4, 3*h//4),  # 中心大区域
                (w//3, 0, 2*w//3, h//3),  # 上部中间（寄养列表区域）
                (w//3, 2*h//3, 2*w//3, h),  # 下部中间（按钮区域）
            ]
            
            for sx1, sy1, sx2, sy2 in sample_regions:
                sx1, sy1 = max(0, sx1), max(0, sy1)
                sx2, sy2 = min(w, sx2), min(h, sy2)
                if sx2 > sx1 and sy2 > sy1:
                    sample = roi[sy1:sy2, sx1:sx2]
                    if sample is not None and sample.size > 0:
                        # 适度降采样
                        if sample.size > 10000:
                            sample = sample[::2, ::2]
                        samples.append(sample.tobytes())
            
            # 组合所有采样区域计算哈希
            combined_data = b''.join(samples) if samples else roi.tobytes()
            # 使用SHA256获得更唯一的哈希
            image_hash = hashlib.sha256(combined_data).hexdigest()[:32]  # 截取前32位
        else:
            image_hash = "null"
        
        # 构建缓存键 - 包含更多信息避免冲突
        key_parts = [template_name, image_hash]
        if region:
            key_parts.append(f"r_{region[0]}_{region[1]}_{region[2]}_{region[3]}")
        if device_id:
            key_parts.append(f"d_{device_id}")
        
        return "_".join(key_parts)
    
    def get_screenshot(self, device_id: str = "default", force_new: bool = False) -> Optional[np.ndarray]:
        """
        获取截图（带缓存，按设备ID分组）
        
        Args:
            device_id: 设备ID
            force_new: 是否强制获取新截图
            
        Returns:
            截图图像数组
        """
        with self.screenshot_lock:
            self.stats['total_requests'] += 1
            current_time = self._get_current_time_ms()
            
            # 确保screenshot_cache已初始化
            if self.screenshot_cache is None:
                self.screenshot_cache = {}
            
            # 检查设备特定的缓存
            if not force_new and device_id in self.screenshot_cache:
                entry = self.screenshot_cache[device_id]
                if entry.is_valid(self.config['screenshot_ttl']):
                    entry.access_count += 1
                    self.stats['screenshot_hits'] += 1
                    # logger.debug(f"截图缓存命中: {device_id}")
                    return entry.value
                else:
                    # 过期删除
                    del self.screenshot_cache[device_id]
            
            # 检查是否距离上次截图时间太短（防止高频IPC调用导致卡顿）
            if device_id in self.last_screenshot_time:
                time_since_last = current_time - self.last_screenshot_time[device_id]
                if time_since_last < self.min_screenshot_interval:
                    # 如果时间太短，返回缓存的截图（即使已过期）
                    if device_id in self.screenshot_cache:
                        logger.debug(f"截图间隔太短({time_since_last}ms)，返回旧缓存")
                        return self.screenshot_cache[device_id].value
                    # 等待一小段时间，避免过于频繁的IPC调用
                    import time
                    time.sleep((self.min_screenshot_interval - time_since_last) / 1000.0)
            
            # 记录本次截图时间
            self.last_screenshot_time[device_id] = current_time
            
            # 缓存未命中，获取新截图
            self.stats['screenshot_misses'] += 1
            
            # 直接调用底层截图实现，避免递归
            try:
                new_screenshot = self._take_screenshot_direct(device_id, force_new)
                
                if new_screenshot is not None:
                    # 检测屏幕变化
                    self._detect_screen_change(device_id, new_screenshot)
                    
                    # 存入设备特定的缓存
                    self.screenshot_cache[device_id] = CacheEntry(
                        key=f"screenshot_{device_id}",
                        value=new_screenshot,
                        timestamp=current_time,
                        confidence=1.0,
                        device_id=device_id
                    )
                    # logger.debug(f"截图缓存更新: {device_id}")
                
                return new_screenshot
                
            except Exception as e:
                logger.error(f"获取截图失败 ({device_id}): {e}")
                return None
    
    def get_template_match_result(self,
                                template_name: str,
                                template_image: np.ndarray,
                                screen_image: np.ndarray,
                                region: Optional[Tuple[int, int, int, int]] = None,
                                threshold: float = 0.8,
                                device_id: Optional[str] = None) -> Optional[Tuple[bool, Optional[Tuple[int, int]], float]]:
        """
        获取模板匹配结果（带全局缓存）
        
        Args:
            template_name: 模板名称
            template_image: 模板图像
            screen_image: 屏幕截图
            region: 匹配区域
            threshold: 匹配阈值
            device_id: 设备ID
            
        Returns:
            (是否找到, 点击坐标, 置信度)
        """
        with self.cache_lock:
            self.stats['total_requests'] += 1
            current_time = self._get_current_time_ms()
            
            # 生成缓存键
            cache_key = self._generate_cache_key(template_name, screen_image, region, device_id)
            
            # 按优先级检查三级缓存
            cache_levels = [
                (self.l1_cache, self.config['l1_ttl'], 'L1', 'l1_hits', 'l1_misses'),
                (self.l2_cache, self.config['l2_ttl'], 'L2', 'l2_hits', 'l2_misses'),
                (self.l3_cache, self.config['l3_ttl'], 'L3', 'l3_hits', 'l3_misses')
            ]
            
            for cache_dict, ttl, cache_name, hit_key, miss_key in cache_levels:
                if cache_key in cache_dict:
                    entry = cache_dict[cache_key]
                    if entry.is_valid(ttl):
                        # 缓存命中
                        entry.access_count += 1
                        cache_dict.move_to_end(cache_key)  # LRU更新
                        self.stats[hit_key] += 1
                        logger.debug(f"模板匹配缓存命中 {cache_name}: {template_name}")
                        return entry.value
                    else:
                        # 过期删除
                        del cache_dict[cache_key]
                        self.stats[miss_key] += 1
            
            # 所有缓存未命中，返回None表示需要执行实际匹配
            return None
    
    def store_template_match_result(self,
                                  template_name: str,
                                  screen_image: np.ndarray,
                                  result: Tuple[bool, Optional[Tuple[int, int]], float],
                                  region: Optional[Tuple[int, int, int, int]] = None,
                                  device_id: Optional[str] = None):
        """
        存储模板匹配结果到适当的缓存层
        
        Args:
            template_name: 模板名称
            screen_image: 屏幕截图  
            result: 匹配结果
            region: 匹配区域
            device_id: 设备ID
        """
        with self.cache_lock:
            found, click_point, confidence = result
            
            # 生成缓存键
            cache_key = self._generate_cache_key(template_name, screen_image, region, device_id)
            current_time = self._get_current_time_ms()
            
            # 创建缓存条目
            entry = CacheEntry(
                key=cache_key,
                value=result,
                timestamp=current_time,
                confidence=confidence,
                device_id=device_id
            )
            
            # 根据置信度选择缓存层
            if confidence >= 0.95:
                # 高置信度 -> L3长期缓存
                self._add_to_cache(self.l3_cache, cache_key, entry, self.config['l3_max_size'])
                logger.debug(f"存储到L3缓存: {template_name} (置信度: {confidence:.3f})")
            elif confidence >= 0.85:
                # 中等置信度 -> L2缓存
                self._add_to_cache(self.l2_cache, cache_key, entry, self.config['l2_max_size'])
                logger.debug(f"存储到L2缓存: {template_name} (置信度: {confidence:.3f})")
            elif confidence >= 0.75:
                # 低置信度 -> L1缓存
                self._add_to_cache(self.l1_cache, cache_key, entry, self.config['l1_max_size'])
                logger.debug(f"存储到L1缓存: {template_name} (置信度: {confidence:.3f})")
            # 置信度太低不缓存
    
    def _add_to_cache(self, cache_dict: OrderedDict, key: str, entry: CacheEntry, max_size: int):
        """添加到缓存，维护容量限制"""
        # 检查容量，LRU淘汰
        while len(cache_dict) >= max_size:
            cache_dict.popitem(last=False)
        
        cache_dict[key] = entry
    
    def clear_cache(self, level: str = "all", device_id: Optional[str] = None):
        """
        清空缓存
        
        Args:
            level: 清理级别 ("l1", "l2", "l3", "screenshot", "all")
            device_id: 特定设备ID，None则清理所有
        """
        # 避免死锁：分别获取锁并快速释放
        with self.cache_lock:
            cleared_count = 0
            
            if level in ["all", "l1"]:
                cleared_count += len(self.l1_cache)
                self.l1_cache.clear()
            
            if level in ["all", "l2"]:
                cleared_count += len(self.l2_cache) 
                self.l2_cache.clear()
                
            if level in ["all", "l3"]:
                cleared_count += len(self.l3_cache)
                self.l3_cache.clear()
            
            self.stats['cache_clears'] += 1
        
        # 单独处理截图缓存，避免锁嵌套
        if level in ["all", "screenshot"]:
            with self.screenshot_lock:
                # 截图缓存是全局共享的
                if self.screenshot_cache is not None:
                    cleared_count += len(self.screenshot_cache) if isinstance(self.screenshot_cache, dict) else 0
                    self.screenshot_cache = {}  # 使用空字典而不是None
        
        logger.info(f"清空缓存 {level}: 清理了 {cleared_count} 个条目")
    
    def cleanup_expired(self):
        """清理过期缓存条目"""
        current_time = self._get_current_time_ms()
        
        # 检查是否需要清理
        if current_time - self.last_cleanup < self.config['cleanup_interval']:
            return
        
        # 避免死锁：分别获取锁并快速释放
        with self.cache_lock:
            total_cleaned = 0
            
            # 清理三级缓存
            cache_configs = [
                (self.l1_cache, self.config['l1_ttl'], 'L1'),
                (self.l2_cache, self.config['l2_ttl'], 'L2'), 
                (self.l3_cache, self.config['l3_ttl'], 'L3')
            ]
            
            for cache_dict, ttl, name in cache_configs:
                expired_keys = []
                for key, entry in cache_dict.items():
                    if not entry.is_valid(ttl):
                        expired_keys.append(key)
                
                for key in expired_keys:
                    del cache_dict[key]
                    total_cleaned += 1
            
            self.last_cleanup = current_time
        
        # 单独处理截图缓存，避免锁嵌套
        with self.screenshot_lock:
            # 清理截图缓存（全局共享）
            if self.screenshot_cache is not None:
                # screenshot_cache是字典，需要遍历每个设备的缓存项
                if isinstance(self.screenshot_cache, dict):
                    expired_devices = []
                    for device_id, entry in self.screenshot_cache.items():
                        if not entry.is_valid(self.config['screenshot_ttl']):
                            expired_devices.append(device_id)
                    
                    for device_id in expired_devices:
                        del self.screenshot_cache[device_id]
                        total_cleaned += 1
                else:
                    # 如果screenshot_cache不是字典，重新初始化
                    self.screenshot_cache = {}
            
            if total_cleaned > 0:
                logger.debug(f"清理过期缓存: {total_cleaned} 个条目")
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """获取缓存统计信息"""
        # 避免死锁：分别获取锁并快速释放
        with self.cache_lock:
            total_requests = self.stats['total_requests']
            if total_requests == 0:
                hit_rates = {'l1': 0, 'l2': 0, 'l3': 0, 'screenshot': 0, 'overall': 0}
            else:
                hit_rates = {
                    'l1': self.stats['l1_hits'] / total_requests,
                    'l2': self.stats['l2_hits'] / total_requests,
                    'l3': self.stats['l3_hits'] / total_requests,
                    'screenshot': self.stats['screenshot_hits'] / total_requests,
                    'overall': (self.stats['l1_hits'] + self.stats['l2_hits'] + 
                              self.stats['l3_hits'] + self.stats['screenshot_hits']) / total_requests
                }
            
            return {
                'hit_rates': hit_rates,
                'cache_sizes': {
                    'l1': len(self.l1_cache) if self.l1_cache else 0,
                    'l2': len(self.l2_cache) if self.l2_cache else 0,
                    'l3': len(self.l3_cache) if self.l3_cache else 0,
                    'screenshots': len(self.screenshot_cache) if self.screenshot_cache else 0
                },
                'stats': self.stats.copy(),
                'config': self.config.copy()
            }
    
    def optimize_config(self):
        """根据使用情况自动优化配置"""
        stats = self.get_cache_stats()
        hit_rates = stats['hit_rates']
        
        # 动态调整TTL
        if hit_rates['l1'] < 0.2:
            self.config['l1_ttl'] = min(self.config['l1_ttl'] * 1.5, 1000)
            logger.info(f"L1 TTL优化到: {self.config['l1_ttl']}ms")
        
        if hit_rates['l2'] < 0.3:
            self.config['l2_ttl'] = min(self.config['l2_ttl'] * 1.2, 5000)
            logger.info(f"L2 TTL优化到: {self.config['l2_ttl']}ms")
        
        if hit_rates['screenshot'] < 0.4:
            self.config['screenshot_ttl'] = min(self.config['screenshot_ttl'] * 1.3, 1000)
            logger.info(f"截图TTL优化到: {self.config['screenshot_ttl']}ms")


# 全局缓存管理器实例
_global_cache_manager = None
_manager_lock = threading.Lock()


def get_global_cache_manager() -> GlobalCacheManager:
    """获取全局缓存管理器单例"""
    global _global_cache_manager
    if _global_cache_manager is None:
        with _manager_lock:
            if _global_cache_manager is None:
                _global_cache_manager = GlobalCacheManager()
    return _global_cache_manager


# 便捷函数
def get_cached_screenshot(device_id: str = "default", force_new: bool = False) -> Optional[np.ndarray]:
    """便捷函数：获取缓存截图"""
    return get_global_cache_manager().get_screenshot(device_id, force_new)


def get_cached_template_match(template_name: str,
                            template_image: np.ndarray, 
                            screen_image: np.ndarray,
                            region: Optional[Tuple[int, int, int, int]] = None,
                            threshold: float = 0.8,
                            device_id: Optional[str] = None) -> Optional[Tuple[bool, Optional[Tuple[int, int]], float]]:
    """便捷函数：获取缓存的模板匹配结果"""
    return get_global_cache_manager().get_template_match_result(
        template_name, template_image, screen_image, region, threshold, device_id
    )


def store_cached_template_match(template_name: str,
                              screen_image: np.ndarray,
                              result: Tuple[bool, Optional[Tuple[int, int]], float],
                              region: Optional[Tuple[int, int, int, int]] = None,
                              device_id: Optional[str] = None):
    """便捷函数：存储模板匹配结果到缓存"""
    get_global_cache_manager().store_template_match_result(
        template_name, screen_image, result, region, device_id
    )