import functions_framework
import cards

@functions_framework.http
def main(request):
    if request.method == "GET":
        return {"status": "ok"}

    event = request.get_json(silent=True) or {}
    chat_event = event.get("chat", {})
    
    if "addedToSpacePayload" in chat_event or event.get("type") == "ADDED_TO_SPACE":
        added_payload = chat_event.get("addedToSpacePayload") or {}
        spaces = (
            chat_event.get("space", {}),
            added_payload.get("space", {}),
            event.get("space", {}),
        )
        if any(
            space.get(space_type_field) in {"DM", "DIRECT_MESSAGE"}
            for space in spaces
            for space_type_field in ("type", "spaceType")
        ):
            return cards.setting_card()

    return {}