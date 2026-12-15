import functions_framework
import cards

@functions_framework.http
def main(request):
    request_json = request.get_json(silent=True)
    if request.method == "GET":
        return {"status": "ok"}

    event = request.get_json(silent=True) or {}
    chat_event = event.get("chat", {})
    
    if "addedToSpacePayload" in chat_event or event.get("type") == "ADDED_TO_SPACE":
        space_type = chat_event.get("space", {}).get("type") or event.get("space", {}).get("type")
        if space_type == "DIRECT_MESSAGE":
            return cards.setting_card()

    return {}