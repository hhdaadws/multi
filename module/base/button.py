import uuid

import cv2
import numpy as np
import time

from module.base.method.adb import screenshot, tap
from module.base.utils import generate_normal_point
from module.base.logger_manager import logger




class Button:
    def __init__(self, path):
        self.path = path  # 保存路径
        self.img_id = str(uuid.uuid4())
        
        # 直接加载图像，不使用缓存
        self.image = cv2.imread(path)
        
        # 检查图像是否成功加载
        if self.image is None:
            logger.error(f"无法加载图像: {path}")

    def appeear_on(self, large_image, queue, template_name: str = None, device_id: str = None):
        """
        模板匹配检测（无缓存版本）
        
        Args:
            large_image: 大图像
            queue: 队列
            template_name: 模板名称（保留参数兼容性）
            device_id: 设备ID（保留参数兼容性）
        
        Returns:
            bool: 是否找到模板
        """
        if large_image is None:
            return False
        
        # 确保模板图像存在
        if self.image is None:
            # 直接加载，不使用缓存
            self.image = cv2.imread(self.path)
            
            if self.image is None:
                logger.error(f"模板图像为空，无法进行匹配: {self.path}")
                return False
        
        # 缓存未命中，执行实际模板匹配
        try:
            # 确保图像数据类型正确
            if large_image.dtype != np.uint8:
                large_image = large_image.astype(np.uint8)
            if self.image.dtype != np.uint8:
                template_img = self.image.astype(np.uint8)
            else:
                template_img = self.image
            
            # 安全的颜色空间转换
            if len(large_image.shape) == 3:
                large_image_gray = cv2.cvtColor(large_image, cv2.COLOR_BGR2GRAY)
            else:
                large_image_gray = large_image
                
            if len(template_img.shape) == 3:
                template_image_gray = cv2.cvtColor(template_img, cv2.COLOR_BGR2GRAY)
            else:
                template_image_gray = template_img
            
            # 确保转换后的图像也是uint8类型
            if large_image_gray.dtype != np.uint8:
                large_image_gray = large_image_gray.astype(np.uint8)
            if template_image_gray.dtype != np.uint8:
                template_image_gray = template_image_gray.astype(np.uint8)
            
            # 获取小图的宽度和高度
            h, w = template_image_gray.shape[:2]
            
            # 检查图像尺寸有效性
            if h == 0 or w == 0 or large_image_gray.shape[0] < h or large_image_gray.shape[1] < w:
                logger.warning(f"图像尺寸无效: template({h},{w}), image{large_image_gray.shape}")
                return False
            
            # 执行模板匹配
            result = cv2.matchTemplate(large_image_gray, template_image_gray, cv2.TM_CCOEFF_NORMED)
            
        except Exception as e:
            logger.error(f"模板匹配预处理失败: {e}")
            return False

        # 设置匹配阈值
        threshold = 0.8
        # 找到匹配大于阈值的位置
        loc = np.where(result >= threshold)

        found = False
        confidence = 0.0
        click_point = None
        
        for pt in zip(*loc[::-1]):  # *loc[::-1] 反转 loc 并解包
            found = True
            top_left = pt
            bottom_right = (pt[0] + w, pt[1] + h)
            
            # 获取匹配置信度
            confidence = result[pt[1], pt[0]]
            
            # 生成点击坐标（用于缓存）- 传递设备ID以避免跨设备影响
            click_point = generate_normal_point(top_left[0], top_left[1], bottom_right[0], bottom_right[1], device_id)
            break

        # 不再存储缓存

        if found:
            queue.add(self.img_id)
            return True
        else:
            return False

    def find_template_tupian(self, large_img):
        """
        在大图片中查找小图片（模板），并点击匹配度最高的位置
        
        参数:
            large_img: 大图片
            
        返回:
            如果找到匹配，返回True并点击匹配位置
            如果未找到匹配，返回False
        """
        start_time = time.time()
        
        try:
            # 使用传入的大图片和self.image作为模板
            image = large_img.copy() if large_img is not None else None
            template = self.image.copy() if self.image is not None else None
            
            if image is None:
                print("无法读取大图像")
                return False
            if template is None:
                print("无法读取模板图像")
                return False
                
            # 打印图像信息以便调试
            print(f"大图像形状: {image.shape}, 类型: {image.dtype}")
            print(f"模板图像形状: {template.shape}, 类型: {template.dtype}")
            
            # 确保两个图像都是3通道BGR格式
            if len(image.shape) == 3 and image.shape[2] == 4:
                print("大图像是4通道格式，转换为3通道BGR格式")
                image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
            
            if len(template.shape) == 3 and template.shape[2] == 4:
                print("模板图像是4通道格式，转换为3通道BGR格式")
                template = cv2.cvtColor(template, cv2.COLOR_BGRA2BGR)
            
            # 转换为灰度图进行匹配
            image_gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            template_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
            
            # 保存处理后的图像以便调试

            # 获取模板的宽度和高度
            h, w = template_gray.shape[:2]
            print(f"模板尺寸: {w}x{h}")
            
            # 存储匹配位置
            all_boxes = []
            all_scores = []
            
            # 模板匹配参数
            # 对4x太鼓和5x太鼓使用更高的阈值
            if '4xtg' in self.path or '5xtg' in self.path or '4x5xtg' in self.path:
                threshold = 0.85  # 4x和5x太鼓使用更高阈值
            else:
                threshold = 0.8  # 其他模板使用默认阈值
            
            # 执行模板匹配（固定1.0缩放比例）
            try:
                result = cv2.matchTemplate(image_gray, template_gray, cv2.TM_CCOEFF_NORMED)
                
                # 找到匹配位置
                locations = np.where(result >= threshold)
                
                # 如果有匹配位置
                if len(locations[0]) > 0:
                    # 获取坐标和分数
                    for y, x in zip(locations[0], locations[1]):
                        # 计算坐标
                        orig_x = x
                        orig_y = y
                        # 计算右下角坐标
                        orig_right = orig_x + w
                        orig_bottom = orig_y + h
                        # 获取匹配分数
                        score = result[y, x]
                        
                        print(f"匹配位置: ({orig_x}, {orig_y}) - ({orig_right}, {orig_bottom}), 分数: {score}")
                        
                        # 添加到匹配位置列表
                        all_boxes.append([orig_x, orig_y, orig_right, orig_bottom])
                        all_scores.append(score)
            except cv2.error as e:
                print(f"模板匹配错误: {e}")
                # 尝试进一步处理图像
                try:
                    print("尝试使用二值化处理图像")
                    # 应用阈值处理
                    _, image_thresh = cv2.threshold(image_gray, 127, 255, cv2.THRESH_BINARY)
                    _, template_thresh = cv2.threshold(template_gray, 127, 255, cv2.THRESH_BINARY)
                    
                    # 保存阈值处理后的图像以便调试
                    cv2.imwrite("large_thresh.png", image_thresh)
                    cv2.imwrite("template_thresh.png", template_thresh)
                    
                    # 再次尝试模板匹配
                    result = cv2.matchTemplate(image_thresh, template_thresh, cv2.TM_CCOEFF_NORMED)
                    
                    # 找到匹配位置
                    locations = np.where(result >= threshold)
                    
                    
                    # 如果有匹配位置
                    if len(locations[0]) > 0:
                        # 获取坐标和分数
                        for y, x in zip(locations[0], locations[1]):
                            # 计算坐标
                            orig_x = x
                            orig_y = y
                            # 计算右下角坐标
                            orig_right = orig_x + w
                            orig_bottom = orig_y + h
                            # 获取匹配分数
                            score = result[y, x]
                            
                            print(f"二值化后匹配位置: ({orig_x}, {orig_y}) - ({orig_right}, {orig_bottom}), 分数: {score}")
                            
                            # 添加到匹配位置列表
                            all_boxes.append([orig_x, orig_y, orig_right, orig_bottom])
                            all_scores.append(score)
                except Exception as e2:
                    print(f"二次处理失败: {e2}")
            
            
            # 如果有匹配位置，选择分数最高的
            if len(all_boxes) > 0:
                # 转换为numpy数组
                all_boxes = np.array(all_boxes)
                all_scores = np.array(all_scores)
                
                # 找到分数最高的匹配
                best_idx = np.argmax(all_scores)
                x1, y1, x2, y2 = all_boxes[best_idx]
                score = all_scores[best_idx]
                best_match = ((int(x1), int(y1)), (int(x2), int(y2)), float(score))
                
                end_time = time.time()
                
                left_top, right_bottom, score = best_match
                
                # 在结果图像上绘制匹配位置
                result_img = large_img.copy()  # 使用原始图像进行绘制
                cv2.rectangle(result_img, left_top, right_bottom, (0, 255, 0), 2)
                cv2.putText(result_img, f"Score: {score:.4f}", (left_top[0], left_top[1] - 10),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
                cv2.imwrite("result.png", result_img)
                
                # 生成点击坐标
                point = generate_normal_point(left_top[0], left_top[1], right_bottom[0], right_bottom[1])
                # 执行点击
                tap(point[0], point[1])
                
                return True
            else:
                end_time = time.time()
                return False
        except Exception as e:
            print(f"find_template_tupian方法发生未处理的异常: {e}")
            import traceback
            traceback.print_exc()
            return False

    def appeear_on_then_click(self, large_image, queue, template_name: str = None, device_id: str = None):
        """
        模板匹配并点击（无缓存版本）
        
        Args:
            large_image: 大图像
            queue: 队列
            template_name: 模板名称（保留参数兼容性）
            device_id: 设备ID（保留参数兼容性）
        
        Returns:
            bool: 是否找到并点击
        """
        if large_image is None:
            return False
        
        # 检查模板图像是否有效
        if self.image is None:
            # 直接加载，不使用缓存
            self.image = cv2.imread(self.path)
            if self.image is None:
                logger.error(f"模板图像为空，无法进行匹配: {self.path}")
                return False
        
        # 直接执行模板匹配
        try:
            # 确保图像数据类型正确
            if large_image.dtype != np.uint8:
                large_image = large_image.astype(np.uint8)
            if self.image.dtype != np.uint8:
                template_img = self.image.astype(np.uint8)
            else:
                template_img = self.image
            
            # 安全的颜色空间转换
            if len(large_image.shape) == 3:
                large_image_gray = cv2.cvtColor(large_image, cv2.COLOR_BGR2GRAY)
            else:
                large_image_gray = large_image
                
            if len(template_img.shape) == 3:
                template_image_gray = cv2.cvtColor(template_img, cv2.COLOR_BGR2GRAY)
            else:
                template_image_gray = template_img
            
            # 确保转换后的图像也是uint8类型
            if large_image_gray.dtype != np.uint8:
                large_image_gray = large_image_gray.astype(np.uint8)
            if template_image_gray.dtype != np.uint8:
                template_image_gray = template_image_gray.astype(np.uint8)
            
            # 获取小图的宽度和高度
            h, w = template_image_gray.shape[:2]
            
            # 检查图像尺寸有效性
            if h == 0 or w == 0 or large_image_gray.shape[0] < h or large_image_gray.shape[1] < w:
                logger.warning(f"图像尺寸无效: template({h},{w}), image{large_image_gray.shape}")
                return False
            
            # 执行模板匹配
            result = cv2.matchTemplate(large_image_gray, template_image_gray, cv2.TM_CCOEFF_NORMED)
            
        except Exception as e:
            logger.error(f"模板匹配预处理失败: {e}")
            return False

        # 设置匹配阈值
        threshold = 0.8
        # 找到匹配大于阈值的位置
        loc = np.where(result >= threshold)

        found = False
        coordinates = (0, 0, 0, 0)  # 初始化坐标
        confidence = 0.0
        click_point = None
        
        for pt in zip(*loc[::-1]):  # *loc[::-1] 反转 loc 并解包
            found = True
            top_left = pt
            bottom_right = (pt[0] + w, pt[1] + h)
            coordinates = (top_left[0], top_left[1], bottom_right[0], bottom_right[1])
            
            # 获取匹配置信度
            confidence = result[pt[1], pt[0]]
            
            # 生成点击坐标 - 传递设备ID以避免跨设备影响
            click_point = generate_normal_point(coordinates[:2][0], coordinates[:2][1], 
                                              coordinates[2:][0], coordinates[2:][1], device_id)
            break

        # 不再存储缓存

        if found and click_point:
            tap(click_point[0], click_point[1])
            queue.add(self.img_id)
            return True
        else:
            return False

    def appeear_on_then_click_low(self, large_image, queue):
        if large_image is None:
            return False
        large_image_gray = cv2.cvtColor(large_image, cv2.COLOR_BGR2GRAY)
        template_image_gray = cv2.cvtColor(self.image, cv2.COLOR_BGR2GRAY)
        # 获取小图的宽度和高度
        h, w = self.image.shape[:2]

        # 执行模板匹配
        result = cv2.matchTemplate(large_image_gray, template_image_gray, cv2.TM_CCOEFF_NORMED)

        # 设置匹配阈值
        threshold = 0.65
        # 找到匹配大于阈值的位置
        loc = np.where(result >= threshold)

        found = False
        coordinates = (0, 0, 0, 0)  # 初始化坐标
        for pt in zip(*loc[::-1]):  # *loc[::-1] 反转 loc 并解包
            found = True
            top_left = pt
            bottom_right = (pt[0] + w, pt[1] + h)
            coordinates = (top_left[0], top_left[1], bottom_right[0], bottom_right[1])

            break

        if not found:
            return False
        else:
            point = generate_normal_point(coordinates[:2][0], coordinates[:2][1], coordinates[2:][0],
                                          coordinates[2:][1])
            tap(point[0], point[1])
            queue.add(self.img_id)
            print(queue)
            return True
    def appeear_on_then_click_area(self, area,large_image,queue):
        if large_image is None:
            return False
        large_image_gray = cv2.cvtColor(large_image, cv2.COLOR_BGR2GRAY)
        template_image_gray = cv2.cvtColor(self.image, cv2.COLOR_BGR2GRAY)
        # 获取小图的宽度和高度
        h, w = self.image.shape[:2]

        # 执行模板匹配
        result = cv2.matchTemplate(large_image_gray, template_image_gray, cv2.TM_CCOEFF_NORMED)

        # 设置匹配阈值
        threshold = 0.8
        # 找到匹配大于阈值的位置
        loc = np.where(result >= threshold)

        found = False
        coordinates = (0, 0, 0, 0)  # 初始化坐标
        for pt in zip(*loc[::-1]):  # *loc[::-1] 反转 loc 并解包
            found = True
            top_left = pt
            bottom_right = (pt[0] + w, pt[1] + h)
            coordinates = (top_left[0], top_left[1], bottom_right[0], bottom_right[1])
            # 绘制矩形标记匹配区域（可选）
            cv2.rectangle(large_image, top_left, bottom_right, (0, 0, 255), 2)
            # 只需第一个匹配结果，找到后即可退出循环
            break

        if not found:
            return False
        else:
            point = generate_normal_point(area[0][0], area[0][1], area[1][0], area[1][1])
            tap(point[0], point[1])
            return True


    def ap_on(self, large_image):
        if large_image is None:
            return False
        # 创建 large_image 的副本，使其可写
        large_image_copy = np.copy(large_image)

        large_image_gray = cv2.cvtColor(large_image_copy, cv2.COLOR_BGR2GRAY)
        template_image_gray = cv2.cvtColor(self.image, cv2.COLOR_BGR2GRAY)
        # 获取小图的宽度和高度
        h, w = self.image.shape[:2]

        # 执行模板匹配
        result = cv2.matchTemplate(large_image_gray, template_image_gray, cv2.TM_CCOEFF_NORMED)

        # 设置匹配阈值
        threshold = 0.8
        # 找到匹配大于阈值的位置
        loc = np.where(result >= threshold)

        found = False
        coordinates = (0, 0, 0, 0)  # 初始化坐标
        for pt in zip(*loc[::-1]):  # *loc[::-1] 反转 loc 并解包
            found = True
            top_left = pt
            bottom_right = (pt[0] + w, pt[1] + h)
            coordinates = (top_left[0], top_left[1], bottom_right[0], bottom_right[1])

            # 在大图片上绘制矩形框
            cv2.rectangle(large_image_copy, top_left, bottom_right, (0, 0, 255), 2)  # 红色框，线条粗细为2

            break  # 找到第一个匹配处就停止

        if not found:
            return False
        else:
            return True
    
    def find_template_no_click(self, large_image, threshold=None):
        """
        在大图片中查找模板，只返回是否找到，不进行点击
        
        参数:
            large_image: 大图片
            threshold: 匹配阈值，如果不指定则根据模板类型自动选择
            
        返回:
            如果找到匹配，返回True
            如果未找到匹配，返回False
        """
        if large_image is None:
            return False
        
        try:
            # 如果没有指定阈值，根据模板类型选择
            if threshold is None:
                # 对4x太鼓和5x太鼓使用更高的阈值
                if '4xtg' in self.path or '5xtg' in self.path or '4x5xtg' in self.path:
                    threshold = 0.85  # 4x和5x太鼓使用更高阈值
                else:
                    threshold = 0.8  # 其他模板使用默认阈值
            
            large_image_gray = cv2.cvtColor(large_image, cv2.COLOR_BGR2GRAY)
            template_image_gray = cv2.cvtColor(self.image, cv2.COLOR_BGR2GRAY)
            
            # 执行模板匹配
            result = cv2.matchTemplate(large_image_gray, template_image_gray, cv2.TM_CCOEFF_NORMED)
            
            # 获取最佳匹配值
            max_val = np.max(result)

            if max_val >= threshold:
                logger.debug(f"模板匹配成功: {self.path}, 匹配度: {max_val:.3f}")
                return True
            else:
                logger.debug(f"模板匹配失败: {self.path}, 最高分={max_val:.3f}, 阈值={threshold}")
                return False
        except Exception as e:
            logger.error(f"find_template_no_click error: {e}")
            return False

