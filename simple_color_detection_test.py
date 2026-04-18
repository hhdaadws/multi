"""
测试简单颜色识别方法在不同太鼓图像上的效果
"""

import cv2
import numpy as np

def simple_color_detection(image_path):
    """简单的基于颜色的星星检测"""
    print(f"\n测试图像: {image_path}")
    print("-" * 40)
    
    # 读取图像
    image = cv2.imread(image_path)
    if image is None:
        print(f"[ERROR] 无法加载图像: {image_path}")
        return 0
    
    print(f"图像尺寸: {image.shape[1]}x{image.shape[0]}")
    
    # 转换为HSV
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    
    # 定义多个黄色范围
    yellow_ranges = [
        ([22, 120, 120], [32, 255, 255]),  # 标准黄色
        ([20, 100, 100], [35, 255, 255]),  # 宽范围
        ([18, 80, 80], [38, 255, 255]),    # 更宽范围
        ([15, 50, 50], [40, 255, 255]),    # 非常宽的范围
    ]
    
    results_per_range = []
    
    for i, (lower, upper) in enumerate(yellow_ranges):
        # 创建掩码
        mask = cv2.inRange(hsv, np.array(lower), np.array(upper))
        
        # 形态学操作
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        
        # 连通组件分析
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
        
        # 计数有效的星星
        count = 0
        star_info = []
        
        for j in range(1, num_labels):
            area = stats[j, cv2.CC_STAT_AREA]
            width = stats[j, cv2.CC_STAT_WIDTH]
            height = stats[j, cv2.CC_STAT_HEIGHT]
            
            # 过滤条件
            if 5 < area < 500:  # 面积范围
                if width < 50 and height < 50:  # 尺寸限制
                    aspect_ratio = width / height if height > 0 else 0
                    if 0.3 < aspect_ratio < 3.0:  # 长宽比
                        count += 1
                        star_info.append({
                            'position': (int(centroids[j][0]), int(centroids[j][1])),
                            'area': area,
                            'width': width,
                            'height': height
                        })
        
        results_per_range.append(count)
        print(f"  范围{i+1} {lower}-{upper}: 检测到 {count} 个星星")
        
        # 如果检测到星星，显示详细信息
        if star_info and count <= 10:  # 只显示合理数量的详细信息
            for k, star in enumerate(star_info):
                print(f"    星星{k+1}: 位置{star['position']}, 面积{star['area']}")
    
    # 选择最佳结果
    best_count = max(results_per_range) if results_per_range else 0
    
    print(f"\n最终结果: {best_count} 个星星")
    
    # 根据文件名推测
    import os
    filename = os.path.basename(image_path)
    if "3x" in filename:
        expected = 3
    elif "4x5" in filename:
        expected = "4或5"
    elif "4x" in filename:
        expected = 4
    elif "5x" in filename:
        expected = 5
    elif "6x" in filename:
        expected = 6
    else:
        expected = "未知"
    
    print(f"根据文件名预期: {expected} 个星星")
    
    # 判断结果
    if expected != "未知" and expected != "4或5":
        if best_count == expected:
            print("[SUCCESS] 检测结果正确！")
        else:
            print(f"[WARNING] 检测结果({best_count})与预期({expected})不符")
    elif expected == "4或5":
        if best_count in [4, 5]:
            print("[SUCCESS] 检测结果在预期范围内！")
        else:
            print(f"[WARNING] 检测结果({best_count})不在预期范围(4或5)内")
    
    return best_count


def main():
    """主测试函数"""
    print("="*60)
    print("简单颜色检测方法测试")
    print("="*60)
    
    # 测试两个指定的图像
    test_images = [
        "C:/data/jiyang/yys_4x5xtg.png",
        "C:/data/jiyang/yys_6xtg.png"
    ]
    
    results = {}
    
    for image_path in test_images:
        import os
        if os.path.exists(image_path):
            count = simple_color_detection(image_path)
            results[os.path.basename(image_path)] = count
        else:
            print(f"\n[SKIP] 文件不存在: {image_path}")
    
    # 汇总结果
    print("\n" + "="*60)
    print("测试结果汇总")
    print("="*60)
    
    for filename, count in results.items():
        print(f"{filename}: {count} 个星星")
    
    # 测试其他太鼓图像（如果存在）
    print("\n" + "="*60)
    print("额外测试（如果文件存在）")
    print("="*60)
    
    additional_images = [
        "C:/data/jiyang/yys_3xtg.png",
        "C:/data/jiyang/yys_4xtg.png",
        "C:/data/jiyang/yys_5xdy.png",
        "C:/data/jiyang/yys_6xdy.png"
    ]
    
    for image_path in additional_images:
        import os
        if os.path.exists(image_path):
            count = simple_color_detection(image_path)
            results[os.path.basename(image_path)] = count
    
    # 最终汇总
    print("\n" + "="*60)
    print("所有测试结果")
    print("="*60)
    
    for filename, count in sorted(results.items()):
        # 解析文件名中的数字
        if "3x" in filename:
            expected = 3
        elif "4x5" in filename:
            expected = "4或5"
        elif "4x" in filename:
            expected = 4
        elif "5x" in filename:
            expected = 5
        elif "6x" in filename:
            expected = 6
        else:
            expected = "?"
        
        status = ""
        if expected != "?" and expected != "4或5":
            status = " ✓" if count == expected else f" ✗ (期望{expected})"
        elif expected == "4或5":
            status = " ✓" if count in [4, 5] else f" ✗ (期望4或5)"
        
        print(f"  {filename}: {count}个星星{status}")


if __name__ == "__main__":
    main()