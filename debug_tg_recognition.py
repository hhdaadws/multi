"""
调试脚本：分析4x/5x太鼓模板匹配和LAB颜色分类
用法: python debug_tg_recognition.py [截图路径]
"""
import sys
import cv2
import numpy as np


def weighted_lab_score(image_lab, template_lab):
    """LAB加权匹配: 0.2*L + 0.4*A + 0.4*B"""
    scores = []
    for i in range(3):
        r = cv2.matchTemplate(image_lab[:, :, i], template_lab[:, :, i], cv2.TM_CCOEFF_NORMED)
        _, max_val, _, _ = cv2.minMaxLoc(r)
        scores.append(max_val)
    return 0.2 * scores[0] + 0.4 * scores[1] + 0.4 * scores[2], scores


def main():
    screenshot_path = sys.argv[1] if len(sys.argv) > 1 else "MuMu-20260309-094400-301.png"

    img = cv2.imread(screenshot_path)
    if img is None:
        print(f"无法加载截图: {screenshot_path}")
        return

    t5 = cv2.imread("C:/data/jiyang/jy_5xtg.png")
    t4 = cv2.imread("C:/data/jiyang/jy_4xtg.png")
    t45 = cv2.imread("C:/data/jiyang/yys_4x5xtg.png")

    if t5 is None or t4 is None:
        print("无法加载模板图像")
        return

    # 处理4通道截图
    if len(img.shape) == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    print(f"截图: {screenshot_path} ({img.shape})")
    print(f"jy_5xtg: {t5.shape}, jy_4xtg: {t4.shape}")
    print()

    # === 灰度匹配 ===
    print("=" * 60)
    print("阶段1：灰度模板匹配（检测阶段）")
    print("=" * 60)

    templates = {"jy_5xtg": t5, "jy_4xtg": t4}
    if t45 is not None:
        templates["yys_4x5xtg"] = t45

    thresholds = [0.80, 0.85, 0.90, 0.95]

    for name, tpl in templates.items():
        g = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
        r = cv2.matchTemplate(gray, g, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(r)

        pass_marks = " ".join(
            f"{t}:{'Y' if max_val >= t else 'N'}" for t in thresholds
        )
        print(f"  {name:15s}  score={max_val:.4f}  loc={max_loc}  {pass_marks}")

    # === LAB颜色分类 ===
    print()
    print("=" * 60)
    print("阶段2：LAB加权匹配（分类阶段）")
    print("=" * 60)

    img_lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    t5_lab = cv2.cvtColor(t5, cv2.COLOR_BGR2LAB)
    t4_lab = cv2.cvtColor(t4, cv2.COLOR_BGR2LAB)

    score_5x, ch_5x = weighted_lab_score(img_lab, t5_lab)
    score_4x, ch_4x = weighted_lab_score(img_lab, t4_lab)

    ch_names = ["L(brightness)", "A(green-red)", "B(blue-yellow)"]
    print(f"  {'channel':16s}  {'5xtg':>8s}  {'4xtg':>8s}  {'diff':>8s}")
    print(f"  {'-'*50}")
    for i in range(3):
        d = ch_5x[i] - ch_4x[i]
        w = "<- 5x" if d > 0 else "<- 4x"
        print(f"  {ch_names[i]:16s}  {ch_5x[i]:8.4f}  {ch_4x[i]:8.4f}  {d:+8.4f}  {w}")

    diff_total = score_5x - score_4x
    winner = "5x太鼓" if score_5x >= score_4x else "4x太鼓"
    print(f"  {'-'*50}")
    print(f"  {'LAB weighted':16s}  {score_5x:8.4f}  {score_4x:8.4f}  {diff_total:+8.4f}  <- {winner}")

    print()
    print(f"分类结果: {winner}")
    print()

    # === 保存标注图 ===
    g5 = cv2.cvtColor(t5, cv2.COLOR_BGR2GRAY)
    r5 = cv2.matchTemplate(gray, g5, cv2.TM_CCOEFF_NORMED)
    _, _, _, loc5 = cv2.minMaxLoc(r5)
    h5, w5 = t5.shape[:2]

    result_img = img.copy()
    cv2.rectangle(result_img, loc5, (loc5[0] + w5, loc5[1] + h5), (0, 255, 0), 2)
    label = f"{winner} (5x:{score_5x:.3f} 4x:{score_4x:.3f})"
    cv2.putText(result_img, label, (loc5[0], loc5[1] - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1)
    cv2.imwrite("debug_result.png", result_img)
    print("标注图已保存: debug_result.png")


if __name__ == "__main__":
    main()
