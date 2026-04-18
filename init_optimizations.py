"""
优化初始化脚本
在程序启动时加载所有优化模块
"""
import sys
import os
import glob
from module.base.logger_manager import logger


def init_template_cache():
    """初始化模板缓存池"""
    try:
        from module.base.template_cache_pool import get_template_cache_pool
        
        pool = get_template_cache_pool()
        logger.info("=" * 60)
        logger.info("初始化模板缓存池...")
        logger.info("=" * 60)
        
        # 收集所有模板文件
        template_dirs = [
            'C:/data/jiyang/',
            'C:/data/fangka/',
            'C:/data/button/',
        ]
        
        templates = []
        for dir_path in template_dirs:
            if os.path.exists(dir_path):
                png_files = glob.glob(os.path.join(dir_path, '*.png'))
                jpg_files = glob.glob(os.path.join(dir_path, '*.jpg'))
                templates.extend(png_files)
                templates.extend(jpg_files)
                logger.info(f"发现 {len(png_files) + len(jpg_files)} 个模板在 {dir_path}")
        
        # 预加载模板
        if templates:
            logger.info(f"开始预加载 {len(templates)} 个模板...")
            pool.preload_templates(templates[:100])  # 限制预加载前100个
            
            # 显示缓存统计
            stats = pool.get_stats()
            logger.info(f"缓存统计: {stats}")
            logger.info(f"✅ 模板缓存池初始化完成，缓存命中率: {stats['hit_rate']:.1f}%")
        else:
            logger.warning("未发现模板文件")
            
    except Exception as e:
        logger.error(f"模板缓存池初始化失败: {e}")


def init_adb_pool():
    """初始化ADB连接池"""
    try:
        from module.base.method.adb_connection_pool import get_adb_connection_pool
        
        pool = get_adb_connection_pool()
        logger.info("=" * 60)
        logger.info("初始化ADB连接池...")
        logger.info("=" * 60)
        logger.info(f"✅ ADB连接池初始化完成")
        logger.info(f"   批量执行器数量: {len(pool.batch_executors)}")
        logger.info(f"   连接数: {len(pool.connections)}")
        
    except Exception as e:
        logger.error(f"ADB连接池初始化失败: {e}")


def init_global_cache():
    """初始化全局缓存管理器"""
    try:
        from module.base.global_cache_manager import get_global_cache_manager
        
        cache = get_global_cache_manager()
        logger.info("=" * 60)
        logger.info("初始化全局缓存管理器...")
        logger.info("=" * 60)
        
        stats = cache.get_cache_stats()
        logger.info(f"✅ 全局缓存初始化完成")
        logger.info(f"   L1缓存: {stats['cache_sizes']['l1']} 项")
        logger.info(f"   L2缓存: {stats['cache_sizes']['l2']} 项")
        logger.info(f"   L3缓存: {stats['cache_sizes']['l3']} 项")
        logger.info(f"   截图缓存TTL: {cache.config['screenshot_ttl']}ms")
        
    except Exception as e:
        logger.error(f"全局缓存管理器初始化失败: {e}")


def show_optimization_status():
    """显示优化状态"""
    print("\n" + "=" * 60)
    print("🚀 性能优化模块状态")
    print("=" * 60)
    
    optimizations = {
        "模板缓存池": False,
        "ADB连接池": False,
        "全局缓存": False,
        "智能延迟": False,
    }
    
    # 检查模板缓存池
    try:
        from module.base.template_cache_pool import get_template_cache_pool
        pool = get_template_cache_pool()
        optimizations["模板缓存池"] = True
    except:
        pass
    
    # 检查ADB连接池
    try:
        from module.base.method.adb_connection_pool import get_adb_connection_pool
        pool = get_adb_connection_pool()
        optimizations["ADB连接池"] = True
    except:
        pass
    
    # 检查全局缓存
    try:
        from module.base.global_cache_manager import get_global_cache_manager
        cache = get_global_cache_manager()
        optimizations["全局缓存"] = True
    except:
        pass
    
    # 检查智能延迟
    try:
        from module.base.async_wait import smart_wait
        optimizations["智能延迟"] = True
    except:
        pass
    
    # 显示状态
    for name, status in optimizations.items():
        if status:
            print(f"✅ {name}: 已启用")
        else:
            print(f"❌ {name}: 未启用")
    
    enabled = sum(1 for v in optimizations.values() if v)
    total = len(optimizations)
    percent = (enabled / total) * 100
    
    print("\n" + "-" * 60)
    print(f"优化完成度: {enabled}/{total} ({percent:.0f}%)")
    
    if percent == 100:
        print("🎉 所有优化模块已启用！性能达到最佳状态")
    elif percent >= 75:
        print("👍 大部分优化已启用，性能良好")
    elif percent >= 50:
        print("⚠️ 部分优化已启用，建议启用更多优化")
    else:
        print("❗ 优化不足，可能影响性能")
    
    print("=" * 60 + "\n")


def init_all_optimizations():
    """初始化所有优化"""
    logger.info("\n" + "🚀" * 30)
    logger.info("开始初始化性能优化模块...")
    logger.info("🚀" * 30 + "\n")
    
    # 1. 初始化模板缓存
    init_template_cache()
    
    # 2. 初始化ADB连接池
    init_adb_pool()
    
    # 3. 初始化全局缓存
    init_global_cache()
    
    # 4. 显示优化状态
    show_optimization_status()
    
    logger.info("✅ 所有优化模块初始化完成")
    logger.info("提示: 优化模块将在后台自动工作，提升程序性能")


if __name__ == "__main__":
    init_all_optimizations()