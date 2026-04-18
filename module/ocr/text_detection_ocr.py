"""
文本检测与OCR识别模块
结合文本检测和OCR识别功能，用于扫码任务中的界面文字识别
"""

import os
import cv2
import numpy as np
from typing import List, Tuple, Optional, Dict
from PIL import Image
from module.base.logger_manager import logger

# 尝试导入PaddleOCR相关模块
try:
    from paddleocr import PaddleOCR
    PADDLEOCR_AVAILABLE = True
except ImportError:
    logger.warning("PaddleOCR not available")
    PaddleOCR = None
    PADDLEOCR_AVAILABLE = False


class TextDetectionOCR:
    """文本检测与OCR识别类"""
    
    def __init__(self, 
                 det_model_dir: str = 'C:/data/ocr_model/det',
                 rec_model_dir: str = 'C:/data/ocr_model/v4',
                 use_angle_cls: bool = False,
                 lang: str = 'ch'):
        """
        初始化文本检测OCR
        
        Args:
            det_model_dir: 文本检测模型目录
            rec_model_dir: 文本识别模型目录
            use_angle_cls: 是否使用角度分类
            lang: 语言类型
        """
        self.det_model_dir = det_model_dir
        self.rec_model_dir = rec_model_dir
        self.use_angle_cls = use_angle_cls
        self.lang = lang
        self.ocr = None
        
        # 初始化OCR引擎
        self._init_ocr()
    
    def _init_ocr(self):
        """初始化OCR引擎"""
        if not PADDLEOCR_AVAILABLE:
            logger.error("PaddleOCR不可用，无法初始化OCR引擎")
            return
        
        try:
            logger.info(f"初始化OCR引擎...")
            logger.info(f"  检测模型: {self.det_model_dir}")
            logger.info(f"  识别模型: {self.rec_model_dir}")
            
            # 创建PaddleOCR实例
            self.ocr = PaddleOCR(
                det_model_dir=self.det_model_dir,
                rec_model_dir=self.rec_model_dir,
                use_angle_cls=self.use_angle_cls,
                lang=self.lang,
                show_log=False,
                use_gpu=False,  # 使用CPU
                enable_mkldnn=True  # 启用MKL-DNN加速
            )
            
            logger.info("✅ OCR引擎初始化成功")
            
        except Exception as e:
            logger.error(f"初始化OCR引擎失败: {e}")
            self.ocr = None
    
    def detect_and_recognize(self, image, crop_region: Optional[Tuple[int, int, int, int]] = None) -> List[Dict]:
        """
        检测并识别图像中的文本
        
        Args:
            image: 输入图像（numpy数组或PIL图像）
            crop_region: 裁剪区域 (x, y, width, height)，如果提供则只处理该区域
        
        Returns:
            List[Dict]: 识别结果列表，每个元素包含：
                - 'text': 识别的文本
                - 'confidence': 置信度
                - 'position': 文本位置坐标
        """
        if self.ocr is None:
            logger.error("OCR引擎未初始化")
            return []
        
        try:
            # 转换图像格式
            if isinstance(image, Image.Image):
                image = np.array(image)
            
            # 如果指定了裁剪区域，进行裁剪
            if crop_region:
                x, y, width, height = crop_region
                image = image[y:y+height, x:x+width]
                logger.debug(f"裁剪图像区域: ({x}, {y}, {width}, {height})")
            
            # 执行OCR
            logger.debug("开始文本检测和识别...")
            result = self.ocr.ocr(image, cls=self.use_angle_cls)
            
            if not result or not result[0]:
                logger.debug("未检测到文本")
                return []
            
            # 解析结果
            parsed_results = []
            for line in result[0]:
                if line and len(line) >= 2:
                    # 提取位置和文本信息
                    position = line[0]  # 四个角点坐标
                    text_info = line[1]  # (文本, 置信度)
                    
                    if isinstance(text_info, tuple) and len(text_info) >= 2:
                        text = text_info[0]
                        confidence = text_info[1]
                        
                        # 如果有裁剪，调整坐标
                        if crop_region:
                            adjusted_position = []
                            for point in position:
                                adjusted_position.append([
                                    point[0] + crop_region[0],
                                    point[1] + crop_region[1]
                                ])
                        else:
                            adjusted_position = position
                        
                        parsed_results.append({
                            'text': text,
                            'confidence': confidence,
                            'position': adjusted_position
                        })
                        
                        logger.info(f"识别文本: '{text}' (置信度: {confidence:.3f})")
            
            return parsed_results
            
        except Exception as e:
            logger.error(f"文本检测和识别失败: {e}")
            import traceback
            traceback.print_exc()
            return []
    
    def recognize_bottom_area(self, image, bottom_height: int = 300) -> List[Dict]:
        """
        识别图像底部区域的文本
        专门用于识别游戏界面底部的文字信息
        
        Args:
            image: 输入图像
            bottom_height: 底部区域高度（默认300像素）
        
        Returns:
            List[Dict]: 识别结果
        """
        try:
            # 转换图像格式
            if isinstance(image, Image.Image):
                image = np.array(image)
            
            # 获取图像尺寸
            height, width = image.shape[:2]
            
            # 定义底部区域
            crop_region = (0, height - bottom_height, width, bottom_height)
            
            logger.info(f"识别底部区域文本: {width}x{bottom_height} (从y={height - bottom_height}开始)")
            
            # 执行检测和识别
            results = self.detect_and_recognize(image, crop_region)
            
            return results
            
        except Exception as e:
            logger.error(f"识别底部区域文本失败: {e}")
            return []
    
    def recognize_specific_area(self, image, x: int, y: int, width: int = 960, height: int = 300) -> List[Dict]:
        """
        识别指定区域的文本
        
        Args:
            image: 输入图像
            x: 起始x坐标
            y: 起始y坐标  
            width: 区域宽度
            height: 区域高度
        
        Returns:
            List[Dict]: 识别结果
        """
        crop_region = (x, y, width, height)
        logger.info(f"识别指定区域文本: ({x}, {y}) - {width}x{height}")
        return self.detect_and_recognize(image, crop_region)
    
    def filter_results_by_confidence(self, results: List[Dict], min_confidence: float = 0.8) -> List[Dict]:
        """
        根据置信度过滤结果
        
        Args:
            results: OCR结果列表
            min_confidence: 最小置信度阈值
        
        Returns:
            List[Dict]: 过滤后的结果
        """
        filtered = []
        for result in results:
            if result.get('confidence', 0) >= min_confidence:
                filtered.append(result)
            else:
                logger.debug(f"过滤低置信度文本: '{result.get('text')}' (置信度: {result.get('confidence', 0):.3f})")
        
        return filtered
    
    def get_all_text(self, results: List[Dict], separator: str = ' ') -> str:
        """
        获取所有识别的文本，拼接成字符串
        
        Args:
            results: OCR结果列表
            separator: 文本分隔符
        
        Returns:
            str: 拼接后的文本
        """
        texts = [r.get('text', '') for r in results]
        return separator.join(texts)


