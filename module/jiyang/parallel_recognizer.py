"""
并行识别优化模块
使用线程池和缓存机制加速寄养目标识别
"""
import threading
import queue as queue_module
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import numpy as np
from time import time
import cv2
from module.base.logger_manager import logger
from functools import lru_cache
import pickle

class ImageCache:
    """图像识别缓存"""
    def __init__(self, max_size=100, ttl=300):
        self.cache = {}
        self.max_size = max_size
        self.ttl = ttl  # 缓存生存时间（秒）
        self.lock = threading.Lock()
        
    def _get_image_hash(self, image):
        """计算图像哈希值"""
        # 使用更精确的哈希，包含模板字典信息
        resized = cv2.resize(image, (16, 16), interpolation=cv2.INTER_AREA)  # 提高分辨率
        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        return hashlib.md5(gray.tobytes()).hexdigest()
        
    def get(self, image):
        """从缓存获取结果"""
        with self.lock:
            img_hash = self._get_image_hash(image)
            if img_hash in self.cache:
                result, timestamp = self.cache[img_hash]
                if time() - timestamp < self.ttl:
                    logger.debug(f"缓存命中: {img_hash}")
                    return result
                else:
                    # 过期了，删除
                    del self.cache[img_hash]
            return None
    
    def get_with_key(self, cache_key):
        """使用复合键从缓存获取结果"""
        with self.lock:
            # 为复合键生成哈希
            image, template_names = cache_key
            img_hash = self._get_image_hash(image)
            template_hash = hashlib.md5(str(sorted(template_names)).encode()).hexdigest()
            composite_key = f"{img_hash}_{template_hash}"
            
            if composite_key in self.cache:
                result, timestamp = self.cache[composite_key]
                if time() - timestamp < self.ttl:
                    logger.debug(f"缓存命中: {composite_key}")
                    return result
                else:
                    # 过期了，删除
                    del self.cache[composite_key]
            return None
            
    def put(self, image, result):
        """存入缓存"""
        with self.lock:
            img_hash = self._get_image_hash(image)
            # 如果缓存满了，删除最旧的
            if len(self.cache) >= self.max_size:
                oldest_key = min(self.cache.keys(), 
                               key=lambda k: self.cache[k][1])
                del self.cache[oldest_key]
            self.cache[img_hash] = (result, time())
            logger.debug(f"缓存存储: {img_hash}")
    
    def put_with_key(self, cache_key, result):
        """使用复合键存入缓存"""
        with self.lock:
            # 为复合键生成哈希
            image, template_names = cache_key
            img_hash = self._get_image_hash(image)
            template_hash = hashlib.md5(str(sorted(template_names)).encode()).hexdigest()
            composite_key = f"{img_hash}_{template_hash}"
            
            # 限制缓存大小
            if len(self.cache) >= self.max_size:
                # 删除最旧的条目
                oldest_key = min(self.cache.keys(), key=lambda k: self.cache[k][1])
                del self.cache[oldest_key]
            
            self.cache[composite_key] = (result, time())
            logger.debug(f"缓存存储: {composite_key}")

class ParallelRecognizer:
    """并行识别器"""
    def __init__(self, max_workers=3):
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self.image_cache = ImageCache()
        self.ocr_cache = ImageCache(max_size=200, ttl=600)  # OCR缓存时间更长
        
    def recognize_targets(self, image, templates):
        """
        并行识别多个目标
        
        Args:
            image: 要识别的图像
            templates: 模板字典 {"6x太鼓": tg6x, "5x太鼓": tg4x5x, "6x斗鱼": dy6x}
            
        Returns:
            found_targets: 找到的目标列表
        """
        # 先检查缓存 - 包含模板信息的键
        cache_key = (image, frozenset(templates.keys()))
        cached_result = self.image_cache.get_with_key(cache_key)
        if cached_result is not None:
            return cached_result
            
        # 提交并行任务
        futures = {}
        logger.debug(f"开始并行识别，模板数量: {len(templates)}")
        logger.debug(f"模板列表: {list(templates.keys())}")
        for target_name, template in templates.items():
            logger.debug(f"提交识别任务: {target_name}, 模板对象: {type(template)}")
            future = self.executor.submit(self._recognize_single_target, 
                                        image, template, target_name)
            futures[future] = target_name
            
        # 收集结果
        found_targets = []
        for future in as_completed(futures):
            try:
                target_name = futures[future]
                result = future.result()
                if result:
                    found_targets.append(target_name)
                    logger.debug(f"并行识别找到: {target_name}")
            except Exception as e:
                logger.error(f"识别错误: {e}")
                
        # 存入缓存
        self.image_cache.put_with_key(cache_key, found_targets)
        return found_targets
        
    def _recognize_single_target(self, image, template, target_name):
        """识别单个目标"""
        try:
            # 使用模板的 find_template_no_click 方法
            logger.debug(f"开始识别 {target_name}")
            result = template.find_template_no_click(image)
            logger.debug(f"识别结果 {target_name}: {result}")
            return result
        except Exception as e:
            logger.error(f"识别 {target_name} 时出错: {e}")
            return False
            
    def recognize_ocr_cached(self, image, ocr_func):
        """带缓存的OCR识别"""
        # 检查缓存
        cached_result = self.ocr_cache.get(image)
        if cached_result is not None:
            return cached_result
            
        # 执行OCR
        result = ocr_func(image)
        
        # 存入缓存
        self.ocr_cache.put(image, result)
        return result
        
    def shutdown(self):
        """关闭线程池"""
        self.executor.shutdown(wait=True)

