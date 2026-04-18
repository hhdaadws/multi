"""
模板管理器模块 - 高效管理和匹配游戏模板
"""

import os
import json
import threading
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass
from enum import Enum
import numpy as np
import cv2
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from module.base.logger_manager import logger


class TemplateCategory(Enum):
    """模板分类"""
    UI = "ui"  # UI界面元素
    JIYANG = "jiyang"  # 寄养相关
    BATTLE = "battle"  # 战斗相关
    CARD = "card"  # 卡片相关
    COMMON = "common"  # 通用元素


class TemplateScene(Enum):
    """场景分类"""
    MAIN = "main"  # 主界面
    JIYANG_LIST = "jiyang_list"  # 寄养列表
    BATTLE = "battle"  # 战斗中
    RESULT = "result"  # 结算界面
    DIALOG = "dialog"  # 对话框
    UNKNOWN = "unknown"  # 未知场景


@dataclass
class Template:
    """模板数据"""
    name: str
    path: str
    image: np.ndarray
    category: TemplateCategory
    scenes: List[TemplateScene]
    priority: int  # 优先级，越高越优先加载
    threshold: float  # 匹配阈值
    region: Optional[Tuple[int, int, int, int]]  # 预期出现区域
    features: Optional[np.ndarray]  # 特征描述符（用于快速匹配）
    usage_count: int = 0  # 使用次数统计
    success_rate: float = 1.0  # 成功率统计