# 创建全局实例
_text_detection_ocr_instance = None

def get_text_detection_ocr() -> TextDetectionOCR:
    """获取文本检测OCR单例"""
    global _text_detection_ocr_instance
    if _text_detection_ocr_instance is None:
        _text_detection_ocr_instance = TextDetectionOCR()
    return _text_detection_ocr_instance


def detect_and_ocr_bottom_text(image, bottom_height: int = 300) -> str:
    """
    便捷函数：检测并识别图像底部的文本
    
    Args:
        image: 输入图像
        bottom_height: 底部区域高度
    
    Returns:
        str: 识别的文本内容
    """
    ocr = get_text_detection_ocr()
    results = ocr.recognize_bottom_area(image, bottom_height)
    
    # 过滤低置信度结果
    filtered_results = ocr.filter_results_by_confidence(results, min_confidence=0.7)
    
    # 拼接文本
    text = ocr.get_all_text(filtered_results)
    
    return text


def detect_and_ocr_specific_area(image, x: int = 0, y: int = 540, width: int = 960, height: int = 300) -> str:
    """
    便捷函数：检测并识别指定区域的文本
    
    Args:
        image: 输入图像
        x: 起始x坐标
        y: 起始y坐标
        width: 区域宽度
        height: 区域高度
    
    Returns:
        str: 识别的文本内容
    """
    ocr = get_text_detection_ocr()
    results = ocr.recognize_specific_area(image, x, y, width, height)
    
    # 过滤低置信度结果
    filtered_results = ocr.filter_results_by_confidence(results, min_confidence=0.7)
    
    # 拼接文本
    text = ocr.get_all_text(filtered_results)
    
    return text


if __name__ == "__main__":
    # 测试代码
    print("文本检测OCR模块已创建")