class OptimizedJiyangScanner:
    """优化的寄养扫描器"""
    def __init__(self):
        self.recognizer = ParallelRecognizer(max_workers=3)
        self.last_screenshot = None
        self.unchanged_count = 0
        
    def is_page_changed(self, current_image):
        """检测页面是否变化"""
        if self.last_screenshot is None:
            self.last_screenshot = current_image
            return True
            
        # 计算图像差异
        diff = cv2.absdiff(self.last_screenshot, current_image)
        diff_score = np.mean(diff)
        
        self.last_screenshot = current_image
        
        # 如果差异很小，说明页面没变
        if diff_score < 5:  # 阈值可调整
            self.unchanged_count += 1
            logger.debug(f"页面未变化 (差异值: {diff_score:.2f})")
            return False
        else:
            self.unchanged_count = 0
            return True
            
    def scan_with_optimization(self, screenshot_func, swipe_func, templates, 
                             max_swipes=5, oo=None):
        """
        优化的扫描流程
        
        Args:
            screenshot_func: 截图函数
            swipe_func: 滑动函数
            templates: 模板字典
            max_swipes: 最大滑动次数
            oo: 任务对象
            
        Returns:
            found_targets: 找到的所有目标
        """
        found_targets = []
        swipe_count = 0
        
        # 使用配置的等待时间
        from module.jiyang.jiyang import get_swipe_delay
        wait_time = get_swipe_delay()
        no_target_count = 0
        
        while swipe_count < max_swipes:
            # 截图
            img = screenshot_func()
            if img is None:
                continue
                
            # 检查页面是否变化
            if not self.is_page_changed(img):
                # 页面没变，可能卡住了
                if self.unchanged_count > 2:
                    logger.info("页面似乎卡住了，尝试额外滑动")
                    swipe_func()
                    wait_time = get_swipe_delay()  # 使用配置的等待时间
                else:
                    # 跳过识别，直接滑动
                    swipe_func()
                    swipe_count += 1
                    continue
                    
            # 并行识别
            targets = self.recognizer.recognize_targets(img, templates)

            if targets:
                # 找到目标，直接记录（使用独立模板已在识别阶段区分4x/5x）
                for target in targets:
                    found_targets.append({
                        "type": target,
                        "priority": self._get_priority(target, oo)
                    })

                logger.info(f"第{swipe_count}页找到: {targets}")
                no_target_count = 0
                wait_time = get_swipe_delay()  # 使用配置的速度
            else:
                no_target_count += 1
                # 连续没找到目标，保持配置的速度
                if no_target_count > 2:
                    # 不再动态调整，使用配置的延时
                    wait_time = get_swipe_delay()
                    logger.debug(f"保持配置的滑动速度: {wait_time}s")
                    
            # 检查是否需要立即返回
            if oo and self._should_return_immediately(targets, oo):
                logger.info(f"找到指定目标，立即返回")
                break
                
            # 滑动
            swipe_func()
            swipe_count += 1
            
            # 使用配置的下拉延时
            import time  
            from module.jiyang.jiyang import get_swipe_delay
            time.sleep(get_swipe_delay())
            
        return found_targets
        
    def _get_priority(self, target_type, oo):
        """获取目标优先级"""
        if not oo:
            return 999
            
        mode = getattr(oo, 'mode', '')
        
        if target_type == "6x太鼓":
            return 1 if mode in ["勾玉", "勾玉优先"] else 2
        elif target_type == "5x太鼓":
            return 3
        elif target_type == "6x斗鱼":
            return 1 if mode in ["体力", "体力优先"] else 4
        else:
            return 999
            
    def _should_return_immediately(self, targets, oo):
        """检查是否需要立即返回"""
        if not oo or not targets:
            return False
            
        mode = getattr(oo, 'mode', '')
        
        # 只模式和优先模式
        if mode in ["只6x太鼓", "勾玉", "勾玉优先"] and "6x太鼓" in targets:
            return True
        elif mode == "只5x太鼓" and "5x太鼓" in targets:
            return True
        elif mode in ["只6x斗鱼", "体力", "体力优先"] and "6x斗鱼" in targets:
            return True
            
        return False
        
    def cleanup(self):
        """清理资源"""
        self.recognizer.shutdown()