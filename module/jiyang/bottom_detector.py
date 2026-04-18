"""
列表到底检测器
用于检测寄养列表是否已经滑动到底部
"""
import cv2
import numpy as np
from module.base.method.adb import screenshot_area, screenshot
from module.base.logger_manager import logger
import os


class BottomDetector:
    """检测列表是否到底"""
    
    def __init__(self):
        self.bottom_region = (136, 387, 147, 399)  # (x1, y1, x2, y2)
        self.top_region = (136, 138, 145, 147)  # 顶部检测区域 (x1, y1, x2, y2)
        self.last_bottom_image = None
        self.reach_bottom_count = 0
        self.threshold = 0.85  # 降低阈值，提高检测灵敏度
        self._daodi_button = None
        self._dingbu_button = None
        self._queue = None
        
    def get_daodi_button(self):
        """获取daodi按钮对象（使用模板缓存）"""
        if self._daodi_button is None:
            from module.jiyang.asserts import daodi
            self._daodi_button = daodi
        return self._daodi_button

    def get_dingbu_button(self):
        """获取dingbu按钮对象（使用模板缓存）"""
        if self._dingbu_button is None:
            from module.jiyang.asserts import dingbu
            self._dingbu_button = dingbu
        return self._dingbu_button
    
    def get_queue(self):
        """获取设备队列"""
        if self._queue is None:
            from module.jiyang.jiyang import get_device_queue
            self._queue = get_device_queue()
        return self._queue
    
    def check_bottom_by_template(self, image=None):
        """通过模板匹配检测是否到底（不使用缓存，直接对比）"""
        import cv2
        import numpy as np
        
        # 如果没有提供图像，截取完整屏幕
        if image is None:
            image = screenshot()
            if image is None:
                return False
        
        # 只截取底部区域进行检测 (136, 387, 147, 399)
        x1, y1, x2, y2 = self.bottom_region
        # 扩大检测区域，避免太小
        x1 = max(0, x1 - 20)
        y1 = max(0, y1 - 20)
        x2 = min(image.shape[1], x2 + 20)
        y2 = min(image.shape[0], y2 + 20)
        
        bottom_region_img = image[y1:y2, x1:x2]
        
        # 直接读取daodi模板，不使用缓存
        try:
            daodi_template = cv2.imread('C:/data/jiyang/daodi.png')
            if daodi_template is None:
                logger.warning("无法加载daodi.png模板")
                return False
            
            # 转换为灰度图
            bottom_gray = cv2.cvtColor(bottom_region_img, cv2.COLOR_BGR2GRAY)
            template_gray = cv2.cvtColor(daodi_template, cv2.COLOR_BGR2GRAY)
            
            # 执行模板匹配（不使用缓存）
            result = cv2.matchTemplate(bottom_gray, template_gray, cv2.TM_CCOEFF_NORMED)
            
            # 使用更高的阈值（0.95）来减少误判
            threshold = 0.95
            locations = np.where(result >= threshold)
            
            if len(locations[0]) > 0:
                max_val = np.max(result)
                logger.info(f"检测到列表到底（底部区域匹配度: {max_val:.3f}）")
                return True
            else:
                return False
                
        except Exception as e:
            logger.error(f"到底检测失败: {e}")
            return False
    
    def check_bottom_by_comparison(self, image=None):
        """通过比较连续两次截图检测是否到底（备用方案）"""
        # 截取底部区域
        if image is None:
            bottom_img = screenshot_area(self.bottom_region)
        else:
            x1, y1, x2, y2 = self.bottom_region
            bottom_img = image[y1:y2, x1:x2]
        
        if bottom_img is None:
            return False
        
        # 第一次截图，保存并返回False
        if self.last_bottom_image is None:
            self.last_bottom_image = bottom_img.copy()
            return False
        
        # 比较两次截图
        if self.last_bottom_image.shape == bottom_img.shape:
            diff = cv2.absdiff(self.last_bottom_image, bottom_img)
            mean_diff = np.mean(diff)
            
            # 如果差异很小，说明到底了
            is_bottom = mean_diff < 5  # 阈值可调整
            
            if is_bottom:
                self.reach_bottom_count += 1
                if self.reach_bottom_count >= 2:  # 连续2次相同才确认到底
                    logger.info(f"检测到列表到底（连续{self.reach_bottom_count}次相同）")
                    return True
            else:
                self.reach_bottom_count = 0
        
        # 更新最后的底部图像
        self.last_bottom_image = bottom_img.copy()
        return False
    
    def is_at_bottom(self, image=None):
        """检测是否到底（主接口）"""
        # 优先使用模板匹配（Button类自动处理模板缓存）
        result = self.check_bottom_by_template(image)
        if result:
            return True
        
        # 如果模板匹配失败，使用备用方案
        # 但只在模板文件不存在时使用
        daodi_button = self.get_daodi_button()
        if not os.path.exists(daodi_button.path):
            return self.check_bottom_by_comparison(image)
        
        return False

    def check_top_by_template(self, image=None):
        """通过模板匹配检测是否在顶部"""
        import cv2
        import numpy as np

        # 如果没有提供图像，截取完整屏幕
        if image is None:
            image = screenshot()
            if image is None:
                return False

        # 截取顶部区域进行检测 (136, 138, 145, 147)
        x1, y1, x2, y2 = self.top_region
        # 扩大检测区域，避免太小
        x1_ext = max(0, x1 - 20)
        y1_ext = max(0, y1 - 20)
        x2_ext = min(image.shape[1], x2 + 20)
        y2_ext = min(image.shape[0], y2 + 20)

        top_region_img = image[y1_ext:y2_ext, x1_ext:x2_ext]

        # 直接读取dingbu模板
        try:
            dingbu_template = cv2.imread('C:/data/jiyang/dingbu.png')
            if dingbu_template is None:
                print("[顶部检测] 无法加载dingbu.png模板")
                logger.warning("无法加载dingbu.png模板")
                return False

            # 转换为灰度图
            top_gray = cv2.cvtColor(top_region_img, cv2.COLOR_BGR2GRAY)
            template_gray = cv2.cvtColor(dingbu_template, cv2.COLOR_BGR2GRAY)

            # 执行模板匹配
            result = cv2.matchTemplate(top_gray, template_gray, cv2.TM_CCOEFF_NORMED)
            max_val = np.max(result)

            print(f"[顶部检测] 匹配度: {max_val:.3f}, 阈值: 0.95")

            # 使用高阈值（0.95）来减少误判
            threshold = 0.95
            locations = np.where(result >= threshold)

            if len(locations[0]) > 0:
                print(f"[顶部检测] ✓ 检测到在顶部")
                logger.info(f"检测到列表在顶部（顶部区域匹配度: {max_val:.3f}）")
                return True
            else:
                print(f"[顶部检测] ✗ 不在顶部")
                return False

        except Exception as e:
            print(f"[顶部检测] 错误: {e}")
            logger.error(f"顶部检测失败: {e}")
            return False

    def is_at_top(self, image=None):
        """检测是否在顶部（主接口）"""
        return self.check_top_by_template(image)

    def reset(self):
        """重置检测状态"""
        self.last_bottom_image = None
        self.reach_bottom_count = 0


# 全局检测器实例
_bottom_detector = BottomDetector()


def is_list_at_bottom(image=None):
    """检测寄养列表是否到底
    
    Args:
        image: 完整截图（可选）
        
    Returns:
        bool: 是否到底
    """
    return _bottom_detector.is_at_bottom(image)


def reset_bottom_detector():
    """重置到底检测器状态"""
    _bottom_detector.reset()


def is_list_at_top(image=None):
    """检测寄养列表是否在顶部

    Args:
        image: 完整截图（可选）

    Returns:
        bool: 是否在顶部
    """
    return _bottom_detector.is_at_top(image)