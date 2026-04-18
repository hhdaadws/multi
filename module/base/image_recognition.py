"""
动态图片识别和点击处理模块
支持通过配置文件动态添加识别任务
"""

import json
import os
import time
import cv2
import numpy as np
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from module.base.logger_manager import logger
from module.base.method.adb import screenshot, tap


@dataclass
class RecognitionTask:
    """识别任务数据类"""
    name: str
    description: str
    enabled: bool
    image_path: str
    threshold: float
    action: str  # "click" or "none"
    click_target: str  # "image", "custom", "none"
    click_offset: Optional[Dict[str, int]]
    custom_region: Optional[Dict[str, int]]
    wait_after_click: float
    max_retries: int
    
    def __post_init__(self):
        """验证数据"""
        if self.action not in ["click", "none"]:
            raise ValueError(f"Invalid action: {self.action}")
        if self.click_target not in ["image", "custom", "none"]:
            raise ValueError(f"Invalid click_target: {self.click_target}")


class ImageRecognitionManager:
    """图片识别管理器"""
    
    def __init__(self, config_path: str = "C:/data/config/image_recognition_config.json"):
        self.config_path = config_path
        self.tasks: List[RecognitionTask] = []
        self.global_settings: Dict = {}
        self.template_cache: Dict[str, np.ndarray] = {}
        self.load_config()
    
    def load_config(self):
        """加载配置文件"""
        try:
            if not os.path.exists(self.config_path):
                logger.warning(f"配置文件不存在: {self.config_path}")
                return
            
            with open(self.config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
            
            # 加载全局设置
            self.global_settings = config.get('global_settings', {
                'check_interval': 2.0,
                'enable_logging': True,
                'screenshot_method': 'default'
            })
            
            # 加载识别任务
            self.tasks = []
            for task_data in config.get('recognition_tasks', []):
                try:
                    task = RecognitionTask(**task_data)
                    if task.enabled:
                        self.tasks.append(task)
                        # 预加载模板图片
                        self._load_template(task)
                except Exception as e:
                    logger.error(f"加载任务失败 {task_data.get('name', 'unknown')}: {e}")
            
            logger.info(f"成功加载 {len(self.tasks)} 个识别任务")
            
        except Exception as e:
            logger.error(f"加载配置文件失败: {e}")
    
    def _load_template(self, task: RecognitionTask):
        """加载模板图片到缓存"""
        try:
            if os.path.exists(task.image_path):
                template = cv2.imread(task.image_path)
                if template is not None:
                    self.template_cache[task.name] = template
                    logger.debug(f"加载模板图片: {task.name}")
                else:
                    logger.warning(f"无法读取图片: {task.image_path}")
            else:
                logger.warning(f"图片文件不存在: {task.image_path}")
        except Exception as e:
            logger.error(f"加载模板图片失败 {task.name}: {e}")
    
    def find_image(self, screenshot_img: np.ndarray, template: np.ndarray, threshold: float = 0.8) -> Optional[Tuple[int, int]]:
        """
        在截图中查找模板图片
        
        Args:
            screenshot_img: 截图图像
            template: 模板图像
            threshold: 匹配阈值
            
        Returns:
            找到时返回中心坐标(x, y)，否则返回None
        """
        try:
            # 确保图像格式一致
            if len(screenshot_img.shape) == 3 and len(template.shape) == 3:
                if screenshot_img.shape[2] != template.shape[2]:
                    # 转换为相同的通道数
                    if screenshot_img.shape[2] == 4:
                        screenshot_img = cv2.cvtColor(screenshot_img, cv2.COLOR_BGRA2BGR)
                    if template.shape[2] == 4:
                        template = cv2.cvtColor(template, cv2.COLOR_BGRA2BGR)
            
            # 模板匹配
            result = cv2.matchTemplate(screenshot_img, template, cv2.TM_CCOEFF_NORMED)
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
            
            if max_val >= threshold:
                # 计算中心点坐标
                h, w = template.shape[:2]
                center_x = max_loc[0] + w // 2
                center_y = max_loc[1] + h // 2
                return (center_x, center_y)
            
            return None
            
        except Exception as e:
            logger.error(f"图片匹配失败: {e}")
            return None
    
    def execute_task(self, task: RecognitionTask, screenshot_img: np.ndarray) -> bool:
        """
        执行单个识别任务
        
        Args:
            task: 识别任务
            screenshot_img: 截图图像
            
        Returns:
            是否成功执行
        """
        try:
            template = self.template_cache.get(task.name)
            if template is None:
                logger.warning(f"模板图片未加载: {task.name}")
                return False
            
            # 查找图片
            position = self.find_image(screenshot_img, template, task.threshold)
            
            if position:
                if self.global_settings.get('enable_logging', True):
                    logger.info(f"找到图片 {task.name} ({task.description}) at {position}")
                
                # 执行动作
                if task.action == "click":
                    click_x, click_y = position
                    
                    # 应用偏移
                    if task.click_offset:
                        click_x += task.click_offset.get('x', 0)
                        click_y += task.click_offset.get('y', 0)
                    
                    # 根据点击目标执行点击
                    if task.click_target == "image":
                        # 点击图片位置
                        tap(click_x, click_y)
                        logger.info(f"点击图片位置: ({click_x}, {click_y})")
                    elif task.click_target == "custom" and task.custom_region:
                        # 点击自定义区域
                        custom_x = task.custom_region.get('x', click_x)
                        custom_y = task.custom_region.get('y', click_y)
                        tap(custom_x, custom_y)
                        logger.info(f"点击自定义位置: ({custom_x}, {custom_y})")
                    
                    # 等待
                    if task.wait_after_click > 0:
                        time.sleep(task.wait_after_click)
                    
                    return True
                elif task.action == "none":
                    # 仅检测，不执行动作
                    logger.info(f"检测到 {task.name} ({task.description})，不执行动作")
                    return True
            
            return False
            
        except Exception as e:
            logger.error(f"执行任务失败 {task.name}: {e}")
            return False
    
    def check_all_tasks(self, screenshot_img: np.ndarray = None) -> List[str]:
        """
        检查所有启用的任务
        
        Args:
            screenshot_img: 截图图像，如果为None则自动获取截图
        
        Returns:
            成功执行的任务名称列表
        """
        executed_tasks = []
        
        try:
            # 如果没有提供截图，则获取截图
            if screenshot_img is None:
                screenshot_img = screenshot()
                if screenshot_img is None:
                    logger.warning("无法获取截图")
                    return executed_tasks
            
            # 检查每个任务
            for task in self.tasks:
                try:
                    retries = 0
                    while retries < task.max_retries:
                        if self.execute_task(task, screenshot_img):
                            executed_tasks.append(task.name)
                            break
                        retries += 1
                        if retries < task.max_retries:
                            time.sleep(0.5)  # 重试间隔
                            # 如果需要重试，重新获取截图
                            screenshot_img = screenshot()
                            if screenshot_img is None:
                                break
                except Exception as e:
                    logger.error(f"任务执行异常 {task.name}: {e}")
            
        except Exception as e:
            logger.error(f"检查任务失败: {e}")
        
        return executed_tasks
    
    def reload_config(self):
        """重新加载配置文件"""
        logger.info("重新加载图片识别配置")
        self.template_cache.clear()
        self.load_config()
    
    def add_task(self, task_data: dict):
        """动态添加任务"""
        try:
            task = RecognitionTask(**task_data)
            self.tasks.append(task)
            self._load_template(task)
            logger.info(f"动态添加任务: {task.name}")
        except Exception as e:
            logger.error(f"添加任务失败: {e}")
    
    def remove_task(self, task_name: str):
        """动态移除任务"""
        self.tasks = [t for t in self.tasks if t.name != task_name]
        if task_name in self.template_cache:
            del self.template_cache[task_name]
        logger.info(f"移除任务: {task_name}")
    
    def get_check_interval(self) -> float:
        """获取检查间隔"""
        return self.global_settings.get('check_interval', 2.0)


# 创建全局实例
image_recognition_manager = ImageRecognitionManager()


def check_and_handle_images(screenshot_img: np.ndarray = None) -> List[str]:
    """
    便捷函数：检查并处理所有配置的图片
    
    Args:
        screenshot_img: 截图图像，如果为None则自动获取截图
    
    Returns:
        成功执行的任务名称列表
    """
    return image_recognition_manager.check_all_tasks(screenshot_img)


def reload_recognition_config():
    """便捷函数：重新加载配置"""
    image_recognition_manager.reload_config()