import cv2
import numpy as np


def split_vertical_boxes(image):
    # 初始化参数
    x_start = 230
    y_start = 130
    width = 302
    height = 75

    # 用于存储截取的图片和对应的坐标
    images = []
    positions = []

    for i in range(4):
        # 计算每个小图片的左上角和右下角坐标
        left = x_start
        top = y_start + i * height
        right = left + width
        bottom = top + height

        # 截取图片 (OpenCV 使用numpy数组切片)
        cropped_image = image[top:bottom, left:right]
        images.append(cropped_image)  # 存储图片
        positions.append((left, top, right, bottom))  # 存储坐标为四元组格式 (left, top, right, bottom)

        # 使用 OpenCV 显示截取的小图片
        # cv2.imshow(f'Cropped Image {i + 1}', cropped_image)
        # cv2.waitKey(0)  # 按任意键关闭当前窗口
        # cv2.destroyAllWindows()

    return images, positions



