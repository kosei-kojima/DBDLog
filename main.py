import functions_framework

@functions_framework.http
def main(request):
    request_json = request.get_json(silent=True)
    return {"text": "OK"}