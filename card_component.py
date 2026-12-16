from typing import Any, Optional

CLOUD_RUN_URL = "https://dbd-log-kncmmn6wjq-an.a.run.app"
DEFAULT_BLUE = {"red": 0.102, "green": 0.451, "blue": 0.910, "alpha": 1.0}

def create_card(card_id: str, header: dict[str, Any], sections: list[dict[str, Any]], card_actions: Optional[list[dict[str, Any]]] = None, is_update: bool = False, message_name: Optional[str] = None,) -> dict[str, Any]:
    if is_update and not message_name:
        raise ValueError("message_nameは更新では必須項目です")
    if not is_update and message_name is not None:
        raise ValueError("message_nameは更新でのみ必須項目です")

    message: dict[str, Any] = {
        "cardsV2": [
            {
                "cardId": card_id,
                "card": {
                    "header": header,
                    "sections": sections,
                },
            }
        ]
    }
    if card_actions is not None:
        message["cardsV2"][0]["card"]["cardActions"] = card_actions
    if message_name:
        message["name"] = message_name

    action_key = "updateMessageAction" if is_update else "createMessageAction"
    return {
        "hostAppDataAction": {
            "chatDataAction": {
                action_key: {"message": message},
            }
        }
    }

def header( title: str, subtitle: str = "", image_url: str = "",) -> dict[str, Any]:
    result = {
        "title": title,
        "subtitle": subtitle,
        "imageType": "CIRCLE",
    }
    if image_url:
        result["imageUrl"] = image_url
    return result

def card_action(action_label: str, function: str, extra_params: Optional[dict[str, str]] = None,) -> dict[str, Any]:
    parameters = [{"key": "action", "value": function}]
    if extra_params:
        parameters.extend(
            {"key": key, "value": str(value)}
            for key, value in extra_params.items()
        )

    return {
        "actionLabel": action_label,
        "onClick": {
            "action": {
                "function": CLOUD_RUN_URL,
                "parameters": parameters,
            }
        },
    }

def text_input(name: str, label: str, hint: str = "", value: str = "", input_type: str = "SINGLE_LINE",) -> dict[str, Any]:
    return {
        "textInput": {
            "name": name,
            "label": label,
            "type": input_type,
            "hintText": hint,
            "value": value,
        }
    }

def button(function: str, text: str = "", color: Optional[dict[str, float]] = None, icon_name: Optional[str] = None, alt_text: str = "", extra_params: Optional[dict[str, str]] = None, apply_default_color: bool = True,) -> dict[str, Any]:
    parameters = [{"key": "action", "value": function}]
    if extra_params:
        parameters.extend(
            {"key": key, "value": str(value)}
            for key, value in extra_params.items()
        )

    result: dict[str, Any] = {
        "onClick": {
            "action": {
                "function": CLOUD_RUN_URL,
                "parameters": parameters,
            }
        }
    }
    if text:
        result["text"] = text
    if icon_name:
        result["icon"] = {"materialIcon": {"name": icon_name}}
    if alt_text:
        result["altText"] = alt_text
    if color:
        result["color"] = color
    elif apply_default_color and text:
        result["color"] = DEFAULT_BLUE
    return result

def button_list(buttons: list[dict[str, Any]]) -> dict[str, Any]:
    return {"buttonList": {"buttons": buttons}}

def decorated_text(text: str, button: Optional[dict[str, Any]] = None,) -> dict[str, Any]:
    widget: dict[str, Any] = {"text": text}
    if button:
        widget["button"] = button
    return {"decoratedText": widget}

def columns(widgets: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "columns": {
            "columnItems": [
                {
                    "horizontalSizeStyle": "FILL_AVAILABLE_SPACE",
                    "widgets": [widget],
                }
                for widget in widgets
            ]
        }
    }