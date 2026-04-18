from datetime import timedelta, datetime

import re

import numpy as np
from PIL import Image
import requests

# 尝试导入PaddleOCR，如果失败则设置为None
try:
    import paddle
    from paddleocr import PaddleOCR
    PADDLEOCR_AVAILABLE = True
except (ImportError, AttributeError, FileNotFoundError) as e:
    print(f"Warning: PaddleOCR not available in packaged environment: {e}")
    PaddleOCR = None
    PADDLEOCR_AVAILABLE = False

from module.base.logger_manager import logger


def load_variables_from_txt():
    """
    从指定的 txt 文件中读取变量并赋值给程序中的对应变量。

    参数:
        file_path (str): txt 文件的路径。

    返回:
        dict: 包含从文件中读取的变量名和它们对应值的字典。
    """
    variables = {}

    # 读取 txt 文件
    with open('C:/data/config/setting.txt', 'r', encoding='utf-8') as file:
        lines = file.readlines()

    # 解析文件中的变量
    for line in lines:
        line = line.strip()  # 去掉两端的空格和换行符
        if line and not line.startswith("#"):  # 跳过空行和注释
            # 使用 exec 解析赋值语句并存储到字典中
            exec(line, {}, variables)

    return variables

variables = load_variables_from_txt()

# 优化：启用GPU加速（如果可用）
if PADDLEOCR_AVAILABLE:
    use_gpu = paddle.device.is_compiled_with_cuda()
    logger.info("当前cuda是否可使用："+str(use_gpu))
else:
    use_gpu = False
    logger.info("PaddleOCR不可用，跳过GPU检查")

# 优化：使用单例模式，避免重复初始化
_ocr_reward_instance = None
_ocr_time_instance = None

def get_ocr_reward():
    global _ocr_reward_instance
    if _ocr_reward_instance is None:
        _ocr_reward_instance = PaddleOCR(lang="ch",
                           rec_model_dir="C:/data/ocr_model/rec/ch/ch_PP-OCRv4_rec_infer",
                            enable_mkldnn=True
                           )
    return _ocr_reward_instance

def get_ocr_time():
    global _ocr_time_instance
    if _ocr_time_instance is None:
        _ocr_time_instance = PaddleOCR(lang='ch', enable_mkldnn=True,
                        det_model_dir='C:/data/ocr_model/det_model',
                        rec_model_dir=f'C:/data/ocr_model/rec_model',)
    return _ocr_time_instance
def ocr_easyocr(img):
    result = get_ocr_reward().ocr(img)
    print(result)
    return result


def add_delay(time_str):
    # 解析时间字符串
    hours, minutes, seconds = map(int, time_str.split(':'))
    print(time_str)
    # 将其转换为timedelta对象
    delay = timedelta(hours=hours, minutes=minutes, seconds=seconds)

    # 获取当前时间
    current_time = datetime.now()

    # 当前时间加上延时时间
    new_time = current_time + delay
    print(new_time)
    return new_time


# 示例使用

def normalize_time(time_str):
    print(f"原始时间字符串: {time_str}")
    if time_str:
        # 去除字符串末尾的'm'，如果存在
        time_str = time_str.rstrip('m')

        # 使用正则表达式匹配时间的小时、分钟和秒钟部分
        match = re.match(r"(\d{1,2})[:：](\d{2})[:：]?(\d{1,3})?", time_str)

        if match:
            hours, minutes, seconds = match.groups()

            # 如果小时是一位数，前面补0
            if len(hours) == 1:
                hours = f"0{hours}"
            if seconds and len(seconds)==1:
                seconds = f"{seconds}0"
            # 如果秒数是三位，删除最后一个字符
            if seconds and len(seconds) == 3:
                seconds = seconds[:2]

            # 如果没有提供秒数，补充为 "00"
            if not seconds:
                seconds = "00"

            # 返回标准化后的时间格式
            return f"{hours}:{minutes}:{seconds}"
        else:
            return 0
    else:
        return 0


def convert_to_rgb(img):
    """确保图像为RGB格式"""
    if isinstance(img, np.ndarray):  # 如果是 numpy 数组，先转换为 PIL 图像
        img = Image.fromarray(img)
    if img.mode == 'RGBA':
        img = img.convert('RGB')
    return img


