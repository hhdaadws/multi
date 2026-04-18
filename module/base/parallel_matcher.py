"""
并行模板匹配器 - 优化模板匹配性能
"""
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional, Tuple, Any


class ParallelTemplateMatcher:
    """并行模板匹配器"""
    
    def __init__(self, max_workers: int = 4):
        """
        初始化并行匹配器
        
        Args:
            max_workers: 最大工作线程数
        """
        self.max_workers = max_workers
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
    
    def match_templates_parallel(self, image, templates: Dict[str, Any], queue) -> Optional[str]:
        """
        并行匹配多个模板
        
        Args:
            image: 截图图像
            templates: 模板字典 {name: template_object}
            queue: 队列对象
            
        Returns:
            匹配到的模板名称，如果没有匹配返回None
        """
        if not templates or image is None:
            return None
        
        # 提交所有匹配任务
        futures = {}
        for name, template in templates.items():
            future = self.executor.submit(template.appeear_on, image, queue)
            futures[future] = name
        
        # 获取第一个匹配结果
        try:
            for future in as_completed(futures, timeout=2.0):
                if future.result():
                    # 取消其他未完成的任务
                    for f in futures:
                        if f != future and not f.done():
                            f.cancel()
                    return futures[future]
        except Exception as e:
            print(f"并行匹配出错: {e}")
        
        return None
    
    def match_with_priority(self, image, priority_templates: List[Dict[str, Any]], queue) -> Tuple[Optional[str], Optional[str]]:
        """
        按优先级并行匹配模板组
        
        Args:
            image: 截图图像
            priority_templates: 优先级模板组列表
            queue: 队列对象
            
        Returns:
            (匹配的模板名, 匹配的组名)
        """
        for i, template_group in enumerate(priority_templates):
            group_name = template_group.get('group_name', f'group_{i}')
            templates = template_group.get('templates', {})
            
            result = self.match_templates_parallel(image, templates, queue)
            if result:
                return result, group_name
        
        return None, None
    
    def match_specific_buttons(self, image, queue) -> Optional[str]:
        """
        匹配常见按钮（优化的快捷方法）
        
        Args:
            image: 截图图像 
            queue: 队列对象
            
        Returns:
            匹配到的按钮名称
        """
        # 导入常用模板
        try:
            from module.jiyang.asserts import jihao, jixu, jiachengif, shixiao, quxiao
            
            common_templates = {
                'jihao': jihao,
                'jixu': jixu,
                'jiachengif': jiachengif, 
                'shixiao': shixiao,
                'quxiao': quxiao
            }
            
            return self.match_templates_parallel(image, common_templates, queue)
        except ImportError as e:
            print(f"导入模板失败: {e}")
            return None
    
    def cleanup(self):
        """清理资源"""
        self.executor.shutdown(wait=False)


# 全局并行匹配器实例
parallel_matcher = ParallelTemplateMatcher()


def quick_match_common_buttons(image, queue) -> Optional[str]:
    """快速匹配常见按钮的便捷函数"""
    return parallel_matcher.match_specific_buttons(image, queue)