class TemplateManager:
    """模板管理器"""
    
    def __init__(self, template_dir: str = "C:/data/jiyang/",
                 config_path: str = "C:/data/config/template_config.json"):
        self.template_dir = template_dir
        self.config_path = config_path
        self.config = self._load_config()
        
        # 模板存储
        self.templates: Dict[str, Template] = {}
        self.templates_by_category: Dict[TemplateCategory, List[Template]] = defaultdict(list)
        self.templates_by_scene: Dict[TemplateScene, List[Template]] = defaultdict(list)
        
        # 缓存
        self.feature_cache: Dict[str, np.ndarray] = {}
        self.cache_lock = threading.Lock()
        
        # 特征提取器
        self.feature_detector = cv2.SIFT_create() if self.config.get("use_sift", False) else None
        
        # 线程池
        self.executor = ThreadPoolExecutor(max_workers=self.config.get("parallel_threads", 4))
        
        # 预加载模板
        if self.config.get("preload", True):
            self._preload_templates()
    
    def _load_config(self) -> dict:
        """加载配置"""
        default_config = {
            "preload": True,
            "cache_size": 100,  # MB
            "multi_resolution": True,
            "parallel_threads": 4,
            "use_sift": False,  # 是否使用SIFT特征
            "default_threshold": 0.8,
            "template_definitions": self._get_default_template_definitions()
        }
        
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    loaded_config = json.load(f)
                    default_config.update(loaded_config)
            except Exception as e:
                logger.error(f"加载模板配置失败: {e}")
        
        return default_config
    
    def _get_default_template_definitions(self) -> List[Dict]:
        """获取默认模板定义"""
        return [
            # 寄养相关模板
            {"name": "6x太鼓", "file": "yys_6xtg.png", "category": "jiyang", 
             "scenes": ["jiyang_list"], "priority": 10, "threshold": 0.85},
            {"name": "5x太鼓", "file": "yys_4x5xtg.png", "category": "jiyang",
             "scenes": ["jiyang_list"], "priority": 9, "threshold": 0.85},
            {"name": "4x太鼓", "file": "yys_4xtg.png", "category": "jiyang",
             "scenes": ["jiyang_list"], "priority": 8, "threshold": 0.85},
            {"name": "3x太鼓", "file": "yys_3xtg.png", "category": "jiyang",
             "scenes": ["jiyang_list"], "priority": 7, "threshold": 0.85},
            {"name": "6x斗鱼", "file": "yys_6xdy.png", "category": "jiyang",
             "scenes": ["jiyang_list"], "priority": 10, "threshold": 0.85},
            {"name": "5x斗鱼", "file": "yys_5xdy.png", "category": "jiyang",
             "scenes": ["jiyang_list"], "priority": 9, "threshold": 0.85},
            {"name": "4x斗鱼", "file": "yys_4xdy.png", "category": "jiyang",
             "scenes": ["jiyang_list"], "priority": 8, "threshold": 0.85},
            
            # UI元素
            {"name": "确定", "file": "sure.png", "category": "ui",
             "scenes": ["dialog"], "priority": 10, "threshold": 0.9},
            {"name": "取消", "file": "quxiao.png", "category": "ui",
             "scenes": ["dialog"], "priority": 10, "threshold": 0.9},
            {"name": "关闭", "file": "cha.png", "category": "ui",
             "scenes": ["dialog"], "priority": 10, "threshold": 0.9},
            {"name": "寄养", "file": "jiyang.png", "category": "ui",
             "scenes": ["main"], "priority": 9, "threshold": 0.85},
            {"name": "进入结界", "file": "tag2.png", "category": "ui",
             "scenes": ["jiyang_list"], "priority": 9, "threshold": 0.85},
            
            # 通用元素
            {"name": "加成", "file": "jiacheng.png", "category": "common",
             "scenes": ["main"], "priority": 5, "threshold": 0.8},
            {"name": "聊天", "file": "liao.png", "category": "common",
             "scenes": ["main"], "priority": 5, "threshold": 0.8},
        ]
    
    def _preload_templates(self):
        """预加载所有模板"""
        logger.info("开始预加载模板...")
        
        definitions = self.config.get("template_definitions", [])
        loaded_count = 0
        failed_count = 0
        
        # 按优先级排序
        definitions.sort(key=lambda x: x.get("priority", 0), reverse=True)
        
        for definition in definitions:
            try:
                template = self._load_template(definition)
                if template:
                    self.templates[template.name] = template
                    self.templates_by_category[template.category].append(template)
                    for scene in template.scenes:
                        self.templates_by_scene[scene].append(template)
                    loaded_count += 1
                else:
                    failed_count += 1
            except Exception as e:
                logger.error(f"加载模板失败 {definition.get('name', 'unknown')}: {e}")
                failed_count += 1
        
        logger.info(f"模板预加载完成: 成功{loaded_count}个, 失败{failed_count}个")
    
    def _load_template(self, definition: Dict) -> Optional[Template]:
        """加载单个模板"""
        try:
            file_path = os.path.join(self.template_dir, definition["file"])
            
            if not os.path.exists(file_path):
                logger.warning(f"模板文件不存在: {file_path}")
                return None
            
            # 读取图像
            image = cv2.imread(file_path)
            if image is None:
                logger.error(f"无法读取模板图像: {file_path}")
                return None
            
            # 创建模板对象
            template = Template(
                name=definition["name"],
                path=file_path,
                image=image,
                category=TemplateCategory[definition["category"].upper()],
                scenes=[TemplateScene[s.upper()] for s in definition.get("scenes", ["unknown"])],
                priority=definition.get("priority", 5),
                threshold=definition.get("threshold", self.config.get("default_threshold", 0.8)),
                region=definition.get("region"),
                features=None
            )
            
            # 提取特征（如果启用）
            if self.feature_detector and definition.get("use_features", False):
                template.features = self._extract_features(image)
            
            return template
            
        except Exception as e:
            logger.error(f"加载模板出错: {e}")
            return None
    
    def _extract_features(self, image: np.ndarray) -> Optional[np.ndarray]:
        """提取图像特征"""
        if not self.feature_detector:
            return None
        
        try:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
            keypoints, descriptors = self.feature_detector.detectAndCompute(gray, None)
            return descriptors
        except Exception as e:
            logger.error(f"特征提取失败: {e}")
            return None
    
    def get_template(self, name: str) -> Optional[Template]:
        """获取指定模板"""
        return self.templates.get(name)
    
    def get_templates_by_category(self, category: TemplateCategory) -> List[Template]:
        """获取指定分类的模板"""
        return self.templates_by_category.get(category, [])
    
    def get_templates_by_scene(self, scene: TemplateScene) -> List[Template]:
        """获取指定场景的模板"""
        return self.templates_by_scene.get(scene, [])
    
    def match_template(self, 
                      screenshot: np.ndarray,
                      template_name: str,
                      threshold: Optional[float] = None,
                      region: Optional[Tuple[int, int, int, int]] = None) -> Optional[Tuple[int, int, float]]:
        """
        匹配单个模板
        
        Args:
            screenshot: 截图
            template_name: 模板名称
            threshold: 匹配阈值
            region: 搜索区域
        
        Returns:
            (x, y, confidence) 或 None
        """
        template = self.templates.get(template_name)
        if not template:
            logger.error(f"模板不存在: {template_name}")
            return None
        
        # 更新使用统计
        template.usage_count += 1
        
        # 裁剪搜索区域
        search_image = screenshot
        offset_x, offset_y = 0, 0
        
        if region:
            x, y, w, h = region
            search_image = screenshot[y:y+h, x:x+w]
            offset_x, offset_y = x, y
        elif template.region:
            x, y, w, h = template.region
            search_image = screenshot[y:y+h, x:x+w]
            offset_x, offset_y = x, y
        
        # 执行模板匹配
        try:
            result = cv2.matchTemplate(search_image, template.image, cv2.TM_CCOEFF_NORMED)
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
            
            match_threshold = threshold or template.threshold
            
            if max_val >= match_threshold:
                x, y = max_loc
                return (x + offset_x, y + offset_y, max_val)
            
            return None
            
        except Exception as e:
            logger.error(f"模板匹配失败 {template_name}: {e}")
            return None
    
    def match_multiple(self,
                      screenshot: np.ndarray,
                      template_names: List[str],
                      threshold: Optional[float] = None,
                      parallel: bool = True) -> Dict[str, Optional[Tuple[int, int, float]]]:
        """
        并行匹配多个模板
        
        Args:
            screenshot: 截图
            template_names: 模板名称列表
            threshold: 匹配阈值
            parallel: 是否并行处理
        
        Returns:
            {template_name: (x, y, confidence) or None}
        """
        results = {}
        
        if parallel and len(template_names) > 1:
            # 并行匹配
            futures = {}
            for name in template_names:
                future = self.executor.submit(
                    self.match_template, screenshot, name, threshold
                )
                futures[future] = name
            
            for future in as_completed(futures):
                name = futures[future]
                try:
                    result = future.result(timeout=1.0)
                    results[name] = result
                except Exception as e:
                    logger.error(f"并行匹配失败 {name}: {e}")
                    results[name] = None
        else:
            # 串行匹配
            for name in template_names:
                results[name] = self.match_template(screenshot, name, threshold)
        
        return results
    
    def match_scene_templates(self,
                             screenshot: np.ndarray,
                             scene: TemplateScene,
                             threshold: Optional[float] = None) -> Dict[str, Optional[Tuple[int, int, float]]]:
        """
        匹配场景中的所有模板
        
        Args:
            screenshot: 截图
            scene: 场景
            threshold: 匹配阈值
        
        Returns:
            匹配结果字典
        """
        templates = self.get_templates_by_scene(scene)
        template_names = [t.name for t in templates]
        return self.match_multiple(screenshot, template_names, threshold)
    
    def find_all_matches(self,
                        screenshot: np.ndarray,
                        template_name: str,
                        threshold: Optional[float] = None,
                        max_matches: int = 10) -> List[Tuple[int, int, float]]:
        """
        查找所有匹配位置
        
        Args:
            screenshot: 截图
            template_name: 模板名称
            threshold: 匹配阈值
            max_matches: 最大匹配数量
        
        Returns:
            [(x, y, confidence), ...]
        """
        template = self.templates.get(template_name)
        if not template:
            logger.error(f"模板不存在: {template_name}")
            return []
        
        try:
            result = cv2.matchTemplate(screenshot, template.image, cv2.TM_CCOEFF_NORMED)
            match_threshold = threshold or template.threshold
            
            # 找到所有匹配位置
            matches = []
            while len(matches) < max_matches:
                min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
                
                if max_val < match_threshold:
                    break
                
                matches.append((max_loc[0], max_loc[1], max_val))
                
                # 将已找到的位置置零，避免重复
                h, w = template.image.shape[:2]
                cv2.rectangle(result, 
                            (max_loc[0] - w//2, max_loc[1] - h//2),
                            (max_loc[0] + w//2, max_loc[1] + h//2),
                            0, -1)
            
            return matches
            
        except Exception as e:
            logger.error(f"查找所有匹配失败 {template_name}: {e}")
            return []
    
    def detect_scene(self, screenshot: np.ndarray) -> TemplateScene:
        """
        检测当前场景
        
        Args:
            screenshot: 截图
        
        Returns:
            检测到的场景
        """
        # 定义场景标志性模板
        scene_markers = {
            TemplateScene.MAIN: ["加成", "聊天"],
            TemplateScene.JIYANG_LIST: ["进入结界", "6x太鼓", "6x斗鱼"],
            TemplateScene.DIALOG: ["确定", "取消"],
            TemplateScene.BATTLE: [],  # 需要特殊处理
            TemplateScene.RESULT: []   # 需要特殊处理
        }
        
        best_scene = TemplateScene.UNKNOWN
        best_score = 0
        
        for scene, markers in scene_markers.items():
            if not markers:
                continue
            
            # 检查标志性模板
            matches = self.match_multiple(screenshot, markers, parallel=True)
            score = sum(1 for m in matches.values() if m is not None)
            
            if score > best_score:
                best_score = score
                best_scene = scene
        
        logger.debug(f"场景检测结果: {best_scene.value} (得分: {best_score})")
        return best_scene
    
    def update_statistics(self, template_name: str, success: bool):
        """
        更新模板统计信息
        
        Args:
            template_name: 模板名称
            success: 是否匹配成功
        """
        template = self.templates.get(template_name)
        if template:
            # 更新成功率（指数移动平均）
            alpha = 0.1  # 平滑因子
            template.success_rate = alpha * (1.0 if success else 0.0) + (1 - alpha) * template.success_rate
    
    def get_statistics(self) -> Dict[str, Any]:
        """获取统计信息"""
        stats = {
            "total_templates": len(self.templates),
            "categories": {},
            "scenes": {},
            "top_used": [],
            "low_success_rate": []
        }
        
        # 分类统计
        for category in TemplateCategory:
            templates = self.templates_by_category.get(category, [])
            stats["categories"][category.value] = len(templates)
        
        # 场景统计
        for scene in TemplateScene:
            templates = self.templates_by_scene.get(scene, [])
            stats["scenes"][scene.value] = len(templates)
        
        # 使用最多的模板
        sorted_templates = sorted(self.templates.values(), 
                                 key=lambda t: t.usage_count, 
                                 reverse=True)
        stats["top_used"] = [
            {"name": t.name, "count": t.usage_count}
            for t in sorted_templates[:5]
        ]
        
        # 成功率低的模板
        low_success = [t for t in self.templates.values() if t.success_rate < 0.5]
        stats["low_success_rate"] = [
            {"name": t.name, "rate": t.success_rate}
            for t in low_success
        ]
        
        return stats
    
    def cleanup(self):
        """清理资源"""
        self.executor.shutdown(wait=False)
        self.templates.clear()
        self.feature_cache.clear()


# 全局实例
_template_manager = None


def get_template_manager() -> TemplateManager:
    """获取全局模板管理器实例"""
    global _template_manager
    if _template_manager is None:
        _template_manager = TemplateManager()
    return _template_manager