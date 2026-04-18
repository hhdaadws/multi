import time
from functools import wraps


def timeit_decorator(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        start_time = time.time()  # 记录开始时间
        result = func(*args, **kwargs)
        end_time = time.time()  # 记录结束时间
        execution_time = end_time - start_time
        # print(f"运行时间为 {execution_time:.4f} 秒")
        return result

    return wrapper
