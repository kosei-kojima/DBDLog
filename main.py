import logging
from typing import Any, Optional
import cards
import functions_framework
from google.cloud import firestore

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.propagate = False


def extract_user_id(event: dict[str, Any]) -> Optional[str]:
    chat_event = event.get("chat") or {}
    user = (
        chat_event.get("user")
        or (chat_event.get("buttonClickedPayload") or {}).get("user")
        or (chat_event.get("addedToSpacePayload") or {}).get("user")
        or (chat_event.get("messagePayload") or {}).get("user")
        or event.get("user")
        or {}
    )
    return user.get("name")

def _text_input_value(form_inputs: dict[str, Any], legacy_inputs: dict[str, Any], name: str) -> str:
    values = (
        ((form_inputs.get(name) or {}).get("stringInputs") or {}).get("value")
        or []
    )
    if not values:
        legacy_value = legacy_inputs.get(name, "")
        values = legacy_value if isinstance(legacy_value, list) else [legacy_value]
    return values[0] if values and isinstance(values[0], str) else ""

def extract_setting_values(event: dict[str, Any]) -> dict[str, str]:
    common_event = event.get("commonEventObject") or {}
    legacy_common = event.get("common") or {}
    form_inputs = (
        common_event.get("formInputs")
        or legacy_common.get("formInputs")
        or event.get("formInputs")
        or {}
    )
    legacy_inputs = event.get("formInput") or {}

    return {
        name: _text_input_value(form_inputs, legacy_inputs, name)
        for name in ("user_name", "to_email")
    }

def is_save_setting_click(event: dict[str, Any]) -> bool:
    chat_event = event.get("chat") or {}
    is_click = (
        event.get("type") == "CARD_CLICKED"
        or "buttonClickedPayload" in chat_event
    )
    action = event.get("action") or {}
    common_event = event.get("commonEventObject") or {}
    parameters = common_event.get("parameters") or {}
    action_name = (
        parameters.get("action")
        or common_event.get("invokedFunction")
        or action.get("actionMethodName")
    )
    return is_click and action_name == "save_setting"


def _message_response(event: dict[str, Any], text: str) -> dict[str, Any]:
    message = {"text": text}
    if "commonEventObject" not in event and "chat" not in event:
        return message
    return {
        "hostAppDataAction": {
            "chatDataAction": {"createMessageAction": {"message": message}}
        }
    }


def _silent_card_response(event: dict[str, Any]) -> dict[str, Any]:
    chat_event = event.get("chat") or {}
    button_payload = chat_event.get("buttonClickedPayload") or {}
    message = button_payload.get("message")
    if not isinstance(message, dict):
        logger.error(
            "save_setting event has no clicked message; chat_fields=%s button_payload_fields=%s",
            sorted(chat_event),
            sorted(button_payload),
        )
        return {}
    if not isinstance(message.get("name"), str) or not message["name"]:
        logger.error(
            "save_setting clicked message has no resource name; message_fields=%s",
            sorted(message),
        )
        return {}
    message_update = {"name": message["name"]}
    for field in ("text", "cards", "cardsV2", "fallbackText"):
        if field in message:
            message_update[field] = message[field]
    logger.info(
        "save_setting response action=updateMessageAction message_fields=%s",
        sorted(message_update),
    )
    return {
        "hostAppDataAction": {
            "chatDataAction": {
                "updateMessageAction": {"message": message_update}
            }
        }
    }


def handle_save_setting(event: dict[str, Any]) -> dict[str, Any]:
    user_id = extract_user_id(event)
    common_event = event.get("commonEventObject") or {}
    chat_event = event.get("chat") or {}
    button_payload = chat_event.get("buttonClickedPayload") or {}
    clicked_message = button_payload.get("message")
    logger.info(
        "save_setting event shape top_level_fields=%s common_event_fields=%s chat_fields=%s button_payload_fields=%s message_fields=%s form_input_fields=%s user_id_present=%s",
        sorted(event),
        sorted(common_event),
        sorted(chat_event),
        sorted(button_payload),
        sorted(clicked_message) if isinstance(clicked_message, dict) else [],
        sorted(common_event.get("formInputs") or {}),
        bool(user_id),
    )
    if not user_id:
        return _message_response(event, "ユーザー情報を取得できないため、保存できませんでした。")

    setting_info = extract_setting_values(event)
    document_id = user_id.rsplit("/", 1)[-1]
    db = firestore.Client(database="dbd-log-setting-data")
    db.collection("setting-data").document(document_id).set({
        "user_name": setting_info["user_name"],
        "to_email": setting_info["to_email"],
    }, merge=True)
    logger.info("save_setting Firestore write completed")
    return _silent_card_response(event)

@functions_framework.http
def main(request):
    if request.method == "GET":
        return {"status": "ok"}

    event = request.get_json(silent=True) or {}
    chat_event = event.get("chat") or {}
    if is_save_setting_click(event):
        return handle_save_setting(event)

    if "addedToSpacePayload" in chat_event or event.get("type") == "ADDED_TO_SPACE":
        added_payload = chat_event.get("addedToSpacePayload") or {}
        spaces = (
            chat_event.get("space"),
            added_payload.get("space"),
            event.get("space"),
        )
        if any(
            (space or {}).get(field) in {"DM", "DIRECT_MESSAGE"}
            for space in spaces
            for field in ("type", "spaceType")
        ):
            return cards.setting_card()

    return {}