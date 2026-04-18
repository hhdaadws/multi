"""
颜色敏感的模板匹配验证模块
使用LAB颜色空间进行精确的颜色匹配
专门用于验证5x太鼓等需要颜色区分的目标
"""
import cv2
import numpy as np
from module.base.logger_manager import logger


def verify_5x_taiko_lab(image, template_path="C:/data/jiyang/sure_5xtg.png", threshold=0.89):
    """
    使用LAB颜色空间验证是否为真正的5x太鼓
    
    Args:
        image: 要验证的图像（弹窗界面截图）
        template_path: 模板图像路径（sure_5xtg.png - 999999图标）
        threshold: 匹配阈值，默认0.89
    
    Returns:
        tuple: (是否匹配, 匹配得分, 匹配位置)
    """
    try:
        template = cv2.imread(template_path)
        if template is None:
            logger.error(f"无法读取5x太鼓验证模板: {template_path}")
            return False, 0, None
        
        # 确保图像格式正确
        if len(image.shape) == 2:  # 灰度图
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        
        # 转换到LAB颜色空间
        # L: 亮度(0-100)，A: 绿色到红色(-128到127)，B: 蓝色到黄色(-128到127)
        image_lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        template_lab = cv2.cvtColor(template, cv2.COLOR_BGR2LAB)
        
        # 分离通道
        l_img, a_img, b_img = cv2.split(image_lab)
        l_tpl, a_tpl, b_tpl = cv2.split(template_lab)
        
        # 对每个通道进行模板匹配
        result_l = cv2.matchTemplate(l_img, l_tpl, cv2.TM_CCOEFF_NORMED)
        result_a = cv2.matchTemplate(a_img, a_tpl, cv2.TM_CCOEFF_NORMED)
        result_b = cv2.matchTemplate(b_img, b_tpl, cv2.TM_CCOEFF_NORMED)
        
        # 组合结果：颜色通道（A和B）权重更高，因为主要区分颜色
        # L通道权重较低，因为亮度可能因环境而异
        combined_result = 0.2 * result_l + 0.4 * result_a + 0.4 * result_b
        
        # 找到最佳匹配位置
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(combined_result)
        
        # 进一步验证：检查匹配区域的颜色差异
        h, w = template_lab.shape[:2]
        if max_loc[1] + h <= image_lab.shape[0] and max_loc[0] + w <= image_lab.shape[1]:
            matched_region_lab = image_lab[max_loc[1]:max_loc[1]+h, max_loc[0]:max_loc[0]+w]
            
            # 计算颜色差异（主要关注A和B通道）
            a_diff = np.mean(np.abs(matched_region_lab[:,:,1].astype(float) - template_lab[:,:,1].astype(float)))
            b_diff = np.mean(np.abs(matched_region_lab[:,:,2].astype(float) - template_lab[:,:,2].astype(float)))
            l_diff = np.mean(np.abs(matched_region_lab[:,:,0].astype(float) - template_lab[:,:,0].astype(float)))
            
            # 计算总体颜色差异（欧氏距离）
            color_diff = np.sqrt(a_diff**2 + b_diff**2)
            
            logger.debug(f"LAB颜色差异 - L:{l_diff:.2f}, A:{a_diff:.2f}, B:{b_diff:.2f}, 总体:{color_diff:.2f}")
            
            # 根据颜色差异调整最终得分
            if color_diff < 8:  # 颜色非常相似
                final_score = max_val
                logger.debug(f"颜色非常相似，保持原分数: {final_score:.4f}")
            elif color_diff < 12:  # 颜色有些差异
                final_score = max_val * 0.85
                logger.debug(f"颜色略有差异，降低分数: {final_score:.4f}")
            else:  # 颜色差异明显
                final_score = max_val * 0.3
                logger.debug(f"颜色差异明显，大幅降低分数: {final_score:.4f}")
            
            # 判断是否匹配
            is_match = final_score >= threshold
            
            if is_match:
                logger.info(f"LAB验证通过: 得分={final_score:.4f} >= 阈值={threshold}")
            else:
                logger.info(f"LAB验证失败: 得分={final_score:.4f} < 阈值={threshold}")
            
            return is_match, final_score, max_loc
        else:
            logger.warning(f"匹配位置超出图像边界: max_loc={max_loc}, image_shape={image.shape}")
            return False, max_val, max_loc
            
    except Exception as e:
        logger.error(f"LAB颜色验证出错: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return False, 0, None


def _weighted_lab_match(image_lab, template_lab):
    """
    LAB加权模板匹配: 0.2*L + 0.4*A + 0.4*B

    颜色通道(A/B)权重更高，亮度通道(L)权重较低，
    因为4x和5x太鼓的区别主要在颜色而非亮度。

    Returns:
        float: 加权匹配分数
    """
    l_img, a_img, b_img = cv2.split(image_lab)
    l_tpl, a_tpl, b_tpl = cv2.split(template_lab)

    result_l = cv2.matchTemplate(l_img, l_tpl, cv2.TM_CCOEFF_NORMED)
    result_a = cv2.matchTemplate(a_img, a_tpl, cv2.TM_CCOEFF_NORMED)
    result_b = cv2.matchTemplate(b_img, b_tpl, cv2.TM_CCOEFF_NORMED)

    _, max_l, _, _ = cv2.minMaxLoc(result_l)
    _, max_a, _, _ = cv2.minMaxLoc(result_a)
    _, max_b, _, _ = cv2.minMaxLoc(result_b)

    return 0.2 * max_l + 0.4 * max_a + 0.4 * max_b


def classify_4x_or_5x_taiko(color_image, position, template_h, template_w):
    """
    用LAB加权匹配区分4x和5x太鼓

    灰度匹配无法区分4x和5x（甚至4x分数更高），
    但LAB颜色空间中B通道(蓝-黄)差异显著，加权后能正确分类。

    Args:
        color_image: 原始彩色截图(BGR)
        position: 灰度匹配到的位置 (x, y)
        template_h: 匹配区域高度
        template_w: 匹配区域宽度

    Returns:
        str: "5x太鼓" 或 "4x太鼓"
    """
    from module.jiyang.asserts import jy_5xtg, jy_4xtg

    try:
        if jy_5xtg.image is None or jy_4xtg.image is None:
            logger.warning("4x/5x太鼓模板未加载，默认返回4x太鼓")
            return "4x太鼓"

        # 从彩色截图裁剪匹配区域（稍微扩大以容纳两个不同尺寸的模板）
        x, y = position
        max_h = max(jy_5xtg.image.shape[0], jy_4xtg.image.shape[0])
        max_w = max(jy_5xtg.image.shape[1], jy_4xtg.image.shape[1])

        # 确保不超出图像边界
        crop_h = min(max_h + 4, color_image.shape[0] - y)
        crop_w = min(max_w + 4, color_image.shape[1] - x)

        if crop_h < max_h or crop_w < max_w:
            logger.warning(f"裁剪区域不足，默认返回4x太鼓")
            return "4x太鼓"

        crop = color_image[y:y + crop_h, x:x + crop_w]

        # 转LAB
        crop_lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
        t5_lab = cv2.cvtColor(jy_5xtg.image, cv2.COLOR_BGR2LAB)
        t4_lab = cv2.cvtColor(jy_4xtg.image, cv2.COLOR_BGR2LAB)

        # LAB加权匹配
        score_5x = _weighted_lab_match(crop_lab, t5_lab)
        score_4x = _weighted_lab_match(crop_lab, t4_lab)

        result = "5x太鼓" if score_5x >= score_4x else "4x太鼓"
        logger.info(f"LAB颜色分类: 5x={score_5x:.4f} 4x={score_4x:.4f} -> {result}")
        return result

    except Exception as e:
        logger.error(f"LAB颜色分类出错: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return "4x太鼓"


def find_all_5x_taiko_positions(image):
    """
    在图像中找到所有可能的5x太鼓位置（基于形状）
    
    Args:
        image: 要搜索的图像
    
    Returns:
        list: 所有可能的5x太鼓位置列表 [(x, y), ...]
    """
    from module.jiyang.asserts import tg4x5x
    
    positions = []
    
    try:
        if tg4x5x.image is None:
            logger.error("5x太鼓模板未加载")
            return positions
        
        # 转换为灰度图进行初步匹配（基于形状）
        gray_img = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gray_tpl = cv2.cvtColor(tg4x5x.image, cv2.COLOR_BGR2GRAY)
        
        # 使用较低的阈值来找到所有可能的位置
        result = cv2.matchTemplate(gray_img, gray_tpl, cv2.TM_CCOEFF_NORMED)
        
        # 设置较低的阈值，确保找到所有可能的5x太鼓
        threshold = 0.7
        
        # 找到所有超过阈值的位置
        locations = np.where(result >= threshold)
        
        # 获取模板尺寸
        h, w = gray_tpl.shape
        
        # 转换为坐标列表并去重（合并相近的位置）
        raw_positions = []
        for pt in zip(*locations[::-1]):
            raw_positions.append(pt)
        
        # 去重：合并距离很近的位置
        if raw_positions:
            positions = []
            for pos in raw_positions:
                # 检查是否与已有位置太近
                is_duplicate = False
                for existing_pos in positions:
                    if abs(pos[0] - existing_pos[0]) < 30 and abs(pos[1] - existing_pos[1]) < 30:
                        is_duplicate = True
                        break
                
                if not is_duplicate:
                    # 计算点击位置（模板中心）
                    click_x = pos[0] + w // 2
                    click_y = pos[1] + h // 2
                    positions.append((click_x, click_y))
        
        logger.info(f"找到 {len(positions)} 个可能的5x太鼓位置")
        
    except Exception as e:
        logger.error(f"查找5x太鼓位置出错: {e}")
    
    return positions


def verify_5x_taiko_at_position(image, position, template_path="C:/data/jiyang/sure_5xtg.png", threshold=0.89):
    """
    验证指定位置的5x太鼓是否为真
    点击指定位置后调用此函数验证弹窗
    
    Args:
        image: 点击后的弹窗截图
        position: 原始点击位置（用于日志）
        template_path: 验证模板路径
        threshold: 验证阈值
    
    Returns:
        bool: 是否为真正的5x太鼓
    """
    is_match, score, _ = verify_5x_taiko_lab(image, template_path, threshold)
    
    if is_match:
        logger.info(f"位置 {position} 的5x太鼓验证通过 (LAB得分: {score:.4f})")
    else:
        logger.warning(f"位置 {position} 的5x太鼓验证失败 (LAB得分: {score:.4f})")
    
    return is_match