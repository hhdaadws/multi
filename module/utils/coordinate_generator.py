"""
坐标生成器 - 生成随机坐标，用于模拟人类点击行为
"""

import random
import math
from typing import Tuple, Optional, List
import numpy as np
from scipy.stats import truncnorm

from .exceptions import UtilsError


class CoordinateGenerator:
    """
    坐标生成器 - 提供多种坐标生成策略
    
    支持的生成方式:
    - 截断正态分布（模拟人类点击习惯）
    - 均匀分布
    - 圆形区域内生成
    - 路径轨迹生成
    """
    
    def __init__(self, seed: Optional[int] = None):
        """
        初始化坐标生成器
        
        Args:
            seed: 随机种子，用于可重复的随机数生成
        """
        if seed is not None:
            random.seed(seed)
            np.random.seed(seed)
    
    def generate_normal_point(self, x1: int, y1: int, x2: int, y2: int) -> Tuple[float, float]:
        """
        在指定的矩形范围内生成一个符合截断正态分布的点
        
        这个方法模拟人类点击的自然偏好，更倾向于点击区域的中心部分
        
        Args:
            x1: 左上角X坐标
            y1: 左上角Y坐标  
            x2: 右下角X坐标
            y2: 右下角Y坐标
            
        Returns:
            Tuple[float, float]: 生成的点的坐标 (x, y)
            
        Raises:
            UtilsError: 当坐标参数无效时
        """
        try:
            # 确保坐标顺序正确
            x_min, x_max = min(x1, x2), max(x1, x2)
            y_min, y_max = min(y1, y2), max(y1, y2)
            
            # 验证坐标有效性
            if x_min == x_max or y_min == y_max:
                raise UtilsError(f"Invalid rectangle coordinates: ({x1}, {y1}) -> ({x2}, {y2})")
            
            # 计算均值（矩形中心）
            mu_x = (x_min + x_max) / 2
            mu_y = (y_min + y_max) / 2
            
            # 计算标准差（矩形宽度和高度的六分之一）
            sigma_x = (x_max - x_min) / 6
            sigma_y = (y_max - y_min) / 6
            
            # 防止标准差为零
            if sigma_x == 0:
                sigma_x = 1e-6
            if sigma_y == 0:
                sigma_y = 1e-6
            
            # 定义截断范围（标准化后）
            a_x, b_x = (x_min - mu_x) / sigma_x, (x_max - mu_x) / sigma_x
            a_y, b_y = (y_min - mu_y) / sigma_y, (y_max - mu_y) / sigma_y
            
            # 从截断正态分布中生成随机数
            x = truncnorm.rvs(a=a_x, b=b_x, loc=mu_x, scale=sigma_x)
            y = truncnorm.rvs(a=a_y, b=b_y, loc=mu_y, scale=sigma_y)
            
            # 确保结果在边界内
            x = max(x_min, min(x_max, x))
            y = max(y_min, min(y_max, y))
            
            return float(x), float(y)
            
        except Exception as e:
            raise UtilsError(f"Failed to generate normal point: {e}")
    
    def generate_uniform_point(self, x1: int, y1: int, x2: int, y2: int) -> Tuple[float, float]:
        """
        在指定矩形范围内生成均匀分布的随机点
        
        Args:
            x1, y1: 左上角坐标
            x2, y2: 右下角坐标
            
        Returns:
            Tuple[float, float]: 生成的点的坐标 (x, y)
        """
        try:
            x_min, x_max = min(x1, x2), max(x1, x2)
            y_min, y_max = min(y1, y2), max(y1, y2)
            
            x = random.uniform(x_min, x_max)
            y = random.uniform(y_min, y_max)
            
            return float(x), float(y)
            
        except Exception as e:
            raise UtilsError(f"Failed to generate uniform point: {e}")
    
    def generate_circle_point(self, center_x: int, center_y: int, radius: int, 
                             min_radius: int = 0) -> Tuple[float, float]:
        """
        在圆形区域内生成随机点
        
        Args:
            center_x: 圆心X坐标
            center_y: 圆心Y坐标
            radius: 最大半径
            min_radius: 最小半径（用于生成环形区域）
            
        Returns:
            Tuple[float, float]: 生成的点的坐标 (x, y)
        """
        try:
            if radius <= 0 or min_radius < 0 or min_radius >= radius:
                raise UtilsError(f"Invalid radius parameters: min={min_radius}, max={radius}")
            
            # 生成随机角度
            angle = random.uniform(0, 2 * math.pi)
            
            # 生成随机半径（均匀分布在圆形区域内）
            r = random.uniform(min_radius, radius)
            # 为了在面积上均匀分布，需要开根号
            if min_radius == 0:
                r = radius * math.sqrt(random.uniform(0, 1))
            
            # 计算坐标
            x = center_x + r * math.cos(angle)
            y = center_y + r * math.sin(angle)
            
            return float(x), float(y)
            
        except Exception as e:
            raise UtilsError(f"Failed to generate circle point: {e}")
    
    def generate_path_points(self, start_x: int, start_y: int, end_x: int, end_y: int, 
                           num_points: int = 5, noise_level: float = 0.1) -> List[Tuple[float, float]]:
        """
        生成从起点到终点的路径上的多个点，用于模拟滑动轨迹
        
        Args:
            start_x, start_y: 起点坐标
            end_x, end_y: 终点坐标
            num_points: 生成的点数量
            noise_level: 噪声水平（0-1，用于模拟手指滑动的不稳定性）
            
        Returns:
            List[Tuple[float, float]]: 路径上的点坐标列表
        """
        try:
            if num_points < 2:
                raise UtilsError("Path points count must be at least 2")
            
            points = []
            
            # 计算路径长度
            path_length = math.sqrt((end_x - start_x)**2 + (end_y - start_y)**2)
            
            for i in range(num_points):
                # 计算当前点在路径上的比例
                t = i / (num_points - 1)
                
                # 线性插值计算基础坐标
                base_x = start_x + t * (end_x - start_x)
                base_y = start_y + t * (end_y - start_y)
                
                # 添加噪声模拟手指滑动的不稳定性
                if noise_level > 0 and 0 < i < num_points - 1:  # 起点和终点不添加噪声
                    noise_range = path_length * noise_level * 0.1
                    noise_x = random.uniform(-noise_range, noise_range)
                    noise_y = random.uniform(-noise_range, noise_range)
                    
                    base_x += noise_x
                    base_y += noise_y
                
                points.append((float(base_x), float(base_y)))
            
            return points
            
        except Exception as e:
            raise UtilsError(f"Failed to generate path points: {e}")
    
    def generate_bezier_curve_points(self, start_x: int, start_y: int, end_x: int, end_y: int,
                                   control_points: Optional[List[Tuple[int, int]]] = None,
                                   num_points: int = 10) -> List[Tuple[float, float]]:
        """
        生成贝塞尔曲线上的点，用于更自然的滑动轨迹
        
        Args:
            start_x, start_y: 起点坐标
            end_x, end_y: 终点坐标
            control_points: 控制点列表，如果为None则自动生成
            num_points: 生成的点数量
            
        Returns:
            List[Tuple[float, float]]: 贝塞尔曲线上的点坐标列表
        """
        try:
            if control_points is None:
                # 自动生成控制点
                mid_x = (start_x + end_x) / 2
                mid_y = (start_y + end_y) / 2
                
                # 添加一些随机偏移使曲线更自然
                offset_range = math.sqrt((end_x - start_x)**2 + (end_y - start_y)**2) * 0.2
                offset_x = random.uniform(-offset_range, offset_range)
                offset_y = random.uniform(-offset_range, offset_range)
                
                control_points = [(int(mid_x + offset_x), int(mid_y + offset_y))]
            
            # 构建贝塞尔曲线控制点序列
            all_points = [(start_x, start_y)] + control_points + [(end_x, end_y)]
            
            # 生成曲线上的点
            curve_points = []
            for i in range(num_points):
                t = i / (num_points - 1) if num_points > 1 else 0
                point = self._calculate_bezier_point(all_points, t)
                curve_points.append(point)
            
            return curve_points
            
        except Exception as e:
            raise UtilsError(f"Failed to generate bezier curve points: {e}")
    
    def _calculate_bezier_point(self, control_points: List[Tuple[int, int]], t: float) -> Tuple[float, float]:
        """
        计算贝塞尔曲线在参数t处的点
        
        Args:
            control_points: 控制点列表
            t: 参数值 (0-1)
            
        Returns:
            Tuple[float, float]: 曲线上的点坐标
        """
        n = len(control_points) - 1
        x, y = 0, 0
        
        for i, (px, py) in enumerate(control_points):
            # 计算二项式系数
            binomial_coeff = math.comb(n, i)
            # 计算贝塞尔基函数
            basis = binomial_coeff * (t ** i) * ((1 - t) ** (n - i))
            
            x += px * basis
            y += py * basis
        
        return float(x), float(y)
    
    def add_human_like_variation(self, x: float, y: float, variation_range: float = 2.0) -> Tuple[float, float]:
        """
        为坐标添加人类般的微小变化
        
        Args:
            x, y: 原始坐标
            variation_range: 变化范围（像素）
            
        Returns:
            Tuple[float, float]: 添加变化后的坐标
        """
        try:
            # 添加小幅度的随机偏移
            offset_x = random.uniform(-variation_range, variation_range)
            offset_y = random.uniform(-variation_range, variation_range)
            
            return float(x + offset_x), float(y + offset_y)
            
        except Exception as e:
            raise UtilsError(f"Failed to add human-like variation: {e}")
    
    def validate_coordinates(self, x: float, y: float, screen_width: int = None, 
                           screen_height: int = None) -> bool:
        """
        验证坐标是否在有效范围内
        
        Args:
            x, y: 坐标值
            screen_width: 屏幕宽度
            screen_height: 屏幕高度
            
        Returns:
            bool: 坐标是否有效
        """
        try:
            # 基础验证
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                return False
            
            if x < 0 or y < 0:
                return False
            
            # 屏幕边界验证
            if screen_width is not None and x >= screen_width:
                return False
            if screen_height is not None and y >= screen_height:
                return False
            
            return True
            
        except Exception:
            return False