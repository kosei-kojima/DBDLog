import functions_framework

@functions_framework.http
def main(request):
    request_json = request.get_json(silent=True)
    if request.method == "GET":
        return {"status": "ok"}

    event = request.get_json(silent=True) or {}
    
    return {
        "hostAppDataAction": {
            "chatDataAction": {
                "createMessageAction": {
                    "message": {
                        "text": "DBD-Log からの返信テスト成功です！"
                    }
                }
            }
        }
    }