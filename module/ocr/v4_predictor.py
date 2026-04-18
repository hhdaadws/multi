"""
直接使用Paddle预测器加载v4模型，完全避开PaddleOCR的自动下载
"""
import os
import cv2
import numpy as np
import paddle.inference as paddle_infer
from PIL import Image

class V4TimePredictor:
    def __init__(self, model_dir='C:/data/ocr_model/v4'):
        """
        初始化v4时间识别预测器
        
        Args:
            model_dir: 模型文件目录
        """
        self.model_dir = model_dir
        self.predictor = None
        self.input_names = None
        self.output_names = None
        self._init_predictor()
    
    def _init_predictor(self):
        """初始化预测器"""
        model_file = os.path.join(self.model_dir, 'inference.json')
        params_file = os.path.join(self.model_dir, 'inference.pdiparams')
        
        if not os.path.exists(model_file) or not os.path.exists(params_file):
            raise FileNotFoundError(f"模型文件不存在: {model_file} 或 {params_file}")
        
        # 创建配置
        config = paddle_infer.Config(model_file, params_file)
        
        # 启用CPU优化
        config.enable_mkldnn()
        # config.enable_memory_optim()  # 注释掉这行避免错误
        
        # 禁用GPU（如果需要GPU可以启用）
        config.disable_gpu()
        
        # 创建预测器
        self.predictor = paddle_infer.create_predictor(config)
        
        # 获取输入输出名称
        self.input_names = self.predictor.get_input_names()
        self.output_names = self.predictor.get_output_names()
        
        print(f"模型加载成功")
        print(f"输入名称: {self.input_names}")
        print(f"输出名称: {self.output_names}")
    
    def preprocess_image(self, img):
        """预处理图像"""
        if isinstance(img, str):
            # 如果是路径，读取图像
            img = Image.open(img)
            img = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        elif isinstance(img, Image.Image):
            # PIL图像转OpenCV格式
            img = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        
        # 确保是3通道BGR图像（模型期望3通道输入）
        if len(img.shape) == 2:
            # 如果是灰度图，转换为3通道
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        elif len(img.shape) == 3 and img.shape[2] == 4:
            # 如果是RGBA，转换为BGR
            img = cv2.cvtColor(img, cv2.COLOR_RGBA2BGR)
        
        # 归一化到0-1
        img = img.astype(np.float32) / 255.0
        
        # 调整尺寸（根据你的模型输入要求）
        # 通常OCR模型需要固定高度，宽度可变
        h, w, c = img.shape
        target_h = 32  # 常见的OCR模型高度
        target_w = int(w * target_h / h)
        
        img = cv2.resize(img, (target_w, target_h))
        
        # 转换通道顺序从BGR到RGB（如果模型需要RGB）
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        
        # 转换维度顺序 [H, W, C] -> [C, H, W]
        img = np.transpose(img, (2, 0, 1))
        
        # 扩展batch维度 [1, C, H, W]
        img = img[np.newaxis, :, :, :]
        
        print(f"预处理后图像形状: {img.shape}")
        return img
    
    def predict(self, img):
        """预测文本"""
        try:
            # 预处理
            processed_img = self.preprocess_image(img)
            
            # 设置输入
            input_tensor = self.predictor.get_input_handle(self.input_names[0])
            input_tensor.reshape(processed_img.shape)
            input_tensor.copy_from_cpu(processed_img)
            
            # 运行预测
            self.predictor.run()
            
            # 获取输出
            output_tensor = self.predictor.get_output_handle(self.output_names[0])
            output_data = output_tensor.copy_to_cpu()
            
            # 解码结果（简单的argmax解码）
            result_text = self._decode_result(output_data)
            
            return result_text
            
        except Exception as e:
            print(f"预测失败: {e}")
            return None
    
    def _get_character_dict(self):
        """从ppocr_keys_v1.txt文件加载完整字符字典"""
        dict_file = os.path.join(self.model_dir, 'ppocr_keys_v1.txt')
        
        if not os.path.exists(dict_file):
            print(f"字典文件不存在: {dict_file}")
            # 降级到简化字典
            return self._get_simple_time_dict()
        
        try:
            with open(dict_file, 'r', encoding='utf-8') as f:
                chars = ['']  # CTC空白符 (索引0)
                for line in f:
                    chars.append(line.strip())
            
            print(f"从文件加载字符字典，大小: {len(chars)}")
            return chars
            
        except Exception as e:
            print(f"加载字典文件失败: {e}")
            return self._get_simple_time_dict()
    
    def _get_simple_time_dict(self):
        """简化的时间识别字符字典"""
        chars = ['']  # CTC空白符 (索引0)
        
        # 扩展到18385个字符以匹配模型输出
        for i in range(18384):
            if i < 10:
                chars.append(str(i))  # 数字0-9
            elif i == 10:
                chars.append(':')  # 冒号
            elif i == 11:
                chars.append('：')  # 中文冒号
            elif i == 12:
                chars.append('-')  # 短横线
            elif i == 13:
                chars.append('.')  # 点
            elif i == 14:
                chars.append(' ')  # 空格
            else:
                chars.append(chr(32 + (i % 95)))  # 可打印ASCII字符循环
        
        print(f"使用简化时间识别字符字典，大小: {len(chars)}")
        return chars
    
    def _decode_result(self, output_data):
        """解码预测结果 - 使用完整字符字典，支持中文识别"""
        print(f"输出数据形状: {output_data.shape}")
        print(f"输出数据类型: {output_data.dtype}")
        
        # 获取字符字典
        char_dict = self._get_character_dict()
        
        try:
            if len(output_data.shape) == 3:
                # 输出形状 [batch, seq_len, vocab_size]
                batch_size, seq_len, vocab_size = output_data.shape
                print(f"批次大小: {batch_size}, 序列长度: {seq_len}, 词汇表大小: {vocab_size}")
                
                # 取最大概率的字符索引
                indices = np.argmax(output_data[0], axis=-1)
                print(f"预测索引序列: {indices}")
                
                # 获取概率最大值
                max_probs = np.max(output_data[0], axis=-1)
                print(f"最大概率序列: {max_probs}")
                
                # 过滤掉低置信度的预测
                filtered_indices = []
                for i, (idx, prob) in enumerate(zip(indices, max_probs)):
                    if prob > 0.1:  # 阈值可调
                        filtered_indices.append(idx)
                        print(f"位置 {i}: 索引 {idx}, 概率 {prob:.3f}")
                
                # CTC去重复
                final_indices = []
                prev_idx = -1
                for idx in filtered_indices:
                    if idx != prev_idx and idx != 0:  # 假设0是空白符
                        final_indices.append(idx)
                    prev_idx = idx
                
                print(f"最终索引序列: {final_indices}")
                
                # 将索引转换为字符
                result_text = ""
                for idx in final_indices:
                    # 直接使用索引访问字符字典
                    if 0 <= idx < len(char_dict):
                        result_text += char_dict[idx]
                        print(f"索引 {idx} -> 字符 '{char_dict[idx]}'")
                    else:
                        print(f"索引 {idx} 超出字典范围 (字典大小: {len(char_dict)})")
                
                print(f"最终识别文本: '{result_text}'")
                return result_text
                
            elif len(output_data.shape) == 2:
                # 输出形状 [seq_len, vocab_size] 
                seq_len, vocab_size = output_data.shape
                print(f"序列长度: {seq_len}, 词汇表大小: {vocab_size}")
                
                # 取最大概率的字符索引
                indices = np.argmax(output_data, axis=-1)
                print(f"预测索引序列: {indices}")
                
                # 获取概率最大值
                max_probs = np.max(output_data, axis=-1)
                print(f"最大概率序列: {max_probs}")
                
                # 过滤掉低置信度的预测
                filtered_indices = []
                for i, (idx, prob) in enumerate(zip(indices, max_probs)):
                    if prob > 0.1:
                        filtered_indices.append(idx)
                        print(f"位置 {i}: 索引 {idx}, 概率 {prob:.3f}")
                
                # CTC去重复
                final_indices = []
                prev_idx = -1
                for idx in filtered_indices:
                    if idx != prev_idx and idx != 0:  # 假设0是空白符
                        final_indices.append(idx)
                    prev_idx = idx
                
                print(f"最终索引序列: {final_indices}")
                
                # 将索引转换为字符
                result_text = ""
                for idx in final_indices:
                    # 直接使用索引访问字符字典
                    if 0 <= idx < len(char_dict):
                        result_text += char_dict[idx]
                        print(f"索引 {idx} -> 字符 '{char_dict[idx]}'")
                    else:
                        print(f"索引 {idx} 超出字典范围 (字典大小: {len(char_dict)})")
                
                print(f"最终识别文本: '{result_text}'")
                return result_text
                
            else:
                print(f"未知的输出形状: {output_data.shape}")
                return None
                
        except Exception as e:
            print(f"解码失败: {e}")
            print(f"输出数据统计:")
            print(f"  最小值: {np.min(output_data)}")
            print(f"  最大值: {np.max(output_data)}")
            print(f"  平均值: {np.mean(output_data)}")
            return None

# 全局预测器实例
_v4_predictor = None

def get_v4_predictor():
    """获取v4预测器实例"""
    global _v4_predictor
    if _v4_predictor is None:
        _v4_predictor = V4TimePredictor()
    return _v4_predictor

def v4_time_ocr(img):
    """使用v4模型进行时间OCR"""
    try:
        predictor = get_v4_predictor()
        result = predictor.predict(img)
        print(f"v4模型识别结果: {result}")
        return result
    except Exception as e:
        print(f"v4 OCR失败: {e}")
        return None

def reset_v4_predictor():
    """重置v4预测器实例，用于应用配置更改"""
    global _v4_predictor
    _v4_predictor = None
    print("v4预测器实例已重置")