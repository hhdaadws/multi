import requests
API_URL_UPDATE = "http://122.51.151.73:8002/accounts/api/alert_shouquan_api/"
api_loacal ="http://122.51.151.73:8000/accounts/api/alert_shouquan_api/"
username = "zhd1042522031"
password =  "zhd3e239faf"
def shi():
    update_data = {
        "admin_code":password,
        "username": username,
        "type": "是"

    }
    response = requests.post(API_URL_UPDATE, json=update_data)
    if response.status_code == 200:
        print("✅ 任务时间更新成功:", response.text)
    else:
        print("❌ 任务时间更新失败:", response.text)
def fou():
    update_data = {
        "admin_code": "123456",
        "username": "18711079144",
        "type": "否"

    }
    response = requests.post(API_URL_UPDATE, json=update_data)
    if response.status_code == 200:
        print("✅ 任务时间更新成功:", response.text)
    else:
        print("❌ 任务时间更新失败:", response.text)
def shi_local():
    update_data = {
        "admin_code":password,
        "username": username,
        "type": "是"

    }
    response = requests.post(api_loacal, json=update_data)
    if response.status_code == 200:
        print("✅ 任务时间更新成功:", response.text)
    else:
        print("❌ 任务时间更新失败:", response.text)
shi()