def ocrtime(img, save_debug_image=False):
    """OCR识别时间，使用本地v4模型
    
    Args:
        img: 输入图像（可以是文件路径或图像数组）
        save_debug_image: 是否保存调试图像
    
    Returns:
        str: 识别到的时间字符串，失败返回None
    """
    try:
        # 如果输入是字符串路径，读取图像
        if isinstance(img, str):
            from PIL import Image
            img = Image.open(img)
            img = np.array(img)
        
        # 创建使用v4模型的OCR实例，使用仅识别模式避免下载检测模型
        ocr_v4 = PaddleOCR(
            text_recognition_model_dir='C:/data/ocr_model/v4'
        )
        
        # OCR 识别（仅识别模式）
        result1 = ''
        logger.debug("开始使用v4模型进行OCR识别时间...")
        result = ocr_v4.ocr(img, det=False, cls=False)
        print(f"OCR原始结果: {result}")
        
        if result and len(result) > 0:
            # 仅识别模式的结果格式不同
            if isinstance(result[0], tuple):
                # 结果格式: [(text, confidence)]
                text = result[0][0]
                confidence = result[0][1]
                logger.info(f"OCR识别结果: 文本='{text}', 置信度={confidence}")
                result1 = normalize_time(text)
                logger.debug(f"标准化后的时间: {result1}")
            elif isinstance(result[0], list) and len(result[0]) > 0:
                # 可能的另一种格式
                if isinstance(result[0][0], tuple):
                    text = result[0][0][0]
                    confidence = result[0][0][1]
                else:
                    text = str(result[0][0])
                    confidence = 0
                logger.info(f"OCR识别结果: 文本='{text}'")
                result1 = normalize_time(text)
                logger.debug(f"标准化后的时间: {result1}")
            else:
                # 其他格式，尝试转换为字符串
                text = str(result[0]) if result[0] else ""
                logger.info(f"OCR识别结果: {text}")
                result1 = normalize_time(text)
        else:
            logger.warning("OCR识别结果为空")
            return "0"
    except Exception as e:
        logger.error(f"OCR识别过程出错: {e}")
        return None

    return result1


def newocr(img):
    """新的通用OCR函数，使用v4模型
    
    Args:
        img: 输入图像
    
    Returns:
        list: OCR识别结果
    """
    try:
        # 创建使用v4模型的OCR实例
        ocr_v4 = PaddleOCR(
            lang='ch',
            enable_mkldnn=True,
            rec_model_dir='C:/data/ocr_model/v4',  # 使用v4识别模型
            use_angle_cls=False
        )
        
        logger.debug("使用v4模型进行通用OCR识别...")
        result = ocr_v4.ocr(img)
        logger.debug(f"OCR结果: {result}")
        return result
    except Exception as e:
        logger.error(f"newocr识别出错: {e}")
        return None


def newtimeocr(img):
    """新的时间OCR函数，专门使用v4模型识别时间
    
    Args:
        img: 输入图像（可以是文件路径或图像数组）
    
    Returns:
        str: 识别并标准化的时间字符串
    """
    try:
        # 如果输入是字符串路径，读取图像
        if isinstance(img, str):
            from PIL import Image
            img = Image.open(img)
            img = np.array(img)
        
        # 创建使用v4模型的OCR实例（仅识别模式）
        ocr_v4 = PaddleOCR(
            lang='ch',
            rec_model_dir='C:/data/ocr_model/v4',  # 使用v4识别模型
            det=False,  # 不使用文本检测
            rec=True,   # 只使用文本识别
            cls=False,  # 不使用方向分类
            use_angle_cls=False
        )
        
        logger.debug("使用v4模型（仅识别）进行时间OCR...")
        result = ocr_v4.ocr(img, cls=False, det=False)
        
        if result and len(result) > 0:
            # 对于仅识别模式，结果格式不同
            if isinstance(result[0], tuple):
                text = result[0][0]
                confidence = result[0][1]
            else:
                text = str(result[0])
                confidence = 0
            
            logger.info(f"v4模型识别结果: 文本='{text}', 置信度={confidence}")
            
            # 标准化时间格式
            normalized = normalize_time(text)
            logger.info(f"标准化后的时间: {normalized}")
            return normalized
        else:
            logger.warning("v4模型未识别到时间")
            return "0"
            
    except Exception as e:
        logger.error(f"newtimeocr识别出错: {e}")
        return "0"


def v4timeocr(img):
    """使用v5模型的直接预测器进行时间OCR，完全避免PaddleOCR的下载问题"""
    try:
        from .v4_predictor import v4_time_ocr
        
        # 使用v5直接预测器
        result = v4_time_ocr(img)
        
        if result:
            # 标准化时间格式
            normalized = normalize_time(result)
            logger.info(f"v5直接预测结果: {result} -> {normalized}")
            return normalized
        else:
            logger.warning("v5直接预测未识别到文本")
            return "0"
            
    except Exception as e:
        logger.error(f"v5直接预测失败: {e}")
        return "0"


def v4timeocrfangka(img):
    """使用v4模型的直接预测器进行时间OCR，完全避免PaddleOCR的下载问题"""
    try:
        from .v4_predictor import v4_time_ocr

        # 使用直接预测器
        result = v4_time_ocr(img)

        if result:

            logger.info(f"v4直接预测结果: {result} ")
            return result
        else:
            logger.warning("v4直接预测未识别到文本")
            return ""  # 返回空字符串而不是"0"，以便区分没有内容和识别错误

    except Exception as e:
        logger.error(f"v4直接预测失败: {e}")
        return ""  # 返回空字符串而不是"0"
