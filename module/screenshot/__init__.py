"""
截图优化模块
"""

from .screenshot_manager_simple import SimpleScreenshotManager, get_screenshot_manager
from .nemu_ipc_wrapper import get_nemu_ipc_wrapper
from .multi_instance_manager import MultiInstanceScreenshotManager, get_multi_instance_manager

try:
    from .template_manager import TemplateManager, get_template_manager, TemplateCategory, TemplateScene
    from .match_optimizer import MatchOptimizer, get_match_optimizer
    from .performance_monitor import PerformanceMonitor, get_performance_monitor
    HAS_ADVANCED_MODULES = True
except ImportError:
    HAS_ADVANCED_MODULES = False

__all__ = [
    'SimpleScreenshotManager',
    'get_screenshot_manager',
    'get_nemu_ipc_wrapper',
    'MultiInstanceScreenshotManager',
    'get_multi_instance_manager'
]

if HAS_ADVANCED_MODULES:
    __all__.extend([
        'TemplateManager', 
        'get_template_manager',
        'TemplateCategory',
        'TemplateScene',
        'MatchOptimizer',
        'get_match_optimizer',
        'PerformanceMonitor',
        'get_performance_monitor'
    ])