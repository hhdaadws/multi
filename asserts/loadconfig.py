import json


def load_ini(file_path):
    config_dict = {}

    # 打开文件并逐行读取
    with open(file_path, 'r', encoding='utf-8') as file:
        for line in file:
            # 去掉空行和注释行
            line = line.strip()
            if not line or line.startswith("#"):
                continue

            # 分割键值对
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip().strip("'").strip('"')  # 去掉可能存在的引号

            # 将键值对存入字典
            config_dict[key] = value

    return config_dict

def loadConfig():
    """
    :return: config_data
    """
    with open('C:/data/config/data.json', 'r', encoding='utf-8') as file:
        data = json.load(file)
        return data